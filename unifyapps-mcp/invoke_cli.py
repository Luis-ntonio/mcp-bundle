#!/usr/bin/env python3
"""CLI dispatcher: stdin JSON {cookie, tool, arguments} -> stdout JSON result.

Reuses the same tool functions as the UnifyApps MCP server. Cookie is per-call
(so the QA Console Copilot can refresh it without restarting the -api).
"""
from __future__ import annotations

import inspect
import json
import os
import sys
from typing import Any, Callable


def _load_server():
    # Ensure sibling import works when spawned from Next.js cwd.
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)
    import server as s  # noqa: WPS433

    return s


def _tool_map(s) -> dict[str, Callable[..., Any]]:
    out: dict[str, Callable[..., Any]] = {}
    for name, obj in vars(s).items():
        if name.startswith("_"):
            continue
        if not callable(obj):
            continue
        # FastMCP leaves the original function callable; skip non-tools.
        if name in {"FastMCP", "mcp"}:
            continue
        if name in {"_headers", "_client", "_request", "_trace_id", "_col_containers",
                    "_call_automation", "_extract_node_error_payloads"}:
            continue
        # Only functions defined in server.py
        if getattr(obj, "__module__", None) != s.__name__:
            continue
        if inspect.isclass(obj):
            continue
        out[name] = obj
    return out


def main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw or "{}")
    except json.JSONDecodeError as e:
        json.dump({"error": "invalid_json", "detail": str(e)}, sys.stdout)
        return 1

    cookie = (payload.get("cookie") or "").strip()
    tool = (payload.get("tool") or "").strip()
    arguments = payload.get("arguments") or {}
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments) if arguments.strip() else {}
        except json.JSONDecodeError as e:
            json.dump({"error": "invalid_arguments_json", "detail": str(e)}, sys.stdout)
            return 1
    if not isinstance(arguments, dict):
        json.dump({"error": "arguments_must_be_object"}, sys.stdout)
        return 1

    if not cookie:
        json.dump({
            "error": "auth_failed",
            "hint": "Pass cookie (UnifyApps session from DevTools). Refresh when you get 401.",
        }, sys.stdout)
        return 0
    if not tool:
        json.dump({"error": "missing_tool", "hint": "Pass tool name matching MCP (e.g. whoami)."}, sys.stdout)
        return 0

    s = _load_server()
    os.environ["UNIFYAPPS_COOKIE"] = cookie
    s.COOKIE = cookie
    if payload.get("baseUrl"):
        os.environ["UNIFYAPPS_BASE_URL"] = str(payload["baseUrl"])
        s.BASE_URL = str(payload["baseUrl"])

    tools = _tool_map(s)
    # Prefer exact MCP names; also expose list for discovery.
    if tool in {"list_mcp_tools", "listToolsCatalog"}:
        catalog = sorted(k for k in tools if not k.startswith("_"))
        json.dump({"count": len(catalog), "tools": catalog}, sys.stdout)
        return 0

    fn = tools.get(tool)
    if fn is None:
        json.dump({
            "error": "unknown_tool",
            "tool": tool,
            "hint": "Call list_mcp_tools for the full catalog.",
            "availableSample": sorted(tools)[:20],
        }, sys.stdout)
        return 0

    try:
        sig = inspect.signature(fn)
        kwargs = {}
        for key, val in arguments.items():
            if key in sig.parameters:
                kwargs[key] = val
        # Also accept camelCase -> snake if needed? keep strict for now.
        result = fn(**kwargs)
        json.dump(result, sys.stdout, default=str)
        return 0
    except TypeError as e:
        json.dump({
            "error": "bad_arguments",
            "detail": str(e),
            "expected": str(inspect.signature(fn)),
        }, sys.stdout)
        return 0
    except Exception as e:  # noqa: BLE001
        json.dump({"error": "tool_exception", "detail": str(e)}, sys.stdout)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
