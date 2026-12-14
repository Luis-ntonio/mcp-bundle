# UnifyApps MCP (reverse-engineered)

An MCP server that drives the UnifyApps builder through the **same internal API
its web UI uses**. Built from HAR captures of the UAT tenant. There is no
public API contract, so this is inherently fragile — a UI release can change
request shapes and break tools.

**Division of docs:** this README is the capability map + setup. The
operational guide is the **split skill** (index `SKILL.md` +
`automations.md` / `agents.md` / `applications.md` / `platform.md`),
canonical copy ships in this bundle at `skills/unifyapps/` (sibling of
this folder). How to copy that split into Cursor/Claude, how to add a
module, and a per-tool description:
[../unifyapps-skill-split.md](../unifyapps-skill-split.md). When you add a
tool here, add a row there **and** a gotcha in the matching module — that
is what an agent reads before using this MCP.

## What's here (~60 tools, all in `server.py`)

### Automations
| Tool | Endpoint | Notes |
|------|----------|-------|
| `list_automations` | `POST /api/lookup` | |
| `create_automation` | `POST /api/workflow-definition` | Optional `project_id` / `tags`; relocates via update if create ignores them |
| `get_automation` | `GET /api/workflow-definition/{id}` | Returns `version` — needed for saves |
| `validate_automation` | `POST /api/workflow-definition/validate` | `[]` = clean |
| `save_automation` | `POST /api/workflow-definition/saveAndReturnViolations` | Optimistic concurrency on `version`. Does **not** send `projectId`/`tags` |
| `update_automation_meta` | `POST /api/workflow-definition/update/{id}` | HAR 2026-09-08: move `project_id` and/or set `tags` (full definition + version) |
| `delete_automation` | `POST /api/workflow-definition/delete/{id}` | HAR 2026-09-08: irreversible, confirm first |
| `edit_and_save` | fetch → mutate → save | Helper; handles version for you |
| `deploy_automation` | `POST /api/workflow-definition/{id}/deploy` | Publish. Save first. |
| `open_editing_session` | `POST /api/collaborators/connect` | Collaborative editing lock |
| `run_automation` | `POST /api/workflow/execute/node` | **Confirmed broken/mislabeled** — despite the docstring, it does not execute the target automation. Live-tested: it returned a `{score, totalChecks, passedChecks, success}`-shaped result, which looks like some kind of automation quality-check/linter run against the hardcoded wrapper (`694bceba315ca84a35e775e4`), not the automation's actual logic. Don't rely on it to execute anything; use `initiate_test` (mock) or a real deployed HTTP/callable trigger instead. Needs a fix or removal. |

### Building blocks / lookup
| Tool | Endpoint |
|------|----------|
| `get_node_catalog` | `GET /api/workflow-builder/nodes` — one row per app; pass `filter_name` |
| `list_app_actions` | `GET /api/workflow-builder/node/{app}/resources?resourceType=ACTION` — HAR 2026-09-08 (S3: `amazon_s3`; includes `description`/`tags`) |
| `get_node_schema` | `GET /api/workflow-builder/node/{app}/resource/{resource}` — input/output + `SCHEMA_AND_LAYOUT` |
| `lookup` | `POST /api/lookup` — raw pass-through to the generic query engine |
| `whoami` | `GET /api/user-context` — health check; `auth_failed` = refresh the cookie |
| `list_projects` | `POST /api/lookup` |

### AI Agents, Topics & Tools
| Tool | Endpoint |
|------|----------|
| `get_agent` | `GET /api/entity/ai_agent/{id}` (or `deployed/ai_agent/{id}`) |
| `get_topic` | `GET /api/entity/e_topic_ai_agent/{id}` |
| `save_agent_instructions` | `POST /api/entity/update` |
| `deploy_agent` | via `callables_call_automation` — **production**, confirm first |
| `list_tools` / `list_task_tools` | `POST /api/aggregation` over `e_action_ai_agent` |
| `get_task_tool` | `GET /api/entity/e_action_ai_agent/{id}` |
| `add_automation_as_tool` | `POST /api/entity/e_action_ai_agent/saveBulkEntities` — wraps an automation as a callable tool, task-scoped or `"GLOBAL"` |
| `remove_task_tool` | bulk-delete, falls back to REST `DELETE` — **unconfirmed** |
| `save_task_instructions` | via `callables_call_automation` — **replaces** the task's `toolIds`, always pass the full current list |
| `save_entity` | `POST /api/entity/{type}/saveBulkEntities` — generic; prefer `save_task_instructions` for topics |

### Governance (when a tool is offered to the agent)
| Tool | Endpoint |
|------|----------|
| `get_tool_governance` | `GET /api/entity/e_action_ai_agent/{id}` |
| `set_tool_governance` | read-before-write → `POST /api/entity/update` |
| `build_governance_filter` | local helper, no API call |

### Objects / Tables
| Tool | Endpoint |
|------|----------|
| `create_object` | `POST /api/entity-type` | **`project_id` required** (no default 20) |
| `update_object_schema` | `POST /api/entity-type/update` |
| `delete_object` | `POST /api/entity-type/delete/{id}` |
| `query_object_records` | `POST /api/entity/{objectId}` |
| `generate_json_schema` | `POST /api/utility/json/generateJsonSchema` — pass `http_node=True` for HTTP `bodySchema`/`responseSchema` (HAR 2026-09-08) |

**Writing a record is confirmed possible, but not as an MCP tool** — it's an
ACTION node inside an automation graph (`storage_by_unifyapps_create_record`,
field name `record`, needs a real `resourceVersion`). See `platform.md`
(Objects) in the split skill for the confirmed shape. `update_object_schema`'s actual accepted body
shape is still unclear — a `properties` key sent to it did not show up in
`columnCounts` on read-back; treat the schema side as unconfirmed until
verified against a real object with columns.

### Runs, debugging & testing
| Tool | Endpoint |
|------|----------|
| `list_runs` | `POST /api/aggregation` — time-windowed, default 7 days |
| `get_run_node_executions` | `POST /api/workflow-runs/node-executions` | Status/timing per node, not the error text |
| `get_run_node_error` | `POST /api/lookup` `WORKFLOW_VARIABLE` | HAR 2026-09-08: `payload.message` (e.g. CollectSlotTerminated) |
| `get_executed_definition` | `POST /api/workflow-definition/executedWorkflowDefinition` |
| `initiate_test` | `POST /api/test-workflow/initiate-test/{id}` — async MOCK run, poll for result |

### Conversation observability (chain-of-thought / traceability)
| Tool | Endpoint |
|------|----------|
| `list_conversations` | via `callables_call_automation` (tenant-specific automation id, env-overridable) |
| `get_conversation_messages` | same pattern — `case_id` doubles as `sessionId` |
| `get_trace_timeline` | same pattern — the CoT step skeleton for one message's `traceId` |
| `get_trace_node_io` | same pattern — actual input/output of one trace step |
| `find_user_by_contact` | `POST /api/lookup/single-key` |

### Knowledge (documents `referFromKnowledge` retrieves)
| Tool | Endpoint |
|------|----------|
| `list_knowledge` | `POST /api/aggregation` filtered by `accessibleTo` |
| `get_knowledge` | `GET /api/entity/knowledge/{id}` |
| `delete_knowledge` | `POST /api/entity/knowledge/delete/{id}` — production-visible |
| `set_knowledge_enabled` | `POST /api/entity/knowledge/saveBulkEntities` |
| `register_knowledge_from_source` | same — registers a doc from an **already-uploaded** file; the S3 multipart upload itself isn't automated |

### Templates
| Tool | Endpoint |
|------|----------|
| `list_templates` / `get_template` | `POST /api/aggregation` / `GET /api/entity/e_template/{id}` |
| `save_template` | `POST /api/entity/update` |

### Changesets — promoting assets UAT → PROD
| Tool | Endpoint |
|------|----------|
| `list_changesets` | `POST /api/aggregation` |
| `list_changeset_asset_classes` | `GET /api/changeset/metadata` |
| `create_changeset` | `POST /api/changeset` |
| `add_changeset_assets` | `POST /api/changeset` — call once per asset class |
| `get_changeset` | `GET /api/changeset/{id}` |
| `resolve_changeset_dependencies` | `POST /api/changeset/dependencies-bulk` — run before export |
| `export_changeset` | via `callables_call_automation` — async; the password-zip download and PROD import are still manual UI steps |

### Applications — the app/page builder (separate from agents/automations)
Yes, UnifyApps low-code apps are covered too — an app shell (`e_interface`) with
pages (`e_component`), each page a nested `blocks` tree:

| Tool | Endpoint |
|------|----------|
| `list_applications` / `get_application` | `POST /api/aggregation` / `GET /api/entity/e_interface/{id}` |
| `list_components` / `get_component` | `POST /api/aggregation` / `GET /api/entity/e_component/{id}` |
| `create_application` | `hierarchical_entity(..., CREATED)` — minimal app shell |
| `create_page` | `hierarchical_entity(..., CREATED)` — minimal page; real pages need a rich `blocks` tree |
| `edit_page_blocks` | reads via `get_component`, saves via `hierarchical_entity(..., UPDATED)` — replaces the page's visual layout |
| `hierarchical_entity` | `POST /api/entity/create-update-or-delete/hierarchical` — the low-level primitive; `create_application`/`create_page` wrap the common cases |
| `deploy_application` | `POST /api/entity/e_interface/{id}/deploy` — production |

The `componentType` vocabulary and style-token system are large and not
guessable from this file alone — always `get_component` on an existing page
and mirror its structure before hand-building a `blocks` tree.

## The edit → deploy cycle (important)
Saving uses **optimistic concurrency**: the save body must include the current
`version` (from `get_automation`); the server bumps it on success. Saving does
**not** deploy — call `deploy_automation` afterward to publish. Recommended flow:

```
d = get_automation(id)          # returns nodes, edges, settings, version
# ...apply your edits to d...
validate_automation(d)          # optional; [] means clean
edit_and_save(id, {"name": "..."})   # or save_automation(...) directly
deploy_automation(id)           # publish
```

The `save_automation` body top-level keys are:
`id, name, version, settings, schemaReferences, standard, nodes, edges`.
Node config (an app+action tool) lives inside each node's `context`
(`appName`, `resourceName`, `resourceVersion`) and `inputs` — visible in a
captured save body, so you can build tool nodes by mirroring that structure.
The same read → mutate → save (→ deploy) discipline applies to agents,
topics/tasks, templates, knowledge, and applications — see the per-section
notes above for which endpoint each uses.

## Setup

```bash
pip install -r requirements.txt
```

Set env vars (the cookie is the important one):

```bash
export UNIFYAPPS_BASE_URL="https://unifyapps.uat.belcorp.biz"
export UNIFYAPPS_PROJECT_ID="0"
export UNIFYAPPS_TIMEZONE="America/Lima"
export UNIFYAPPS_COOKIE="<paste full cookie header from a logged-in request>"
```

A handful of internal automation ids (topic save, agent deploy, changeset
export, conversation observability) are also env-overridable
(`UNIFYAPPS_SAVE_TOPIC_AUTOMATION_ID`, `UNIFYAPPS_DEPLOY_AGENT_AUTOMATION_ID`,
`UNIFYAPPS_EXPORT_CHANGESET_AUTOMATION_ID`, `UNIFYAPPS_OBS_*_ID`) in case they
differ on another tenant — defaults are the ones confirmed on Belcorp UAT.

### Hosted MCP servers (UI `/p/0/mcp-servers`) — HAR 2026-12-14; list/get/add tool/delete tool tested live in UAT

MCP servers that UnifyApps *hosts* for other clients (not this MCP). Each one
auto-creates an API collection with `POST {BASE}/api-endpoint/<name>/mcp/streamableHTTP`.
Create/update request bodies were not in the HAR; shapes are inferred from responses.

| Tool | Endpoint | Notes |
|------|----------|-------|
| `list_mcp_servers` / `get_mcp_server` | `POST /api/aggregation`, `GET /api/entity/e_mcp_server/{id}` | `get` adds `mcpUrl` |
| `create_mcp_server` | `POST /api/entity` (`e_mcp_server`) | Created `enabled=false` |
| `update_mcp_server` | `POST /api/entity/update` | `list_changed` confirmed; `enabled` unconfirmed |
| `add_mcp_http_tool` | `POST /api/entity` (`e_mcp_server_tool`) | Node `custom_http_endpoint_execute`, no Connection; headers saved in clear text |
| `list_mcp_server_tools` / `get_mcp_server_tool` / `update_mcp_server_tool` | aggregation / GET / update | |
| `delete_mcp_server_tool` | `hierarchical` + `DELETED` | Confirmed live (bulk/REST delete give 405) |
| `create_prompt` / `add_prompt_to_mcp_server` / `list_mcp_server_prompts` | `e_prompt` + `e_mcp_server_prompt/saveBulkEntities` | Link is confirmed |

### Getting the cookie
DevTools → Network → click any `/api/...` request → Request Headers → copy the
entire `cookie:` value. It's a **browser session cookie**, so it expires; when
tools start returning `auth_failed`, refresh it. **You must be on the VPN** for
the host to resolve — the MCP server runs on your machine, inside your network.

### Register with Claude Desktop / Code
Register **one server per environment** — each has its own base URL and its own
session cookie (a UAT cookie is not valid on PROD). Tools then show up as
`mcp__unifyapps-uat__*` / `mcp__unifyapps-prod__*`.
```json
{
  "mcpServers": {
    "unifyapps-uat": {
      "command": "python3",
      "args": ["/absolute/path/to/unifyapps-mcp/server.py"],
      "env": {
        "UNIFYAPPS_COOKIE": "… (UAT)",
        "UNIFYAPPS_BASE_URL": "https://unifyapps.uat.belcorp.biz",
        "UNIFYAPPS_PROJECT_ID": "0"
      }
    },
    "unifyapps-prod": {
      "command": "python3",
      "args": ["/absolute/path/to/unifyapps-mcp/server.py"],
      "env": {
        "UNIFYAPPS_COOKIE": "… (PROD)",
        "UNIFYAPPS_BASE_URL": "https://unifyapps.prod.belcorp.biz",
        "UNIFYAPPS_PROJECT_ID": "0"
      }
    }
  }
}
```
To change a URL or refresh an expired cookie, re-register only that server
(`claude mcp remove <name> -s user` then `claude mcp add …`) and restart the
session. Ids (agents, tasks, automations) are not guaranteed to match across
environments, and every PROD write should be confirmed first.

## Auth model note
The captured requests carried **no `Authorization` header** — auth is the
session cookie alone, plus three custom headers the server generates per call:
`x-ua-timestamp`, `x-ua-timezone`, `x-ua-trace-id`. If a future capture shows a
bearer token or CSRF token, add it in `_headers()`.

## What's still unconfirmed / rough
See the split skill modules (`automations.md` / `agents.md` /
`applications.md` / `platform.md`) for unconfirmed edges — kept there
instead of duplicated here so the docs don't drift. Short version:
`remove_task_tool`, creating a brand-new Task/agent/template from scratch,
reading a failed node's full error text, downloading a changeset zip, and
uploading a *new* knowledge file are all either unconfirmed or only
partially automated.

Tip for capturing something new: DevTools → Network → filter **Fetch/XHR** →
check **Preserve log** → one action at a time. Sanitize the `cookie` value
before sharing (replace with `REDACTED`, keep the header name).

## Fragility / etiquette
- Internal API, no contract → expect breakage on UnifyApps updates. Keep the
  HTTP layer (`_request`) isolated so repairs are quick.
- This is a corporate UAT SaaS. Reverse-engineering the internal API may touch
  the UnifyApps contract's terms — worth a heads-up to your platform lead and a
  check on whether an official API is available before relying on this.
- Several sections (deploy_agent, deploy_automation, changesets, governance,
  knowledge deletes, application deploys) are **production-visible actions**.
  Confirm with the user before calling them — see the split skill index
  (`SKILL.md`) for which ones.

### Browser login (`login` tool)

`_at` is HttpOnly + host-only and lasts ~24h, so it cannot be captured by a web
page or an OAuth-style redirect (probe 2026-12-14: UnifyApps returns to an allowed
`returnTo` such as localhost, but with no params and no cookies; other hosts get 401).
`login` opens Edge/Chrome with a dedicated profile (`~/.unifyapps-mcp/profile-<host>`)
and remote debugging, the user signs in via SSO, and the cookie is read over CDP.
It is saved to `~/.unifyapps-mcp/session-<host>.json` (wins over `UNIFYAPPS_COOKIE`
while valid) and is never returned to the model. On a 401 the server retries once
with a headless run of the same profile (disable with `UNIFYAPPS_AUTO_REFRESH=0`).
Env: `UNIFYAPPS_BROWSER`, `UNIFYAPPS_STATE_DIR`. No extra dependency (`websockets`).

### Server mode (hosted) — login from the user's machine

`UNIFYAPPS_TRANSPORT=streamable-http UNIFYAPPS_HOST=0.0.0.0 UNIFYAPPS_PORT=8000
UNIFYAPPS_PUBLIC_URL=https://<server> python server.py` (MCP endpoint: `/mcp`).
The server cannot open a browser for the user, so `login` returns `script` + `run` +
`steps` and a one-time token (10 min). The agent writes the PowerShell script on the
user's machine (nothing to install: PowerShell + Edge/Chrome), runs it, the user signs
in with SSO, and the script POSTs the cookie to `POST /session` (`Authorization:
Bearer <token>`, token single-use, cookie re-validated against UnifyApps). Then
`login_status` confirms. Tested end to end locally 2026-12-14. Gotchas: PowerShell 5.1
drops a `Cookie` header passed via `-Headers` (use `-WebSession`); a second Edge
launched on the same profile joins the running instance and loses the debug port.
Not done yet: auth on `/mcp` itself (Entra OAuth), TLS, cookie at rest is a plain JSON
file (chmod/disk encryption), one shared session for all callers.
