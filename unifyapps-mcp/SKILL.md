---
name: unifyapps
description: Domain knowledge for working with the UnifyApps platform through the unifyapps MCP server — the agent/task/tool hierarchy, automations, custom HTTP endpoint nodes (bodySchema, START output paths), conditionals/branching (IF_ELSE), runs/debugging, conversation observability, knowledge documents (referFromKnowledge), applications (app/page/layout builder), templates, external HTTP-API triggers, changesets (UAT->PROD promotion), governance, objects/tables (including writing records), and code-node output conventions. Use whenever the user asks to inspect, create, edit, test, debug, trace, deploy, promote, or restrict anything in UnifyApps: AI agents (like ISA), agent system instructions, Tasks (topics), Tools, automations, HTTP Request nodes, conditionals/if-else branches, runs, conversations/traces, knowledge, applications/pages/layouts, changesets, governance, or custom objects/tables. Also use when the user mentions UnifyApps, ISA, topics, task tools, custom_http_endpoint, HTTP body/payload, if/else, conditions, branches, conversation traces, knowledge, applications, pages, layouts, changesets, governance, or the CDR/reclamos agent.
---

# UnifyApps

Knowledge for driving UnifyApps via the `unifyapps` MCP server. The MCP talks to
UnifyApps' **internal API** (reverse-engineered, no public contract). Requires an
active corporate VPN and a valid session cookie.

## Before anything else

1. **Check the session** — run `whoami`. If it returns `auth_failed`, the `_at`
   session cookie expired. Tell the user to refresh `UNIFYAPPS_COOKIE` from
   DevTools; do not keep retrying.
2. **VPN must be up.** Connection errors usually mean the VPN dropped, not a bug.

## The hierarchy (this is the core mental model)

```
ai_agent                      e.g. "ISA" (id: e_675d12a3...)
├── system instructions       properties.instructions (+ properties.goal)
├── Tasks  (e_topic_ai_agent)
│    ├── task instructions
│    └── task-scoped Tools    topicId = <the task's topic id>
└── global Tools              topicId = "GLOBAL"   (the "Tools" tab)
```

**Tasks vs Tools — the distinction users care about:**
- A **Task** is a bigger, possibly multi-step process. It groups Tools, which may
  run sequentially or just be clustered by theme (e.g. "user management").
- A **Tool** is a single callable action. It can live *inside a Task*, or
  *standalone* in the agent's Tools tab.

**The mechanical truth:** task-scoped Tools and global Tools are the **same entity
type** (`e_action_ai_agent`). The only difference is `properties.topicId`:

| Scope | `topicId` | Also needs |
|---|---|---|
| Inside a Task | the topic's id | — |
| Standalone (Tools tab) | the literal string `"GLOBAL"` | `aiAgentId` |

**Automations become Tools.** An automation is not callable by the agent on its
own — it becomes callable by being registered as an `e_action_ai_agent` that
wraps `callables_call_automation` pointing at the `automationId`. That
registration is what `add_automation_as_tool` does, at either scope.

## Critical gotchas

### 1. Saving task instructions can silently delete the task's tools
`save_task_instructions` sends a `toolIds` list, and that list **replaces** the
task's tools. If you pass an empty/partial list, you drop tools.

**Always do this:**
```
existing = list_task_tools(topic_id)        # or list_tools(agent_id, topic_id)
save_task_instructions(..., tool_ids=[t["id"] for t in existing["tools"]])
```
Never call `save_task_instructions` without first reading the current tools,
unless the user has explicitly said they want to replace the tool list.

### 2. Optimistic concurrency — always read before you write
Automations, agents, and entities carry a `version`. Saves must send the
**current** version or they're rejected. Never construct a save payload from
memory; always `get_*` first, mutate, then save.

- Automations: `get_automation` → mutate → `save_automation` (or `edit_and_save`,
  which handles version for you).
- Agent: `get_agent` → mutate `properties.instructions` → `save_agent_instructions`.

### 3. Saving ≠ deploying
`save_automation` does **not** publish. Call `deploy_automation` afterward.
Likewise, editing an agent (`save_agent_instructions`) does not publish it —
call `deploy_agent` afterward. Deploying (automation or agent) is a
production-visible action; ask the user before doing it.

Agent deploy is separate from automation deploy: `deploy_agent(agent_id)` calls
an internal deploy-agent automation, distinct from `deploy_automation(id)`.

### 4. ISA is a production agent
The ISA agent serves thousands of daily interactions across 16 markets.
`save_agent_instructions`, `save_task_instructions`, `add_automation_as_tool`,
`remove_task_tool`, `deploy_automation`, `deploy_agent`, and `set_tool_governance`
are **write operations with real consequences**.

**Confirm with the user before any write to a production agent.** Prefer a test
agent/topic. Reads (`get_*`, `list_*`, `whoami`) are always safe.

### 5. Entity responses are base64-encoded
`/api/entity/...` GETs return base64 JSON. The MCP decodes this transparently —
no action needed, but don't be surprised by it if debugging raw responses.

### 6. Unify-side validation can reject a correct call
Some saves fail with server-side validation errors (e.g. `defaultTools invalid`).
That's a UnifyApps platform rule, not an MCP bug. Report the message; don't
retry blindly or "fix" the payload by guessing.

### 6b. Nested Call automation nodes need `CALL_WORKFLOW`
`callables_call_automation` nodes must use `"type": "CALL_WORKFLOW"` and a real
`context.resourceVersion` (copy from a working caller). `"type": "ACTION"` still
renders as “Call automation” in the UI but fails at runtime. See
**Calling another automation** below.

### 7. Custom HTTP nodes — `bodySchema` + correct START output paths (confirmed)

When building automations that call an external API via
`custom_http_endpoint` / `custom_http_endpoint_execute`, two separate mistakes
both look like "the HTTP node has no payload" or "the backend receives an empty
body":

#### A) POST JSON body needs **both** `body` and `bodySchema`

| Field | Role |
|---|---|
| `headersList` | Array of `{key, value}` — **this is why headers show in the UI** |
| `queryParamsList` | Array of `{key, value}` — for GET query strings (not POST JSON body) |
| `body` | Object mapping field names → values or `{{ expressions }}` sent as JSON |
| `bodySchema` | JSON Schema of those fields — **the UI renders payload fields from this** |

Putting only a raw `body` object in the saved JSON is not enough: without
`bodySchema`, the builder shows headers but **no body/query fields**, even though
the API JSON contains a `body` key. Always mirror a working POST node from the
tenant (e.g. `get_automation` on an existing Belcorp flow) — both `body` and
`bodySchema` with matching property names.

Minimal POST shape:
```json
{
  "httpMethod": "POST",
  "requestContentType": "application/json",
  "body": {
    "documento": "{{ _START1.outputs.documento }}",
    "paisIso": "{{ _START1.outputs.paisIso }}"
  },
  "bodySchema": {
    "type": "object",
    "additionalProperties": false,
    "properties": {
      "documento": { "type": "string", "title": "Documento" },
      "paisIso": { "type": "string", "title": "Pais Iso" }
    }
  },
  "headersList": [
    { "key": "Authorization", "value": "Bearer …" },
    { "key": "Content-Type", "value": "application/json" }
  ],
  "authType": "CUSTOM"
}
```

#### B) Don't confuse START **schema** (`inputs.setup`) with **runtime outputs**

For `callables_from_automation` (Trigger via automation — what agent tools use),
the START node declares callable parameters under `inputs.setup` (JSON Schema).
That `setup` key is the **parameter contract**, not the runtime output path.

Downstream expressions must read **flat** outputs:

| Context | Correct expression | Wrong (resolves empty) |
|---|---|---|
| HTTP body field from callable START `_START1` | `{{ _START1.outputs.documento }}` | `{{ _START1.outputs.setup.documento }}` |
| Same for any setup param `foo` | `{{ _START1.outputs.foo }}` | `{{ _START1.outputs.setup.foo }}` |

**Confirmed fix** — QA Driver \| startConversation v4 (`6a87b2c135ce54061f5abec4`):
```json
"body": {
  "aiAgentId": "{{ _START1.outputs.aiAgentId }}",
  "documento": "{{ _START1.outputs.documento }}",
  "paisIso": "{{ _START1.outputs.paisIso }}"
}
```

Do **not** infer `.setup.` in expressions just because the START node has
`inputs.setup` or because the Test tab payload is nested (see below).

#### C) Three different "shapes" — don't mix them

| Trigger | START `context.resourceName` | Test tab / caller payload | Downstream expression path |
|---|---|---|---|
| Agent tool / internal callable | `callables_from_automation` | `{ "setup": { "documento": "…", "paisIso": "CO" } }` | `{{ <startId>.outputs.<param> }}` — **flat, no `.setup.`** |
| External synchronous API | `callables_from_api` | Request JSON body per declared schema | `{{ <startId>.outputs.body.<field> }}` |
| Nested automation call | (parent passes `parameters`) | Varies | Read from `get_automation` on a working flow — don't guess |

The Test tab nests input under `setup`, but **that nesting is only for the test
input object**, not for `{{ … }}` references inside the graph.

#### D) Checklist before save/deploy

1. `get_automation` on a known-good HTTP POST in the same tenant; copy
   `body` + `bodySchema` + `headersList` structure.
2. START: `callables_from_automation` + `inputs.setup` = JSON Schema of tool params.
3. HTTP: map each `body` field to `{{ <startNodeId>.outputs.<paramName> }}`.
4. After UI edits, `get_automation` again and verify expressions — the UI writes
   the canonical paths.
5. Smoke via Test tab with `{ "setup": { … } }`, then confirm the HTTP node I/O
   in the run is non-empty.

#### E) Dynamic `baseUrl` (ephemeral tunnels / Cloudflare)

Do **not** hardcode `https://….trycloudflare.com` in the HTTP node when the URL
changes often. Add a START setup param (e.g. `cloudflareUrl`) and bind:

```json
"baseUrl": "{{ _START1.outputs.cloudflareUrl }}"
```

Caller / Test tab must pass it under `setup` (flat expression, nested test payload):

```json
{ "setup": { "documento": "…", "paisIso": "CO", "cloudflareUrl": "https://….trycloudflare.com" } }
```

Confirmed on QA Driver tools: `startConversation`, `sendMessage`, `closeConversation`.

## Common workflows

**Inspect an agent**
```
get_agent(agent_id)                      # instructions, goal, config
list_tools(agent_id)                     # global Tools tab (topicId=GLOBAL)
list_tools(agent_id, topic_id=<topic>)   # a Task's tools
get_topic(topic_id)                      # a Task's instructions
```

**Make an automation callable by the agent**
```
create_automation(...) → save_automation(...) → deploy_automation(id)
add_automation_as_tool(topic_id=<task> | "GLOBAL", automation_id=..., name=...,
                       agent_id=... if GLOBAL)
```

**Edit a Task's instructions safely**
```
existing = list_task_tools(topic_id)
current  = get_topic(topic_id)
save_task_instructions(topic_id, agent_id, name, instructions,
                       tool_ids=[t["id"] for t in existing["tools"]])
```

**Edit and publish agent-level instructions**
```
a = get_agent(agent_id)
a["properties"]["instructions"] = "...new system prompt..."
save_agent_instructions(a)       # confirmed: POST /api/entity/update
deploy_agent(agent_id)           # confirmed: publishes the agent (production!)
```

**Templates** (reusable message/content templates)
```
list_templates()                 # name, id, channel
get_template(template_id)        # properties: name, channel, type, content, inputSchema
save_template(template_entity)   # full entity + version
```

**Objects / tables**
```
create_object(...) → generate_json_schema(sample) → update_object_schema(...)
query_object_records(object_id)   |   delete_object(object_id)
```
Note: objects were seen under `projectId: 20`, while agents/automations sit under
project `0`. If a create lands in the wrong place, that's why.

**Writing a record from inside an automation (confirmed).** There is no MCP tool
for this — it's an ACTION node you build into an automation graph, not a
standalone call. Confirmed shape (from a real production node):
```json
{
  "context": {
    "appName": "storage_by_unifyapps",
    "resourceName": "storage_by_unifyapps_create_record",
    "resourceVersion": 2968,
    "type": "APPLICATION"
  },
  "title": "Create record",
  "type": "ACTION",
  "inputs": {
    "object_type": "<object id>",
    "record": { "field1": "{{ ... }}", "field2": "{{ ... }}" },
    "useRawPayload": false,
    "writeThroughSessionVariables": false,
    "skipIfBlank": false,
    "useUuid": false,
    "batching": false
  }
}
```
The field for the row data is **`record`**, not `properties`. `resourceVersion`
is required, same as `CALL_WORKFLOW` nodes — copy it from a working node via
`get_automation`, don't omit it.

**`validate_automation` does NOT verify that `resourceName` exists.** A node
with a made-up `resourceName` (e.g. `storage_by_unifyapps_insert_records`,
which doesn't exist — the real one is `_create_record`) can come back with zero
violations. Validation only checks structural/schema shape, not that the
app+action combo is real. A clean `validate_automation` result is *not*
evidence a `resourceName` is correct — the only reliable way is to mirror a
`get_automation` on a real node using that action, or a real (non-mock)
execution.

## Calling another automation (`callables_call_automation`)

When one automation invokes another (the builder node titled **Call automation**),
the child is almost always a START of type `callables_from_automation`. The
**caller** node must be shaped like a real nested workflow call — not a generic
ACTION. Confirmed from `testCallingIsa` and the fixed **QA Driver | Conversation
API** (`6a8dab06e7fa9a5a8f125ee8`).

### Node shape (required)

```json
{
  "id": "n_cm",
  "type": "CALL_WORKFLOW",
  "title": "Call automation",
  "subTitle": "Callable",
  "context": {
    "appName": "callables",
    "resourceName": "callables_call_automation",
    "resourceVersion": 1219,
    "type": "APPLICATION"
  },
  "inputs": {
    "automationId": "<child-workflow-id>",
    "version": "-1",
    "synchronous": true,
    "runtimeConnections": {},
    "parameters": {
      "aiAgentId": "{{ n_prompt.outputs.result.aiAgentId }}",
      "copilotType": "AI_AGENT"
    }
  }
}
```

| Field | Required value | Why |
|---|---|---|
| `type` | **`CALL_WORKFLOW`** | Not `"ACTION"`. With `ACTION` the canvas still shows “Call automation”, but the runtime does not treat it as a nested callable — silent / validation errors that look like “callable node misconfigured”. |
| `context.resourceName` | `callables_call_automation` | Same for every Call-automation node. |
| `context.resourceVersion` | Copy from a working node in the tenant (e.g. `1219`) | Missing version often validates in the UI but fails at run / save-edge cases. Prefer `get_automation` on a known-good caller and reuse its `resourceVersion`. |
| `inputs.automationId` | Child automation id | The workflow being called. |
| `inputs.version` | `"-1"` | Latest deployed (platform convention). |
| `inputs.synchronous` | `true` | Wait for the child to finish and expose outputs on this node. |
| `inputs.parameters` | Flat map of child START inputs | Keys must match the child’s `callables_from_automation` setup fields. Values are `{{ … }}` expressions from **this** graph. |

### Reading outputs from the child

After a synchronous call, child return fields land **flat** on the caller node:

```
{{ n_cm.outputs.caseId }}
{{ n_cm.outputs.messageId }}
```

Do **not** invent paths like `n_cm.outputs.result.caseId` unless a real working
automation in the tenant uses that path — mirror `get_automation` on a known
caller. Expressions must reference the **actual node id** in *this* graph
(e.g. `n_LIUSv`), not a leftover id from a template (`n_create` when the node
was renamed).

### Pairing STOP on the child

| Child START | Child STOP | Caller sees |
|---|---|---|
| `callables_from_automation` | `callables_return_to_automation` with `inputs.result: { … }` | Keys of `result` as `{{ callerNode.outputs.<key> }}` |
| `callables_from_api` | `callables_return_response_to_api` | Only for HTTP entry; nested callers use `from_automation`, not `from_api` |

### Agent / case-management pattern (Belcorp UAT)

To open a case and invoke an AI agent (Driver/ISA-style), do **not** invent
`NEW_CASE_ON_EVERY_MESSAGE` + fake `caseId=__RUN__.executionId` unless you
copied that exact pattern from a live flow. The working QA Driver Conversation
API pattern is:

1. **Create conversation** — call `66ab81a6a1c8b020e8374956` with
   `{ aiAgentId, copilotType: "AI_AGENT" }` → `caseId` out.
2. **Case Management** — call `674afe5adefb851816d61959` with
   `caseAssociationType: "PREVIOUS_FAN_MESSAGE"`, `caseId` from step 1,
   `channelName: "AI_AGENT"`, FAN `text`, `toCustomerUserId: aiAgentId`.
3. **Signal Trigger** — call `6761589c529264022c7d1650` with
   `aiAgentId`, `caseId`, `messageId`, `userQuery`.

Always prefer copying parameters from `testCallingIsa` (`6a0cbd586c930e7549433770`)
or another live caller via `get_automation` over guessing.

### Gotcha — UI looks fine, JSON is wrong

Programmatic creates that set `type: "ACTION"` + omit `resourceVersion` are the
usual cause of “callable nodes error” after a scripted graph. Fix by re-saving
nodes as `CALL_WORKFLOW` with a real `resourceVersion`, or re-add the Call
automation node in the builder (which writes the correct shape) and redeploy.

## Exposing an automation as an external HTTP API (synchronous)

There are **three different START trigger types** under `appName: "callables"` /
`appName: "webhooks"` — don't confuse them:

| Trigger | `context` | `trigger.type` | Can return data to the caller? |
|---|---|---|---|
| Trigger via automation | `resourceName: "callables_from_automation"` | `CALLABLE` | Yes, but only to another **automation** calling it via `callables_call_automation` (internal engine call). Paired with `callables_return_to_automation`. |
| Webhook | `resourceName: "webhooks_default"` (appName `webhooks`) | `WEBHOOK` | **No — confirmed fire-and-forget.** Always returns `204 No Content` no matter what STOP node you put after it. Only use this for one-way ingestion. Public URL: `https://<tenant>/api-endpoint/trigger-workflow/<automationId>` — only for automations registered as a `WEBHOOK_WORKFLOW` resource. |
| **Trigger via API** | `resourceName: "callables_from_api"` | `CALLABLE` | **Yes.** Use this when an external system needs a real synchronous JSON response. |

### "Trigger via API" node shape (confirmed working)

START node uses `callables_from_api` with a `request.body` schema and a
`response` array declaring each outcome (`{name, status, contentType, body}`).
Request body fields are read downstream as
`{{ <startNodeId>.outputs.body.<field> }}`.

Terminal STOP node — `callables_return_response_to_api`:
```json
{
  "type": "STOP",
  "context": {"appName": "callables", "resourceName": "callables_return_response_to_api", "type": "APPLICATION"},
  "inputs": {"streamingCompleted": true, "responseName": "200_success", "status": 200, "body": { }}
}
```

**The one detail that isn't discoverable by guessing:** `responseName` must equal
`"{status}_{name}"` from the START node's `response` entry (e.g. `status:200,
name:"success"` → `"200_success"`). Every other value validates with the same
unhelpful error, so don't bisect blindly. You must declare the `response[0].body`
schema on the START node **before** the terminal node's fields become selectable.
If unsure of the right `responseName`, ask the user to finish it in the builder
and read it back with `get_automation` rather than burning deploys guessing.

**First call after a fresh deploy can take minutes** (observed ~3 min) even when
the logic finishes in under a second — verify via the data it wrote (e.g.
`query_object_records`) before troubleshooting the HTTP layer. Public URL for
`callables_from_api` is `/api-endpoint/<name>/<name>` (NOT the trigger-workflow
form); get the exact URL from the builder rather than guessing.

### Real ISA-conversation example
Automation `6a58dc34e96a2c3b41934475` ("ISA Conversation API", Belcorp UAT):
`Trigger via API` → call `674afe5adefb851816d61959` (registers the FAN message /
resolves `caseId`, `caseAssociationType: "NEW_CASE_ON_EVERY_MESSAGE"`) → call
`6761589c529264022c7d1650` (invokes the AI agent — `aiAgentId`, `caseId`,
`messageId`, `userQuery` in; `listPublicResponse[]`/`agentResponses[]` out) →
`storage_by_unifyapps_fetch_records` on `service_hub_message` filtered by
`properties_additional_parentMessageId EQUAL <FAN messageId>` AND
`properties_type NOT_EQUAL "fan"`, sorted `cTm ASC`, to read back the agent's
chain-of-thought (records with `internalMessageType` like `"AGENT_INTERNAL_RESPONSE"`
carry `content.agentResponse.toolUseDetails`) plus the final response text →
`callables_return_response_to_api`.

## Conversation observability (traceability / chain-of-thought)

To debug what ISA actually *did* in real conversations — which tool it picked,
what went in and out, why it answered the way it did — use the conversation
observability tools. This is distinct from automation runs (`list_runs`): those
trace an automation's execution; these trace an **agent conversation**.

**Drill-down flow**
```
list_conversations(agent_id, start_time, end_time)   # sessions in a time window
get_conversation_messages(case_id, agent_id)         # messages + per-turn traceId, tokens, cost
get_trace_timeline(trace_id)                          # the steps of one turn (the CoT skeleton)
get_trace_node_io(node_id, node_type)                # actual input/output of one step
find_user_by_contact(contact)                         # resolve which consultora a session is
```

- **Times are ISO-8601 with offset**, e.g. `2026-08-13T00:00:00-05:00`. The
  session list is time-windowed like runs — widen the window if it looks empty.
- **sessionId == caseId.** The `sessionId` from `list_conversations` is what you
  pass as `case_id` to `get_conversation_messages`.
- **Each message carries a `traceId`** plus token/cost/latency. Feed the traceId
  to `get_trace_timeline` to see the ordered steps (tool selections, sub-calls),
  then `get_trace_node_io` on a step to read the real prompt/tool-input/tool-output
  — the deepest level of the chain-of-thought.
- This is how you answer "why did ISA route to the wrong topic / not call the
  product tool / hallucinate here": pull the conversation, read the trace, look
  at the node I/O at the point it went wrong.
- The underlying observability automation ids are tenant-specific and
  env-overridable (`UNIFYAPPS_OBS_*_ID`); if a call returns nothing, the id may
  have changed — capture a fresh observability session to confirm.
- These are **reads** — safe, no production risk. But they surface **real
  end-user conversation content** (consultora messages, PII like email/phone from
  `find_user_by_contact`); handle that data with care and don't dump it wholesale.

## Conditionals (IF_ELSE) and branching in automations

Automations branch with an **IF_ELSE** node. Creating one is not just a node — it
**auto-spawns one child node per branch**, and the branch is expressed on the
**edges**, not inside the node. This is the shape (confirmed):

**The condition node**
```json
{
  "id": "n_FLTBZ", "type": "IF_ELSE", "title": "Condition",
  "groupId": "<parentGroup>",
  "context": {"appName": "if_else", "resourceName": "if_else_condition"},
  "inputs": { ...filter conditions... }   // same FilterConditionsField shape as governance:
                                          // {operator: AND|OR, filters:[{property, filter:{operator,value}}]}
}
```

**Each branch gets its own child node**, tagged via a special `groupId` that
encodes which branch it belongs to — `<condNodeId>@<parentGroup>@y` for the true
branch, `...@n` for the false branch:
```
n_Zm4v0  groupId = "n_FLTBZ@_ZfP0V-1@y"   // the "yes" branch body
n_Ibv81  groupId = "n_FLTBZ@_ZfP0V-1@n"   // the "no" branch body
```

**The branch is on the edges** — the true edge is `type:"if", name:"yes"`; the
false edge is `type:"next", name:"no"`. Both branches then fan back in to the
same downstream node:
```json
{"fromNodeId":"n_FLTBZ","toNodeId":"n_Zm4v0","type":"if","name":"yes","id":"if@n_FLTBZ@n_Zm4v0"}
{"fromNodeId":"n_FLTBZ","toNodeId":"n_Ibv81","type":"next","name":"no","id":"next@n_FLTBZ@n_Ibv81"}
{"fromNodeId":"n_Zm4v0","toNodeId":"n_yxMNC","type":"next","id":"next@n_Zm4v0@n_yxMNC"}
{"fromNodeId":"n_Ibv81","toNodeId":"n_yxMNC","type":"next","id":"next@n_Ibv81@n_yxMNC"}
```

Key rules when building or editing a conditional by hand (via `get_automation` →
mutate → `save_automation`):
- **Edge `id` convention is `"{type}@{fromNodeId}@{toNodeId}"`** — follow it.
- The true branch edge is `type:"if"` with `name:"yes"`; the false branch is
  `type:"next"` with `name:"no"`. Don't invent other names.
- Each branch's body node carries the `@y`/`@n` groupId suffix tying it to the
  condition node. A branch node without that groupId won't be placed in the
  branch.
- Branches usually **fan back in** to a shared downstream node — wire both branch
  tails to it, or each branch needs its own terminal.
- The condition itself reuses the **filter shape** you already know from
  governance (`operator` AND/OR + `filters[]` with `property`/`operator`/`value`).
- This is fiddly and easy to get subtly wrong. **Prefer reading an existing
  automation that already has an IF_ELSE (`get_automation`) and mirroring its
  nodes/edges/groupIds** over hand-writing from scratch. `validate_automation`
  before saving to catch a malformed branch.

Other branch/parallel constructs (switch/loop/parallel) weren't captured; if the
user needs those, capture the builder creating one and mirror its shape rather
than guessing.

## Runs, debugging & testing

**Inspect what happened**
```
list_runs(workflow_id)                       # recent runs: STATUS, timing, FAILED_NODES
get_run_node_executions(run_id)              # per-node: status, skipped, retries
get_executed_definition(deployed_workflow_id) # the exact graph that run executed
```
- **The run table is time-windowed.** `list_runs` defaults to the last **7 days**
  (`days` param). If it comes back empty, that usually means the window is too
  narrow, NOT that there are no runs. Retry with a larger `days` (e.g. 30) before
  concluding there are none.
- Results newest-first. A run with a non-empty `FAILED_NODES` or non-success
  `STATUS` is where to look. The `ID` is what you pass to `get_run_node_executions`.
- A node that failed but shows `SKIPPED=true` was bypassed, not run.

**Test a change without deploying**
```
d = get_automation(id)                       # includes version
initiate_test(id, payload={...}, workflow_definition=d)   # -> {runId}
list_runs(id)  /  get_run_node_executions(runId)          # poll
```
- `initiate_test` uses `type="MOCK"` — a test run, not a production trigger. It
  runs the definition you pass, so you can test unsaved edits by mutating `d`
  first. The safe way to try changes against production ISA automations.
- Tests are async: `initiate_test` returns a `runId` immediately; poll for results.

**Nested automations.** A node using `callables_call_automation` shows as that
node in the parent run, but the child automation has its own run. Correlate via
`PARENT_EXECUTION_INSTANCE_ID` / `ROOT_EXECUTION_INSTANCE_ID`.

## Code nodes — output conventions (IMPORTANT)

Code-transform nodes in **JavaScript, Python, and Groovy** do **not** return
values the normal way. Each node declares named **output variables**, and the
code must expose them per language. The keys **must match the declared output
variable names**. Getting this wrong = silent no-output, not an error.

### JavaScript — assign global `result`, no `return`, no `const`/`let`
```javascript
result = { product: resp };
```
### Python — module-level `result` dict, no `return`
```python
result = { "result_encoded": encoded }
```
### Groovy — DO use `return`, returning a Map
```groovy
return ["llm_response_for_function_call": llmResponse]
```

| Language | Mechanism | `return`? |
|---|---|---|
| JavaScript | `result = { ... }` (global, no declaration) | No |
| Python | `result = { ... }` (module-level dict) | No |
| Groovy | `return [ ... ]` (Map) | Yes |

Inputs arrive as pre-bound variables (`products`, `items`, `query`, `input_item`,
...) — reference them directly; they're injected, not read from args/stdin. Never
rewrite a `result = {...}` into a `return` (or vice-versa) — it silently breaks
the node.

## Applications (the app builder — separate from agents/automations)

UnifyApps also builds **low-code applications**: an app shell with pages and UI,
unrelated to agents or automations. The model:
- `e_interface` — the **app** (name, navigation, metadata, locale, manifest)
- `e_component` — a **page** (`componentType: "PAGE"`); its UI is a nested
  `blocks` tree with a `layout` naming header/body/footer root blocks
- supporting entities: `e_data_source` (data), `e_i18n_namespace`
  (translations), `e_page_template`, `e_custom_component`, `e_icon_registry`

**Tools**
```
list_applications()                      # apps in the tenant
get_application(interface_id)            # the app shell
list_components(interface_id)            # its pages
get_component(component_id)              # a page (read its blocks tree first!)
create_application(interface_id, name)   # new app shell
create_page(interface_id, name, slug)    # new page
deploy_application(interface_id)         # publish (production)
hierarchical_entity(entity, request_type) # low-level create/update/delete
```

- **The app and its pages are created/edited/deleted through ONE endpoint**:
  `POST /api/entity/create-update-or-delete/hierarchical` with
  `requestType: CREATED | UPDATED | DELETED`. `create_application`/`create_page`
  wrap the common cases; `hierarchical_entity` is the raw primitive.
- **A page's `blocks` tree is large and deeply nested** — it's the actual visual
  layout (rows, columns, components, styles, data bindings). Building a rich page
  by hand is hard; **always `get_component` on an existing page and mirror its
  structure** rather than writing blocks from scratch. `create_page` with no
  blocks makes only an empty shell.

**Editing the layout (confirmed).** A page's visual layout *is* its `blocks` map.
To change the layout you add/modify block entries and save the whole page via a
hierarchical UPDATE — `edit_page_blocks(component_id, blocks, layout)` does this
(read current page → replace blocks → UPDATE). A block entry:
```json
"b_XXXXX": {
  "id": "b_XXXXX", "displayName": "divider1", "parentId": "root_id",
  "visibility": {"value": true}, "dpOn": [], "v": 0,
  "component": {
    "componentType": "Divider",          // Typography, Stack, Icon, MessageInput, ContextualDialog, ...
    "content": { },                       // component-specific props
    "appearance": {"styles": { }},        // tailwind-like tokens (w-full, gap-md, border-tertiary, ...)
    "slots": { }
  }
}
```
- `layout` names the root blocks: `{"header": "header_id", "body": "root_id",
  "footer": "footer_id"}`. Root blocks carry `additional.isRootBlock: true`;
  children point at their container via `parentId`. Containers are usually
  `Stack` components with `direction`/`gap`/`alignItems`.
- **The componentType vocabulary and style tokens are large and not guessable** —
  always read an existing page/block with `get_component` and copy the shape.
  Don't invent componentType names or style classes.
- Deploying an app is production-visible; confirm first.
- This module is **broad** (data sources, i18n, custom components, templates,
  domain mapping). The MCP covers app/page CRUD + deploy; the deeper pieces
  weren't all captured — say so and capture the specific action if needed.

## Knowledge — complementary documents (referFromKnowledge)

An agent can be given **knowledge documents** (PDFs, etc.) that the built-in,
**non-editable** `referFromKnowledge` tool retrieves at runtime to ground its
answers. Each document is a `knowledge` entity scoped to the agent via
`accessibleTo = ["ai_agent/<agentId>"]`.

**Tools**
```
list_knowledge(agent_id)                 # docs on the agent: name, status, enabled
get_knowledge(knowledge_id)              # full entity
set_knowledge_enabled(entity, enabled)   # toggle whether referFromKnowledge can use it
delete_knowledge(knowledge_id)           # remove a doc (production-visible)
register_knowledge_from_source(...)      # register a doc from an already-uploaded file
```

- **referFromKnowledge is a UnifyApps built-in tool you don't edit.** You don't
  wire it up; you just add/remove documents and it queries them. Documents/links
  answers in ISA route through it (see the agent instructions), not free-form.
- **Status matters.** A freshly added doc is `DRAFT` and indexes before it's
  usable; `list_knowledge` shows `status`. Don't assume a just-added doc is live.
- **Adding a NEW file is a two-part operation.** First the file goes up via a
  3-step S3 multipart upload (`POST /api/uploads/s3/multipart` → PUT parts →
  `.../complete`) which yields a file `source`; then `register_knowledge_from_source`
  creates the entity pointing at it. **The binary upload isn't automated** in the
  MCP — upload in the UI (or capture that flow to automate it), then register.
- `delete_knowledge` and `set_knowledge_enabled` change what the live agent can
  cite — production-visible; confirm before touching ISA.

## Changesets — promoting assets UAT → PROD

The team ships changes from UAT to PROD by building an **EXPORT changeset**: pick
the assets (automations, agents, tasks, templates, objects...), resolve their
dependencies, export a **password-protected zip**, then load that zip into PROD
(currently a manual upload).

**Flow**
```
create_changeset(name, password)                 # type EXPORT -> {id}
add_changeset_assets(cs, "WORKFLOW_DEFINITION", [autoIds])   # once per asset class
resolve_changeset_dependencies(assetDetails)      # include what the assets depend on
export_changeset(id)                              # async -> {result: true}
# poll list_changesets / get_changeset until ready, then download zip in UI
```

- **Asset classes** (use `list_changeset_asset_classes` for the full map). Common
  ones: `WORKFLOW_DEFINITION` = Automation, `ai_agent` = Agent,
  `e_topic_ai_agent` = Task, `e_action_ai_agent` = Tool, `e_template` = Template,
  `e_skill_ai_agent` = Skill, plus objects/knowledge.
- **Resolve dependencies before exporting.** A PROD import that breaks is almost
  always a missing dependency (an automation added without the object or child
  automation it calls). `resolve_changeset_dependencies` surfaces them.
- **Adding multiple asset classes**: call `add_changeset_assets` once per class,
  passing the changeset returned by the previous call so earlier assets survive.
- **The password** protects the zip; it comes back masked in responses (a
  `__UNIFYAPPS_GARBAGE_CONSTANT__...` placeholder) — expected, not a leak.
- **Export is async, and the zip download itself is NOT yet automated.**
  `export_changeset` kicks it off; poll for ready, then the password-zip download
  and the PROD upload are still manual UI steps.
- **This is a production-promotion action** — treat with deploy-level caution.

## Governance — controlling when a tool is available

Every tool (and task) can carry a **governanceConfig**: a filter that decides
*when* the tool is offered to the agent (e.g. only show a tool when the market is
Peru). It's stored on the `e_action_ai_agent` entity under
`properties.governanceConfig` and saved via `POST /api/entity/update` (full
entity + current version — same read-before-write discipline as everywhere).

**Shape (confirmed):**
```json
{
  "enabled": true,
  "filter": {
    "operator": "AND",
    "filters": [
      {"property": "{{ __ua_pre_req.outputs.<nodeId>.Country }}",
       "filter": {"operator": "EQUAL", "value": "PE"}}
    ]
  }
}
```

**Tools**
```
get_tool_governance(tool_id)                       # read current filter
build_governance_filter("{{ ...Country }}", "EQUAL", "PE")   # helper, one condition
set_tool_governance(tool_id, governance_config)    # apply (read-before-write)
set_tool_governance(tool_id, None, enabled=False)  # clear (always available)
```

- The `property` is a UnifyApps expression (e.g.
  `{{ __ua_pre_req.outputs.<nodeId>.Country }}`). **Don't guess it** — copy it
  from an existing governed tool via `get_tool_governance`; the node id and path
  are tenant/agent-specific.
- `operator` combines conditions (`AND`/`OR`); each condition's inner
  `filter.operator` is the comparison (`EQUAL`, etc.).
- Changing governance changes *when a tool is offered to the agent* — a
  production-visible behavior change. Confirm before applying to ISA.
- Task-level governance also exists: `save_task_instructions` accepts a
  `governance_config` param (goes into the topicPayload).

## Unconfirmed / rough edges

Say so plainly rather than pretending:
- `remove_task_tool` — tries two conventions (bulk delete, then REST DELETE).
- `save_entity` — generic bulk save; for topics prefer `save_task_instructions`.
- Creating a **new Task**, **new agent**, or **new template** from scratch
  (edit/save of existing ones is confirmed; create is not).
- Reading a **failed node's error message text** — `get_run_node_executions`
  gives status/timing per node, but the full stack trace may need a dedicated
  capture.
- **Downloading the changeset zip** — `export_changeset` triggers the export, but
  retrieving the actual password-zip download URL wasn't captured; the download
  and the PROD import remain manual UI steps.
- **Uploading a NEW knowledge file** — the S3 multipart binary upload (init → PUT
  parts → complete) isn't automated; `register_knowledge_from_source` only
  registers a doc from an already-uploaded `source`. Capture the full upload to
  automate end-to-end.
- **Application internals** — data sources (`e_data_source`), i18n
  (`e_i18n_namespace`), custom components (`e_custom_component`), page templates,
  and domain mapping weren't fully captured. App/page CRUD + deploy is confirmed;
  building rich page `blocks` trees or wiring data sources needs targeted
  captures. Read an existing app/page and mirror it rather than guessing.

Note: the tenant exposes native `e_mcp_server` and `e_skill_ai_agent` entity
types — UnifyApps has its own MCP/skill concepts. Worth exploring before
extending this MCP much further; an official path may already exist.

## Reporting style

Be concrete about what's confirmed vs guessed. If a write fails, show the actual
server message. Don't invent endpoint shapes — if a capability isn't in the MCP,
say it needs a HAR capture of that action in the UI.
