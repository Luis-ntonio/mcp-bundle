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

mcp = FastMCP("unifyapps")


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


def _request(method: str, path: str, *, json_body: Optional[Any] = None) -> Any:
    with _client() as c:
        resp = c.request(
            method,
            path,
            headers=_headers(json_body=json_body is not None),
            json=json_body,
        )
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
# Automations
# ----------------------------------------------------------------------------

@mcp.tool()
def list_automations(query: str = "", limit: int = 30, offset: int = 0) -> Any:
    """List automations via the lookup endpoint."""
    body = {
        "type": "ByQuery",
        "lookupType": "ENTITY",
        "options": {"entity_type": "platform_automation"},
        "query": query,
        "page": {"limit": limit, "offset": offset},
    }
    return _request("POST", "/api/lookup", json_body=body)


@mcp.tool()
def create_automation(name: str, description: str = "",
                      nodes: Optional[list] = None, edges: Optional[list] = None,
                      draft: bool = True) -> Any:
    """Create/save an automation graph (POST /api/workflow-definition)."""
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
    return _request("POST", "/api/workflow-definition", json_body=body)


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


@mcp.tool()
def run_automation(automation_id: str, parameters: Optional[dict] = None,
                   synchronous: bool = True) -> Any:
    """Execute an automation (POST /api/workflow/execute/node)."""
    body = {
        "context": {"appName": "callables", "resourceName": "callables_call_automation"},
        "inputs": {
            "automationId": "694bceba315ca84a35e775e4",
            "synchronous": synchronous,
            "parameters": {"automation_id": automation_id, **(parameters or {})},
            "runtimeConnections": {}, "version": "-1",
        },
    }
    return _request("POST", "/api/workflow/execute/node", json_body=body)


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
def lookup(payload: dict) -> Any:
    """Raw pass-through to POST /api/lookup (generic query engine)."""
    return _request("POST", "/api/lookup", json_body=payload)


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
                  description: str = "", project_id: int = 20,
                  store: str = "MONGO") -> Any:
    """Create a custom object/table (entity-type)."""
    body = {"id": object_id, "name": name, "pluralName": plural_name,
            "description": description,
            "metadata": {"storeDetails": {"store": store}},
            "tags": [], "projectId": project_id}
    return _request("POST", "/api/entity-type", json_body=body)


@mcp.tool()
def update_object_schema(entity_type: dict) -> Any:
    """Update an object's schema (columns). POST /api/entity-type/update."""
    return _request("POST", "/api/entity-type/update", json_body=entity_type)


@mcp.tool()
def delete_object(object_id: str) -> Any:
    """Delete a custom object/table."""
    return _request("POST", f"/api/entity-type/delete/{object_id}")


@mcp.tool()
def query_object_records(object_id: str, limit: int = 50) -> Any:
    """Query records stored in a custom object/table."""
    return _request("POST", f"/api/entity/{object_id}",
                    json_body={"page": {"limit": limit}})


@mcp.tool()
def generate_json_schema(sample_json: dict, version: str = "draft-04") -> Any:
    """Infer a JSON schema from a sample record."""
    return _request("POST", "/api/utility/json/generateJsonSchema",
                    json_body={"json": sample_json, "version": version})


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
            "RUN_TIME_TYPE", "START_NODE_OUTPUT", "FAILED_NODES",
            "DEPLOYED_WORKFLOW_ID")],
        "page": {"limit": limit, "offset": 0},
    }
    res = _request("POST", "/api/aggregation", json_body=body)
    if isinstance(res, dict) and "objects" in res:
        cols = ["START_TIME", "END_TIME", "STATUS", "EXECUTION_TIME", "ID",
                "RUN_TIME_TYPE", "START_NODE_OUTPUT", "FAILED_NODES",
                "DEPLOYED_WORKFLOW_ID"]
        runs = []
        for o in res["objects"]:
            c = o.get("columns", {})
            runs.append({name: c.get(f"P_{i+1}") for i, name in enumerate(cols)})
        note = None
        if not runs:
            note = (f"No runs in the last {days} days. Runs may exist earlier — "
                    f"retry with a larger `days` value.")
        return {"workflowId": workflow_id, "windowDays": days,
                "count": len(runs), "runs": runs, **({"note": note} if note else {})}
    return res


@mcp.tool()
def get_run_node_executions(execution_instance_id: str) -> Any:
    """Per-node execution detail for a run (status, skipped, retries, timing)."""
    body = {"aggregationQuery": {
        "entityType": "WORKFLOW_NODE_EXECUTION", "group": "PLATFORM",
        "projections": [{"name": "CURRENT_NODE_ID", "projections": [
            {"name": "CURRENT_NODE_ID", "aggregationFunction": "GROUP"},
            {"name": "ENTRY_TIME", "aggregationFunction": "MAX"},
            {"name": "EXIT_TIME", "aggregationFunction": "MAX_BY",
             "additional": {"AGGREGATE_BY": "ENTRY_TIME"}},
            {"name": "STATUS", "aggregationFunction": "MAX_BY",
             "additional": {"AGGREGATE_BY": "ENTRY_TIME"}},
            {"name": "EXECUTION_INSTANCE_ID", "aggregationFunction": "MAX_BY",
             "additional": {"AGGREGATE_BY": "ENTRY_TIME"}},
            {"name": "SKIPPED", "aggregationFunction": "MAX_BY",
             "additional": {"AGGREGATE_BY": "ENTRY_TIME"}},
            {"name": "RETRY_COUNT", "aggregationFunction": "MAX_BY",
             "additional": {"AGGREGATE_BY": "ENTRY_TIME"}},
        ]}],
        "filter": {"op": "AND", "values": [
            {"op": "IN", "field": "EXECUTION_INSTANCE_ID",
             "values": [execution_instance_id]}]},
    }}
    return _request("POST", "/api/workflow-runs/node-executions", json_body=body)


@mcp.tool()
def get_executed_definition(deployed_workflow_id: str, test: bool = False) -> Any:
    """Get the exact graph that a run executed."""
    return _request("POST", "/api/workflow-definition/executedWorkflowDefinition",
                    json_body={"deployedWorkflowId": deployed_workflow_id, "test": test})


@mcp.tool()
def initiate_test(automation_id: str, payload: dict,
                  workflow_definition: dict) -> Any:
    """Start a test run (MOCK) with mock inputs. Returns {runId}. Async — poll."""
    body = {"payload": payload, "type": "MOCK",
            "workflowDefinition": workflow_definition}
    return _request("POST", f"/api/test-workflow/initiate-test/{automation_id}",
                    json_body=body)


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
def hierarchical_entity(entity: dict, request_type: str = "CREATED",
                        ignore_version: bool = True,
                        ui_identifier: Optional[str] = None) -> Any:
    """Create/update/delete an app or page via the hierarchical endpoint.

    POST /api/entity/create-update-or-delete/hierarchical. Confirmed — this is
    how the builder creates the app (e_interface) and its pages (e_component).

    `entity` is the full entity object (entityType + properties). `request_type`
    is CREATED / UPDATED / DELETED. This is the low-level primitive; prefer
    create_application / create_page for the common cases.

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


if __name__ == "__main__":
    mcp.run()