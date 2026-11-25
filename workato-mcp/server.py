"""
Workato internal-API MCP server.

Drives the UnDOCUMENTED internal API behind app.workato.com using a browser
session cookie. See workato-web-api-recon.md for how each endpoint was
confirmed.

THIS IS A PROOF OF CONCEPT. The endpoints carry no contract and can change
without notice. If your workspace has the documented Developer API available,
use that instead -- it is supported, token-authenticated, and stable.

Configuration (environment):
    WORKATO_COOKIE    required. The full Cookie header copied from DevTools.
                      Must include the session cookie AND XSRF-TOKEN-V2.
    WORKATO_HOST      optional. Default https://app.workato.com
    WORKATO_CSRF      optional. Overrides the CSRF token if it cannot be
                      parsed out of WORKATO_COOKIE.
    WORKATO_ALLOW_WRITES  optional. Must be "true" to enable any write tool.
                      Defaults to false: reads work, writes refuse.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from typing import Any
from urllib.parse import unquote

import httpx

# The MCP Python SDK renamed FastMCP to MCPServer in 2.x. Support both so this
# runs whatever the user already has installed.
try:
    from mcp.server.mcpserver import MCPServer as _Server  # mcp >= 2
except ImportError:  # pragma: no cover
    from mcp.server.fastmcp import FastMCP as _Server  # mcp < 2

mcp = _Server("workato")

HOST = os.environ.get("WORKATO_HOST", "https://app.workato.com").rstrip("/")
COOKIE = os.environ.get("WORKATO_COOKIE", "")
ALLOW_WRITES = os.environ.get("WORKATO_ALLOW_WRITES", "").lower() == "true"

# Workato's own environment switcher is per-session UI state, not a header we
# control. Whatever environment the captured cookie belongs to is the
# environment every call below hits. Check before you point this at anything.


class WorkatoError(RuntimeError):
    pass


def _csrf() -> str:
    """CSRF token for writes.

    Confirmed: the value the UI sends as X-CSRF-TOKEN is the URL-decoded
    XSRF-TOKEN-V2 cookie. Verified with a live PUT that returned 200.
    """
    override = os.environ.get("WORKATO_CSRF")
    if override:
        return override
    m = re.search(r"XSRF-TOKEN-V2=([^;]+)", COOKIE)
    if not m:
        raise WorkatoError(
            "No XSRF-TOKEN-V2 in WORKATO_COOKIE, so writes cannot be signed. "
            "Re-copy the whole Cookie header from DevTools, or set WORKATO_CSRF."
        )
    return unquote(m.group(1))


def _headers(write: bool) -> dict[str, str]:
    if not COOKIE:
        raise WorkatoError("WORKATO_COOKIE is not set.")
    h = {
        "Cookie": COOKIE,
        "Accept": "application/json, text/plain, */*",
        "X-Requested-With": "XMLHttpRequest",
    }
    if write:
        h["Content-Type"] = "application/json"
        h["X-CSRF-TOKEN"] = _csrf()
    return h


def _request(
    method: str,
    path: str,
    *,
    params: dict | None = None,
    json_body: Any = None,
    unwrap: bool = True,
    read_only: bool = False,
) -> Any:
    """Single choke point for HTTP. Keep all transport concerns here so the
    API layer stays repairable when Workato changes something.

    unwrap=True strips the {"result": ...} envelope. Pass unwrap=False for the
    endpoints that return bare objects -- jobs and versions both do. The
    envelope is NOT universal; see the recon notes.
    """
    write = method.upper() != "GET"
    # read_only=True: a POST that only reads (e.g. a query). It is still signed
    # with the CSRF token, but it does not need WORKATO_ALLOW_WRITES.
    if write and not read_only and not ALLOW_WRITES:
        raise WorkatoError(
            "Writes are disabled. Set WORKATO_ALLOW_WRITES=true to enable them, "
            "and confirm you are pointed at a non-production environment."
        )

    url = f"{HOST}{path}"
    try:
        r = httpx.request(
            method,
            url,
            headers=_headers(write),
            params=params,
            json=json_body,
            timeout=60.0,
            follow_redirects=False,
        )
    except httpx.HTTPError as e:
        raise WorkatoError(f"Request to {path} failed: {e}") from e

    if r.status_code in (401, 403):
        raise WorkatoError(
            f"{r.status_code} on {path}. The session cookie has most likely "
            "expired -- refresh WORKATO_COOKIE from DevTools. If it is fresh, "
            "your role may lack this privilege: check get_privileges()."
        )
    if r.status_code == 404:
        raise WorkatoError(
            f"404 on {path}. Either the id is wrong, or this route does not "
            "live on this surface. Workato splits its internal API between "
            "root-level paths and /web_api/ with no predictable rule."
        )
    if r.status_code >= 400:
        # Surface the server's own message rather than guessing a fix.
        try:
            detail = r.json()
        except ValueError:
            detail = r.text[:500]
        raise WorkatoError(f"{r.status_code} on {path}: {detail}")

    try:
        data = r.json()
    except ValueError:
        return r.text

    if unwrap and isinstance(data, dict) and "result" in data:
        return data["result"]
    return data


def _project_path(folder_id: int | str) -> str:
    """Project routes key off 'f' + folder_id, NOT the project id. A project
    create returns both; using the wrong one silently 404s."""
    fid = str(folder_id)
    return f"/web_api/projects/{fid if fid.startswith('f') else 'f' + fid}.json"


def _providers(node: Any, acc: list | None = None) -> list:
    """Every connector ('provider') used anywhere in a recipe definition, in order."""
    acc = [] if acc is None else acc
    if isinstance(node, dict):
        prov = node.get("provider")
        if isinstance(prov, str) and prov not in acc:
            acc.append(prov)
        for child in node.get("block") or []:
            _providers(child, acc)
    return acc


def _config_from_code(code: dict) -> str:
    """The `config` string the UI sends with a recipe: one entry per connector.
    Confirmed for connector-less apps (clock, logger). Apps that need a
    connection carry an account/connection reference here that was NOT captured."""
    return json.dumps(
        [{"keyword": "application", "name": p, "provider": p, "skip_validation": False} for p in _providers(code)],
        separators=(",", ":"),
    )


# --------------------------------------------------------------------------
# Session & permissions
# --------------------------------------------------------------------------

@mcp.tool()
def whoami() -> dict:
    """Who the session cookie belongs to, and which host/mode this server runs in.

    Call this before anything else, and always before a write: the cookie decides
    the account and workspace every call hits, so this is how you confirm you are
    where you think you are. Returns the user's name, email and workspace handle,
    plus the workspace name, account mode, environments, trial state and whether
    Airo (Workato's AI layer) is enabled, together with this server's host and
    whether writes are enabled. Never returns the cookie.

    Confirmed: GET /web_api/auth_user.json
    """
    u = _request("GET", "/web_api/auth_user.json")
    keys = (
        "id", "name", "email", "handle", "logged_workspace_name",
        "workspace_account_mode", "current_environment", "environments",
        "in_trial", "trial_expired", "count_of_projects", "airo_enabled",
        "coworker_enabled", "timezone", "created_at",
    )
    info = {k: u[k] for k in keys if isinstance(u, dict) and k in u}
    info["host"] = HOST
    info["writes_enabled"] = ALLOW_WRITES
    return info


@mcp.tool()
def get_privileges() -> dict:
    """Return the current user's full RBAC matrix, and verify the session works.

    Call this FIRST. It tells you what you are allowed to attempt instead of
    discovering limits by collecting 403s. Keys are resources
    (recipe, connection, project, deployments, ...) mapping to action booleans.

    Confirmed: GET /web_api/auth_user/privileges.json
    """
    result = _request("GET", "/web_api/auth_user/privileges.json")
    return result.get("privileges", result)


# --------------------------------------------------------------------------
# Projects
# --------------------------------------------------------------------------

@mcp.tool()
def list_projects(text: str = "", page: int = 1, sort_term: str = "latest_activity") -> dict:
    """List projects, optionally filtered by name.

    Confirmed: GET /web_api/projects.json
    """
    return _request(
        "GET",
        "/web_api/projects.json",
        params={"text": text, "page": page, "sort_term": sort_term},
    )


@mcp.tool()
def get_project(folder_id: int) -> dict:
    """Get one project by its folder_id (not its project id).

    Confirmed: GET /web_api/projects/f{folder_id}.json
    """
    return _request("GET", _project_path(folder_id))


@mcp.tool()
def create_project(name: str, description: str = "") -> dict:
    """Create a project. WRITE. Returns both 'id' and 'folder_id' -- later
    calls need folder_id.

    Confirmed: POST /web_api/projects.json {name, description}
    """
    body: dict[str, Any] = {"name": name}
    if description:
        body["description"] = description
    return _request("POST", "/web_api/projects.json", json_body=body)


@mcp.tool()
def update_project(folder_id: int, name: str | None = None, description: str | None = None) -> dict:
    """Update a project's name and/or description. WRITE. Partial bodies are
    accepted -- only the fields you pass are changed.

    Confirmed: PUT /web_api/projects/f{folder_id}.json
    """
    body = {k: v for k, v in (("name", name), ("description", description)) if v is not None}
    if not body:
        raise WorkatoError("Nothing to update: pass name and/or description.")
    return _request("PUT", _project_path(folder_id), json_body=body)


@mcp.tool()
def delete_project(folder_id: int, confirm: bool = False) -> dict:
    """Delete a project. DESTRUCTIVE -- it takes every asset inside it.

    Pass confirm=True only after the user has explicitly approved deleting this
    specific project. Do not set it on your own initiative.

    Confirmed: DELETE /web_api/projects/f{folder_id}.json
    """
    if not confirm:
        p = get_project(folder_id)
        raise WorkatoError(
            f"Refusing to delete project {p.get('name')!r} (folder_id={folder_id}) "
            "without confirm=True. Show the user what will be deleted and ask first."
        )
    _request("DELETE", _project_path(folder_id))
    return {"deleted": True, "folder_id": folder_id}


# --------------------------------------------------------------------------
# Assets
# --------------------------------------------------------------------------

@mcp.tool()
def list_assets(folder_id: int | None = None, page: int = 1, sort_term: str = "latest_activity", asset_type: str | None = None) -> dict:
    """List assets -- recipes, genies, connections and skills together,
    discriminated by 'asset_type' / 'kind'. Omit folder_id for the whole
    workspace. asset_type narrows the listing: "recipe" or "table" (both
    confirmed); other values were not captured.

    This is the only recipe listing there is: GET /recipes.json returns 404
    (that path is create-only).

    Confirmed: GET /web_api/mixed_assets.json
    """
    params: dict[str, Any] = {"page": page, "sort_term": sort_term}
    if asset_type:
        params["asset_type"] = asset_type
    if folder_id is not None:
        params["folder_id"] = folder_id
    return _request("GET", "/web_api/mixed_assets.json", params=params)


@mcp.tool()
def list_adapters() -> list:
    """List every connector identifier available in this workspace.

    Confirmed: GET /web_api/mixed_assets/adapters.json
    """
    return _request("GET", "/web_api/mixed_assets/adapters.json")


# --------------------------------------------------------------------------
# Recipes
# --------------------------------------------------------------------------

@mcp.tool()
def get_recipe(recipe_id: int) -> dict:
    """Get a recipe's metadata: state, running, folder, job counts, lineage,
    and 'allowed_operations' ({clone, delete, edit, restore, start, stop}).

    Read allowed_operations before attempting an action rather than guessing.

    Confirmed: GET /recipes/{id}.json  (root surface, not /web_api/)
    """
    result = _request("GET", f"/recipes/{recipe_id}.json", params={"error_format": "json"})
    data = result.get("recipe_data", result)
    if isinstance(data, dict):
        data.pop("rtc_url", None)  # websocket URL that embeds a short-lived JWT
    return data


@mcp.tool()
def get_recipe_code(recipe_id: int) -> dict:
    """Get a recipe's definition, parsed.

    The API returns it as a JSON *string*; this parses it. Shape is
    {number, keyword, input, block[], uuid, unfinished}, recursive through
    block[]. 'keyword' distinguishes trigger from action from logic step.

    Confirmed: GET /recipes/{id}/code.json  (root surface)
    """
    raw = _request("GET", f"/recipes/{recipe_id}/code.json")
    if isinstance(raw, str):
        return json.loads(raw)
    return raw


@mcp.tool()
def save_recipe_code(recipe_id: int, code: dict, confirm: bool = False) -> dict:
    """Overwrite a recipe's definition. WRITE, and it replaces the whole thing.

    Read the current definition with get_recipe_code first, mutate it, and send
    it back -- never build a definition from memory.

    Saving is not deploying and not starting: a running recipe must usually be
    stopped before its definition can change.

    This sends what the web UI sends (confirmed from a HAR): a `flow` envelope
    with the recipe's current name/folder/version, the code as a JSON STRING and
    `config` -- the list of connectors the code uses, recomputed here from the
    code. The response carries `code_errors`, `requirements_errors` and the new
    `version_no`; check them before assuming the save is valid.

    Confirmed: PUT /recipes/{id}.json {flow: {...}, client_uuid, error_format}
    """
    r = get_recipe(recipe_id)
    flow = r.get("flow", {})
    if not confirm:
        raise WorkatoError(
            f"Refusing to overwrite recipe {flow.get('name')!r} (id={recipe_id}, "
            f"state={r.get('state')}, running={r.get('running')}) without "
            "confirm=True. Show the user the diff and ask first."
        )
    body = {
        "flow": {
            "name": flow.get("name"),
            "description": flow.get("description") or "",
            "visibility_private": bool(flow.get("visibility_private")),
            "curated": bool(flow.get("curated")),
            "last_version_no": flow.get("version_no"),
            "code": json.dumps(code),
            "config": _config_from_code(code),
            "copy_in_progress": False,
            "worker_concurrency": flow.get("worker_concurrency") or 1,
            "folder_id": flow.get("folder_id"),
            "job_data_retention_policy": flow.get("job_data_retention_policy") or "default",
        },
        "client_uuid": str(uuid.uuid4()),
        "error_format": "json",
    }
    return _request("PUT", f"/recipes/{recipe_id}.json", json_body=body)


@mcp.tool()
def list_recipe_jobs(recipe_id: int, query: str = "", offset_count: int = 0, test_jobs_only: bool = False, per_page: int = 20) -> dict:
    """List a recipe's job runs, with success/failure counts.

    Confirmed: GET /web_api/recipes/{id}/jobs.json
    Note this one is NOT wrapped in {result} -- it returns job_count,
    job_succeeded_count, job_failed_count and jobs[] at the top level.
    """
    return _request(
        "GET",
        f"/web_api/recipes/{recipe_id}/jobs.json",
        params={"query": query, "offset_count": offset_count, "per_page": per_page,
                **({"test_jobs_only": "true"} if test_jobs_only else {})},
        unwrap=False,
    )


@mcp.tool()
def list_recipe_versions(recipe_id: int, offset: int = 0, limit: int = 20) -> dict:
    """List a recipe's version history.

    Confirmed: GET /recipes/{id}/versions.json  (root surface)
    Also not wrapped in {result}.
    """
    return _request(
        "GET",
        f"/recipes/{recipe_id}/versions.json",
        params={"offset": offset, "limit": limit},
        unwrap=False,
    )


@mcp.tool()
def delete_recipe(recipe_id: int, confirm: bool = False) -> dict:
    """Delete a recipe (soft delete -- it moves to Trash). WRITE.

    Confirmed: DELETE /recipes/{id}.json  (root surface)
    Restoring from Trash was not captured, so treat this as one-way for now.
    """
    if not confirm:
        r = get_recipe(recipe_id)
        raise WorkatoError(
            f"Refusing to delete recipe {r.get('flow', {}).get('name')!r} "
            f"(id={recipe_id}) without confirm=True. Ask the user first."
        )
    _request("DELETE", f"/recipes/{recipe_id}.json")
    return {"deleted": True, "recipe_id": recipe_id, "note": "moved to Trash"}


# --------------------------------------------------------------------------
# Connections
# --------------------------------------------------------------------------

@mcp.tool()
def list_connections(page: int = 1, adapter: str | None = None) -> dict:
    """List connections, with provider, authorization_status, recipe_count and
    folder/project placement.

    This tenant has ~700 connections, so page through rather than expecting one
    call to cover it. adapter filters by connector id (e.g. "rest").

    Confirmed: GET /connections.json  (root surface; /web_api/connections 404s)
    """
    params: dict[str, Any] = {"page": page}
    if adapter:
        params["adapter[]"] = adapter  # connector id, e.g. "rest"
    return _request("GET", "/connections.json", params=params)


# --------------------------------------------------------------------------
# Tags & activity
# --------------------------------------------------------------------------

@mcp.tool()
def list_tags(per_page: int = 100, only_assigned: bool = False) -> dict:
    """List tags. Filters use Ransack syntax (q[...]).

    Confirmed: GET /web_api/tags.json
    """
    return _request(
        "GET",
        "/web_api/tags.json",
        params={"per_page": per_page, "q[only_assigned]": str(only_assigned).lower()},
    )


@mcp.tool()
def recent_activity(resource_id: int | None = None, resource_type: str | None = None) -> dict:
    """Recent activity. With resource_id + resource_type, scoped to that
    resource; without, the current user's recent asset activity.

    Confirmed: GET /web_api/activity_logs/latest_activity_by_resource
               GET /web_api/activity_logs/latest_assets_activity_for_user
    """
    if resource_id is not None and resource_type is not None:
        return _request(
            "GET",
            "/web_api/activity_logs/latest_activity_by_resource",
            params={"resource_id": resource_id, "resource_type": resource_type},
        )
    return _request("GET", "/web_api/activity_logs/latest_assets_activity_for_user")


# --------------------------------------------------------------------------
# Recipes: create, test, start/stop, status, jobs
# --------------------------------------------------------------------------

def _scheduler_trigger(every_minutes: int) -> dict:
    """The trigger the UI creates for 'Scheduler by Workato > Scheduled event'
    (clock / scheduled_event), copied from a HAR. Needs no connection."""
    return {
        "number": 0, "provider": "clock", "name": "scheduled_event", "as": uuid.uuid4().hex[:8],
        "title": None,
        "description": "<span class=\"provider\">Trigger</span> every %d minutes" % every_minutes,
        "keyword": "trigger",
        "input": {"time_unit": "minutes", "trigger_every": str(every_minutes)},
        "extended_input_schema": [
            {"control_type": "integer", "default": "5", "enforce_template_mode": True, "extends_schema": True,
             "hint": "Define repeating schedule. Enter whole numbers only.This field can be set to a minimum of 5 minutes.",
             "label": "Trigger every", "name": "trigger_every", "optional": False, "suffix": {"text": "minutes"}, "type": "string"},
            {"control_type": "select", "hint": "Select the timezone to use. Leave it blank to use <b>{{authUser.account_timezone}}</b>",
             "label": "Timezone", "name": "timezone", "optional": True, "pick_list": "timezone_id_global_pick_list",
             "pick_list_connection_less": True, "type": "string"},
            {"control_type": "date_time", "enforce_template_mode": True, "extends_schema": True,
             "hint": "Set date and time to start or leave blank to start immediately.", "label": "Start after",
             "name": "start_after", "optional": True, "parse_output": "date_time_conversion", "since_field": True,
             "type": "date_time", "ignore_timezone": True, "render_input": "date_time_conversion"},
        ],
        "block": [], "uuid": str(uuid.uuid4()), "unfinished": False,
    }


@mcp.tool()
def create_recipe(folder_id: int, name: str, code: dict | None = None, description: str = "", every_minutes: int = 5) -> dict:
    """Create a recipe in a project folder. WRITE. Returns the new recipe (look at
    result['flow']['id'] and ['state']; it starts STOPPED).

    Without `code` it creates a scheduler-triggered recipe with no steps
    (trigger every `every_minutes`, minimum 5). With `code`, pass a full
    definition object (same shape get_recipe_code returns); build it by reading
    an existing recipe, not from memory. `config` is derived from the connectors
    in the code. Recipes that use an app needing a CONNECTION are not supported
    yet: that part of the payload was never captured.

    Confirmed: POST /recipes.json {flow: {name, runtime_type, description,
    visibility_private, code (JSON string), config (JSON string),
    worker_concurrency, folder_id}}
    """
    definition = code if code is not None else _scheduler_trigger(every_minutes)
    body = {"flow": {
        "name": name, "runtime_type": "standard", "description": description, "visibility_private": False,
        "code": json.dumps(definition), "config": _config_from_code(definition),
        "worker_concurrency": 1, "folder_id": folder_id,
    }}
    return _request("POST", "/recipes.json", json_body=body)


@mcp.tool()
def test_recipe(recipe_id: int) -> dict:
    """Run the recipe once as a TEST (the 'Test recipe' button). WRITE. The
    scheduler trigger fires immediately and the job shows up with
    list_recipe_jobs(test_jobs_only=True). Real steps run for real.

    Confirmed: PUT /recipes/{id}/test.json {error_format}
    """
    return _request("PUT", f"/recipes/{recipe_id}/test.json", json_body={"error_format": "json"}, unwrap=False)


@mcp.tool()
def start_recipe(recipe_id: int) -> dict:
    """Start a recipe (turn it on). WRITE, and a running scheduler recipe keeps
    firing and consuming tasks until stopped. Asynchronous: it returns
    {status: 'enqueued'}; poll get_recipe_status until state is 'running'.

    Check get_recipe_status(...).allowed_operations.start first.

    Confirmed: POST /web_api/recipes/{id}/start.json
    """
    return _request("POST", f"/web_api/recipes/{recipe_id}/start.json", json_body={}, unwrap=False)


@mcp.tool()
def stop_recipe(recipe_id: int) -> dict:
    """Stop a running recipe. WRITE. Asynchronous: returns {status: 'enqueued'}.

    Confirmed: POST /web_api/recipes/{id}/stop.json
    """
    return _request("POST", f"/web_api/recipes/{recipe_id}/stop.json", json_body={}, unwrap=False)


@mcp.tool()
def get_recipe_status(recipe_id: int) -> dict:
    """Lightweight status: state, running, testing, last error, allowed_operations
    ({start, stop, delete, restore, edit, clone}) and the latest activity. Cheaper
    than get_recipe; use it to poll after start/stop. Also returns the platform
    'state' string ('activating', 'running', 'stopped', ...) as state_detail.

    Confirmed: GET /recipes/{id}/status.json and GET /web_api/recipes/{id}/state.json
    """
    status = _request("GET", f"/recipes/{recipe_id}/status.json", unwrap=False)
    try:
        status["state_detail"] = _request("GET", f"/web_api/recipes/{recipe_id}/state.json",
                                           params={"error_format": "json"}, unwrap=False)
    except WorkatoError:
        pass
    return status


@mcp.tool()
def get_job(recipe_id: int, job_id: str) -> dict:
    """One job's result: status (succeeded/failed), timings, whether it was a
    test, stats, plus the recipe definition it ran. job_id looks like
    'j-AcRDnDY3-4xWtzM-CD' (from list_recipe_jobs).

    Confirmed: GET /web_api/recipes/{id}/jobs/{job_id}
    """
    return _request("GET", f"/web_api/recipes/{recipe_id}/jobs/{job_id}")


@mcp.tool()
def get_job_line_details(recipe_id: int, job_id: str) -> dict:
    """Step-by-step input and output of a job -- what each step received and
    produced, and any error. This is how you debug a failed run.

    Confirmed: GET /web_api/recipes/{id}/jobs/{job_id}/line_details
    """
    return _request("GET", f"/web_api/recipes/{recipe_id}/jobs/{job_id}/line_details",
                    params={"stringify_big_numbers": "true"}, unwrap=False)


# --------------------------------------------------------------------------
# Data tables (Workato DB)
# --------------------------------------------------------------------------

TABLE_COLUMN_TYPES = ("short-text", "long-text", "integer", "number", "boolean", "date", "file")


def _table_path(table_id: int | str) -> str:
    return f"/web_api/workato_db/tables/{table_id}.json"


@mcp.tool()
def create_table(folder_id: int, name: str) -> dict:
    """Create a data table in a project folder. WRITE. It starts with only the
    three hidden system columns (Record ID, Created time, Last modified time);
    add your own with add_table_column. The id to use afterwards is result['id'].

    Confirmed: POST /web_api/workato_db/tables.json {name, folder_id}
    """
    return _request("POST", "/web_api/workato_db/tables.json", json_body={"name": name, "folder_id": folder_id})


@mcp.tool()
def get_table(table_id: int) -> dict:
    """A data table's metadata and full column schema (id, title, type,
    required, default_value, hidden/read_only for system columns).

    Confirmed: GET /web_api/workato_db/tables/{id}.json
    """
    return _request("GET", _table_path(table_id))


@mcp.tool()
def query_table_records(table_id: int, limit: int = 200, direction: str = "desc", order_by: str | None = None) -> dict:
    """Read a data table's records. order_by is a column id (defaults to the
    'Created time' system column). Returns records[], count and a
    continuation_token. Read-only: it works with writes disabled.

    Confirmed: POST /web_api/workato_db/tables/{id}/records/query.json
    Inserting, updating and deleting records was NOT captured.
    """
    if order_by is None:
        schema = get_table(table_id).get("schema", [])
        order_by = next((c["id"] for c in schema if c.get("title") == "Created time"), None)
    body = {"order_by": order_by, "direction": direction, "limit": limit}
    return _request("POST", f"/web_api/workato_db/tables/{table_id}/records/query.json",
                    json_body=body, unwrap=False, read_only=True)


@mcp.tool()
def add_table_column(table_id: int, title: str, type: str = "short-text", required: bool = False,
                     default_value: Any = None) -> dict:
    """Add a column to a data table. WRITE. type is one of: short-text,
    long-text, integer, number (decimal), boolean, date, file.

    Workato replaces the whole schema on every change, so this reads the
    current schema, appends the column and sends it all back.

    Confirmed: PUT /web_api/workato_db/tables/{id}.json {schema: [...]}
    """
    if type not in TABLE_COLUMN_TYPES:
        raise WorkatoError(f"Unknown column type {type!r}. Use one of {TABLE_COLUMN_TYPES}.")
    schema = get_table(table_id)["schema"]
    if any(c.get("title") == title for c in schema):
        raise WorkatoError(f"Column {title!r} already exists.")
    schema.append({"type": type, "title": title, "default_value": default_value, "required": required})
    return _request("PUT", _table_path(table_id), json_body={"schema": schema})


@mcp.tool()
def remove_table_column(table_id: int, column: str, confirm: bool = False) -> dict:
    """Remove a column (by title or id) from a data table. DESTRUCTIVE: the
    column's data is lost. WRITE. The three system columns cannot be removed.

    Confirmed: PUT /web_api/workato_db/tables/{id}.json with the schema minus the column.
    """
    schema = get_table(table_id)["schema"]
    target = next((c for c in schema if column in (c.get("title"), c.get("id"))), None)
    if target is None:
        raise WorkatoError(f"No column {column!r}. Columns: {[c.get('title') for c in schema]}")
    if target.get("read_only"):
        raise WorkatoError(f"{target['title']!r} is a system column and cannot be removed.")
    if not confirm:
        raise WorkatoError(f"Refusing to remove column {target['title']!r} ({target['type']}) from table {table_id} "
                           "without confirm=True. Its data would be lost; ask the user first.")
    return _request("PUT", _table_path(table_id), json_body={"schema": [c for c in schema if c["id"] != target["id"]]})


@mcp.tool()
def delete_table(table_id: int, confirm: bool = False) -> dict:
    """Delete a data table and its records. DESTRUCTIVE. WRITE.

    Confirmed: DELETE /web_api/workato_db/tables/{id}.json -> {result: "ok"}
    """
    if not confirm:
        t = get_table(table_id)
        raise WorkatoError(f"Refusing to delete table {t.get('name')!r} (id={table_id}, "
                           f"{t.get('total_entries_count')} records) without confirm=True. Ask the user first.")
    _request("DELETE", _table_path(table_id))
    return {"deleted": True, "table_id": table_id}


# --------------------------------------------------------------------------
# Connections: create / test / read / disconnect / delete
# --------------------------------------------------------------------------

# Defaults the UI sends for the generic HTTP connector (provider "rest").
_REST_DEFAULTS = {
    "allow_legacy_md5": "false", "case_sensitive_headers": "false", "azure_endpoint_version": "2.0",
    "ssl_params": "false", "verifyHost": "true", "trustAll": "false",
}


@mcp.tool()
def create_connection(folder_id: int, name: str, provider: str, input: dict) -> dict:
    """Create AND test a connection in a project folder. WRITE. Workato creates it
    and checks it in one call; look at status ('success' or an error message) and
    account.id, account.authorization_status.

    `input` holds the connector's fields. Confirmed ONLY for provider "rest" (the
    generic HTTP connector), e.g. {"auth_type": "basic", "basic_user": "...",
    "basic_password": "...", "base_url": "https://..."}; the UI's defaults for that
    connector are filled in for you. Other providers (an LLM vendor, OAuth apps)
    were not captured: OAuth ones also need a browser consent step that this tool
    cannot do. The secret you pass is sent to Workato and never returned in clear.

    Confirmed: POST /connections/test_async.json {account_data: {...}}
    """
    data_input = {**_REST_DEFAULTS, **input} if provider == "rest" else dict(input)
    body = {"account_data": {
        "name": name, "provider": provider, "identity": None, "recipe_count": 0, "genie_count": 0,
        "proxy_api_endpoints_count": 0, "alr_connection": False, "secrets_manager_connection": False,
        "traffic_mirroring_connection": False, "folder_id": folder_id, "use_managed_connection": True,
        "input": data_input, "running_recipe_count": 0, "running_genie_count": 0,
    }}
    return _request("POST", "/connections/test_async.json", json_body=body)


@mcp.tool()
def get_connection(connection_id: int) -> dict:
    """A connection's details: provider, authorization_status, recipe_count and its
    input fields (secrets come back as 'MASKED').

    Confirmed: GET /connections/extended.json?id[]={id}
    """
    r = _request("GET", "/connections/extended.json", params={"id[]": connection_id})
    return r[0] if isinstance(r, list) and r else r


@mcp.tool()
def disconnect_connection(connection_id: int) -> dict:
    """Disconnect a connection (clears its authorization, keeps the record). WRITE.
    Recipes using it will fail until it is reconnected.

    Confirmed: PUT /connections/{id}/disconnect.json
    """
    return _request("PUT", f"/connections/{connection_id}/disconnect.json")


@mcp.tool()
def delete_connection(connection_id: int, confirm: bool = False) -> dict:
    """Delete a connection. DESTRUCTIVE: recipes and genies that use it break.
    WRITE. The UI disconnects first and then deletes; this does the same.

    Confirmed: PUT /connections/{id}/disconnect.json then DELETE /connections/{id}.json
    """
    if not confirm:
        c = get_connection(connection_id)
        raise WorkatoError(
            f"Refusing to delete connection {c.get('name')!r} (id={connection_id}, provider={c.get('provider')}, "
            f"recipes={c.get('recipe_count')}, genies={c.get('genie_count')}) without confirm=True. Ask the user first.")
    try:
        _request("PUT", f"/connections/{connection_id}/disconnect.json")
    except WorkatoError:
        pass  # already disconnected
    _request("DELETE", f"/connections/{connection_id}.json", unwrap=False)
    return {"deleted": True, "connection_id": connection_id}


# --------------------------------------------------------------------------
# Recipe step helpers (shapes confirmed from saved recipes)
# --------------------------------------------------------------------------

@mcp.tool()
def build_recipe_step(provider: str, name: str, input: dict, number: int, keyword: str = "action") -> dict:
    """Return one recipe step object, ready to put in a definition's `block`
    (it only builds the dict, no request is made). Steps must be numbered in
    order across the whole recipe, nested ones included.

    Shapes confirmed by saved recipes that ran: logger/log_message {message},
    open_ai_utility/analyse_document {text, question} (needs no connection),
    workato_db_table/add_record (use data_table_add_record_step).

    A datapill that refers to an earlier step's output is the string
    #{_dp('{"pill_type":"output","provider":"<p>","line":"<as of that step>","path":["<field>"]}')}
    """
    import uuid as _u
    return {"number": number, "provider": provider, "name": name, "as": _u.uuid4().hex[:8], "title": None,
            "keyword": keyword, "input": input, "uuid": str(_u.uuid4())}


@mcp.tool()
def data_table_add_record_step(table_id: int, values: dict, number: int) -> dict:
    """Return a 'Data tables > Add record' step (provider workato_db_table, action
    add_record) for a recipe, mapping column TITLES to the column ids Workato wants.
    values = {"col_title": "value or datapill", ...}. Read-only (it reads the table).
    Needs no connection. Put the returned dict in the recipe's `block`.

    Confirmed from a saved recipe that inserted a row: input is {table_id,
    parameters: {<column id with '-' replaced by '_'>: value}}.
    """
    schema = get_table(table_id)["schema"]
    by_title = {c["title"]: c for c in schema if not c.get("read_only")}
    params = {}
    for title, val in values.items():
        if title not in by_title:
            raise WorkatoError(f"No writable column {title!r} in table {table_id}. Columns: {list(by_title)}")
        params[by_title[title]["id"].replace("-", "_")] = val
    return build_recipe_step("workato_db_table", "add_record", {"table_id": str(table_id), "parameters": params}, number)


# --------------------------------------------------------------------------
# Genies (AI agents)
# --------------------------------------------------------------------------

@mcp.tool()
def list_genies() -> list:
    """List genies with state (active/inactive), model, skills_count and
    knowledge_bases_count.

    Confirmed: GET /web_api/genies.json
    """
    return _request("GET", "/web_api/genies.json")


@mcp.tool()
def get_genie(genie_id: str) -> dict:
    """One genie: name, instructions, ai_provider/ai_model, state, counts of
    skills and knowledge bases, whether a Workato-hosted model is available.
    genie_id looks like 'gin-AcRERR3L-mER9Wx-CD'.

    Confirmed: GET /web_api/genies/{id}.json
    """
    return _request("GET", f"/web_api/genies/{genie_id}.json")


@mcp.tool()
def create_genie(folder_id: int, description: str, wait_seconds: int = 60) -> dict:
    """Create a genie from a plain-language description. WRITE. Workato generates
    its name and its structured instructions with AI, which takes a few seconds:
    this waits up to wait_seconds for generation_status == 'success'.

    The genie starts INACTIVE and uses Workato's hosted model by default. Editing
    its instructions or model, adding skills and chatting with it were not captured.

    Confirmed: POST /web_api/generate_genie_description/start_building.json
               GET  /web_api/generate_genie_description/result.json?uuid=...
    """
    import time as _t
    r = _request("POST", "/web_api/generate_genie_description/start_building.json",
                 json_body={"user_input": description, "folder_id": folder_id})
    out = {"genie_id": r.get("genie_id"), "name": r.get("name"), "generation_status": "inprogress"}
    deadline = _t.time() + wait_seconds
    while _t.time() < deadline:
        res = _request("GET", "/web_api/generate_genie_description/result.json", params={"uuid": r["uuid"]})
        out["generation_status"] = res.get("generation_status")
        if out["generation_status"] != "inprogress":
            out["instructions"] = res.get("instructions")
            break
        _t.sleep(2)
    return out


@mcp.tool()
def start_genie(genie_id: str) -> dict:
    """Activate a genie. WRITE.

    Confirmed: POST /web_api/genies/{id}/start.json
    """
    return _request("POST", f"/web_api/genies/{genie_id}/start.json")


@mcp.tool()
def stop_genie(genie_id: str) -> dict:
    """Deactivate a genie. WRITE.

    Confirmed: POST /web_api/genies/{id}/stop.json
    """
    return _request("POST", f"/web_api/genies/{genie_id}/stop.json")


@mcp.tool()
def delete_genie(genie_id: str, confirm: bool = False) -> dict:
    """Delete a genie. DESTRUCTIVE. WRITE.

    Confirmed: DELETE /web_api/genies/{id}.json
    """
    if not confirm:
        g = get_genie(genie_id)
        raise WorkatoError(f"Refusing to delete genie {g.get('name')!r} (id={genie_id}, state={g.get('state')}, "
                           f"skills={g.get('skills_count')}) without confirm=True. Ask the user first.")
    _request("DELETE", f"/web_api/genies/{genie_id}.json", unwrap=False)
    return {"deleted": True, "genie_id": genie_id}


@mcp.tool()
def list_genie_skills(genie_id: str, assigned: bool = True, page: int = 1, per_page: int = 20) -> dict:
    """Skills (recipes of type workato_skill). assigned=True lists the ones attached
    to this genie. Attaching a skill to a genie was not captured.

    Confirmed: GET /web_api/skills.json?genie_id=...&assigned=...
    """
    return _request("GET", "/web_api/skills.json", params={
        "genie_id": genie_id, "assigned": str(assigned).lower(), "query": "", "page": page, "per_page": per_page,
        "sort_term": "latest_activity", "sort_direction": "desc"})


@mcp.tool()
def list_genie_knowledge_bases(genie_id: str, assigned: bool = True, page: int = 1, per_page: int = 20) -> dict:
    """Knowledge bases attached to (or available for) a genie.

    Confirmed: GET /web_api/knowledges.json?genie_id=...&assigned=...
    """
    return _request("GET", "/web_api/knowledges.json", params={
        "genie_id": genie_id, "assigned": str(assigned).lower(), "query": "", "page": page, "per_page": per_page,
        "sort_term": "latest_activity", "sort_direction": "desc"})


# --------------------------------------------------------------------------
# Not implemented on purpose
# --------------------------------------------------------------------------
# clone / move / restore-from-Trash of a recipe : not captured (the recipes HAR
#     covered create, save, test, start, stop and jobs only).
# table records: insert is done by a recipe (data_table_add_record_step); update/delete
#     records and table rename were not captured.
# genies: edit instructions/model, attach a skill, chat, knowledge-base upload : not captured.
# connections: only provider 'rest' (HTTP) captured; LLM vendors / OAuth apps not.
# deployments / recipe lifecycle : the captured account has every deployments
#     privilege set to false, so these would 403. Check get_privileges() on
#     your own account before building them.
# connection create / test / reauthorize, job detail, trash restore,
# folder create / move, MCP server CRUD : not captured.


if __name__ == "__main__":
    mcp.run()
