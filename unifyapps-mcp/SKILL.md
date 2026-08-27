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

**Finding the real action catalog of a connector, and its exact input schema
(confirmed, 2026-08-26).** `get_node_catalog` only lists one row per
connector/app (e.g. one row for `storage_by_unifyapps`) — it does **not**
expose the individual actions inside it, and there's no MCP tool that *lists*
them (still requires the builder UI once: Automations → open/create one →
add a node → pick the app → the "App & Action" panel lists every action with
a search box, e.g. 37 actions for `storage_by_unifyapps` — read back the
node's `context.resourceName` via `get_automation` after selecting one).
Don't assume a connector only has the one or two actions you've seen in
captured graphs.

**But once you know (or guess) a `resourceName`, `get_node_schema(app_name,
resource_name)` gives its exact input/output JSON Schema directly** — no
browser needed for this part. This is the real fix for "what fields does
this action need" that previously required a HAR capture or reading a
confirmed example off an existing automation: it returns required fields,
types, `oneOf`/enum constraints (e.g. a storage update's
`updateFields[].actionType` is one of SET/UNSET/INCREMENT/DECREMENT/ADD/
REMOVE/ADD_TO_SET/REMOVE_FROM_SET — the automation-node docs below only
showed `SET` in the wild), and field titles. Resource names follow
`<appName>_<verb>_<noun>` (e.g. `storage_by_unifyapps_fetch_records`,
`storage_by_unifyapps_update_record_fields_by_id`,
`callables_call_automation`) — worth trying a guessed name against
`get_node_schema` before falling back to the UI catalog browse.

**For a specific automation's required call parameters**, prefer
`get_automation_start_schema(automation_id)` over digging through
`get_automation`'s full node graph — it's the same information (the
`CALLABLE` START node's input schema) as one small direct call, meant to be
used right before building/updating a `callables_call_automation` Data
Source (`save_data_source`) for that automation.

**Writing a record from inside an automation (confirmed, corrected).** There
is no MCP tool for this — it's an ACTION node you build into an automation
graph, not a standalone call. Confirmed shape, read directly via
`get_automation` off a real **deployed** automation (`QA Probe - Storage
Insert Test`, id `6a8e2d3fc25ae1383e7f7dc7`, node `n_insert`):
```json
{
  "context": {
    "appName": "storage_by_unifyapps",
    "resourceName": "storage_by_unifyapps_insert_records",
    "type": "APPLICATION"
  },
  "title": "Insert record probe",
  "type": "ACTION",
  "inputs": {
    "object_type": "<object id>",
    "properties": { "field1": "{{ ... }}", "field2": "{{ ... }}" }
  }
}
```
**Correction:** an earlier version of this doc claimed the field was `record`
and that `storage_by_unifyapps_insert_records` "doesn't exist." Both claims
were wrong — verified 2026-08-26 by reading the real action picker (see
above) and a real deployed node using it. The field for the row data is
**`properties`**. If you find a node using `storage_by_unifyapps_create_record`
with a `record` field elsewhere, it may be a different/older connector
version — trust whatever `get_automation` shows you on the specific node over
either claim in this doc.

**Updating an existing record by id (confirmed, 2026-08-26).** Also read
directly off a real node (same probe automation, node `n_TIdRq`, action
selected via the builder's action picker and saved):
```json
{
  "context": {
    "appName": "storage_by_unifyapps",
    "resourceName": "storage_by_unifyapps_update_record_fields_by_id",
    "resourceVersion": 2956,
    "type": "APPLICATION"
  },
  "title": "Update an existing record's fields",
  "type": "ACTION",
  "inputs": {
    "object_type": "<object id>",
    "id": "<record id>",
    "properties": { "field1": "{{ ... }}" },
    "writeThroughSessionVariables": false,
    "skipIfBlank": false,
    "skipPermissionCheck": false,
    "skipSchemaValidation": true,
    "unsetIfNull": false
  }
}
```
(`id`/record-id field name not 100%-pinned since it was captured before filling
the form — confirm the exact key via `get_automation` once you've filled in
Object + Record ID in the builder and saved.) Other update-family actions seen
in the same picker, not yet captured in detail — same "open in builder, pick
it, save, read back via `get_automation`" method applies: "Update an existing
record" (upsert — creates if the id doesn't exist), "Upsert Record", "Bulk
update records via primary key", "Bulk upsert records via id".

**Builder UI gotcha: adding a new "Update field" row can invalidate sibling
pills (confirmed, 2026-08-26).** On `storage_by_unifyapps_update_record_fields_by_id`,
the builder's "Update fields" list lets you add multiple `{Field name, Action
type, Set a value}` rows. Observed repeatedly: after filling a `{{ }}` pill
into row N's value, adding row N+1 (via "+ Add Update Fields") sometimes
invalidates row N's pill — it still displays as a resolved pill in the UI, but
saving reports `Data Pill referenced in input no longer exists in Automation`
for it. This isn't unique to the newly-added row; already-filled rows further
up the list get orphaned too. **Fix**: after adding all the rows you need,
re-touch every pill-based value once more (triple-click → Delete → retype the
`{{ }}` expression) in one pass with no further structural edits in between,
then Save. Prefer building via the MCP's `create_automation`/`save_automation`
JSON for the node's static shape, and only touch the builder UI for the bits
that need App&Action-picker discovery (like this one) — round-tripping through
the UI form repeatedly is what triggers the orphaning.

**`validate_automation` does NOT verify that `resourceName` exists.** A node
with a made-up `resourceName` can come back with zero violations — validation
only checks structural/schema shape, not that the app+action combo is real. A
clean `validate_automation` result is *not* evidence a `resourceName` is
correct — the only reliable way is to mirror a `get_automation` on a real node
using that action (or read it from the action picker as above), or a real
(non-mock) execution.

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

**Per-node error handling (success/error branch on ACTION nodes) — confirmed,
2026-08-26.** Any ACTION node (confirmed on `custom_http_endpoint_execute`) can
branch into a normal continuation and a separate error-recovery path, instead of
a failure aborting the whole run:
- Set **`"fallbackMode": "MANUAL"`** on the node itself (default elsewhere in a
  graph is `"STOP"` — abort on failure; `"MANUAL"` is what enables branching
  instead).
- The node's existing success edge gets **`"name": "success"`** added (type
  stays `"next"`, nothing else changes).
- Add a **second edge, `"type": "error"`, `"name": "error"`**, from the same
  node to whatever should run on failure:
  ```json
  {"fromNodeId": "n_http_x", "toNodeId": "n_next_ok", "type": "next", "name": "success", "id": "next@n_http_x@n_next_ok"}
  {"fromNodeId": "n_http_x", "toNodeId": "n_on_error", "type": "error", "name": "error", "id": "error@n_http_x@n_on_error"}
  ```
- In the wild, the downstream nodes of each branch get re-grouped under
  `"<sourceNodeId>@<sourceNode's own groupId>@success"` /
  `"...@error"` (mirroring the IF_ELSE `@y`/`@n` convention, one level deeper).
  **This nested regrouping was not re-tested inside a LOOP body** — when adding
  error handling to an HTTP node that already lives inside a `loop_while` body,
  the lower-risk option (used successfully in `QA Console | Batch Runner`) is
  to leave the branch nodes at the **same flat groupId as the rest of the loop
  body** (e.g. `"<loopNodeId>@<parentGroup>@l"`) rather than reproducing the
  nested `@success`/`@error` suffix — the edges alone (`type:"next"` vs
  `type:"error"`, both correctly sourced from the HTTP node) are what drive the
  branching; the groupId nesting appears to be cosmetic/organizational in the
  reference example, not load-bearing, but this wasn't proven for the
  loop-nesting case specifically.
- No confirmed way to read the failure's actual error message/detail back into
  a downstream node (`{{ <httpNodeId>.error }}` or similar) — the one real
  example found just used a generic user-facing fallback message and didn't
  reference the failure detail at all. If per-error diagnostic detail is
  needed, that's still unconfirmed; a generic status/message is the safe
  fallback in the meantime.
- Multiple error edges from different nodes **can** target the same shared
  error-handling node (confirmed indirectly — this mirrors how a `loop_while`
  body already re-enters the same loop node from two different upstream
  nodes), so one small "mark this row as errored" node can catch failures from
  several HTTP calls in the same loop body instead of duplicating it per call.

**DELAY node — confirmed, 2026-08-26.** A native wait/sleep node exists for
pacing polling loops (e.g. rate-limiting repeated HTTP calls inside a
`loop_while` body). `get_node_catalog` lists it (`filter_name:"delay"`) but
only returns `{id, name:"delay", displayName:"Delay", type:"DELAY", tags:
["Helpers","Internal"]}` — **it does NOT expose the `resourceName`** needed
for `get_node_schema`/to build the node, and none of the "Helpers/Internal"
tagged connectors (Delay, Loop, Code, Variable, ...) do. Guessing the
resourceName by convention (`delay_wait`, `delay_delay`, ...) failed — the
real one only surfaced from a live example the user pointed to. Confirmed
shape:
```json
{
  "type": "DELAY",
  "context": {"appName": "delay", "resourceVersion": 25, "resourceName": "delay_for"},
  "inputs": {"duration": 1500, "unit": "MILLISECONDS"},
  "fallbackMode": "STOP"
}
```
`unit` accepts `MILLISECONDS | SECONDS | MINUTES | HOURS | DAYS | WEEKS`
(confirmed via `get_node_schema("delay","delay_for")` once the resourceName
was known). **General lesson**: for any "Helpers/Internal" tagged node whose
resourceName isn't obvious, don't burn guesses on `get_node_schema` — ask the
user for one real automation+node id that already uses it (same approach as
the error-branching shape above) rather than guessing blind.

**Polling loop with mutable state (poll-until-condition-or-timeout) —
pattern, 2026-08-26.** Built for "ISA | Send message and wait (native)"
(`6a8f8585a8d0336937703458`), reusable for any "call something, then poll a
status endpoint until it changes or a deadline passes" need:
1. Before the loop: a Code node computes `deadlineMs = Date.now() + <window>`
   (plain JS `Date.now()` works inside `code_by_unifyapps_javascript`).
2. `variable_by_unifyapps_create_variables` declares the loop's mutable
   state as a flat set of **string** fields (a `continueFlag` sentinel
   — `"1"` while looping, `""` to stop — plus whatever result fields need to
   survive past the loop, e.g. `lastMessage`/`timedOut`/`deadlineMs`). This
   is the same "empty string in a variable" idiom the Batch Runner uses to
   end its `loop_while` (`{{ ... }}` + `filter:{operator:"EXISTS"}`), just
   applied to a boolean-ish flag instead of a record id.
3. `loop_while` condition: `{"property": "{{ n_vars.outputs.continueFlag }}", "filter": {"operator": "EXISTS"}}`.
4. Inside the loop body (groupId `<loopNodeId>@<parentGroup>@l`): the HTTP
   poll call → a Code node comparing the new result against the
   baseline/deadline and computing `{done, continueFlag, ...}` → a `DELAY`
   node (see above) → `variable_by_unifyapps_update_variables` writing the
   Code node's output back onto the *same* variable set (this is what makes
   the loop's condition — and any result field — change across iterations;
   confirmed working since the Batch Runner already relies on the identical
   mechanic for its `recordId` variable).
5. After the loop (back in the parent groupId): read the final values via
   `{{ <varsNodeId>.outputs.<field> }}` — variables created before a loop and
   mutated inside it remain readable after the loop exits (not explicitly
   proven by an official example, but it's the only way the Batch Runner's
   own pattern makes sense, and it held up here too).
6. A transient failure on the poll HTTP call itself doesn't need to abort the
   whole wait — route both its `success` and `error` edges to the same
   "evaluate result" Code node (treat a failed poll as "no new message yet")
   rather than a hard error, so one flaky poll doesn't blow up an otherwise
   fine wait window.

## Runs, debugging & testing

**Executing an automation for real — use `execute_automation`, not `run_automation`.**
Confirmed live 2026-08-26: `run_automation`'s body hardcodes
`inputs.automationId` to a **self-check/governance-score automation**
(`694bceba315ca84a35e775e4`) and passes your real `automation_id` as just
another parameter — so calling `run_automation(my_id, params)` does NOT run
`my_id`, it runs a lint/health-check ABOUT `my_id` and hands back
`{score, totalChecks, passedChecks, success}` (no side effects, nothing in
`list_runs`, nothing actually executed). This looks superficially like a
real result — don't mistake it for one. `execute_automation(automation_id,
parameters)` is the one that actually POSTs `/api/workflow/execute/node`
with your `automation_id` as the target and runs it for real (real side
effects — writes, external calls, cost — same caveats as any production
trigger).

**Inspect what happened**
```
list_runs(workflow_id)                       # recent runs: STATUS, timing, FAILED_NODES
get_run_node_executions(run_id, workflow_id, deployed_workflow_id, test=False)
                                              # per-node: status, skipped, retries
get_executed_definition(deployed_workflow_id) # the exact graph that run executed
```
- **The run table is time-windowed.** `list_runs` defaults to the last **7 days**
  (`days` param). If it comes back empty, that usually means the window is too
  narrow, NOT that there are no runs. Retry with a larger `days` (e.g. 30) before
  concluding there are none.
- Results newest-first. A run with a non-empty `FAILED_NODES` or non-success
  `STATUS` is where to look. The `ID` is what you pass to `get_run_node_executions`.
- A node that failed but shows `SKIPPED=true` was bypassed, not run.
- `get_run_node_executions` **requires** `workflow_id` + `deployed_workflow_id`
  (confirmed via HAR 2026-08-26 — omitting them 500s with `'deployedWorkflowId'
  cannot be null or empty`). Get `deployed_workflow_id` from
  `get_automation(id).deploymentState.deployedDefinitionId` for a real run, or
  from `get_test_run_status`'s `DEPLOYED_WORKFLOW_ID` for a test run (pass
  `test=True` in that case).

**Test a change without deploying**
```
d = get_automation(id)                       # includes version
r = initiate_test(id, payload={...}, workflow_definition=d)   # -> {runId}
get_test_run_status(r["runId"])              # poll: STATUS / FAILED_NODES / START_NODE_OUTPUT
```
- `initiate_test` uses `type="MOCK"` — a test run, not a production trigger. It
  runs the definition you pass, so you can test unsaved edits by mutating `d`
  first. **This is the tool to use for testing** — not `execute_automation`/
  `run_automation`, which trigger a real production run with real side effects.
- Tests are async: `initiate_test` returns a `runId` immediately; poll with
  `get_test_run_status(run_id)` — confirmed live 2026-08-26 via HAR of the
  builder's own "Test" button, this is exactly what it polls
  (`POST /api/aggregation`, `entityType: WORKFLOW_EXECUTION`,
  `group: TEST_WORKFLOW_EXECUTION`, filtered by `ID`). Do NOT use `list_runs`
  for test runs — that's `group: PLATFORM` and won't show them.
- `get_test_run_status` gives per-**run** status (which node failed, not why).
  For per-node timing on a test run, use `get_run_node_executions(runId,
  workflow_id, deployed_workflow_id, test=True)`.
- **Neither tool returns the failing node's actual error message** — only
  `STATUS: "FAILED"` and which node. For a real upstream HTTP error (e.g. a
  `custom_http_endpoint_execute` call), the only confirmed way to see the
  actual text is to trigger the same action for real via `execute_automation`
  (accept the real side effects) and read the error straight from that call's
  response. But for a **Code node** throwing on bad/unexpected input data
  (no HTTP involved), `execute_automation` won't help — confirmed 2026-08-26:
  when a `code_by_unifyapps_javascript` node throws, `get_test_run_status`
  gives no detail beyond `FAILED_NODES`, and there is no confirmed way to pull
  the JS error/stack from either tool. The only reliable method found:
  **bisect the code via `initiate_test`** — swap the failing node's `code` for
  a trivial `result = {...}` literal (confirms the harness itself is fine),
  then binary-search the real code back in (comment out the back half, run;
  if it passes, the bug is in the half you removed) using `initiate_test` +
  `get_test_run_status` in a loop. Each iteration only needs a fresh `runId`;
  don't bother re-deploying between attempts — `initiate_test` runs whatever
  `workflow_definition` you pass inline, deploy state is irrelevant to it.

**`storage_by_unifyapps_get_record_by_id` output shape — confirmed,
2026-08-26.** The fetched record is `<nodeId>.outputs` **directly** — there
is **no** `.object` wrapper, despite `get_node_schema` advertising an output
schema of `{properties: {object: {type: "object"}}}` (that schema is
misleading/wrong for this action; don't trust it here). Referencing
`{{ <nodeId>.outputs.object }}` as a downstream Code node parameter doesn't
error at save/validate time — it fails silently at **execution** time (the
Code node throws when it tries to use the bound value, and the *only*
symptom is that node showing `STATUS: FAILED` with zero further detail,
found via the bisection method above). Use `{{ <nodeId>.outputs }}` — or
`{{ <nodeId>.outputs.properties }}` / `.id` for a single field — instead.

**Nested automations.** A node using `callables_call_automation` shows as that
node in the parent run, but the child automation has its own run. Correlate via
`PARENT_EXECUTION_INSTANCE_ID` / `ROOT_EXECUTION_INSTANCE_ID`.

**`storage_by_unifyapps_create_record` — "forbidden datasource: not found"
(PARTIALLY RESOLVED, 2026-08-26).** The correct node shape is
`useRawPayload:false` + a `record: {...}` object matching the object's own
flat field names (NOT `useRawPayload:true`/`rawPayload`, and NOT a
`{properties:{...}}` wrapper — both of those looked plausible but were
wrong):
```json
{
  "object_type": "qa_console_batch",
  "useRawPayload": false,
  "record": {"filename": "{{ ... }}", "status": "pending", "total_rows": "{{ ... }}", "source": "{{ ... }}"}
}
```
`resourceVersion` should still be pinned explicitly (`2968` confirmed for
this action) like every other node — it wasn't the fix here, but omitting it
is still wrong practice.

With that shape, **`initiate_test` executes it successfully and writes real
records** (confirmed: `qa_console_batch` + `qa_console_test_case` both
created correctly via `initiate_test`, verified with `query_object_records`).
**However `execute_automation` (the real/deployed `callables_call_automation`
path) still fails with the same "forbidden datasource: not found" error on
the identical node/payload**, even well after deploy. Per the user
(2026-08-26): likely caused by something specific to how they've configured
this tenant, to be investigated on their end later — **not** something to
keep guessing at from this side. Net effect for now: **use `initiate_test`
to verify a `Create record` node works**; don't assume a deployed automation
that creates records will also work when triggered for real (e.g. from a
page's Data Source via `callables_call_automation`, same as
`execute_automation` uses) until this is resolved. Re-verify with a real
trigger before relying on any automation with a `Create record` node in
production.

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

- **`create_application` produces a broken app unless you set `metadata.logo`
  (confirmed bug, 2026-08-26).** `create_application`'s minimal shell sets
  `properties.metadata: {}`. The UnifyApps frontend reads
  `metadata.logo.small` without a null-check to render the app shell's brand
  nav item — with `metadata` empty this throws
  `TypeError: Cannot read properties of undefined (reading 'small')` at
  `getBrandNavigationItem`, and it's not cosmetic: it breaks **both** the
  builder's Overview page AND the actual rendered app (Preview and the live
  deployed app) — confirmed on two separately-created apps in this tenant
  (`qa-console`, `qa-native-mockup`), both via direct navigation and via
  browser console errors. A `list_applications`/`get_application` result gives
  no hint anything is wrong; the entity looks fine, it just won't render.
  **Always set `metadata.logo` on create** (reuse the generic UnifyApps
  framework assets, they're not tenant-custom — copied from a real working
  app, `ai-agent-insights`):
  ```json
  "metadata": {
    "logo": {
      "small": "https://assets.unifyapps.com/user-uploads/theme/unify.svg",
      "large": "https://assets.unifyapps.com/user-uploads/theme/unify-logo.svg",
      "favicon": "/favicon.png"
    }
  }
  ```
  If an app made via `create_application` shows "Something went wrong" on its
  Overview/Preview, check `get_application` for a missing `metadata.logo`
  before assuming anything else is broken — it's a one-field
  `hierarchical_entity` UPDATE to fix (bump nothing else, `ignore_version`
  defaults to `true`).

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

**Multi-page apps: three distinct, confirmed mechanisms (HAR capture,
2026-08-26).** Relevant to rebuilding a React-style frontend natively — these
are independent and easy to conflate, so keep them separate:

1. **The app's real nav menu** lives on the *app* entity (`e_interface`), not
   any page — `properties.navigation.primary[]`, plus
   `properties.navigation.defaultPageId` for the landing page:
   ```json
   {"defaultPageId": "<e_component id>",
    "primary": [{"name": "Test Cases", "id": "nav_XXXXX", "type": "PAGE",
                 "pageId": "<e_component id>", "slug": "test-cases",
                 "icon": "...", "activeIcon": "..."}]}
   ```
   Creating a page **through the builder's page picker** appends an entry
   here automatically (confirmed: a new page named "UnifyApps Agent Editor
   (mcp)" got both its own `e_component` *and* a `nav_XXXXX` entry in the
   same create flow) — this is what actually renders the app's sidebar/menu.
   **`create_page` (the MCP tool) does NOT do this** — it only creates the
   page's `e_component`; the page won't appear in the sidebar until you also
   call **`add_page_to_navigation(interface_id, page_id, name, slug, icon?,
   active_icon?, public?, set_as_default?)`** — confirmed shape, updates
   `navigation.primary[]` *and* the three other places the builder's own
   create-page flow updates in the same request
   (`interfacePageIdVsSlugMap`, `paths.f_root.children`, `entityDetailsMap`;
   all four were seen changing together in one HAR-captured create). A page
   missing from nav is still fully reachable via `navigateToPage` (below) or
   a direct URL, so this only matters for it showing up in the menu.
2. **Programmatic navigation** — independent of nav-menu registration, any
   block's event can carry a `navigateToPage` action:
   ```json
   {"eventType": "onClick", "action": {"actionType": "navigateToPage",
     "payload": {"method": "trigger", "pageId": "<page slug>",
                 "pageInputs": {"<key>": "{{ <expr> }}"}}}}
   ```
   Confusingly, `payload.pageId` here is the page's **slug** (e.g.
   `"login"`), not its `e_component` id — opposite of the nav-menu entry
   above, where `pageId` *is* the `e_component` id. `pageInputs` passes data
   to the destination page — the React-Router equivalent of route
   params/query, readable there via `pageInputs['<key>']` bindings (seen
   used for a `returnTo` redirect param). Set this the same way as any other
   event, via `edit_page_blocks`.
3. **Shared shell** — `e_global_<interfaceId>` (e.g. `e_global_qa-console`)
   is a real, separate `e_component` (confirmed live via `get_component`;
   same `componentType: "PAGE"` shape as any page, `name`/`slug` both
   literally `"global-page-of-<interfaceId>"`) that wraps every page with a
   persistent `header`/`footer` — the equivalent of a React `<Layout>`
   around `<Outlet/>`. Fetch/edit it with
   `get_component("e_global_<interfaceId>")` /
   `edit_page_blocks("e_global_<interfaceId>", ...)` exactly like a normal
   page. **A freshly-created app's global shell has empty, hidden header and
   footer** (`header_id`/`footer_id` blocks exist with
   `content.blockIds: ["__PLACEHOLDER__"]` and `visibility.value: false`) —
   build a real nav bar by populating `header_id`'s `blockIds` with real
   blocks (Buttons/Links wired to `navigateToPage`) and flipping its
   `visibility.value` to `true`; do this once here rather than repeating a
   nav bar on every page. This is also the data source scope named `"App"`
   in the builder's Data panel (vs. per-page scope) — see
   `save_data_source`'s `interface_page_id`: pass `"e_global_<interfaceId>"`
   for something that belongs to the shell, a specific page's component id
   for something that belongs to one page.

**HAR-analysis gotcha that produced a wrong finding, then got caught and
fixed (2026-08-26)** — worth remembering when mining a HAR file: a plain
`grep` for a distinctive string (e.g. `"footer_id"`) can match text from an
*unrelated* request/response elsewhere in the same file (a stale list/GET
response, a different entity's identical-looking default skeleton, etc.),
and eyeballing the surrounding ~300 characters of raw escaped JSON is not
enough to tell which request that match actually belongs to. First pass at
this file's "create new page" flow wrongly concluded it was editing
`e_global_qa-console`, because a nearby grep match happened to contain that
id from a different response. The fix: parse each HAR entry's `request`/
`response` JSON properly (Python's `json` module, not regex) and walk the
*specific* parsed object to confirm which request/response an id actually
came from — that's what surfaced the real answer (a brand new page,
`unifyapps-agent-editor-mcp`, plus the `e_interface.navigation.primary`
update). Regex over raw HAR text is fine for a first scan to decide *where*
to look; don't trust it alone to attribute a finding to a specific call.

**Event `action` vocabulary beyond `controlDataSource`/`navigateToPage`
(confirmed via HAR capture, 2026-08-26).** Any block event (`onClick`,
`onChange`, ...) set via `edit_page_blocks` can carry one of these — same
`{"eventType": ..., "action": {"actionType": ..., "payload": {...}}}` shape
throughout:
  - **`setPageVariable`** — write into a page Variable without a Data Source:
    `{"actionType": "setPageVariable", "payload": {"variableId": "var_XXXXX",
    "method": "trigger", "operationDetails": {"operation": "SET",
    "value": "<literal or {{ expr }}>"}}}`. This is what a TextInput's
    `onChange` should target if you want its value captured into a page
    Variable (the `cloudflareUrlInput` pattern earlier in this doc bound a
    Data Source parameter straight to the TextInput block's own state
    instead, sidestepping the need for this — both work; a Variable is worth
    it when more than one thing needs to read the value, or when you want to
    transform it before storing).
  - **`controlModal`** — open/close a Modal block:
    `{"actionType": "controlModal", "payload": {"method": "trigger",
    "modalId": "<modal block id>", "operation": "show" | "hide"}}`. This was
    the missing piece for wiring a button to open a Modal/ContextualDialog
    (the section above found the *component* shape but not this — the open/
    close wiring — hence the eventual decision to skip the dialog approach
    for the Retry-button case; with this confirmed, a dialog-based flow is
    viable if a later use case actually needs one).
  - **`controlDrawer`** — same idea for a Drawer:
    `{"actionType": "controlDrawer", "payload": {"drawerId": "<id>",
    "method": "trigger", "operation": "show"}}`.
  - **`controlBlockMethod`** — call a named method on another block, e.g. a
    Form: `{"actionType": "controlBlockMethod", "payload": {"blockId":
    "<id>", "methodName": "resetForm" | "submitForm" | "moveToNextStep"}}`
    (method names seen are Form/wizard-block methods; likely block-type
    specific, unconfirmed which methods exist on which componentTypes).
  - **`showNotification`** and **`submitForm`** also seen as `actionType`
    values in the wild but not yet captured with their full `payload` shape.

**Object-bound Table columns — two different `fieldKey` shapes (confirmed,
2026-08-26).** A Table block with `content.source: "entity"` +
`content.entityId: "<object_id>"` reads rows via a synthetic runtime token
`entityDataSource$<blockId>$<entityId>` (see the `e_data_source` note below —
there's no separate data-source entity for this pattern). Each entry in
`content.columns[]` needs a `fieldKey`, and its **shape depends on whether the
field is a built-in entity field or a custom schema property**:
  - Built-in fields (`id`, `lastModifiedBy`, `modifiedTime`, `ownerUserId`,
    `projectId`, `standard`, `version`, ...) use an **object**:
    `"fieldKey": {"path": "id", "key": "id"}`.
  - Custom schema properties (anything under the Object's `schema.properties`,
    e.g. `batch_id`, `status`) use a **flat string**, prefixed with
    `properties.`: `"fieldKey": "properties.batch_id"`. Not `{path, key}`,
    not just `"batch_id"` — the raw entity storage shape is
    `{id, properties: {...}, ...}` and this string is a literal dot-path into
    it, not a resolved binding.
  Getting this wrong (e.g. using `{path,key}` for a custom field, or omitting
  the `properties.` prefix) doesn't error — the column just renders empty.
  Discovered by adding one column through the builder UI's "+ Add Column" →
  "Enter Custom Value" on Field Key, then reading it back with
  `get_component` to see the shape UnifyApps actually saved.
- **Builder UI gotcha: the "Add Column" `+` can silently no-op.** Clicking it
  sometimes shows no dropdown at all — if that happens, wait ~2s and retry
  (it's the same rendering-lag issue as elsewhere in the builder, not a dead
  control). Once "Add Column" fires, it inserts an unbound "New Column 1" —
  click that row to open its config and set Field Key from there.
- **Table columns are added by a single CLICK on the target, not
  drag-and-drop.** Same for inserting new components onto the canvas in
  general — drag gestures are unreliable/misinterpreted (can select text
  instead of moving a block); click the item in the component picker with the
  target block/slot already selected.
- Once one column's exact shape is confirmed this way, adding the rest is
  much faster (and MCP-only, no more browser) via `edit_page_blocks` with the
  full `columns[]` array mirroring that shape — no need to repeat the UI
  dance per column.

**Wiring a button/row-action to call an automation, with row context
(confirmed, 2026-08-26 — MCP-only path confirmed via HAR capture the same
day).** UI events can't call an automation directly — there's no "Call
Automation" event action. Instead: a page or app-level **Data Source**
(`e_data_source`) wraps the call, and a button's `onClick` event triggers
*that*. Do this entirely via MCP, no browser needed:
1. **Create the Data Source with `save_data_source`**, scoped to the right
   level: pass a specific page's component id as `interface_page_id` (from
   `get_component`) so its `inputs` expressions can bind to that page's block
   state (e.g. a Table's `selectedRow`); pass `"e_global_<interfaceId>"` only
   for something that must be app-global (its state explorer — and therefore
   what its inputs can bind to — is limited to Environment
   Variables/User Context/Application/Location/Theme/Utilities, never page
   blocks). For calling an automation:
   ```python
   save_data_source(
     interface_page_id="<page component id>",
     context={"appName": "callables", "resourceName": "callables_call_automation"},
     inputs={"automationId": "<target automation id>", "version": "-1",
             "synchronous": False, "distributeLoad": False,
             "parameters": {"<param>": "{{ <expr> }}", ...}},
   )
   ```
   `save_data_source` defaults `run_behaviour` to `"manual"` — **do not
   override this to `"automatic"`** for anything that calls a real,
   cost-incurring automation. The builder UI's own default is "automatic",
   which executes the moment the associated component becomes visible *and
   re-executes whenever its dependent pills change* — that footgun is exactly
   why this tool flips the default. **The target automation must be
   `deploy_automation`-deployed**, not just saved as a draft, or the
   builder's schema-validation lookup fails with "Related
   DEPLOYED_WORKFLOW_DEFINITION not found" and the data source won't resolve
   at runtime.
2. **Wire the triggering block's event with `edit_page_blocks`**: on the
   target block (e.g. a Table row action), set
   `events: [{"eventType": "onClick", "targetId": "<rowActionId or block id>",
   "action": {"actionType": "controlDataSource", "executionType": "delay",
   "payload": {"dataSourceId": "<ds_id from step 1>", "method": "trigger"}}}]`.
   `targetId` is needed when the event belongs to a sub-element of the block
   (e.g. one specific row-action button on a Table) rather than the block
   itself.
3. **Binding a parameter to row/block context**: the expression syntax is the
   same one page blocks use elsewhere, e.g.
   `"{{ <tableBlockId>['selectedRow']['properties']['<field>'] }}"` for a
   Table's selected row, or `"{{ <variableId>['value'] }}"` for a page
   Variable's current value (a Variable's runtime state is nested one level
   under a `value` key, not the raw value itself — confirmed by clicking it
   in the builder's state explorer and reading back the resolved
   expression). A wrong key doesn't error, it just resolves to `undefined` —
   after saving, re-fetch with `get_data_source`/`get_component` and sanity
   check the bound expression looks right; if in doubt about a *new*
   component's state key (e.g. a TextInput's live value — unconfirmed at
   time of writing, guessed as `['value']` by analogy with Variable), ask
   for a HAR capture of clicking that key in the state explorer once rather
   than guessing blind.
4. **Deleting a stale/misconfigured data source**: `delete_data_source`. It
   does not clean up dangling references — if some block's `events` still
   points at the deleted id, that click will silently no-op; rewire or
   remove that event via `edit_page_blocks` in the same pass.
- The rest of this section (steps below) documents what was learned doing
  this by hand in the browser the first time, before `save_data_source` /
  `delete_data_source` existed — kept for context on *why* the tool is shaped
  this way, not as instructions to repeat in the browser.
5. Old manual step: **binding a parameter to row context** by clicking into
   the parameter's input field first (to focus it — the right-rail "State
   explorer" panel shows state for whichever input is focused), then
   clicking the desired node in the tree, e.g. `dataTable1` → `Selected Row`
   → `Properties` → `Batch Id`. This resolves to
   `{{ b_jv4IV['selectedRow']['properties']['batch_id'] }}` (the block id is
   used at runtime, not the display name). Typing the `{{ }}` expression by
   hand in the browser risked a stray duplicate `}}` from editor
   auto-bracket-pairing — moot now that this is set via `edit_page_blocks`
   MCP calls instead of a text field.
6. Old manual step: **binding to a page Variable** by creating one via "+"
   next to the page name → Variable (gives `pageVariables.var_XXXXX`,
   default type String). Its state explorer node needed one extra click to
   expand — click the node's chevron
   first to reveal a `Value` leaf, *then* click `Value` to bind
   (`{{ var_XXXXX['value'] }}`); clicking the variable's own name/row does
   nothing by itself.
7. A row-action button click does **not** guarantee the clicked row is
   `Selected Row` unless the Table's `rowSelection` is enabled and the click
   actually selects it — verify this in practice (unconfirmed at the time of
   writing) before relying on `Selected Row` for a table with
   `rowSelection: "NONE"`.
- Practical pattern for a **per-row "Retry"**-style action that needs a
  value only available interactively (e.g. an ephemeral tunnel URL that
  changes every session): **prefer a plain always-visible field over a
  Modal/ContextualDialog.** A Dialog needs an explicit open/close wiring
  (unconfirmed action shape at time of writing) on top of everything else,
  and the component picker's quick-insert for Modal/ContextualDialog does
  **not** give you a blank canvas — it inserts a whole templated skeleton
  (header Stack + body Stack, each a 3-column `Container` grid full of
  `__PLACEHOLDER__` slots, sometimes pre-filled with decorative
  `LottieAnimation`/`Loader`/`Typography` blocks) that still needs a real
  Input/Button placed into the actual placeholder slots — confirmed by HAR
  capture of someone picking it, twice, and getting only the
  loading-animation skeleton both times, no functional input. A simple field
  next to the table, always on screen, sidesteps all of that: add one
  `TextInput` block (confirmed shape below) whose live value the automation
  parameter binds to directly — no page Variable, no dialog, no confirm
  button needed at all.
  ```json
  {
    "component": {
      "componentType": "TextInput",
      "content": {"placeholder": "Enter Value",
        "addOns": {"label": {"value": "<label text>",
          "appearance": {"variant": "text-sm", "weight": "medium", "color": "text-secondary"}}}},
      "appearance": {"size": "md", "variant": "outlined"}
    },
    "displayName": "textInput1", "id": "b_XXXXX", "v": 0, "dpOn": [],
    "visibility": {"value": true}, "parentId": "<a real container in the render tree>"
  }
  ```
  Its live value is presumed bindable as `{{ b_XXXXX['value'] }}` by analogy
  with how a page Variable's leaf is named `['value']` — **unconfirmed**,
  verify by reading back the data source that binds to it (see point 3
  above) rather than trusting this blind.
- **Silent-failure mode: a block that exists in `blocks` but isn't reachable
  from `root_id`/`layout.header`/`layout.footer` via any parent's
  `content.blockIds` renders nowhere and is invisible** — no error, no
  warning, it just never shows up. This happened by hand in the browser
  (a `TextInput` ended up set as the page's `layout.header` in isolation,
  wrapped in a `Stack` whose own parent link never got attached to
  `root_id`, and the `TextInput` itself had `visibility.value: false` on top
  of that) — two independent reasons for the same symptom ("I added a field
  but nothing shows"). When building a page's blocks via `edit_page_blocks`,
  double-check: the new block's id appears in some ancestor's
  `content.blockIds` (or in a `slots.*.blockId` for a component with slots),
  the chain reaches `root_id` (or `layout.header`/`footer` if that's the
  intent), and `visibility.value` is `true`.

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

## File upload (page block) → automation processing

**`FileUpload` block — confirmed, 2026-08-26.** Block shape:
```json
{
  "componentType": "FileUpload",
  "content": {
    "label": "Upload File",
    "supportedFileTypes": ["*"],
    "allowDownload": true,
    "fileVisibility": "RESTRICTED",
    "selectionVariant": "single"
  },
  "appearance": {"uploadIcon": "SvgUploadCloud02"}
}
```
- The event that fires when a file finishes uploading is **`onFileUpload`**
  (confirmed by configuring it through the builder UI and reading the saved
  entity back — **not** `onFileUploaded`, which looks more natural but is
  wrong and fails silently: the block accepts it at save time with no
  validation error, but the event just never fires). For any block event
  whose exact string you're guessing, the safe method is the same one used
  here: configure it once through the real builder UI, then `get_component`
  to read back the real `eventType` string, rather than trusting a plausible
  camelCase guess.
- After upload, the block's bound value is `{{ <blockId>['value'] }}`,
  confirmed (via `JSON.stringify` in a Text block bound to it) to be:
  ```json
  {
    "id": "<blockId>", "content": {...same as above...}, "componentType": "FileUpload",
    "files": [
      {
        "id": "uppy-file/...", "name": "original-filename.csv",
        "url": "/api/file/download/__UNIFY_ENCR_...", "fileType": "csv",
        "size": 145, "type": "FILE", "mimeType": "text/csv",
        "referenceId": "file-upload-pageScopeKey__...", "publicAcl": false,
        "useExternalApi": false, "previewUrl": "blob:...", "hasError": false
      }
    ],
    "isUploading": false
  }
  ```
  Even with `"selectionVariant": "single"`, `files` is still an **array** —
  use `files[0]`. The practical bindings to wire into a Data Source /
  automation parameter are `{{ <blockId>['value']['files'][0]['url'] }}`
  (a platform-internal encrypted file reference, not a plain public URL —
  pass it through as-is, don't try to prefix it with a host) and
  `{{ <blockId>['value']['files'][0]['name'] }}`.
- Wiring pattern: on the FileUpload block, add an event
  `{"eventType": "onFileUpload", "action": {"actionType": "controlDataSource", "executionType": "delay", "payload": {"dataSourceId": "<id>", "method": "trigger"}}}`
  pointing at a manual-run Data Source that calls your automation with those
  two bindings as parameters.

**`csv_by_unifyapps_for_each_row_or_rows` — confirmed, 2026-08-26.** The
"Iterate over rows in CSV file" action. It's a **LOOP** node (same
loop/loopback/exit edge convention as `loop_for_each` — see the Conditionals
section above), not a one-shot bulk read:
```json
{
  "context": {"appName": "csv_by_unifyapps", "resourceVersion": 776, "resourceName": "csv_by_unifyapps_for_each_row_or_rows", "type": "APPLICATION"},
  "type": "LOOP",
  "fallbackMode": "STOP",
  "inputs": {
    "startFromRow": 1,
    "file": "{{ <fileUploadOrUrlSource> }}",
    "headerRow": true,
    "delimiter": ",",
    "columns": {"source": "colA,colB,colC", "ua:type": "mappedArray"},
    "batch": false,
    "batchSize": 100,
    "encoding": "UTF-8"
  }
}
```
- `columns.source` is a **plain comma-separated string** of column names
  (matching the CSV's header names when `headerRow:true`) — not a JSON array
  literal, despite the `mappedArray` wrapper type looking like it expects one
  elsewhere. The `Items` field shown in the builder UI can be left absent.
- `batch:false` (default) iterates one row per loop iteration; output
  `item` is `{colA: "...", colB: "...", colC: "..."}` per the `columns`
  names. Set **`batch:true` with a large `batchSize`** (e.g. 10000) to get
  the **entire file back as one array in a single iteration** instead —
  much simpler than accumulating across iterations when you just want "give
  me all the rows" (confirmed working: used to feed a whole parsed CSV into
  a single downstream `callables_call_automation` call with `rows:
  {{ <csvLoopNodeId>.outputs.item }}`).
- Discovered the confirmed field names (`file`, `columns.source`) the same
  way as other "Internal"-tagged connectors: guessed field values in the
  builder UI, saved, then read back via `get_automation` — `get_node_schema`
  alone wasn't enough to name the columns sub-fields precisely.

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
