---
name: unifyapps
description: Domain knowledge for the UnifyApps MCP (internal API). Session/VPN, versioned saves, and where to read automations, agents, applications, or platform modules. Use when working with UnifyApps, ISA mechanics (not ISA prompt content), automations, HTTP nodes, IF_ELSE, code nodes, runs, agents, tasks, topics, tools, governance, knowledge, conversation traces, applications, pages, layouts, data sources, objects, templates, or changesets.
---

# UnifyApps

Drive UnifyApps via the UnifyApps MCP (internal API, no public contract).
Needs corporate VPN and a valid `_at` session cookie.

## Environments (UAT vs PROD)

The MCP is registered **once per environment**, each with its own base URL and
its own session cookie (a UAT cookie does not work on PROD):

| MCP name | Tools are named | Base URL |
|---|---|---|
| `unifyapps-uat` | `mcp__unifyapps-uat__*` | `https://unifyapps.uat.belcorp.biz` |
| `unifyapps-prod` | `mcp__unifyapps-prod__*` | `https://unifyapps.prod.belcorp.biz` |

- **Always say which environment you are acting on** before the first call, and
  use the matching server's tools. If the user does not say, ask — do not
  default to PROD.
- **Ids are not portable.** Agent, task, tool, and automation ids can differ
  between UAT and PROD. Never reuse an id from one environment in the other;
  re-resolve it there.
- **PROD writes need explicit confirmation** every time (`save_*`, `deploy_*`,
  `delete_*`, `set_*`, `add_*`, `remove_*`). Reads are safe in both.
- Older docs and traces may mention a single `unifyapps` / `mcp__unifyapps__*`
  server; that is the pre-split name. Read it as the matching environment above.
- Changing URL or cookie = re-register that server (`claude mcp remove` +
  `claude mcp add`, see the root `README.md` §4) and restart the session.

This `SKILL.md` is the **index**. Read **one module** for the work at hand — do
not load all four unless the task actually spans them (e.g. an app button that
calls an automation registered as an agent tool).

| Work | Read |
|---|---|
| Automation graphs, nodes, HTTP, IF_ELSE, code nodes, runs, tests, deploy workflow | [automations.md](automations.md) |
| Agents, Tasks/topics, Tools, governance, knowledge, conversation traces | [agents.md](agents.md) |
| Apps, pages, layouts/blocks, nav, data sources, UI events, deploy app | [applications.md](applications.md) |
| Objects/tables, templates, changesets UAT→PROD, entity encoding | [platform.md](platform.md) |
| ISA **prompts / routing / task content** | **isa-agent** skill (not this one) |

## Before anything else

1. **Check the session** — `whoami` on the environment you will use (it reports
   `environment`). If `auth_failed`, tell the user to refresh `UNIFYAPPS_COOKIE`
   for that environment from DevTools; do not keep retrying.
2. **VPN must be up.** Connection errors usually mean the VPN dropped, not a bug.

## Cross-cutting rules (always)

1. **Read before write.** Entities carry `version`. `get_*` → mutate → `save_*`.
   Never build a save payload from memory. Automations: `get_automation` then
   `save_automation` / `edit_and_save`. Agents: `get_agent` then
   `save_agent_instructions`.
2. **Saving ≠ deploying.** `save_automation` / `save_agent_instructions` /
   `edit_page_blocks` do not publish. Deploy is production-visible — **confirm
   with the user** first (`deploy_automation`, `deploy_agent`,
   `deploy_application`).
3. **ISA writes are production.** Confirm before `save_agent_instructions`,
   `save_task_instructions`, `add_automation_as_tool`, `remove_task_tool`,
   `deploy_*`, `set_tool_governance`. Prefer a test agent/topic. Reads are safe.
4. **Don't guess shapes.** Copy a working `get_automation` / `get_component` /
   `get_node_schema`. If a capability isn't in the MCP, say it needs a HAR
   capture. Report the actual server message on failure — don't retry blindly.
5. **`save_task_instructions` replaces tools.** Always
   `list_task_tools(topic_id)` first and pass the full `tool_ids` list, unless
   the user explicitly wants to replace the list. Details: [agents.md](agents.md).

## Mental model (short)

```
ai_agent
├── system instructions
├── Tasks (e_topic_ai_agent) → task-scoped Tools (topicId = task id)
└── global Tools (topicId = "GLOBAL")
```

## When to read a second module

Default: read **one** module from the table above.

Read a **second** module only in these cases (the pieces live in different files):

| If the user wants… | First | Also |
|---|---|---|
| An automation that ISA (or another agent) can call as a tool | [automations.md](automations.md) for the graph | [agents.md](agents.md) to register it with `add_automation_as_tool` after deploy |
| A page button / form that runs an automation | [applications.md](applications.md) for the Data Source + click wiring | [automations.md](automations.md) for the workflow being called |
| Why ISA answered something in a **chat** | [agents.md](agents.md) conversation traces | Not `list_runs` — that is automation execution, a different trail |

A button never calls an automation by itself. The page has a Data Source that wraps `callables_call_automation`. An automation is never visible to an agent until it is registered as a tool.

## Raw API shapes confirmed from the UI (2026-11-17, Belcorp prod)

The MCP `list_runs` and a guessed `lookup` payload both failed with HTTP 500 (`list_runs` fixed in `unifyapps-mcp/server.py` on 2026-11-17; restart the MCP to pick it up).
These are the shapes the web UI itself sends (captured by hooking fetch on
`https://unifyapps.prod.belcorp.biz`). Use them via `lookup` (raw pass-through)
or, when the MCP cannot express them, from the browser with the user's session.

**Why `list_runs` 500s:** it projects `FAILED_NODES`, which this tenant rejects
(`Invalid Projection : FAILED_NODES`, ReportingService). The UI never asks for
it. `FAILURE_COUNT` is valid. Fix: drop `FAILED_NODES`, use `FAILURE_COUNT`.

**Runs of one automation** — `POST /api/aggregation`
```json
{"entityType":"WORKFLOW_EXECUTION","group":"PLATFORM","includeTotalHits":true,
 "filter":{"op":"AND","values":[{"op":"AND","values":[
   {"op":"IN","field":"WORKFLOW_ID","values":["<automationId>"]},
   {"op":"IN","field":"CONCURRENT_EXECUTION","values":[false]}]}]},
 "additional":{"workflowId":"<automationId>"},
 "timeFilter":{"since":<ms>,"until":<ms>},
 "sorts":[{"field":"START_TIME","order":"DESC"}],
 "projections":[{"name":"ID"},{"name":"STATUS"},{"name":"START_TIME"}],
 "page":{"limit":200,"offset":0}}
```
Rows come back as `objects[].columns.<FIELD>`. Valid fields:
`POST /api/aggregation/metadata` with `{"group":"PLATFORM","entityType":"WORKFLOW_EXECUTION","additionalParams":{"workflowId":"<id>"}}`
(63 fields, incl. `ID, STATUS, START_TIME, END_TIME, EXECUTION_TIME, WORKFLOW_ID,
DEPLOYED_WORKFLOW_ID, PARENT_EXECUTION_INSTANCE_ID, ROOT_EXECUTION_INSTANCE_ID,
IS_CHILD_EXECUTION_INSTANCE, FAILURE_COUNT, CASE_ID`). `limit` 200 works.

**Lookup by id (any asset)** — `POST /api/lookup`
`{"type":"ByKeys","keys":["<id>"],"lookupType":"WORKFLOW_DEFINITION"}` →
`response.objects[<id>]` is the full definition (nodes, edges, name). Batches of
10 keys work. `{"type":"Query",...}` is NOT valid (500). `lookupType:"USER"` works
the same way.

**List all automations** — `POST /api/aggregation` with `entityType:"WorkflowDefinition"`,
`group:"STANDARD"`, filter `(standard EQUAL false OR standard MISSING) AND d EQUAL false`,
projections `id,name,deployed,trigger,pId,tags,cTm,mTm`, sorts `cTm DESC`,
paged by 200. Belcorp prod had 917.

**Who calls automation X (reverse dependencies).** The UI Dependencies tab
calls `POST /api/asset-dependency/dependencies` with
`{"assetClass":"WORKFLOW_DEFINITION","assetId":"<id>","assetVersion":"<n>"}`
and it returned HTTP 500 server-side for the asset tested, so do not rely on it.
Reliable method, two independent ways:
1. Static: list all definitions (above), `ByKeys` them in batches of 10, and keep
   those whose `nodes[].inputs` contain X's id (`CALL_WORKFLOW` /
   `callables_call_automation`, `inputs.automationId`). ~3 minutes for 917.
2. Runtime: query X's runs with `PARENT_EXECUTION_INSTANCE_ID`, then query
   `WORKFLOW_EXECUTION` filtered by `ID IN [parents]` projecting `WORKFLOW_ID`.
Static misses agent tools and app data sources; runtime only sees callers that ran
in the window.

Session note: the browser calls need no cookie handling (same-origin fetch from
an open UnifyApps tab). Do not print URLs with query strings or response bodies
through the browser JS tool; the tool blocks them.

## Reporting style

Be concrete about confirmed vs guessed. Show the actual server message on
write failure. Don't invent endpoint shapes.
