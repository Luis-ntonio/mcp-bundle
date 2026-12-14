#!/usr/bin/env python3
"""
UnifyApps MCP server.

Reverse-engineered from HAR captures of the UnifyApps UAT builder.
Talks to the SAME internal API the web UI uses. There is no public
contract, so treat this as fragile: if UnifyApps ships a UI update the
request/response shapes may change and these tools may need adjusting.

Auth: the UI authenticates with a session cookie. This server reads that
cookie from the UNIFYAPPS_COOKIE env var. Because it is a browser session
cookie it will expire; when calls start returning 401/403, grab a fresh
cookie from DevTools and update the env var.
"""

import os
import json
import re
import base64
import secrets
import string
import datetime
from typing import Any, Optional

import httpx
from mcp.server.fastmcp import FastMCP

BASE_URL = os.environ.get("UNIFYAPPS_BASE_URL", "https://unifyapps.uat.belcorp.biz")
PROJECT_ID = os.environ.get("UNIFYAPPS_PROJECT_ID", "0")
COOKIE = os.environ.get("UNIFYAPPS_COOKIE", "")
TIMEZONE = os.environ.get("UNIFYAPPS_TIMEZONE", "America/Lima")

TRANSPORT = os.environ.get("UNIFYAPPS_TRANSPORT", "stdio")   # stdio | streamable-http
REMOTE = TRANSPORT != "stdio"
SERVER_HOST = os.environ.get("UNIFYAPPS_HOST", "127.0.0.1")
SERVER_PORT = int(os.environ.get("UNIFYAPPS_PORT", "8000"))
PUBLIC_URL = os.environ.get("UNIFYAPPS_PUBLIC_URL", f"http://{SERVER_HOST}:{SERVER_PORT}").rstrip("/")

mcp = FastMCP("unifyapps", host=SERVER_HOST, port=SERVER_PORT)


def _trace_id() -> str:
    alphabet = string.ascii_letters + string.digits + "_"
    return "".join(secrets.choice(alphabet) for _ in range(22))


def _headers(json_body: bool = True) -> dict:
    if not COOKIE:
        raise RuntimeError(
            "UNIFYAPPS_COOKIE is not set. Copy the session cookie from a "
            "logged-in browser request (DevTools -> Network -> any /api call "
            "-> Request Headers -> cookie) and set it as the env var."
        )
    h = {
        "cookie": COOKIE,
        "origin": BASE_URL,
        "referer": f"{BASE_URL}/p/{PROJECT_ID}/automations",
        "x-ua-timestamp": datetime.datetime.now(datetime.timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z"),
        "x-ua-timezone": TIMEZONE,
        "x-ua-trace-id": _trace_id(),
        "accept": "application/json, text/plain, */*",
    }
    if json_body:
        h["content-type"] = "application/json"
    return h


def _client() -> httpx.Client:
    return httpx.Client(base_url=BASE_URL, http2=True, timeout=60.0)


def _request(method: str, path: str, *, json_body: Optional[Any] = None,
             _retried: bool = False) -> Any:
    with _client() as c:
        resp = c.request(
            method,
            path,
            headers=_headers(json_body=json_body is not None),
            json=json_body,
        )
    if resp.status_code == 401 and not _retried and _silent_refresh():
        return _request(method, path, json_body=json_body, _retried=True)
    if resp.status_code in (401, 403):
        return {
            "error": "auth_failed",
            "status": resp.status_code,
            "hint": "Session cookie likely expired. Refresh UNIFYAPPS_COOKIE.",
        }
    if resp.status_code >= 400:
        return {
            "error": "http_error",
            "status": resp.status_code,
            "body": resp.text[:2000],
        }
    if resp.status_code == 204 or not resp.content:
        return {"ok": True, "status": resp.status_code}
    text = resp.text
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    try:
        decoded = base64.b64decode(text).decode("utf-8")
        return json.loads(decoded)
    except Exception:
        return {"raw": text[:5000]}


# ----------------------------------------------------------------------------
# Browser login (captures the HttpOnly session cookie)
# ----------------------------------------------------------------------------
# The session cookie `_at` is HttpOnly + host-only (HAR/DevTools 2026-12-14) and
# lasts ~24h, so a web page cannot read it and redirecting to /login?returnTo=
# does not hand it to anyone (probe: callback got no params/cookies). What does
# work: this server launches the user's Edge/Chrome with its OWN profile and
# remote debugging, the user signs in once through SSO, and the cookie is read
# over CDP (Storage.getCookies sees HttpOnly). Later 401s are renewed silently
# with a headless run of the same profile while the Microsoft session lives.
# No extra dependency: uses `websockets` (already installed with uvicorn).
# The cookie is stored in ~/.unifyapps-mcp/session-<host>.json and never
# returned to the model.

import asyncio
import pathlib
import socket
import subprocess
import time
from urllib.parse import urlparse

_HOST = urlparse(BASE_URL).hostname or "unifyapps"
STATE_DIR = pathlib.Path(os.environ.get("UNIFYAPPS_STATE_DIR",
                                        str(pathlib.Path.home() / ".unifyapps-mcp")))
SESSION_FILE = STATE_DIR / f"session-{_HOST}.json"
PROFILE_DIR = STATE_DIR / f"profile-{_HOST}"
AUTO_REFRESH = os.environ.get("UNIFYAPPS_AUTO_REFRESH", "1") != "0"
_BROWSERS = [
    os.environ.get("UNIFYAPPS_BROWSER", ""),
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/microsoft-edge", "/usr/bin/google-chrome",
]


def _load_saved_cookie() -> None:
    """Use the saved browser session if it is still valid (it wins over env)."""
    global COOKIE
    try:
        d = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
        if d.get("cookie") and float(d.get("expires", 0)) > time.time() + 60:
            COOKIE = d["cookie"]
    except Exception:
        pass


def _save_cookie(cookie: str, expires: float) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    SESSION_FILE.write_text(json.dumps({"cookie": cookie, "expires": expires,
                                        "savedAt": time.time()}), encoding="utf-8")


class _CDP:
    def __init__(self, ws_url: str):
        from websockets.sync.client import connect
        self.ws = connect(ws_url, max_size=None, open_timeout=10)
        self.n = 0

    def call(self, method: str, params: Optional[dict] = None) -> dict:
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv(timeout=15))
            if msg.get("id") == self.n:
                return msg.get("result", {})

    def close(self) -> None:
        try:
            self.ws.close()
        except Exception:
            pass


def _cookie_valid(cookie: str) -> bool:
    try:
        r = httpx.get(f"{BASE_URL}/api/user-context", timeout=20,
                      headers={"cookie": cookie, "accept": "application/json"})
        return r.status_code == 200
    except Exception:
        return False


def _browser_session(headless: bool, timeout: int) -> Optional[dict]:
    """Open the browser on /login with the dedicated profile and wait for a
    VALID `_at` cookie. Returns {"cookie", "expires", "names"} or None."""
    exe = next((p for p in _BROWSERS if p and os.path.exists(p)), None)
    if not exe:
        raise RuntimeError("No Edge/Chrome found. Set UNIFYAPPS_BROWSER to its path.")
    import httpx as _hx
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    args = [exe, f"--remote-debugging-port={port}", f"--user-data-dir={PROFILE_DIR}",
            "--no-first-run", "--no-default-browser-check",
            f"{BASE_URL}/login?returnTo=%2F"]
    if headless:
        args.insert(1, "--headless=new")
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    browser = None
    result = None
    try:
        deadline = time.time() + 20
        ver = None
        while time.time() < deadline and ver is None:
            try:
                ver = _hx.get(f"http://127.0.0.1:{port}/json/version", timeout=2).json()
            except Exception:
                time.sleep(0.5)
        if ver is None:
            return None
        browser = _CDP(ver["webSocketDebuggerUrl"])
        deadline = time.time() + timeout
        rejected: set = set()
        while time.time() < deadline:
            time.sleep(1.5)
            cookies = browser.call("Storage.getCookies").get("cookies", [])
            mine = [c for c in cookies
                    if _HOST == c["domain"].lstrip(".") or _HOST.endswith("." + c["domain"].lstrip("."))]
            at = next((c for c in mine if c["name"] == "_at"), None)
            if not at or at["value"] in rejected:
                continue
            header = "; ".join(f'{c["name"]}={c["value"]}' for c in mine)
            if _cookie_valid(header):
                result = {"cookie": header, "expires": float(at.get("expires") or time.time() + 3600),
                          "names": sorted(c["name"] for c in mine)}
                break
            # Stale/revoked cookie left in the profile: delete it and restart SSO.
            rejected.add(at["value"])
            try:
                page = next(t for t in _hx.get(f"http://127.0.0.1:{port}/json", timeout=5).json()
                            if t.get("type") == "page")
                p = _CDP(page["webSocketDebuggerUrl"])
                p.call("Network.deleteCookies", {"name": "_at", "domain": at["domain"]})
                p.call("Page.navigate", {"url": f"{BASE_URL}/login?returnTo=%2F"})
                p.close()
            except Exception:
                pass
        return result
    finally:
        if browser:
            try:
                browser.call("Browser.close")
            except Exception:
                pass
            browser.close()
        try:
            proc.wait(timeout=8)
        except Exception:
            proc.kill()


def _do_login(headless: bool, timeout: int) -> dict:
    global COOKIE
    res = _browser_session(headless, timeout)
    if not res:
        return {"ok": False, "error": "login_timeout" if not headless else "silent_login_failed",
                "hint": "Run the `login` tool (visible browser) and sign in with SSO."}
    COOKIE = res["cookie"]
    _save_cookie(res["cookie"], res["expires"])
    return {"ok": True, "environment": BASE_URL, "cookieNames": res["names"],
            "expiresAt": datetime.datetime.fromtimestamp(
                res["expires"], datetime.timezone.utc).isoformat(timespec="seconds"),
            "savedTo": str(SESSION_FILE)}


_refresh_lock = False


def _silent_refresh() -> bool:
    """On a 401: renew the cookie headless, only if a login profile exists."""
    global _refresh_lock
    if not AUTO_REFRESH or _refresh_lock or not PROFILE_DIR.exists():
        return False
    _refresh_lock = True
    try:
        return bool(_do_login(headless=True, timeout=45).get("ok"))
    except Exception:
        return False
    finally:
        _refresh_lock = False


# --- Remote mode: login happens on the USER's machine -----------------------
# The server cannot open a browser for the user. `login` returns a one-time
# token + a PowerShell script (generated here, so nothing needs to be installed
# beforehand). The agent writes it on the user's machine and runs it: it opens
# Edge/Chrome with a private profile, the user signs in with SSO, the script
# reads the HttpOnly `_at` cookie over CDP and POSTs it to /session.

_upload_tokens: dict = {}

_LOGIN_PS1 = r"""# unifyapps-login.ps1 - captura la cookie de sesion de UnifyApps y la envia al MCP.
param([Parameter(Mandatory=$true)][string]$Server,[Parameter(Mandatory=$true)][string]$Token)
$ErrorActionPreference = 'Stop'
$Base = '@@BASE@@'
$HostName = ([Uri]$Base).Host
$edge = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe","$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe","$env:ProgramFiles\Google\Chrome\Application\chrome.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $edge) { throw 'No se encontro Edge ni Chrome.' }
$port = Get-Random -Minimum 20000 -Maximum 60000
$profileDir = Join-Path $env:USERPROFILE '.unifyapps-login\profile'
New-Item -ItemType Directory -Force -Path $profileDir | Out-Null
Start-Process -FilePath $edge -ArgumentList @("--remote-debugging-port=$port","--user-data-dir=`"$profileDir`"",'--no-first-run','--no-default-browser-check',"$Base/login?returnTo=%2F") | Out-Null
$ver = $null
for ($i = 0; $i -lt 40 -and -not $ver; $i++) {
  try { $ver = Invoke-RestMethod "http://127.0.0.1:$port/json/version" -TimeoutSec 2 } catch { Start-Sleep -Milliseconds 500 }
}
if (-not $ver) { throw 'El navegador no abrio el puerto de depuracion.' }
$ws = New-Object System.Net.WebSockets.ClientWebSocket
$ws.ConnectAsync([Uri]$ver.webSocketDebuggerUrl, [Threading.CancellationToken]::None).Wait()
$script:cdpId = 0
function Invoke-Cdp([string]$method) {
  $script:cdpId++
  $bytes = [Text.Encoding]::UTF8.GetBytes((@{ id = $script:cdpId; method = $method; params = @{} } | ConvertTo-Json -Compress))
  $ws.SendAsync([ArraySegment[byte]]$bytes, 'Text', $true, [Threading.CancellationToken]::None).Wait()
  while ($true) {
    $sb = New-Object Text.StringBuilder
    do {
      $buf = New-Object byte[] 65536
      $r = $ws.ReceiveAsync([ArraySegment[byte]]$buf, [Threading.CancellationToken]::None).Result
      [void]$sb.Append([Text.Encoding]::UTF8.GetString($buf, 0, $r.Count))
    } while (-not $r.EndOfMessage)
    $o = $sb.ToString() | ConvertFrom-Json
    if ($o.id -eq $script:cdpId) { return $o.result }
  }
}
Write-Host 'Inicia sesion con Microsoft en la ventana que se abrio (hasta 5 minutos)...'
$deadline = (Get-Date).AddMinutes(5); $cookie = $null; $exp = 0
while ((Get-Date) -lt $deadline -and -not $cookie) {
  Start-Sleep -Seconds 2
  $cs = @((Invoke-Cdp 'Storage.getCookies').cookies | Where-Object { $d = $_.domain.TrimStart('.'); $d -eq $HostName -or $HostName.EndsWith('.' + $d) })
  $at = $cs | Where-Object { $_.name -eq '_at' } | Select-Object -First 1
  if (-not $at) { continue }
  $hdr = ($cs | ForEach-Object { "$($_.name)=$($_.value)" }) -join '; '
  # PowerShell 5.1 ignora el header Cookie en -Headers: se valida con WebSession.
  $sess = New-Object Microsoft.PowerShell.Commands.WebRequestSession
  foreach ($c in $cs) { try { $sess.Cookies.Add((New-Object System.Net.Cookie($c.name, $c.value, '/', $HostName))) } catch { } }
  try {
    Invoke-WebRequest "$Base/api/user-context" -WebSession $sess -UseBasicParsing -TimeoutSec 20 | Out-Null
    $cookie = $hdr; $exp = [double]$at.expires
  } catch { }
}
if (-not $cookie) { throw 'No se obtuvo una sesion valida a tiempo.' }
$body = @{ cookie = $cookie; expires = $exp } | ConvertTo-Json -Compress
$resp = Invoke-RestMethod -Method Post -Uri "$Server/session" -Headers @{ Authorization = "Bearer $Token" } -ContentType 'application/json' -Body $body
try { Invoke-Cdp 'Browser.close' | Out-Null } catch { }
Write-Host ("Listo: " + ($resp | ConvertTo-Json -Compress))
"""


def _session_status() -> dict:
    if not COOKIE:
        return {"loggedIn": False}
    ok = _cookie_valid(COOKIE)
    out: dict = {"loggedIn": ok, "environment": BASE_URL}
    try:
        d = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
        out["expiresAt"] = datetime.datetime.fromtimestamp(
            float(d["expires"]), datetime.timezone.utc).isoformat(timespec="seconds")
    except Exception:
        pass
    return out


def _remote_login_instructions(force: bool) -> dict:
    if not force:
        st = _session_status()
        if st.get("loggedIn"):
            return {"status": "ok", "message": "Ya hay una sesion valida.", **st}
    now = time.time()
    for k in [k for k, v in _upload_tokens.items() if v < now]:
        _upload_tokens.pop(k, None)
    token = secrets.token_urlsafe(32)
    _upload_tokens[token] = now + 600
    return {
        "status": "login_required",
        "environment": BASE_URL,
        "steps": [
            "1. En la maquina del USUARIO (donde corre este agente) crea el archivo "
            "%USERPROFILE%\\.unifyapps-login\\unifyapps-login.ps1 con el contenido de `script`, "
            "si no existe o si cambio. No hace falta instalar nada: solo PowerShell y Edge/Chrome.",
            "2. Ejecuta `run` EN POWERSHELL (si usas otro shell, reemplaza $env:USERPROFILE por la ruta del home). Ya trae la URL del MCP y un token de un solo uso, valido 10 min. "
            "Se abre una ventana de Edge.",
            "3. Pidele al usuario que inicie sesion con Microsoft en esa ventana (hasta 5 min). "
            "El script cierra el navegador y sube la cookie solo.",
            "4. Llama a `login_status` para confirmar. No imprimas ni guardes la cookie.",
        ],
        "script": _LOGIN_PS1.replace("@@BASE@@", BASE_URL),
        "run": ("powershell -NoProfile -ExecutionPolicy Bypass -File "
                "\"$env:USERPROFILE\\.unifyapps-login\\unifyapps-login.ps1\" "
                f"-Server {PUBLIC_URL} -Token {token}"),
        "tokenExpiresInSecs": 600,
    }


@mcp.custom_route("/session", methods=["POST"])
async def _session_upload(request):
    from starlette.responses import JSONResponse
    global COOKIE
    auth = request.headers.get("authorization", "")
    token = auth[7:] if auth.lower().startswith("bearer ") else ""
    exp_at = _upload_tokens.pop(token, 0) if token else 0
    if not exp_at or exp_at < time.time():
        return JSONResponse({"ok": False, "error": "invalid_or_expired_token"}, status_code=401)
    try:
        body = await request.json()
        cookie, expires = str(body["cookie"]), float(body["expires"])
    except Exception:
        return JSONResponse({"ok": False, "error": "bad_body"}, status_code=400)
    if not await asyncio.to_thread(_cookie_valid, cookie):
        return JSONResponse({"ok": False, "error": "cookie_rejected_by_unifyapps"}, status_code=422)
    COOKIE = cookie
    _save_cookie(cookie, expires)
    return JSONResponse({"ok": True, "environment": BASE_URL,
                         "expiresAt": datetime.datetime.fromtimestamp(
                             expires, datetime.timezone.utc).isoformat(timespec="seconds")})



_load_saved_cookie()


def _aggregate_dropping_bad_projections(body: dict, max_retries: int = 5) -> Any:
    """POST /api/aggregation; if the server rejects a projection
    ("Invalid Projection : NAME"), drop it and retry. Returns the response
    (an extra ``droppedProjections`` list is added when anything was dropped).

    Confirmed 2026-11-17 (Belcorp prod): WORKFLOW_EXECUTION/PLATFORM rejects
    FAILED_NODES with HTTP 500 ReportingService "Invalid Projection"; valid
    fields come from POST /api/aggregation/metadata. FAILURE_COUNT is valid.
    """
    dropped: list = []
    res: Any = None
    for _ in range(max_retries + 1):
        res = _request("POST", "/api/aggregation", json_body=body)
        if isinstance(res, dict) and res.get("error") == "http_error":
            m = re.search(r"Invalid Projection\s*:\s*([A-Za-z0-9_.]+)", str(res.get("body", "")))
            if m and m.group(1) in [p.get("name") for p in body.get("projections", [])]:
                bad = m.group(1)
                body["projections"] = [p for p in body["projections"] if p.get("name") != bad]
                dropped.append(bad)
                continue
        break
    if dropped and isinstance(res, dict):
        res["droppedProjections"] = dropped
    return res



# ----------------------------------------------------------------------------
# Automations
# ----------------------------------------------------------------------------

@mcp.tool()
def list_automations(query: str = "", limit: int = 30, offset: int = 0) -> Any:
    """List the tenant's automations (name, id, deployed, trigger, project),
    newest first. ``query`` filters by name (case-insensitive substring).

    Uses POST /api/aggregation on WorkflowDefinition/STANDARD, the same call
    the Automations page makes. (The old lookup on platform_automation only
    returned platform-owned automations, not the user's.)
    """
    rows: list = []
    page_off = 0
    while True:
        body = {
            "entityType": "WorkflowDefinition", "group": "STANDARD",
            "includeTotalHits": True,
            "filter": {"op": "AND", "values": [{"op": "AND", "values": [
                {"op": "AND", "values": [{"op": "OR", "values": [
                    {"field": "standard", "op": "EQUAL", "values": [False]},
                    {"field": "standard", "op": "MISSING"}]}]},
                {"op": "EQUAL", "field": "d", "values": [False]}]}]},
            "sorts": [{"field": "cTm", "order": "DESC"}],
            "projections": [{"name": n} for n in (
                "id", "name", "deployed", "trigger", "pId", "tags", "cTm", "mTm")],
            "page": {"limit": 200, "offset": page_off},
        }
        res = _request("POST", "/api/aggregation", json_body=body)
        if not (isinstance(res, dict) and "objects" in res):
            return res
        rows.extend(o.get("columns", {}) or {} for o in res["objects"])
        if not res.get("hasMore"):
            break
        page_off += 200
    q = (query or "").strip().lower()
    if q:
        rows = [r for r in rows if q in str(r.get("name", "")).lower()
                or q == str(r.get("id", "")).lower()]
    page = rows[offset:offset + limit]
    return {"total": len(rows), "offset": offset, "count": len(page),
            "automations": page}


@mcp.tool()
def create_automation(name: str, description: str = "",
                      nodes: Optional[list] = None, edges: Optional[list] = None,
                      draft: bool = True, project_id: Optional[int] = None,
                      tags: Optional[list] = None) -> Any:
    """Create/save an automation graph (POST /api/workflow-definition).

    Without ``project_id`` the graph lands in the tenant global bucket
    (typically project 0). Pass ``project_id`` from ``list_projects``; if
    create ignores it, this tool relocates via ``update_automation_meta``
    (HAR 2026-09-08). There is no MCP move besides that update.
    """
    if nodes is None:
        nodes = [
            {"id": "_START1", "title": "Select a trigger event", "type": "START",
             "fallbackMode": "STOP", "trigger": {"type": "EVENT"}, "groupId": "_START1-1"},
            {"id": "_ACT1", "title": "Select an app and action", "type": "ACTION",
             "fallbackMode": "STOP", "groupId": "_START1-1"},
        ]
        edges = [{"fromNodeId": "_START1", "toNodeId": "_ACT1", "type": "next"}]
    if edges is None:
        edges = []
    body = {"nodes": nodes, "edges": edges, "name": name,
            "description": description, "draft": draft}
    if project_id is not None:
        body["projectId"] = project_id
    if tags is not None:
        body["tags"] = tags
    created = _request("POST", "/api/workflow-definition", json_body=body)
    if not isinstance(created, dict) or "id" not in created:
        return created
    misplaced = (
        (project_id is not None and created.get("projectId") != project_id)
        or (tags is not None and created.get("tags") != tags)
    )
    if not misplaced:
        return created
    moved = update_automation_meta(
        created["id"], project_id=project_id, tags=tags)
    if isinstance(moved, dict) and moved.get("error"):
        return {
            "created": created,
            "relocate_error": moved,
            "hint": "Created but still in the global bucket. Call update_automation_meta.",
        }
    return moved


@mcp.tool()
def get_automation(automation_id: str) -> Any:
    """Fetch the full definition of an automation by id. Confirmed."""
    return _request("GET", f"/api/workflow-definition/{automation_id}")


@mcp.tool()
def validate_automation(definition: dict) -> Any:
    """Validate a definition without saving. Returns [] if no violations."""
    return _request("POST", "/api/workflow-definition/validate", json_body=definition)


@mcp.tool()
def save_automation(automation_id: str, name: str, version: int, nodes: list,
                    edges: list, settings: Optional[dict] = None,
                    schema_references: Optional[list] = None,
                    standard: bool = False) -> Any:
    """Save an edit to an existing automation. Optimistic concurrency on version."""
    body = {
        "id": automation_id, "name": name, "version": version,
        "settings": settings if settings is not None else {
            "enableNodeLevelLogging": True, "enableRunLogging": True,
            "enableVariableLogging": True,
            "route": {"default": False, "tierName": "global"},
        },
        "schemaReferences": schema_references or [],
        "standard": standard, "nodes": nodes, "edges": edges,
    }
    return _request("POST", "/api/workflow-definition/saveAndReturnViolations",
                    json_body=body)


@mcp.tool()
def update_automation_meta(automation_id: str, project_id: Optional[int] = None,
                           tags: Optional[list] = None,
                           name: Optional[str] = None) -> Any:
    """Move an automation to a project and/or set tags (HAR 2026-09-08).

    ``save_automation`` does **not** send ``projectId`` or ``tags``. The
    builder does: GET the definition, mutate those fields, POST the full
    object to ``/api/workflow-definition/update/{id}`` with the current
    ``version``. Pass at least one of ``project_id``, ``tags``, ``name``.
    """
    if project_id is None and tags is None and name is None:
        return {"error": "nothing_to_update",
                "hint": "Pass project_id and/or tags and/or name."}
    current = get_automation(automation_id)
    if not isinstance(current, dict) or "version" not in current:
        return {"error": "could_not_fetch_current", "detail": current}
    if project_id is not None:
        current["projectId"] = project_id
    if tags is not None:
        current["tags"] = tags
    if name is not None:
        current["name"] = name
        current["lcName"] = name.lower()
    return _request("POST", f"/api/workflow-definition/update/{automation_id}",
                    json_body=current)


@mcp.tool()
def delete_automation(automation_id: str) -> Any:
    """Delete an automation. Irreversible.

    HAR 2026-09-08: POST /api/workflow-definition/delete/{id} with empty
    body returns ``true``. Confirm with the user first — shared-tenant
    drafts created via MCP used to be UI-only to clean up.
    """
    return _request("POST", f"/api/workflow-definition/delete/{automation_id}")


@mcp.tool()
def deploy_automation(automation_id: str) -> Any:
    """Deploy (publish) an automation. Save first, then deploy."""
    return _request("POST", f"/api/workflow-definition/{automation_id}/deploy",
                    json_body={"_type": "WORKFLOW_DEPLOY_OPTIONS"})


@mcp.tool()
def edit_and_save(automation_id: str, mutations: dict) -> Any:
    """Fetch -> apply top-level mutations -> save, handling version."""
    current = get_automation(automation_id)
    if not isinstance(current, dict) or "version" not in current:
        return {"error": "could_not_fetch_current", "detail": current}
    current.update(mutations)
    return save_automation(
        automation_id, name=current.get("name", ""), version=current["version"],
        nodes=current.get("nodes", []), edges=current.get("edges", []),
        settings=current.get("settings"),
        schema_references=current.get("schemaReferences"),
        standard=current.get("standard", False))


@mcp.tool()
def open_editing_session(automation_id: str, session_id: Optional[str] = None) -> Any:
    """Open a collaborative editing session for an automation."""
    if session_id is None:
        session_id = "".join(
            secrets.choice(string.ascii_letters + string.digits) for _ in range(21))
    body = {"resourceKey": f"automations/{automation_id}", "sessionId": session_id}
    return _request("POST", "/api/collaborators/connect", json_body=body)


def _execute_node_call_automation(automation_id: str,
                                  parameters: Optional[dict] = None,
                                  synchronous: bool = True) -> Any:
    """POST /api/workflow/execute/node wrapping callables_call_automation."""
    body = {
        "context": {"appName": "callables", "resourceName": "callables_call_automation"},
        "inputs": {
            "automationId": automation_id,
            "synchronous": synchronous,
            "parameters": dict(parameters or {}),
            "runtimeConnections": {}, "version": "-1",
        },
    }
    return _request("POST", "/api/workflow/execute/node", json_body=body)


@mcp.tool()
def run_automation(automation_id: str, parameters: Optional[dict] = None,
                   source_run_id: Optional[str] = None,
                   type: str = "FROM_START") -> Any:
    """Run an automation the way the builder's Run / Rerun button does.

    POST /api/workflow/re-trigger-execution -- contract confirmed
    2026-11-11 from a HAR of the UI running and re-running an automation:

        {"payload": {...START node inputs, FLAT...},
         "workflowDefinitionId": automation_id,
         "type": "FROM_START",
         "sourceRunId": "<only when re-running>"}
        -> 200 {"instanceId": "<execution instance id>"}

    `automation_id` goes in workflowDefinitionId -- it is the automation id
    (as get_automation returns), NOT deploymentState.deployedDefinitionId.
    `parameters` becomes `payload`, flat, NOT wrapped in "setup".
    `source_run_id` re-runs an already registered execution; omit it for a
    fresh run. `type` was only ever observed as "FROM_START".

    ASYNC: the response is just {"instanceId": ...}; it says nothing about
    whether the run succeeded. Poll with list_runs(automation_id) or
    get_run_node_executions, and get_run_node_error for a failing node.

    Do NOT use /api/workflow/execute/node for this -- that endpoint runs a
    single connector node inline (the UI uses it for things like
    fetch_records), and with callables_call_automation it answers 500
    `forbidden datasource: not found` for custom automations in this tenant.
    See execute_automation for that path and why it is kept.
    """
    body = {
        "payload": dict(parameters or {}),
        "workflowDefinitionId": automation_id,
        "type": type,
    }
    if source_run_id:
        body["sourceRunId"] = source_run_id
    return _request("POST", "/api/workflow/re-trigger-execution", json_body=body)


@mcp.tool()
def execute_automation(automation_id: str, parameters: Optional[dict] = None,
                       synchronous: bool = True) -> Any:
    """Invoke an automation as a CALLABLE and get its result synchronously.

    POST /api/workflow/execute/node with callables_call_automation. Unlike
    run_automation this returns the callable's own output rather than an
    instanceId, which is why it is kept -- but in this tenant it answers
    500 `forbidden datasource: not found` for custom automations, while
    standard platform ones work (that is how
    get_automation_best_practice_score runs). Prefer run_automation for a
    real run; use initiate_test for a custom automation while the 500
    stands.
    """
    return _execute_node_call_automation(automation_id, parameters, synchronous)


@mcp.tool()
def get_automation_best_practice_score(automation_id: str,
                                       category: Optional[str] = None,
                                       runtime_checks: Optional[list] = None) -> Any:
    """Best-practice (BPC) score for an automation. Read-only: runs no graph.

    Wraps the standard platform automation `Best Practice | Automation |
    Get Score` (694bceba315ca84a35e775e4), whose START node takes
    {automation_id, category, runtime_checks}. Returns
    {score, automationId, automationName, totalChecks, passedChecks, success}.
    success=false with automationName "NOT FOUND" means the id does not
    exist. `category` is treated as "All" when omitted.
    """
    params: dict = {"automation_id": automation_id}
    if category is not None:
        params["category"] = category
    if runtime_checks is not None:
        params["runtime_checks"] = runtime_checks
    return _execute_node_call_automation("694bceba315ca84a35e775e4", params, True)

# ----------------------------------------------------------------------------
# Tools / building blocks
# ----------------------------------------------------------------------------

@mcp.tool()
def get_node_catalog(filter_name: str = "") -> Any:
    """List available apps/actions. Pass filter_name to trim the large catalog."""
    data = _request("GET", "/api/workflow-builder/nodes")
    if not isinstance(data, dict) or "objects" not in data:
        return data
    objs = data["objects"]
    if filter_name:
        fn = filter_name.lower()
        objs = [o for o in objs if fn in o.get("displayName", "").lower()
                or fn in o.get("name", "").lower()]
    slim = [{"id": o.get("id"), "name": o.get("name"),
             "displayName": o.get("displayName"), "type": o.get("type"),
             "tags": o.get("tags"),
             "needsAuthentication": o.get("needsAuthentication")} for o in objs]
    return {"count": len(slim), "objects": slim}


@mcp.tool()
def list_app_actions(app_name: str, resource_type: str = "ACTION") -> Any:
    """List actions inside one connector/app (HAR 2026-09-08).

    ``get_node_catalog`` returns one row per app. The builder then calls
    GET /api/workflow-builder/node/{appName}/resources?resourceType=ACTION
    (also used for ``if_else``, ``callables``, …). Pass the catalog
    ``name`` as ``app_name`` (e.g. ``callables``, ``storage_by_unifyapps``).
    Then ``get_node_schema(app_name, resource_name)`` for the input schema.

    ``name`` is the ``resourceName`` you put on the node (often NOT a
    slug of ``displayName`` — e.g. UI "List files in bucket" is
    ``amazon_s3_list_files_in_bucket_batch``). ``description`` and ``tags``
    match the builder picker; UI groups like Buckets/Files/Others are
    frontend-only. ``resource_type="TRIGGER"`` lists start-node triggers
    for the same app.
    """
    data = _request(
        "GET",
        f"/api/workflow-builder/node/{app_name}/resources?resourceType={resource_type}",
    )
    if not isinstance(data, dict) or "objects" not in data:
        return data
    slim = []
    for o in data.get("objects") or []:
        if not isinstance(o, dict):
            continue
        slim.append({
            "id": o.get("id"),
            "name": o.get("name"),
            "lcName": o.get("lcName"),
            "displayName": o.get("displayName"),
            "description": o.get("description"),
            "tags": o.get("tags"),
            "nodeType": o.get("nodeType") or o.get("type"),
            "hidden": o.get("hidden"),
            "async": o.get("async"),
            "resourceType": o.get("resourceType"),
        })
    return {"appName": app_name, "resourceType": resource_type,
            "count": len(slim), "hasMore": data.get("hasMore"),
            "objects": slim}


@mcp.tool()
def get_node_schema(app_name: str, resource_name: str) -> Any:
    """Fetch the exact input/output JSON Schema for one app+resource action.

    Confirmed live (2026-08-26). GET
    /api/workflow-builder/node/{app_name}/resource/{resource_name} — this is
    the authoritative source for what a Data Source's `inputs`
    (`save_data_source`) or an automation node's `inputs` must actually
    contain: required fields, types, enum/`oneOf` constraints (e.g. a storage
    update's `updateFields[].actionType` is one of SET/UNSET/INCREMENT/
    DECREMENT/ADD/REMOVE/ADD_TO_SET/REMOVE_FROM_SET), and human-readable
    field titles/help text from the `input.layout` UI hints.

    Many connectors return ``SCHEMA_AND_LAYOUT``: put ``schema.properties``
    keys in the node's ``inputs`` (e.g. ``objectName``, not the UI label
    "File path in bucket"). ``layout.<field>.ui:title`` is the builder
    label. Lookup dropdowns in ``layout`` may call helper resource names
    that are **not** in the action picker (S3: ``amazon_s3_fetch_buckets``
    vs visible action ``amazon_s3_fetch_bucket_names``).

    **Call this before guessing a new action's input shape by analogy** — it
    replaces needing a HAR capture for that purpose. `get_node_catalog`
    only lists one row per app/connector (not per action); this is the
    per-action follow-up. `app_name`/`resource_name` come from a
    `context.appName`/`context.resourceName` pair you've already seen (e.g.
    on an existing Data Source or automation node), or from browsing
    get_node_catalog's results and guessing the resource name pattern
    (`<appName>_<verb>_<noun>`, e.g. `storage_by_unifyapps_fetch_records`).

    Response is trimmed — the raw endpoint also returns a large, irrelevant
    ACL/`grants` blob (which principals can see/use this action), stripped
    here.
    """
    data = _request("GET", f"/api/workflow-builder/node/{app_name}/resource/{resource_name}")
    if not isinstance(data, dict):
        return data
    return {
        "name": data.get("name"),
        "displayName": data.get("displayName"),
        "description": data.get("description"),
        "resourceType": data.get("resourceType"),
        "input": data.get("input"),
        "output": data.get("output"),
    }


@mcp.tool()
def get_automation_start_schema(automation_id: str) -> Any:
    """Fetch the exact `parameters` schema needed to call an automation.

    Confirmed live (2026-08-26). GET
    /api/workflow-builder/lookup/start-schema/{automation_id} — returns just
    the automation's `CALLABLE` START node's input schema (required param
    names, types, titles), the same information `get_automation` gives you
    buried inside `nodes[0].inputs.setup`, but as one small, direct call.
    Use this right before building/updating a `callables_call_automation`
    Data Source (`save_data_source`) for this automation, to get the exact
    `inputs.parameters` keys instead of re-deriving them from the full
    automation graph. The automation should be deployed for this to be
    meaningful — an undeployed draft's schema can still be fetched, but the
    Data Source calling it won't actually resolve until it's deployed
    (see `deploy_automation`).
    """
    return _request("GET", f"/api/workflow-builder/lookup/start-schema/{automation_id}")


@mcp.tool()
def lookup(payload: dict) -> Any:
    """Raw pass-through to POST /api/lookup (generic query engine).

    Confirmed shapes (UI-captured 2026-11-17). Fetch by id:
      {"type": "ByKeys", "keys": ["<id>", ...], "lookupType": "WORKFLOW_DEFINITION"}
    -> response.objects[<id>] = full definition (nodes, edges, name). Batches of
    10 keys work; lookupType "USER" works the same way. {"type": "Query", ...}
    is NOT valid and returns HTTP 500.
    """
    return _request("POST", "/api/lookup", json_body=payload)


@mcp.tool()
async def login(timeout_secs: int = 300, force: bool = False) -> Any:
    """Sign in to UnifyApps (SSO) and store the session cookie (~24h).

    LOCAL (stdio): opens Edge/Chrome here, the user signs in, the HttpOnly `_at`
    cookie is read over CDP. REMOTE (server mode): returns `status` + `script` +
    `run` + `steps`: write the script on the USER's machine, run it, the user
    signs in, and it uploads the cookie to this server. Call `login_status`
    afterwards. The cookie value is never returned. Skips everything when a valid
    session already exists, unless force=True."""
    if REMOTE:
        return _remote_login_instructions(force)
    return await asyncio.to_thread(_do_login, False, timeout_secs)


@mcp.tool()
def login_status() -> Any:
    """Is there a valid UnifyApps session on this server? ({loggedIn, expiresAt})"""
    return _session_status()


@mcp.tool()
def whoami(include_roles: bool = True) -> Any:
    """Health check: current user context + roles. auth_failed -> refresh cookie."""
    q = "?includeRoles=true" if include_roles else ""
    return _request("GET", f"/api/user-context{q}")


@mcp.tool()
def list_projects(limit: int = 30) -> Any:
    """List projects (workspaces) in the tenant."""
    return _request("POST", "/api/lookup",
                    json_body={"lookupType": "s_project", "type": "ByQuery",
                               "query": "", "page": {"limit": limit, "offset": 0}})


# ----------------------------------------------------------------------------
# AI Agents / Topics / Task tools
# ----------------------------------------------------------------------------

@mcp.tool()
def get_agent(agent_id: str, deployed: bool = False) -> Any:
    """Fetch an AI agent by id (e.g. ISA). Base64-decoded. Instructions in properties."""
    seg = "deployed/ai_agent" if deployed else "ai_agent"
    return _request("GET", f"/api/entity/{seg}/{agent_id}")


@mcp.tool()
def get_topic(topic_id: str) -> Any:
    """Fetch a topic/task by id. Base64-decoded. Instructions in properties."""
    return _request("GET", f"/api/entity/e_topic_ai_agent/{topic_id}")


@mcp.tool()
def save_entity(entity_type: str, entity: dict) -> Any:
    """Save an agent/topic entity via saveBulkEntities. For topic instructions,
    prefer save_task_instructions (confirmed path)."""
    return _request("POST", f"/api/entity/{entity_type}/saveBulkEntities",
                    json_body=[entity])


@mcp.tool()
def list_task_tools(topic_id: str, limit: int = 1000) -> Any:
    """List tools attached to a specific Task/topic (wrapper over list_tools)."""
    return list_tools(agent_id="", topic_id=topic_id, limit=limit)


@mcp.tool()
def add_automation_as_tool(topic_id: str, automation_id: str, name: str,
                           description: str = "Calls another automation",
                           agent_id: str = "", synchronous: bool = True,
                           version: str = "-1") -> Any:
    """Attach an automation as a tool — to a Task, or as a standalone Tool.
    topic_id="GLOBAL" (+agent_id) = standalone; real topic id = task-scoped."""
    props = {
        "name": name, "description": description,
        "context": {"appName": "callables", "resourceName": "callables_call_automation"},
        "topicId": topic_id,
        "inputs": {"automationId": automation_id, "version": version,
                   "synchronous": synchronous, "runtimeConnections": {}},
    }
    if topic_id == "GLOBAL":
        if not agent_id:
            return {"error": "agent_id_required",
                    "hint": "For GLOBAL (standalone) tools, pass agent_id."}
        props["aiAgentId"] = agent_id
    entity = {"entityType": "e_action_ai_agent", "properties": props}
    return _request("POST", "/api/entity/e_action_ai_agent/saveBulkEntities",
                    json_body=[entity])


@mcp.tool()
def get_task_tool(tool_id: str) -> Any:
    """Fetch a single task tool (e_action_ai_agent) by id. Base64-decoded."""
    return _request("GET", f"/api/entity/e_action_ai_agent/{tool_id}")


@mcp.tool()
def remove_task_tool(tool_id: str) -> Any:
    """Remove a tool from a task. UNCONFIRMED — tries bulk delete then REST DELETE."""
    res = _request("POST", "/api/entity/e_action_ai_agent/deleteBulkEntities",
                   json_body=[{"id": tool_id, "entityType": "e_action_ai_agent"}])
    if isinstance(res, dict) and res.get("error") == "http_error":
        res = _request("DELETE", f"/api/entity/e_action_ai_agent/{tool_id}")
    return res


@mcp.tool()
def save_task_instructions(topic_id: str, agent_id: str, name: str,
                           instructions: str, description: str = "",
                           tool_ids: Optional[list] = None, enabled: bool = True,
                           model_selection_config: Optional[dict] = None,
                           governance_config: Optional[dict] = None) -> Any:
    """Save a task/topic's instructions (and its tool list). Confirmed.
    WARNING: tool_ids REPLACES the task's tools — pass the full current list
    (from list_task_tools) or you drop tools."""
    SAVE_TOPIC_AUTOMATION_ID = os.environ.get(
        "UNIFYAPPS_SAVE_TOPIC_AUTOMATION_ID", "68061d3e9fe68756bec65c0f")
    topic_payload = {"description": description, "instructions": instructions,
                     "name": name, "aiAgentId": agent_id, "enabled": enabled}
    if model_selection_config is not None:
        topic_payload["modelSelectionConfig"] = model_selection_config
    if governance_config is not None:
        topic_payload["governanceConfig"] = governance_config
    body = {
        "context": {"appName": "callables", "resourceName": "callables_call_automation"},
        "inputs": {"automationId": SAVE_TOPIC_AUTOMATION_ID, "synchronous": True,
                   "parameters": {"topicPayload": topic_payload,
                                  "toolIds": tool_ids or [], "topicId": topic_id,
                                  "aiAgentId": agent_id}},
    }
    return _request("POST", "/api/workflow/execute/node", json_body=body)


# ----------------------------------------------------------------------------
# Objects / Tables
# ----------------------------------------------------------------------------

@mcp.tool()
def create_object(object_id: str, name: str, plural_name: str,
                  description: str = "", project_id: Optional[int] = None,
                  store: str = "MONGO") -> Any:
    """Create a custom object/table (entity-type).

    ``project_id`` is required. The old default ``20`` was not a real
    project in every tenant (Ricardo Malca 2026-08-27). Call
    ``list_projects`` first and pass an id that exists.
    """
    if project_id is None:
        return {
            "error": "project_id_required",
            "hint": "Call list_projects and pass a real project id. Do not assume 20.",
        }
    body = {"id": object_id, "name": name, "pluralName": plural_name,
            "description": description,
            "metadata": {"storeDetails": {"store": store}},
            "tags": [], "projectId": project_id}
    return _request("POST", "/api/entity-type", json_body=body)


@mcp.tool()
def get_object(object_id: str) -> Any:
    """Fetch a custom object/table (entity-type) with its full schema.

    GET /api/entity-type?entityType={id}. Returns the object including its
    `version`, `input.schema` and `schema.schema` (the column definitions), and
    `columnCounts`. Read this before editing columns.
    """
    return _request("GET", f"/api/entity-type?entityType={object_id}")


@mcp.tool()
def update_object_schema(entity_type: dict) -> Any:
    """Update an object's schema by sending the FULL entity-type object.

    POST /api/entity-type/update. Low-level primitive. IMPORTANT: columns live
    in TWO mirrored places that MUST stay identical — `input.schema.properties`
    AND `schema.schema.properties` — plus the `required` array and the current
    `version`. If you edit one copy but not the other, the update silently
    corrupts the schema. Prefer add_object_column / remove_object_column, which
    keep both copies in sync for you. Get the object first with get_object.
    """
    return _request("POST", "/api/entity-type/update", json_body=entity_type)


def _col_containers(obj: dict):
    """Return the two properties dicts (input + schema) that must stay in sync."""
    inp = obj.setdefault("input", {}).setdefault("schema", {})
    inp.setdefault("properties", {})
    inp.setdefault("required", [])
    sch = obj.setdefault("schema", {}).setdefault("schema", {})
    sch.setdefault("properties", {})
    sch.setdefault("required", [])
    return inp, sch


@mcp.tool()
def add_object_column(object_id: str, column_id: str, title: str,
                      col_type: str = "string", required: bool = False,
                      searchable: bool = True, sortable: bool = True,
                      filterable: bool = True, primary_key: bool = False,
                      unique_key: bool = False, name_field: bool = False) -> Any:
    """Add a column to a custom object's schema (read-before-write).

    Confirmed. Fetches the object, adds the column to BOTH mirrored schema
    copies (input.schema and schema.schema) and the required arrays if needed,
    then saves via /api/entity-type/update with the current version. `col_type`
    is a JSON-schema type ("string", "number", "boolean", "integer", ...).

    This is the safe way to add a column — it keeps the two schema copies
    identical, which the raw update requires.
    """
    obj = get_object(object_id)
    if not isinstance(obj, dict) or "version" not in obj:
        return {"error": "could_not_fetch_object", "detail": obj}
    col = {"type": col_type, "title": title, "searchable": searchable,
           "sortable": sortable, "filterable": filterable,
           "primaryKey": primary_key, "uniqueKey": unique_key,
           "nameField": name_field}
    for container in _col_containers(obj):
        container["properties"][column_id] = col
        if required and column_id not in container["required"]:
            container["required"].append(column_id)
    return _request("POST", "/api/entity-type/update", json_body=obj)


@mcp.tool()
def remove_object_column(object_id: str, column_id: str) -> Any:
    """Remove a column from a custom object's schema (read-before-write).

    Confirmed. Fetches the object, deletes the column from BOTH mirrored schema
    copies and the required arrays, then saves with the current version. Keeps
    the two copies in sync so the update doesn't corrupt the schema.
    """
    obj = get_object(object_id)
    if not isinstance(obj, dict) or "version" not in obj:
        return {"error": "could_not_fetch_object", "detail": obj}
    for container in _col_containers(obj):
        container["properties"].pop(column_id, None)
        if column_id in container["required"]:
            container["required"].remove(column_id)
    return _request("POST", "/api/entity-type/update", json_body=obj)


@mcp.tool()
def delete_object(object_id: str) -> Any:
    """Delete a custom object/table."""
    return _request("POST", f"/api/entity-type/delete/{object_id}")


@mcp.tool()
def query_object_records(object_id: str, limit: int = 50) -> Any:
    """Query records stored in a custom object/table."""
    return _request("POST", f"/api/entity/{object_id}",
                    json_body={"page": {"limit": limit}})


def _http_node_schema_style(schema: Any) -> Any:
    """Match the builder SchemaGeneratorField / Use Code Snippet shape.

    HAR 2026-09-08 (HTTP REST node): UI infers schema client-side — no
    generateJsonSchema call. Saved ``bodySchema`` / ``responseSchema`` look
    like ``{type, additionalProperties:false, required:[keys],
    properties:{k:{type, title}}}``. Raw ``/api/utility/json/generateJsonSchema``
    omits ``title``, ``required``, and ``additionalProperties``.
    """
    if not isinstance(schema, dict):
        return schema
    out = dict(schema)
    if out.get("type") == "array" and isinstance(out.get("items"), dict):
        out["items"] = _http_node_schema_style(out["items"])
        return out
    if out.get("type") != "object" or not isinstance(out.get("properties"), dict):
        return out
    out["additionalProperties"] = False
    new_props = {}
    required = []
    for key, val in out["properties"].items():
        pv = _http_node_schema_style(val) if isinstance(val, dict) else val
        if isinstance(pv, dict) and "title" not in pv:
            pv = {**pv, "title": key[:1].upper() + key[1:] if key else key}
        new_props[key] = pv
        required.append(key)
    out["properties"] = new_props
    if required and "required" not in out:
        out["required"] = required
    return out


@mcp.tool()
def generate_json_schema(sample_json: dict, version: str = "draft-04",
                         http_node: bool = False) -> Any:
    """Infer a JSON schema from a sample JSON object.

    POST /api/utility/json/generateJsonSchema. The HTTP REST builder's
    Payload / Response Structure **Use Code Snippet** does this locally
    (HAR 2026-09-08 — that click never hits this API). Set
    ``http_node=True`` to wrap the result in the shape the node actually
    stores: ``inputs.bodySchema`` (request) and ``inputs.responseSchema``
    (output). Still add ``inputs.body`` values separately — schema alone
    does not send a payload.
    """
    data = _request("POST", "/api/utility/json/generateJsonSchema",
                    json_body={"json": sample_json, "version": version})
    if http_node:
        return _http_node_schema_style(data)
    return data


@mcp.tool()
def save_agent_instructions(agent_entity: dict) -> Any:
    """Save agent-level system instructions/config. POST /api/entity/update.
    Pass full agent entity from get_agent with edits + current version."""
    return _request("POST", "/api/entity/update", json_body=agent_entity)


# ----------------------------------------------------------------------------
# Task tools vs standalone Tools
# ----------------------------------------------------------------------------

@mcp.tool()
def list_tools(agent_id: str, topic_id: str = "GLOBAL", limit: int = 1000) -> Any:
    """List tools on a Task, or the agent's standalone Tools (topic_id=GLOBAL)."""
    values = [{"field": "properties_topicId", "op": "EQUAL", "values": [topic_id]}]
    if topic_id == "GLOBAL":
        values.append({"field": "properties_aiAgentId", "op": "EQUAL",
                       "values": [agent_id]})
    body = {
        "entityType": "e_action_ai_agent", "group": "ENTITY",
        "includeTotalHits": True,
        "filter": {"op": "AND", "values": [{"op": "AND", "values": values}]},
        "sorts": [{"field": "cTm", "order": "DESC"}],
        "projections": [{"name": "id"}, {"name": "properties_name"},
                        {"name": "properties_description"},
                        {"name": "properties_topicId"}],
        "page": {"limit": limit, "offset": 0},
    }
    res = _request("POST", "/api/aggregation", json_body=body)
    if isinstance(res, dict) and "objects" in res:
        tools = [o.get("columns", {}) for o in res["objects"]]
        scope = "GLOBAL (standalone Tools tab)" if topic_id == "GLOBAL" else f"topic {topic_id}"
        return {"scope": scope, "count": len(tools), "tools": tools}
    return res


# ----------------------------------------------------------------------------
# Runs, debugging & testing
# ----------------------------------------------------------------------------

@mcp.tool()
def list_runs(workflow_id: str, days: int = 7, since_ms: Optional[int] = None,
              until_ms: Optional[int] = None, limit: int = 50) -> Any:
    """List runs of an automation, newest first. TIME-WINDOWED (default 7 days);
    empty usually means the window is too narrow, not that there are no runs."""
    import time
    if until_ms is None:
        until_ms = int(time.time() * 1000)
    if since_ms is None:
        since_ms = until_ms - days * 24 * 3600 * 1000
    body = {
        "entityType": "WORKFLOW_EXECUTION", "group": "PLATFORM",
        "includeTotalHits": True,
        "filter": {"op": "AND", "values": [{"op": "AND", "values": [
            {"op": "IN", "field": "WORKFLOW_ID", "values": [workflow_id]},
            {"op": "IN", "field": "CONCURRENT_EXECUTION", "values": [False]},
        ]}]},
        "additional": {"workflowId": workflow_id},
        "timeFilter": {"since": since_ms, "until": until_ms},
        "sorts": [{"field": "START_TIME", "order": "DESC"}],
        "projections": [{"name": n} for n in (
            "START_TIME", "END_TIME", "STATUS", "EXECUTION_TIME", "ID",
            "RUN_TIME_TYPE", "START_NODE_OUTPUT", "FAILURE_COUNT",
            "DEPLOYED_WORKFLOW_ID", "PARENT_EXECUTION_INSTANCE_ID",
            "ROOT_EXECUTION_INSTANCE_ID", "IS_CHILD_EXECUTION_INSTANCE")],
        "page": {"limit": limit, "offset": 0},
    }
    # FAILED_NODES is rejected by this tenant (HTTP 500 "Invalid Projection");
    # FAILURE_COUNT is valid. Any other rejected field is dropped and retried.
    res = _aggregate_dropping_bad_projections(body)
    if isinstance(res, dict) and "objects" in res:
        cols = [p["name"] for p in body["projections"]]
        runs = []
        for o in res["objects"]:
            c = o.get("columns", {}) or {}
            # PLATFORM aggregation returns named columns (START_TIME, …).
            # Some other aggregations use P_1/P_2 — accept either.
            row = {}
            for i, name in enumerate(cols):
                if name in c:
                    row[name] = c.get(name)
                else:
                    row[name] = c.get(f"P_{i+1}")
            runs.append(row)
        note = None
        if not runs:
            note = (f"No runs in the last {days} days. Runs may exist earlier — "
                    f"retry with a larger `days` value.")
        return {"workflowId": workflow_id, "windowDays": days,
                "count": len(runs), "runs": runs, **({"note": note} if note else {})}
    return res


@mcp.tool()
def get_run_node_executions(execution_instance_id: str, workflow_id: str,
                            deployed_workflow_id: str, test: bool = False) -> Any:
    """Per-node execution detail for a run (status, skipped, retries, timing).

    Needs `workflow_id` + `deployed_workflow_id` (from get_automation's
    deploymentState.deployedDefinitionId, or from get_test_run_status's
    DEPLOYED_WORKFLOW_ID for a test run) — confirmed live 2026-08-26 via HAR:
    without the matching executedWorkflowDefinitionRequest the endpoint 500s
    with "'deployedWorkflowId' cannot be null or empty". Set test=True for a
    run started via initiate_test (get_test_run_status is usually simpler
    for those — this gives per-NODE timing, that gives per-RUN status)."""
    body = {"aggregationQuery": {
        "entityType": "WORKFLOW_NODE_EXECUTION", "group": "TEST_WORKFLOW_EXECUTION" if test else "PLATFORM",
        "projections": [{"name": "CURRENT_NODE_ID", "projections": [
            {"name": "CURRENT_NODE_ID", "aggregationFunction": "GROUP"},
            {"name": "ENTRY_TIME", "aggregationFunction": "MAX"},
            {"name": "EXIT_TIME", "aggregationFunction": "MAX_BY",
             "additional": {"AGGREGATE_BY": "ENTRY_TIME"}},
            {"name": "STATUS", "aggregationFunction": "MAX_BY",
             "additional": {"AGGREGATE_BY": "ENTRY_TIME"}},
            {"name": "ROOT_EXECUTION_INSTANCE_ID", "aggregationFunction": "MAX_BY",
             "additional": {"AGGREGATE_BY": "ENTRY_TIME"}},
            {"name": "PARENT_EXECUTION_INSTANCE_ID", "aggregationFunction": "MAX_BY",
             "additional": {"AGGREGATE_BY": "ENTRY_TIME"}},
            {"name": "EXECUTION_INSTANCE_ID", "aggregationFunction": "MAX_BY",
             "additional": {"AGGREGATE_BY": "ENTRY_TIME"}},
            {"name": "SKIPPED", "aggregationFunction": "MAX_BY",
             "additional": {"AGGREGATE_BY": "ENTRY_TIME"}},
            {"name": "RETRY_COUNT", "aggregationFunction": "MAX_BY",
             "additional": {"AGGREGATE_BY": "ENTRY_TIME"}},
        ]}],
        "filter": {"op": "AND", "values": [
            {"op": "IN", "field": "DEPLOYED_WORKFLOW", "values": [deployed_workflow_id]},
            {"op": "OR", "values": [
                {"op": "IN", "field": "EXECUTION_INSTANCE_ID", "values": [execution_instance_id]},
                {"op": "AND", "values": [
                    {"op": "MISSING", "field": "TRIGGER_INSTANCE_ID", "values": ["true"]},
                    {"op": "IN", "field": "ROOT_EXECUTION_INSTANCE_ID", "values": [execution_instance_id]},
                    {"op": "IN", "field": "CONCURRENT_EXECUTION", "values": ["true"]},
                ]},
                {"op": "IN", "field": "TRIGGER_INSTANCE_ID", "values": [execution_instance_id]},
            ]},
        ]},
        "page": {"limit": 999, "offset": 0},
    }, "executedWorkflowDefinitionRequest": {
        "deployedWorkflowId": deployed_workflow_id, "test": test, "workflowId": workflow_id,
    }}
    return _request("POST", "/api/workflow-runs/node-executions", json_body=body)


def _extract_node_error_payloads(res: Any) -> list:
    found: list = []

    def walk(obj: Any) -> None:
        if isinstance(obj, dict):
            payload = obj.get("payload")
            if isinstance(payload, dict) and (
                "message" in payload or "rootCauseMessage" in payload
            ):
                found.append({
                    "nodeId": obj.get("nodeId"),
                    "type": obj.get("type"),
                    "id": obj.get("id"),
                    "errorCode": payload.get("errorCode"),
                    "errorId": payload.get("errorId"),
                    "message": payload.get("message"),
                    "rootCauseMessage": payload.get("rootCauseMessage"),
                })
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)

    walk(res)
    return found


@mcp.tool()
def get_run_node_error(run_id: str, node_id: str, workflow_id: str,
                       start_time_ms: Optional[int] = None,
                       end_time_ms: Optional[int] = None) -> Any:
    """Fetch the failing node's error text (HAR 2026-09-08).

    ``list_runs`` / ``get_run_node_executions`` / ``get_test_run_status``
    only name the failed node. The run UI loads the message via
    POST /api/lookup lookupType=WORKFLOW_VARIABLE,
    key ``{runId}.{runId}.{nodeId}``.

    Confirmed payload shape: ``payload.message`` /
    ``payload.rootCauseMessage`` (example:
    ``CollectSlotTerminated: Another Tool Invoked``). Aged-out runs return
    ``inaccessibleObjects`` — retry on a fresh failure. Optional epoch-ms
    window defaults to the last 24h.
    """
    now = int(datetime.datetime.now(datetime.timezone.utc).timestamp() * 1000)
    start = start_time_ms if start_time_ms is not None else now - 24 * 3600 * 1000
    end = end_time_ms if end_time_ms is not None else now
    key = f"{run_id}.{run_id}.{node_id}"
    res = _request("POST", "/api/lookup", json_body={
        "type": "ByKeys",
        "lookupType": "WORKFLOW_VARIABLE",
        "keys": [key],
        "options": {
            "startTime": start,
            "endTime": end,
            "workflowId": workflow_id,
        },
    })
    if not isinstance(res, dict):
        return res
    inaccessible = (res.get("response") or {}).get("inaccessibleObjects") or []
    payloads = _extract_node_error_payloads(res)
    return {
        "runId": run_id,
        "nodeId": node_id,
        "workflowId": workflow_id,
        "key": key,
        "inaccessible": inaccessible,
        "errors": payloads,
        **({"hint": "Run I/O expired or wrong env — use a fresh failed run."}
           if inaccessible and not payloads else {}),
    }


@mcp.tool()
def get_executed_definition(deployed_workflow_id: str, test: bool = False) -> Any:
    """Get the exact graph that a run executed."""
    return _request("POST", "/api/workflow-definition/executedWorkflowDefinition",
                    json_body={"deployedWorkflowId": deployed_workflow_id, "test": test})


@mcp.tool()
def initiate_test(automation_id: str, payload: dict,
                  workflow_definition: dict) -> Any:
    """Start a test run (MOCK) with mock inputs. Returns {runId}. Async — poll
    with get_test_run_status(run_id) to see STATUS/FAILED_NODES/output — do
    NOT use get_run_node_executions or run_automation for this, they expect a
    real (non-test) run and will error or return the wrong thing."""
    body = {"payload": payload, "type": "MOCK",
            "workflowDefinition": workflow_definition}
    return _request("POST", f"/api/test-workflow/initiate-test/{automation_id}",
                    json_body=body)


@mcp.tool()
def get_test_run_status(run_id: str) -> Any:
    """Poll the status of a run started by initiate_test.

    Confirmed live (2026-08-26) via HAR capture of the builder's own "Test"
    button. POST /api/aggregation, entityType WORKFLOW_EXECUTION, group
    TEST_WORKFLOW_EXECUTION, filtered by ID=run_id — this is what the
    builder itself polls after calling initiate-test. Returns STATUS
    (RUNNING/COMPLETED/FAILED), FAILED_NODES (list of node ids that failed,
    if any), and START_NODE_OUTPUT (the payload the run actually started
    with). This does NOT include the failing node's error message/detail —
    only that it failed. For the node's real inputs/outputs use
    get_executed_definition with the returned DEPLOYED_WORKFLOW_ID and
    test=True, or re-run the same failing action for real (e.g. via
    execute_automation on a tiny wrapper automation) to see the raw HTTP
    error.
    """
    body = {
        "entityType": "WORKFLOW_EXECUTION", "group": "TEST_WORKFLOW_EXECUTION",
        "projections": [{"name": n} for n in (
            "START_TIME", "END_TIME", "STATUS", "ID", "RUN_TIME_TYPE",
            "EXECUTION_TIME", "DEPLOYED_WORKFLOW_ID",
            "ROOT_EXECUTION_INSTANCE_ID", "PARENT_EXECUTION_INSTANCE_ID",
            "DEBUGGED", "START_NODE_OUTPUT", "OTEL_TRACE_ID", "FAILED_NODES")],
        "filter": {"op": "IN", "field": "ID", "values": [run_id]},
        "page": {"limit": 30, "offset": 0},
    }
    # Drops any projection the server rejects (e.g. FAILED_NODES) and retries.
    res = _aggregate_dropping_bad_projections(body)
    if isinstance(res, dict) and "objects" in res:
        runs = [o.get("columns", {}) for o in res["objects"]]
        return {"runId": run_id, "count": len(runs), "runs": runs}
    return res


# ----------------------------------------------------------------------------
# Templates
# ----------------------------------------------------------------------------

@mcp.tool()
def list_templates(limit: int = 30) -> Any:
    """List message/content templates (e_template), newest first."""
    body = {"entityType": "e_template", "group": "ENTITY", "includeTotalHits": True,
            "sorts": [{"field": "cTm", "order": "DESC"}],
            "projections": [{"name": "properties_name"}, {"name": "id"},
                            {"name": "properties_channel"}],
            "page": {"limit": limit, "offset": 0}}
    res = _request("POST", "/api/aggregation", json_body=body)
    if isinstance(res, dict) and "objects" in res:
        out = [{"name": o.get("columns", {}).get("P_1"),
                "id": o.get("columns", {}).get("P_2"),
                "channel": o.get("columns", {}).get("P_3")} for o in res["objects"]]
        return {"count": len(out), "templates": out}
    return res


@mcp.tool()
def get_template(template_id: str) -> Any:
    """Fetch a template by id (base64-decoded)."""
    return _request("GET", f"/api/entity/e_template/{template_id}")


@mcp.tool()
def save_template(template_entity: dict) -> Any:
    """Save an edit to a template. POST /api/entity/update. Full entity + version."""
    return _request("POST", "/api/entity/update", json_body=template_entity)


@mcp.tool()
def deploy_agent(agent_id: str, deploy_on_copilot: bool = True) -> Any:
    """Deploy (publish) an AI agent, e.g. ISA. PRODUCTION action — confirm first."""
    DEPLOY_AGENT_AUTOMATION_ID = os.environ.get(
        "UNIFYAPPS_DEPLOY_AGENT_AUTOMATION_ID", "67fe2db4681aaa178c5489e2")
    body = {
        "context": {"appName": "callables", "resourceName": "callables_call_automation"},
        "inputs": {"automationId": DEPLOY_AGENT_AUTOMATION_ID, "synchronous": True,
                   "parameters": {"aiAgentId": agent_id,
                                  "deployOnCopilot": deploy_on_copilot}},
    }
    return _request("POST", "/api/workflow/execute/node", json_body=body)


# ----------------------------------------------------------------------------
# Changesets (promote assets UAT -> PROD)
# ----------------------------------------------------------------------------

@mcp.tool()
def list_changesets(limit: int = 30) -> Any:
    """List changesets, newest first. name, id, type, status, asset counts."""
    body = {"entityType": "Changeset", "group": "STANDARD", "includeTotalHits": True,
            "sorts": [{"field": "mTm", "order": "DESC"}],
            "projections": [{"name": n} for n in (
                "name", "id", "type", "status", "totalAssetCount",
                "importedAssetCount", "cTm", "mTm", "oUId")],
            "page": {"limit": limit, "offset": 0}}
    return _request("POST", "/api/aggregation", json_body=body)


@mcp.tool()
def list_changeset_asset_classes() -> Any:
    """List the asset classes that can go in a changeset (with display names).
    GET /api/changeset/metadata. e.g. WORKFLOW_DEFINITION=Automation,
    ai_agent=Agent, e_topic_ai_agent=Task, e_template=Template."""
    res = _request("GET", "/api/changeset/metadata")
    if isinstance(res, dict) and "changesetMetadataMap" in res:
        out = {k: {"displayName": v.get("displayName"), "group": v.get("group")}
               for k, v in res["changesetMetadataMap"].items()}
        return {"count": len(out), "assetClasses": out}
    return res


@mcp.tool()
def create_changeset(name: str, password: str, changeset_type: str = "EXPORT") -> Any:
    """Create an export changeset for UAT->PROD promotion. password protects the zip."""
    body = {"name": name, "type": changeset_type, "password": password,
            "encryptionConfig": {"provider": "NO_OP"}}
    return _request("POST", "/api/changeset", json_body=body)


@mcp.tool()
def add_changeset_assets(changeset: dict, asset_class: str, asset_ids: list,
                         versions: Optional[list] = None) -> Any:
    """Add assets of one class to a changeset. Call once per class, passing the
    changeset returned by the previous call to preserve prior assets."""
    versions = versions or ["LAST_SAVED"]
    entries = [{"assetId": aid, "assetClass": asset_class, "versions": versions}
               for aid in asset_ids]
    cs = dict(changeset)
    details = dict(cs.get("assetDetails") or {})
    details[asset_class] = entries
    cs["assetDetails"] = details
    return _request("POST", "/api/changeset", json_body=cs)


@mcp.tool()
def get_changeset(changeset_id: str) -> Any:
    """Fetch a changeset's current state (assets, status, version)."""
    return _request("GET", f"/api/changeset/{changeset_id}")


@mcp.tool()
def resolve_changeset_dependencies(asset_details: list) -> Any:
    """Resolve dependencies for the changeset's asset set. Review before export —
    missing deps are the usual cause of a broken PROD import."""
    return _request("POST", "/api/changeset/dependencies-bulk",
                    json_body={"assetDetails": asset_details})


@mcp.tool()
def export_changeset(changeset_id: str) -> Any:
    """Trigger the export of a changeset (password-protected zip). ASYNC — poll
    get_changeset/list_changesets until ready. Zip download itself is manual UI."""
    EXPORT_AUTOMATION_ID = os.environ.get(
        "UNIFYAPPS_EXPORT_CHANGESET_AUTOMATION_ID", "681f3323eb25b274339c4d3c")
    body = {
        "context": {"appName": "callables", "resourceName": "callables_call_automation"},
        "inputs": {"automationId": EXPORT_AUTOMATION_ID, "synchronous": True,
                   "parameters": {"changesetId": changeset_id}},
    }
    return _request("POST", "/api/workflow/execute/node", json_body=body)


# ----------------------------------------------------------------------------
# Governance (tool availability restrictions)
#
# Governance = a filter rule deciding WHEN a tool is available to the agent
# (e.g. only when Country == "PE"). Stored on the e_action_ai_agent entity under
# properties.governanceConfig, saved via POST /api/entity/update (full entity +
# version). Confirmed shape:
#   governanceConfig = {
#     "enabled": true,
#     "filter": {"operator": "AND",   # AND | OR
#                "filters": [{"property": "{{ <expr> }}",
#                             "filter": {"operator": "EQUAL", "value": "PE"}}]}}
# ----------------------------------------------------------------------------

@mcp.tool()
def get_tool_governance(tool_id: str) -> Any:
    """Read a tool's governance (availability filter). Returns governanceConfig
    or None if unset. Confirmed."""
    ent = _request("GET", f"/api/entity/e_action_ai_agent/{tool_id}")
    if isinstance(ent, dict) and "properties" in ent:
        return {"toolId": tool_id,
                "governanceConfig": ent["properties"].get("governanceConfig")}
    return ent


@mcp.tool()
def set_tool_governance(tool_id: str, governance_config: Optional[dict],
                        enabled: bool = True) -> Any:
    """Set/replace a tool's governance (availability filter). Confirmed.
    POST /api/entity/update on the e_action_ai_agent entity. Read-before-write:
    fetches the tool, sets properties.governanceConfig, saves with current
    version. Pass governance_config as the full filter object (see
    build_governance_filter for a one-condition helper), or None + enabled=False
    to clear the restriction (tool always available).

    The `property` expression must match how the builder references the variable
    — copy it from an existing governed tool via get_tool_governance rather than
    guessing. Changes WHEN a tool is offered — production-visible; confirm first."""
    ent = _request("GET", f"/api/entity/e_action_ai_agent/{tool_id}")
    if not isinstance(ent, dict) or "properties" not in ent or "version" not in ent:
        return {"error": "could_not_fetch_tool", "detail": ent}
    if governance_config is None:
        ent["properties"]["governanceConfig"] = {"enabled": False}
    else:
        gc = dict(governance_config)
        gc.setdefault("enabled", enabled)
        ent["properties"]["governanceConfig"] = gc
    return _request("POST", "/api/entity/update", json_body=ent)


@mcp.tool()
def build_governance_filter(property_expr: str, operator: str, value: Any,
                            combine: str = "AND") -> Any:
    """Helper: build a single-condition governanceConfig for set_tool_governance.
    e.g. build_governance_filter("{{ ...Country }}", "EQUAL", "PE"). No API call."""
    return {"enabled": True,
            "filter": {"operator": combine,
                       "filters": [{"property": property_expr,
                                    "filter": {"operator": operator, "value": value}}]}}


# ----------------------------------------------------------------------------
# Conversation observability (traceability / chain-of-thought)
#
# Debug what ISA actually did in real conversations. The UI drives this through
# a set of internal "platform" automations (tenant-specific ids, env-overridable):
#   fetchSessions        list conversations/sessions for an agent (time-windowed)
#   session messages     messages of one session (caseId) w/ tokens/cost/latency
#   trace timeline       a trace's step timeline (status/latency) by traceId
#   trace node I/O        the input/output content of a trace node
# Flow: list_conversations -> get_conversation_messages(caseId) ->
#       get_trace_timeline(traceId) -> get_trace_node_io(nodeId, type).
# Responses are base64-decoded transparently.
# ----------------------------------------------------------------------------

_OBS_FETCH_SESSIONS = os.environ.get(
    "UNIFYAPPS_OBS_FETCH_SESSIONS_ID", "66eb213bdee489482ed19ecb")
_OBS_SESSION_MESSAGES = os.environ.get(
    "UNIFYAPPS_OBS_SESSION_MESSAGES_ID", "69c3712f35729b0d7cf8ffe7")
_OBS_TRACE_TIMELINE = os.environ.get(
    "UNIFYAPPS_OBS_TRACE_TIMELINE_ID", "680cdbcaa3741471fc7c22e9")
_OBS_TRACE_NODE_IO = os.environ.get(
    "UNIFYAPPS_OBS_TRACE_NODE_IO_ID", "6943f1be474ba4398bf4201c")


def _call_automation(automation_id: str, parameters: dict,
                     synchronous: bool = True) -> Any:
    body = {
        "context": {"appName": "callables", "resourceName": "callables_call_automation"},
        "inputs": {"automationId": automation_id, "synchronous": synchronous,
                   "parameters": parameters},
    }
    return _request("POST", "/api/workflow/execute/node", json_body=body)


@mcp.tool()
def list_conversations(agent_id: str, start_time: str, end_time: str,
                       limit: int = 30, offset: int = 0) -> Any:
    """List conversations/sessions of an agent in a time window (newest first).

    Confirmed. start_time/end_time are ISO-8601 with offset, e.g.
    "2026-08-13T00:00:00-05:00". Returns per-session: sessionId, customerName,
    customerProfileId, firstMessage, lastMessage, summary, traceCount, cost,
    tokenUsed, timing — plus aggregate stats (avgCost, avgTokenUsed, ...).

    The sessionId doubles as the caseId for get_conversation_messages.
    """
    params = {"agentId": agent_id, "sort": [{"field": "startTime", "order": "DESC"}],
              "filter": None, "startTime": start_time, "endTime": end_time,
              "limit": limit, "offset": offset}
    res = _call_automation(_OBS_FETCH_SESSIONS, params)
    if isinstance(res, dict) and "response" in res:
        return res["response"]
    return res


@mcp.tool()
def get_conversation_messages(case_id: str, agent_id: str) -> Any:
    """Get the messages of one conversation (session), with per-message metrics.

    Confirmed. `case_id` is the sessionId from list_conversations. Returns each
    message with its text, `traceId`, token counts (input/output/cache),
    tokenCost, latency, and status. Use the traceId with get_trace_timeline to
    drill into the agent's chain-of-thought for that turn.
    """
    res = _call_automation(_OBS_SESSION_MESSAGES,
                           {"caseId": case_id, "aiAgentId": agent_id})
    if isinstance(res, dict) and "response" in res:
        return res["response"]
    return res


@mcp.tool()
def get_trace_timeline(trace_id: str) -> Any:
    """Get the step-by-step timeline of one trace (a single agent turn).

    Confirmed. Returns the ordered timeline of what the agent did for that
    message: node/step entries with status, latency, and type — the
    chain-of-thought skeleton (tool selections, sub-steps). Each step can be
    expanded with get_trace_node_io for its actual input/output.
    """
    res = _call_automation(_OBS_TRACE_TIMELINE, {"traceId": trace_id})
    if isinstance(res, dict) and "response" in res:
        return res["response"]
    return res


@mcp.tool()
def get_trace_node_io(node_id: str, node_type: str = "Query") -> Any:
    """Get the input/output content of a single trace step (node).

    Confirmed. `node_id` and `node_type` come from a trace timeline entry
    (type is e.g. "Query"). Returns inputOutputContent — the actual data that
    flowed into and out of that step (prompt, tool input, tool output). This is
    the deepest level of the chain-of-thought.
    """
    res = _call_automation(_OBS_TRACE_NODE_IO, {"id": node_id, "type": node_type})
    if isinstance(res, dict) and "response" in res:
        return res["response"]
    return res


@mcp.tool()
def find_user_by_contact(contact: str) -> Any:
    """Look up an end user (consultora) by contact (email/phone/id).

    POST /api/lookup/single-key with lookupType USER. Confirmed. Useful to
    resolve who a conversation belongs to. Returns the user profile.
    """
    return _request("POST", "/api/lookup/single-key",
                    json_body={"lookupType": "USER", "options": {}, "key": contact})


# ----------------------------------------------------------------------------
# Knowledge (complementary documents queried by referFromKnowledge)
#
# A `knowledge` entity = one document attached to an agent, retrieved at runtime
# by the built-in (non-editable) referFromKnowledge tool. Scoped to an agent via
# properties.accessibleTo = ["ai_agent/<agentId>"]. Confirmed:
#   list:   POST /api/aggregation (entityType "knowledge", filter accessibleTo)
#   save:   POST /api/entity/knowledge/saveBulkEntities   (register a doc)
#   delete: POST /api/entity/knowledge/delete/{id}
#
# Adding a NEW file is a 3-step S3 multipart upload (init -> upload parts ->
# complete) that yields a file `source`/`url`; that reference is then put in the
# knowledge entity's fileDetails. The binary upload is not automated here (see
# register_knowledge_from_source / rough edges).
# ----------------------------------------------------------------------------

@mcp.tool()
def list_knowledge(agent_id: str, limit: int = 50) -> Any:
    """List knowledge documents attached to an agent.

    POST /api/aggregation over entityType "knowledge" filtered by
    accessibleTo = ai_agent/<agent_id>. Confirmed. Returns name, id, status
    (DRAFT/ready), enabled, fileDetails, sourceType per document.
    """
    body = {
        "entityType": "knowledge", "group": "ENTITY", "includeTotalHits": True,
        "filter": {"op": "AND", "values": [{"op": "OR", "values": [
            {"op": "IN", "field": "properties_accessibleTo",
             "values": [f"ai_agent/{agent_id}"]}]}]},
        "sorts": [{"field": "cTm", "order": "DESC"}, {"field": "id", "order": "ASC"}],
        "projections": [{"name": n} for n in (
            "properties_name", "id", "properties_status", "properties_enabled",
            "properties_sourceType", "properties_fileDetails",
            "properties_errorDetails", "mTm")],
        "page": {"limit": limit, "offset": 0},
    }
    res = _request("POST", "/api/aggregation", json_body=body)
    if isinstance(res, dict) and "objects" in res:
        docs = [o.get("columns", {}) for o in res["objects"]]
        return {"agentId": agent_id, "count": len(docs), "documents": docs}
    return res


@mcp.tool()
def get_knowledge(knowledge_id: str) -> Any:
    """Fetch a knowledge document entity by id (base64-decoded)."""
    return _request("GET", f"/api/entity/knowledge/{knowledge_id}")


@mcp.tool()
def delete_knowledge(knowledge_id: str) -> Any:
    """Delete a knowledge document from an agent.

    POST /api/entity/knowledge/delete/{id}. Confirmed (returns true). This
    removes a document referFromKnowledge can pull — production-visible for a
    live agent; confirm with the user first.
    """
    return _request("POST", f"/api/entity/knowledge/delete/{knowledge_id}")


@mcp.tool()
def set_knowledge_enabled(knowledge_entity: dict, enabled: bool) -> Any:
    """Enable/disable a knowledge document (whether referFromKnowledge can use it).

    POST /api/entity/knowledge/saveBulkEntities with the full entity (from
    get_knowledge) and properties.enabled toggled. Read-before-write; keep the
    current version. Production-visible on a live agent — confirm first.
    """
    ent = dict(knowledge_entity)
    ent.setdefault("properties", {})["enabled"] = enabled
    return _request("POST", "/api/entity/knowledge/saveBulkEntities",
                    json_body=[ent])


@mcp.tool()
def register_knowledge_from_source(agent_id: str, name: str, file_source: str,
                                   file_extension: str, file_type: str,
                                   size: int, url: Optional[str] = None) -> Any:
    """Register a knowledge document from an ALREADY-UPLOADED file source.

    POST /api/entity/knowledge/saveBulkEntities. Confirmed shape. This creates
    the `knowledge` entity that points at a file you already uploaded to
    UnifyApps storage (the `source`/`url` from the S3 multipart upload). It does
    NOT upload the file itself.

    PARTIAL: uploading a brand-new file is a 3-step S3 multipart flow
    (POST /api/uploads/s3/multipart -> PUT parts -> .../complete) that yields
    the `source`. That binary upload isn't automated here — do the upload in the
    UI (or capture it to automate), then pass its `source`/`url` to this tool.
    After registering, the doc indexes (status DRAFT -> ready) before
    referFromKnowledge can use it.
    """
    file_details = {"name": name, "fileExtension": file_extension,
                    "fileType": file_type, "size": size,
                    "sourceType": "URL", "source": file_source,
                    "url": url or file_source}
    entity = {"entityType": "knowledge", "properties": {
        "name": name, "sourceType": "FILE", "aiAgentId": agent_id,
        "enabled": True, "status": "DRAFT",
        "accessibleTo": [f"ai_agent/{agent_id}"], "fileDetails": file_details}}
    return _request("POST", "/api/entity/knowledge/saveBulkEntities",
                    json_body=[entity])


# ----------------------------------------------------------------------------
# Applications (e_interface) — UnifyApps' app builder
#
# Separate from agents/automations: a low-code app with pages and UI. Model:
#   e_interface   the app shell (name, navigation, metadata, locale)
#   e_component   a page (componentType "PAGE") — its UI is a `blocks` tree
#                 (layout header/body/footer + nested block components)
#   e_data_source a page/app data source
#   e_i18n_namespace  translations per locale
#   e_page_template / e_custom_component / e_icon_registry  supporting entities
#
# The app + its pages are created/edited/deleted through ONE endpoint:
#   POST /api/entity/create-update-or-delete/hierarchical
#   body: {entity, requestType: CREATED|UPDATED|DELETED, ignoreVersion, uiIdentifier}
# Deploy: POST /api/entity/e_interface/{id}/deploy
#
# NOTE: a page's `blocks` tree (the actual UI layout) is large and deeply
# nested. These tools handle the app shell, page create/list, and deploy; full
# visual page-building by hand is possible via hierarchical_entity but is complex
# — read an existing page with get_component first and mirror its structure.
# ----------------------------------------------------------------------------

@mcp.tool()
def list_applications(limit: int = 30) -> Any:
    """List applications (e_interface of type "application"), newest first.

    POST /api/aggregation. Returns name, id, deployment info per app.
    """
    body = {
        "entityType": "e_interface", "group": "ENTITY", "includeTotalHits": True,
        "filter": {"op": "AND", "values": [
            {"op": "EQUAL", "field": "properties.type", "values": ["application"]}]},
        "sorts": [{"field": "mTm", "order": "DESC"}],
        "projections": [{"name": "id"}, {"name": "properties_name"},
                        {"name": "deploymentState"}, {"name": "tags"}],
        "page": {"limit": limit, "offset": 0},
    }
    return _request("POST", "/api/aggregation", json_body=body)


@mcp.tool()
def get_application(interface_id: str, deployed: bool = False) -> Any:
    """Fetch an application (e_interface) by id. Base64-decoded.

    GET /api/entity/e_interface/{id} (or /deployed/... for the live version).
    Returns the app shell: navigation, metadata, locale, manifest.
    """
    seg = "deployed/e_interface" if deployed else "e_interface"
    return _request("GET", f"/api/entity/{seg}/{interface_id}")


@mcp.tool()
def get_component(component_id: str) -> Any:
    """Fetch a page/component (e_component) by id. Base64-decoded.

    A page's UI lives under properties.blocks (a nested block tree) with
    properties.layout naming the header/body/footer root blocks. Read this
    before trying to build or edit a page so you can mirror the structure.
    """
    return _request("GET", f"/api/entity/e_component/{component_id}")


@mcp.tool()
def get_data_source(data_source_id: str) -> Any:
    """Fetch a page/app data source (e_data_source) by id. Base64-decoded.

    Referenced by UI blocks (e.g. a Table's `content.dataSourceId`) via
    `get_component`, but the data source itself is a separate top-level
    entity — `e_component.properties.dataSources` is typically empty even
    when its blocks reference real data source ids. Read this before wiring
    a new Table/chart/dropdown to data so you can mirror a real data source's
    shape (query type, entityType, filters, pagination) instead of guessing.
    """
    return _request("GET", f"/api/entity/e_data_source/{data_source_id}")


@mcp.tool()
def save_data_source(interface_page_id: str, context: dict, inputs: dict,
                     name: Optional[str] = None,
                     data_source_id: Optional[str] = None,
                     run_behaviour: str = "manual",
                     advanced_options: Optional[dict] = None) -> Any:
    """Create or update a Data Source (e_data_source) — confirmed via HAR capture.

    A Data Source is how a page/app UI calls an automation or a storage action
    (fetch/update records, etc.) in response to an event — e.g. a button's
    onClick fires `{actionType: "controlDataSource", payload: {dataSourceId,
    method: "trigger"}}` (set that on a block via edit_page_blocks). There is
    no separate "wire a button to an automation" primitive; the button always
    targets a Data Source, and the Data Source holds the actual call.

    `interface_page_id` — scope matters: pass a specific page's component id
    (from get_component) to let this data source's `inputs` expressions bind to
    THAT page's block state (e.g. a Table's `selectedRow`); pass
    `"e_global_<interfaceId>"` for an app-global data source, which can only
    bind to Environment Variables/User Context/Application/Location/Theme/
    Utilities — never to page block state. Prefer page-scoped unless you
    specifically need the data source shared across pages.

    `context` — which action to call, e.g.:
      - Call an automation: `{"appName": "callables",
        "resourceName": "callables_call_automation", "resourceVersion": 1219}`
      - Fetch records: `{"appName": "storage_by_unifyapps",
        "resourceName": "storage_by_unifyapps_fetch_records"}`
      - Update record fields by id: `{"appName": "storage_by_unifyapps",
        "resourceName": "storage_by_unifyapps_update_record_fields_by_id"}`
      (resourceVersion is optional — the platform resolves the latest if
      omitted; include it if you copied it from a confirmed example.)

    `inputs` — action-specific. For `callables_call_automation`:
      `{"automationId": "<id>", "version": "-1", "synchronous": false,
        "distributeLoad": false, "parameters": {"<param>": "{{ <expr> }}"}}`.
      **The target automation must be DEPLOYED** (deploy_automation) or the
      builder's schema-validation lookup fails with "Related
      DEPLOYED_WORKFLOW_DEFINITION not found" and the data source won't
      resolve at runtime — a draft-only automation is not callable this way.
      Bind a parameter to page block state the same way page blocks do, e.g.
      `"{{ <tableBlockId>['selectedRow']['properties']['<field>'] }}"` for a
      Table's selected row, or `"{{ <textInputBlockId>['value'] }}"` for a
      TextInput's live value (unconfirmed key name — verify by reading back
      with get_data_source; if the bound value comes back `undefined` at
      preview time the key guess was wrong).

    `run_behaviour` — **defaults to `"manual"` here deliberately, opposite of
    the builder UI's own default.** The UI defaults new data sources to
    `"automatic"`, which executes the moment the associated component becomes
    visible on the UI *and re-executes whenever its dependent pills change* —
    for a data source that calls a real, cost-incurring automation this can
    fire it just by opening the page. Only pass `"automatic"` if you have
    confirmed that's actually safe for this specific data source (e.g. a
    read-only fetch).

    Omit `data_source_id` to create a new one; pass it to update an existing
    one (its current `interfacePageId`/`context`/etc. are preserved except for
    what you override — this fetches first, then merges). Triggering a real
    automation is production-visible; confirm before pointing this at
    anything cost-incurring.
    """
    body: dict = {
        "metadata": {"isManuallyRenamed": name is not None},
        "advancedOptions": advanced_options if advanced_options is not None else {
            "refetchOnWindowFocus": True,
            "timing": {"runQueryOnPageLoad": False, "runQueryPeriodically": False},
            "runBehaviour": run_behaviour,
        },
        "context": context,
        "type": "APPLICATION",
        "interfacePageId": interface_page_id,
        "inputs": inputs,
        "dpOn": [],
    }
    if name:
        body["name"] = name

    if data_source_id:
        current = get_data_source(data_source_id)
        if isinstance(current, dict) and "properties" in current:
            current["properties"].update(body)
            return hierarchical_entity(current, request_type="UPDATED")
        entity = {"id": data_source_id, "entityType": "e_data_source", "properties": body}
        return hierarchical_entity(entity, request_type="UPDATED")

    entity = {"entityType": "e_data_source", "properties": body}
    return hierarchical_entity(entity, request_type="CREATED")


@mcp.tool()
def delete_data_source(data_source_id: str) -> Any:
    """Delete a Data Source (e_data_source) via the hierarchical endpoint.

    Fetches the entity first (needed for the DELETE call shape), then deletes.
    Unwiring any block event that still points at this data source's id is a
    separate step (edit_page_blocks) — deleting the data source does not clean
    up references to it, and a dangling `dataSourceId` in a block's `events`
    will silently no-op when clicked.
    """
    current = get_data_source(data_source_id)
    if not isinstance(current, dict) or "properties" not in current:
        return {"error": "could_not_fetch_data_source", "detail": current}
    return hierarchical_entity(current, request_type="DELETED")


@mcp.tool()
def hierarchical_entity(entity: dict, request_type: str = "CREATED",
                        ignore_version: bool = True,
                        ui_identifier: Optional[str] = None) -> Any:
    """Create/update/delete an entity via the hierarchical endpoint.

    POST /api/entity/create-update-or-delete/hierarchical. Confirmed for
    e_interface (app), e_component (page), and e_data_source — the builder
    uses this same endpoint for all three (confirmed via HAR capture of the
    Data panel's save calls, not just app/page saves).

    `entity` is the full entity object (entityType + properties). `request_type`
    is CREATED / UPDATED / DELETED. This is the low-level primitive; prefer
    create_application / create_page / save_data_source for the common cases.

    Editing a live app is production-visible — confirm before UPDATE/DELETE on a
    deployed app.
    """
    if ui_identifier is None:
        ui_identifier = "hierarchical-update:{}:{}".format(
            entity.get("entityType", "e_interface"),
            "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(6)))
    body = {"entity": entity, "requestType": request_type,
            "ignoreVersion": ignore_version, "uiIdentifier": ui_identifier}
    return _request("POST", "/api/entity/create-update-or-delete/hierarchical",
                    json_body=body)


@mcp.tool()
def create_application(interface_id: str, name: str,
                       tags: Optional[list] = None) -> Any:
    """Create a new application (e_interface) shell.

    Confirmed. `interface_id` is the app's slug/id (e.g. "test-1"). Creates a
    minimal application; add pages with create_page, then deploy_application.
    The full navigation/metadata can be extended later via hierarchical_entity by
    reading an existing app with get_application and mirroring it.
    """
    entity = {
        "id": interface_id, "entityType": "e_interface", "tags": tags or [],
        "properties": {"type": "application", "name": name, "standard": False,
                       "metadata": {}, "navigation": {}, "locale": "en-US"},
    }
    return hierarchical_entity(entity, request_type="CREATED")


@mcp.tool()
def create_page(interface_id: str, name: str, slug: str,
                blocks: Optional[dict] = None, layout: Optional[dict] = None,
                public_access: bool = False) -> Any:
    """Create a page (e_component of componentType PAGE) in an application.

    Confirmed shape. A page needs a `blocks` tree and a `layout` naming the
    header/body/footer root block ids. If omitted, a minimal empty layout is
    used — but real pages have a rich blocks tree; to build a meaningful page,
    read an existing one with get_component and adapt its blocks/layout.

    Production-visible once deployed — confirm before adding to a live app.

    This does NOT add the page to the app's nav menu — it's only reachable
    via a direct URL or a `navigateToPage` event until you also call
    `add_page_to_navigation` with this call's response's `entity.id`.
    """
    if layout is None:
        layout = {"body": "root_id"}
    if blocks is None:
        blocks = {"root_id": {"additional": {"isRootBlock": True}, "id": "root_id",
                              "displayName": "body", "dataSourceIds": [], "dpOn": [],
                              "component": {}}}
    entity = {"entityType": "e_component", "properties": {
        "layout": layout, "blocks": blocks, "pageVariables": {}, "dataSources": {},
        "metadata": {}, "flags": {}, "interfaceId": interface_id,
        "interfaceType": "application", "componentType": "PAGE",
        "name": name, "slug": slug, "publicAccess": public_access}}
    return hierarchical_entity(entity, request_type="CREATED")


@mcp.tool()
def add_page_to_navigation(interface_id: str, page_id: str, name: str, slug: str,
                           icon: Optional[str] = None, active_icon: Optional[str] = None,
                           public: bool = False, set_as_default: bool = False) -> Any:
    """Register a page in the app's sidebar/nav menu — confirmed via HAR capture.

    `create_page` only creates the page's `e_component`; it does NOT make the
    page appear in the app's nav menu. The builder's own page-creation flow
    does four things together on the app (`e_interface`) entity, which this
    tool replicates:
      1. Appends `{"name", "id": "nav_<random>", "type": "PAGE", "pageId":
         <page_id>, "slug", "icon"?, "activeIcon"?}` to
         `properties.navigation.primary[]` (this is what actually renders in
         the sidebar).
      2. Sets `properties.interfacePageIdVsSlugMap[page_id] = slug`.
      3. Appends `page_id` to `properties.paths.f_root.children[]`.
      4. Sets `properties.entityDetailsMap[page_id] = {"slug", "isPublic":
         public, "type": "PAGE"}`.
      If `set_as_default` is true, also sets
      `properties.navigation.defaultPageId = page_id` (the app's landing
      page).

    A page not registered here is still fully reachable via a `navigateToPage`
    event (payload.pageId = the page's **slug**, not this id) or a direct
    URL — this tool only controls whether it shows up in the menu.

    `page_id` and `slug` must match the page's actual `e_component` id and
    `slug` (from `create_page`'s response / `get_component`) — mismatches
    here won't error, they'll just produce a nav entry that links somewhere
    wrong or nowhere.

    Production-visible once the app is (re)deployed; confirm first.
    """
    app = get_application(interface_id)
    if not isinstance(app, dict) or "properties" not in app:
        return {"error": "could_not_fetch_application", "detail": app}
    props = app["properties"]

    nav = props.setdefault("navigation", {})
    primary = nav.setdefault("primary", [])
    entry = {"name": name, "id": "nav_" + "".join(
                secrets.choice(string.ascii_letters + string.digits) for _ in range(5)),
             "type": "PAGE", "pageId": page_id, "slug": slug}
    if icon:
        entry["icon"] = icon
    if active_icon:
        entry["activeIcon"] = active_icon
    primary.append(entry)
    if set_as_default:
        nav["defaultPageId"] = page_id

    props.setdefault("interfacePageIdVsSlugMap", {})[page_id] = slug

    paths = props.setdefault("paths", {})
    f_root = paths.setdefault("f_root", {"id": "f_root", "segment": "", "children": [], "path": "/"})
    if page_id not in f_root.setdefault("children", []):
        f_root["children"].append(page_id)

    props.setdefault("entityDetailsMap", {})[page_id] = {
        "slug": slug, "isPublic": public, "type": "PAGE"}

    return hierarchical_entity(app, request_type="UPDATED")


@mcp.tool()
def edit_page_blocks(component_id: str, blocks: dict,
                     layout: Optional[dict] = None) -> Any:
    """Update a page's layout by replacing its blocks tree (confirmed).

    Editing a page's visual layout = updating the page component's `blocks` map
    and saving the whole component via a hierarchical UPDATE. This reads the
    current page, replaces `blocks` (and `layout` if given), and saves.

    A block entry looks like:
      "b_XXXXX": {
        "id": "b_XXXXX", "displayName": "divider1", "parentId": "root_id",
        "visibility": {"value": true}, "dpOn": [], "v": 0,
        "component": {
          "componentType": "Divider" | "Typography" | "Stack" | "Icon" |
                           "MessageInput" | "ContextualDialog" | ...,
          "content": { ... },       # component-specific props
          "appearance": {"styles": { ... }},  # tailwind-like tokens
          "slots": {}
        }
      }
    Root blocks (header_id/root_id/footer_id) carry additional.isRootBlock=true;
    children reference their container via parentId. Build blocks by reading an
    existing page with get_component and mirroring the shape — the vocabulary of
    componentTypes and style tokens is large and not guessable.

    Production-visible once the app is deployed — confirm first.
    """
    page = get_component(component_id)
    if not isinstance(page, dict) or "properties" not in page:
        return {"error": "could_not_fetch_page", "detail": page}
    page["properties"]["blocks"] = blocks
    if layout is not None:
        page["properties"]["layout"] = layout
    return hierarchical_entity(page, request_type="UPDATED")


@mcp.tool()
def list_components(interface_id: str, limit: int = 100) -> Any:
    """List pages/components of an application.

    POST /api/aggregation over e_component filtered by interfaceId. Returns
    name, id, componentType, slug per page.
    """
    body = {
        "entityType": "e_component", "group": "ENTITY", "includeTotalHits": True,
        "filter": {"op": "AND", "values": [
            {"op": "EQUAL", "field": "properties.interfaceId", "values": [interface_id]}]},
        "sorts": [{"field": "cTm", "order": "ASC"}],
        "projections": [{"name": "id"}, {"name": "properties_name"},
                        {"name": "properties_componentType"}, {"name": "properties_slug"}],
        "page": {"limit": limit, "offset": 0},
    }
    return _request("POST", "/api/aggregation", json_body=body)


@mcp.tool()
def deploy_application(interface_id: str) -> Any:
    """Deploy (publish) an application.

    POST /api/entity/e_interface/{id}/deploy. Confirmed. Publishes the app and
    its pages. PRODUCTION action — confirm with the user first.
    """
    return _request("POST", f"/api/entity/e_interface/{interface_id}/deploy",
                    json_body={})


# ----------------------------------------------------------------------------
# Hosted MCP servers  (UI: /p/0/mcp-servers)
# ----------------------------------------------------------------------------
# HAR 2026-12-14 (UAT). NOT the same thing as this MCP: these are MCP servers
# that UnifyApps *hosts* for other clients (Confluence, sheets, ...).
#   e_mcp_server          POST /api/entity            -> also auto-creates an API
#                         Platform collection (properties.apiCollectionId) with
#                         endpoint POST {BASE}/api-endpoint/<name>/mcp/streamableHTTP
#   e_mcp_server_tool     POST /api/entity            properties = {name,
#                         description, serverId, context{appName,resourceName},
#                         inputs{...node inputs...}, output}
#   e_prompt              POST /api/entity (project-scoped; messages+inputSchema)
#   e_mcp_server_prompt   POST /api/entity/e_mcp_server_prompt/saveBulkEntities
#                         {templateId: <e_prompt id>, serverId}
# Create/update request bodies were NOT in the HAR (only responses): the create
# shape {"entityType", "properties", "tags"} is inferred from the responses.
# Updates use the usual GET -> mutate -> POST /api/entity/update with version.

def _entity_aggregate(entity_type: str, filt: Optional[dict] = None,
                      projections: Optional[list] = None, limit: int = 100) -> Any:
    body: dict = {
        "entityType": entity_type, "group": "ENTITY", "includeTotalHits": True,
        "sorts": [{"field": "cTm", "order": "DESC"}],
        "projections": projections or [{"name": "id"}, {"name": "properties_name"},
                                        {"name": "mTm"}],
        "page": {"limit": limit, "offset": 0},
    }
    if filt:
        body["filter"] = {"op": "AND", "values": [filt]}
    return _request("POST", "/api/aggregation", json_body=body)


@mcp.tool()
def list_mcp_servers(limit: int = 100) -> Any:
    """List hosted MCP servers (e_mcp_server): id, name, description, enabled."""
    return _entity_aggregate(
        "e_mcp_server",
        projections=[{"name": "id"}, {"name": "properties_name"},
                     {"name": "properties_description"},
                     {"name": "properties_enabled"},
                     {"name": "properties_apiCollectionId"}, {"name": "mTm"}],
        limit=limit)


@mcp.tool()
def get_mcp_server(server_id: str) -> Any:
    """Fetch a hosted MCP server entity. Includes properties.apiCollectionId,
    properties.enabled and properties.settings. The MCP URL is
    {BASE}/api-endpoint/<name>/mcp/streamableHTTP."""
    res = _request("GET", f"/api/entity/e_mcp_server/{server_id}")
    if isinstance(res, dict) and "properties" in res:
        name = res["properties"].get("name")
        res["mcpUrl"] = f"{BASE_URL}/api-endpoint/{name}/mcp/streamableHTTP"
    return res


@mcp.tool()
def create_mcp_server(name: str, description: str = "",
                      tags: Optional[list] = None) -> Any:
    """Create a hosted MCP server (UAT/PROD write). It is created disabled
    (enabled=false) and UnifyApps auto-creates its API collection + the
    streamableHTTP endpoint. `name` becomes part of the URL path: keep it
    lowercase, no spaces."""
    ent = {"entityType": "e_mcp_server",
           "properties": {"name": name, "standard": False,
                          "description": description or name},
           "tags": tags or []}
    return _request("POST", "/api/entity", json_body=ent)


@mcp.tool()
def update_mcp_server(server_id: str, description: Optional[str] = None,
                      list_changed: Optional[list] = None,
                      enabled: Optional[bool] = None) -> Any:
    """Update a hosted MCP server: read -> mutate -> POST /api/entity/update.

    list_changed: notification list, subset of ["tools","prompts"] (confirmed
    from the Settings tab). `enabled` is stored in properties.enabled but the
    UI toggle was not captured, so setting it is UNCONFIRMED — verify with
    get_mcp_server afterwards."""
    ent = _request("GET", f"/api/entity/e_mcp_server/{server_id}")
    if not isinstance(ent, dict) or "properties" not in ent:
        return {"error": "could_not_fetch_server", "detail": ent}
    p = ent["properties"]
    if description is not None:
        p["description"] = description
    if list_changed is not None:
        p.setdefault("settings", {}).setdefault("notification", {})["listChanged"] = list_changed
    if enabled is not None:
        p["enabled"] = enabled
    return _request("POST", "/api/entity/update", json_body=ent)


@mcp.tool()
def list_mcp_server_tools(server_id: str, limit: int = 200) -> Any:
    """List the tools (e_mcp_server_tool) of a hosted MCP server."""
    return _entity_aggregate(
        "e_mcp_server_tool",
        {"op": "EQUAL", "field": "properties.serverId", "values": [server_id]},
        projections=[{"name": "id"}, {"name": "properties_name"},
                     {"name": "properties_description"}, {"name": "mTm"}],
        limit=limit)


@mcp.tool()
def get_mcp_server_tool(tool_id: str) -> Any:
    """Fetch one hosted-MCP tool (e_mcp_server_tool), full inputs included."""
    return _request("GET", f"/api/entity/e_mcp_server_tool/{tool_id}")


def _kv(items: Optional[dict]) -> list:
    return [{"key": k, "value": v} for k, v in (items or {}).items()]


@mcp.tool()
def add_mcp_http_tool(server_id: str, name: str, description: str,
                      base_url: str, path: str = "/", http_method: str = "GET",
                      headers: Optional[dict] = None,
                      query_params: Optional[dict] = None,
                      content_type: str = "application/json",
                      ssl_verify: bool = True,
                      timeout_secs: int = -1,
                      extra_inputs: Optional[dict] = None) -> Any:
    """Add an HTTP tool (custom_http_endpoint -> custom_http_endpoint_execute,
    the "Ejecutar solicitud REST" node) to a hosted MCP server. UAT/PROD write.

    Mirrors the tool saved in the HAR (google.com): authType=CUSTOM,
    connectionType=DIRECT, no stored Connection. Put credentials in `headers`
    (they are saved in clear text on the tool — a Connection would be better,
    but how a tool references one was not captured). headers/query_params are
    {key: value} dicts. `extra_inputs` overrides/extends the raw node inputs
    (e.g. headersList, pathParamsList, followRedirects)."""
    method = http_method.upper()
    if method not in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"):
        return {"error": "bad_http_method", "got": http_method}
    inputs = {
        "isAsync": False, "enableProxy": False,
        "requestTimeoutInSecs": timeout_secs, "httpMethod": method,
        "connectionType": "DIRECT", "sslVerify": ssl_verify,
        "path": path, "baseUrl": base_url.rstrip("/"),
        "httpVersion": "HTTP_2", "responseContentType": "HEADER_BASED",
        "followRedirects": "NORMAL", "authType": "CUSTOM",
        "requestContentType": content_type, "ignoreTrailingSlashes": False,
        "certificateType": "CERT_STRING",
    }
    if headers:
        inputs["headersList"] = _kv(headers)
    if query_params:
        inputs["queryParamsList"] = _kv(query_params)
    if extra_inputs:
        inputs.update(extra_inputs)
    ent = {"entityType": "e_mcp_server_tool", "properties": {
        "name": name, "description": description, "serverId": server_id,
        "context": {"appName": "custom_http_endpoint",
                    "resourceName": "custom_http_endpoint_execute"},
        "inputs": inputs, "output": {"content": [], "isError": False}}}
    return _request("POST", "/api/entity", json_body=ent)


@mcp.tool()
def update_mcp_server_tool(tool_id: str, name: Optional[str] = None,
                           description: Optional[str] = None,
                           inputs: Optional[dict] = None) -> Any:
    """Edit a hosted-MCP tool: GET -> mutate -> POST /api/entity/update.
    `inputs` is MERGED into the existing node inputs."""
    ent = _request("GET", f"/api/entity/e_mcp_server_tool/{tool_id}")
    if not isinstance(ent, dict) or "properties" not in ent:
        return {"error": "could_not_fetch_tool", "detail": ent}
    p = ent["properties"]
    if name is not None:
        p["name"] = name
    if description is not None:
        p["description"] = description
    if inputs:
        p.setdefault("inputs", {}).update(inputs)
    return _request("POST", "/api/entity/update", json_body=ent)


@mcp.tool()
def delete_mcp_server_tool(tool_id: str) -> Any:
    """Delete a hosted-MCP tool. Confirmed live (UAT 2026-12-14): the
    hierarchical endpoint with requestType DELETED (deleteBulkEntities and
    REST DELETE both return 405 for this entity type)."""
    ent = _request("GET", f"/api/entity/e_mcp_server_tool/{tool_id}")
    if not isinstance(ent, dict) or "properties" not in ent:
        return {"error": "could_not_fetch_tool", "detail": ent}
    return hierarchical_entity(ent, request_type="DELETED")


@mcp.tool()
def list_mcp_server_prompts(server_id: str, limit: int = 200) -> Any:
    """List prompt links of a hosted MCP server (e_mcp_server_prompt ->
    templateId = e_prompt id)."""
    return _entity_aggregate(
        "e_mcp_server_prompt",
        {"op": "EQUAL", "field": "properties.serverId", "values": [server_id]},
        projections=[{"name": "id"}, {"name": "properties_templateId"},
                     {"name": "properties_serverId"}],
        limit=limit)


@mcp.tool()
def create_prompt(name: str, messages: list, description: str = "",
                  input_schema: Optional[dict] = None,
                  tags: Optional[list] = None,
                  project_id: Optional[int] = None) -> Any:
    """Create a reusable prompt (e_prompt) for hosted MCP servers.

    messages = [{"role": "user"|"assistant", "content": "..."}]. Use {{var}}
    placeholders only if input_schema declares them (placeholder syntax was not
    captured: check in the UI). Create is POST /api/entity (name+description),
    then the messages/inputSchema are saved with POST /api/entity/update, as the
    UI does. Link it with add_prompt_to_mcp_server."""
    props: dict = {"name": name, "description": description or name}
    ent: dict = {"entityType": "e_prompt", "properties": props, "tags": tags or []}
    if project_id is not None:
        ent["projectId"] = project_id
    created = _request("POST", "/api/entity", json_body=ent)
    if not isinstance(created, dict) or "id" not in created:
        return created
    created["properties"]["messages"] = messages
    created["properties"]["inputSchema"] = input_schema or {"type": "object", "properties": {}}
    return _request("POST", "/api/entity/update", json_body=created)


@mcp.tool()
def add_prompt_to_mcp_server(server_id: str, prompt_id: str) -> Any:
    """Link a prompt (e_prompt) to a hosted MCP server. Confirmed:
    POST /api/entity/e_mcp_server_prompt/saveBulkEntities."""
    ent = {"entityType": "e_mcp_server_prompt",
           "properties": {"templateId": prompt_id, "serverId": server_id}}
    return _request("POST", "/api/entity/e_mcp_server_prompt/saveBulkEntities",
                    json_body=[ent])


if __name__ == "__main__":
    mcp.run(transport=TRANSPORT)