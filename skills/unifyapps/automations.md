# UnifyApps — Automations

Read this when creating, editing, testing, debugging, or deploying **automation
graphs** (nodes, edges, triggers, runs). Session / version / deploy rules live
in [SKILL.md](SKILL.md). Agent registration of an automation as a tool lives in
[agents.md](agents.md). App buttons that *trigger* an automation live in
[applications.md](applications.md).

## Creating an automation (project scope — confirmed gap)

`create_automation` accepts optional `project_id` / `tags`. If create still
lands in the global bucket (typical project `0`), the MCP relocates with
`update_automation_meta`. Prefer passing `project_id` from `list_projects`.

**Move + tags:** `update_automation_meta(id, project_id=…, tags=…)` —
`save_automation` still does not send those fields.

**Delete:** `delete_automation(id)` — irreversible; confirm with the user
first.

`nodes` / `edges` on `create_automation` are untyped (`items: {}`). Do not
invent a graph: `get_automation` on a working flow in the same tenant and
mirror nodes/edges/`resourceVersion`, or start empty (`draft: true`) and
shape it via `get_automation` → mutate → `save_automation`.

## Graph gotchas (CALL_WORKFLOW + HTTP body)

### Nested Call automation nodes need `CALL_WORKFLOW`
`callables_call_automation` nodes must use `"type": "CALL_WORKFLOW"` and a real
`context.resourceVersion` (copy from a working caller). `"type": "ACTION"` still
renders as “Call automation” in the UI but fails at runtime. See
**Calling another automation** below.

## Custom HTTP nodes — `bodySchema` + correct START output paths (confirmed)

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

#### A2) Empty HTTP node → structures from a JSON sample (HAR 2026-09-08)

Connector: `custom_http_endpoint` / `custom_http_endpoint_execute` (Execute
REST request). `list_app_actions("custom_http_endpoint")` also lists GraphQL,
SOAP, multipart, streaming — this HAR is REST only.

A freshly dropped node has **no** Payload and **no** Response Structure.
`get_node_schema` lists `responseSchema` but **not** `bodySchema` in
`input.schema.properties` — both are `SchemaGeneratorField` widgets in
`input.layout` (UI empty-state: Add Field / **Use Code Snippet** / Map from
step). The snippet infer is **client-side**; this HAR never called
`/api/utility/json/generateJsonSchema`.

Observed on node `n_cvhpB` in `QA Console | Case Trace Node IO`:

| Moment | Node `inputs` | Output picker (`POST .../lookup/output-schema/with-errors`) |
|---|---|---|
| Just added | no `bodySchema`, no `responseSchema` | `dynamic: true` — `result` empty object + `status` integer |
| Snippet `{"example": …}` on Response Structure | `responseSchema` with `example: string` | `result.example` + `status` |
| Snippet `{"test": …}` on Payload | `bodySchema` with `test: string` — still **no** `body` | output unchanged |

Saved schema shape (what to write on the node):
```json
{
  "type": "object",
  "additionalProperties": false,
  "required": ["test"],
  "properties": { "test": { "type": "string", "title": "Test" } }
}
```

MCP: `generate_json_schema({"test": "x"}, http_node=True)` → put on
`inputs.bodySchema`. Same for `{"example": "x"}` → `inputs.responseSchema`.
Raw `generate_json_schema` (no `http_node`) omits `title` / `required` /
`additionalProperties`. Schema-only is not a payload: also set
`inputs.body` (`{"test": "{{ … }}"}`) or the POST still sends an empty body.

Downstream expressions after `responseSchema`: `{{ n_cvhpB.outputs.result.example }}`
and `{{ n_cvhpB.outputs.status }}`.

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

## Common workflows — node catalog & storage actions

**Finding the real action catalog of a connector, and its exact input schema
(confirmed, 2026-08-26; list-actions URL 2026-09-08 HAR).** `get_node_catalog`
only lists one row per connector/app (e.g. one row for `storage_by_unifyapps`)
— it does **not** expose the individual actions inside it. MCP:
`list_app_actions(app_name)` then `get_node_schema(app_name, resource_name)`.
The builder calls:

`GET /api/workflow-builder/node/<appName>/resources?resourceType=ACTION`

(e.g. `.../node/callables/resources`, `.../node/if_else/resources`) then
`GET /api/workflow-builder/node/<appName>/resource/<resourceName>` for the
full action schema (this is the same data `get_node_schema` already wraps).
If `list_app_actions` is empty, pick the action once in the UI and read
`context.resourceName` via `get_automation`.

**Amazon S3 (HAR 2026-09-08, `har/amazons3Node.har`) — displayName ≠
resourceName.** `list_app_actions("amazon_s3")` is the App & Action picker
(13 actions). Do not slug the UI label:

| UI (`displayName`) | `resourceName` |
|---|---|
| Create bucket | `amazon_s3_create_bucket` |
| Get bucket region | `amazon_s3_get_bucket_region` |
| List files in bucket | `amazon_s3_list_files_in_bucket_batch` |
| Copy file | `amazon_s3_copy_file` |
| Delete file | `amazon_s3_delete_file` |
| Download file | `amazon_s3_download_file_content` |
| Generate presigned URL | `amazon_s3_generate_presigned_url` |
| Get file ACL | `amazon_s3_get_file_acl` |
| Get head of file | `amazon_s3_get_head_file` |
| Get raw file | `amazon_s3_get_raw_file` |
| Read file content as string | `amazon_s3_read_file_content` |
| Upload file | `amazon_s3_upload_file` |
| Fetch bucket Names | `amazon_s3_fetch_bucket_names` |

UI groups (Buckets / Files / Others) are **not** in the API. Only
`tags: ["File"]` on Download / Read as string / Upload. Triggers exist
but are a different `resourceType`: `amazon_s3_on_new_file_realtime`,
`amazon_s3_on_new_file_polling`.

`get_node_schema("amazon_s3", "amazon_s3_get_file_acl")` matches the
Input/Output tabs. Node `inputs` keys (not UI labels):

- required: `bucketName`, `objectName` ("File path in bucket")
- optional: `region` (defaults from the connection; UI `us-east-1`)

Output properties: `Owner.{DisplayName,ID}`,
`AccessControlList.Grant[].{Grantee.{Type,ID,DisplayName,URI,EmailAddress},Permission}`.

Bucket/file dropdowns in the builder call **helper** resources that are
**not** in the picker: `amazon_s3_fetch_buckets`,
`amazon_s3_fetch_bucket_objects` via `POST /api/lookup`
`lookupType: CONNECTOR_OBJECT_NAME`. Don't put those helpers on a node.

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
list_runs(workflow_id)                       # recent runs: STATUS, timing, FAILURE_COUNT
get_run_node_executions(run_id, workflow_id, deployed_workflow_id, test=False)
                                              # per-node: status, skipped, retries
get_executed_definition(deployed_workflow_id) # the exact graph that run executed
```
- **The run table is time-windowed.** `list_runs` defaults to the last **7 days**
  (`days` param). If it comes back empty, that usually means the window is too
  narrow, NOT that there are no runs. Retry with a larger `days` (e.g. 30) before
  concluding there are none.
- Results newest-first. A run with a non-zero `FAILURE_COUNT` or non-success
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
- **Failed-node error text** (HAR 2026-09-08, run UI).
  `list_runs` / `get_test_run_status` / `get_run_node_executions` do **not**
  carry the message. The builder loads it with:

  `POST /api/lookup?ByKeys=WORKFLOW_VARIABLE`

  ```json
  {
    "type": "ByKeys",
    "lookupType": "WORKFLOW_VARIABLE",
    "keys": ["<runId>.<runId>.<nodeId>"],
    "options": {
      "startTime": <runStartMs>,
      "endTime": <runEndMs>,
      "workflowId": "<automationId>"
    }
  }
  ```

  The MCP **`lookup`** tool is a pass-through to that endpoint (query string
  optional if `type`/`lookupType` are in the body). The message lives at:

  `response.objects.<runId>.<runId>.<nodeId>[]` entries with `"type": "outputs"`
  → `payload.message` and `payload.rootCauseMessage`
  (`payload.errorCode`, `payload.errorId` also present).

  Confirmed example: node `hxtR4` on run `6a9f6186ec17de74352e3357`,
  workflow `67850d225384a9541846f5b9` →
  `"CollectSlotTerminated: Another Tool Invoked"`.
  That string is a Collect Slots abort (another tool was invoked while slots
  were open), not a missing stack. Replays after the run ages out come back
  as `inaccessibleObjects` with empty `objects` — use a fresh failed run.

  MCP: `get_run_node_error(run_id, node_id, workflow_id)` wraps this lookup.
  Aged-out runs return `inaccessibleObjects`. For **Code-node** throws with
  no HTTP, try that first; if empty, bisect via `initiate_test`.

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

## Code nodes (IMPORTANT)

Code-transform nodes (`code_by_unifyapps_javascript`, `_python`, `_groovy`) have
**three separate concerns** that are easy to conflate:

1. **The code** — how you assign `result` (language-specific; see below).
2. **The node config** — `inputs.input` / `inputs.output` JSON Schema + `parameters`
   bindings. Getting this wrong means the **builder UI won't show parameters** and
   downstream expressions fail at runtime.
3. **Downstream paths** — how other nodes read this node's outputs
   (`{{ <nodeId>.outputs.result.<field> }}`).

### Output conventions — the code itself

Code-transform nodes do **not** return values the normal way. Each node declares
named **output variables** in `inputs.output`, and the code must expose them
per language. The keys **must match the declared output property names**. Getting
this wrong = silent no-output, not an error.

#### JavaScript — assign global `result`, no `return`, no `const`/`let`
```javascript
result = { product: resp };
```
#### Python — module-level `result` dict, no `return`
```python
result = { "result_encoded": encoded }
```
#### Groovy — DO use `return`, returning a Map
```groovy
return ["llm_response_for_function_call": llmResponse]
```

| Language | Mechanism | `return`? |
|---|---|---|
| JavaScript | `result = { ... }` (global, no declaration) | No |
| Python | `result = { ... }` (module-level dict) | No |
| Groovy | `return [ ... ]` (Map) | Yes |

Inputs arrive as pre-bound variables (`products`, `items`, `query`, …) — reference
them directly; they're injected from `inputs.parameters`, not read from
args/stdin. Never rewrite a `result = {...}` into a `return` (or vice-versa) —
it silently breaks the node.

### Node configuration — input/output schema + parameters (confirmed)

**Reference node:** `n_O9ZUW` ("JS Products in context") in automation
`67062c3bdd29271951219f18`. Copy this shape when scripting Code nodes — minimal
schemas (`properties` only, no `required`/`title`) often **work in the API** but
break the builder (parameters invisible) and fail at runtime when bindings can't
resolve.

**Required shape under `inputs`:**

```json
{
  "output": {
    "type": "object",
    "additionalProperties": false,
    "required": ["product"],
    "properties": {
      "product": { "type": "array", "items": { "type": "string" }, "title": "Product" }
    }
  },
  "input": {
    "type": "object",
    "additionalProperties": false,
    "required": ["products", "items"],
    "properties": {
      "products": { "type": "string", "title": "Products" },
      "items": { "type": "array", "items": { "type": "string" }, "title": "Items" }
    }
  },
  "code": "result = { product: resp };",
  "isAsync": false,
  "parameters": {
    "products": "{{ 7elhS.outputs.result.product_name }}",
    "items": {
      "source": "{{ Dbe0h.outputs.items }}",
      "ua:type": "mappedArray",
      "items": "{{ Dbe0h.outputs.items[0] }}"
    }
  }
}
```

**Rules (confirmed):**

| Piece | Requirement |
|---|---|
| `input.properties` | One entry per parameter the JS/Python/Groovy code reads as a variable. Each needs **`type` and `title`** — never `{}` or type-less stubs. |
| `input.required` | List **every** input property name (can be `[]` on working nodes like `n_pTcLg`, but listing all names is safer). |
| `input.additionalProperties` | `false` |
| `output.properties` | One entry per key in `result = { ... }`. Each needs `type` **and** `title`. |
| `output.required` | List **every** output property name. |
| `output.additionalProperties` | `false` |
| `parameters` | Keys must match `input.properties` keys exactly. Values are either expression strings or structured objects (see below). |
| `context.resourceVersion` | Pin `0` (seen on working nodes). |
| `subTitle` | `"Code by UnifyApps"` (cosmetic but matches builder convention). |

**Why the builder shows input names but Parameters/bindings are blank (confirmed via
`get_node_schema("code_by_unifyapps","code_by_unifyapps_javascript")`):**

The bottom **Parameters** panel is **not** a separate manual form. It is generated
at runtime by `parameters_loader` → `getGeneratedSchema`, which reads
`inputs.input` and renders widgets for `inputs.parameters`. If
`input.properties.<name>` is `{}` (no `type`, no `title`), the API may still store:

```json
"parameters": {
  "timelineRaw": "{{ _TRACE1.outputs.result.timeline }}",
  "traceTitle": "{{ _TRACE1.outputs.result.title }}"
}
```

…but the builder **cannot display those bindings** — you see "Timeline Raw" /
"Trace Title" labels (from camelCase) with empty mapping fields and an empty
Parameters section. This is exactly what `_CODE2` looked like in
`sendAndObserve` before the v7 schema fix (automation `6a94abf7b41e3961cdd90feb`).

**Anti-pattern (invisible bindings):**
```json
"input": {
  "type": "object",
  "properties": {
    "timelineRaw": {},
    "traceTitle": {}
  }
}
```

**Working pattern (copy `n_pTcLg` / `_bXhMp` for scalars, `n_O9ZUW` for arrays):**
```json
"input": {
  "type": "object",
  "additionalProperties": false,
  "required": ["timelineRaw", "traceTitle"],
  "properties": {
    "timelineRaw": { "type": "string", "title": "Timeline Raw" },
    "traceTitle": { "type": "string", "title": "Trace Title" }
  }
},
"parameters": {
  "timelineRaw": "{{ _TRACE1.outputs.result.timeline }}",
  "traceTitle": "{{ _TRACE1.outputs.result.title }}"
}
```

Prefer `type: "string"` for upstream scalar/object fields passed into JS — the
platform stringifies objects; parse in code if needed (`JSON.parse` or
`typeof x === 'object'`). Use `type: "array"` + `mappedArray` parameters only
when the input schema declares an array (see `n_O9ZUW`).

**Parameter binding shapes:**

- **Scalar / expression** — map an upstream field directly:
  `"products": "{{ upstream.outputs.result.foo }}"`
- **Literal** — plain string is OK for constants:
  `"traceText": "Trace aún no indexado — pulsa Actualizar trace."`
- **Array / list from upstream** — use the `mappedArray` object (don't guess a
  flat expression if the input schema declares `type: array`):
  ```json
  "items": {
    "source": "{{ Dbe0h.outputs.items }}",
    "ua:type": "mappedArray",
    "items": "{{ Dbe0h.outputs.items[0] }}"
  }
  ```
- **Whole upstream result blob** — when passing an entire child-callable or HTTP
  response object into JS, bind the **root** result, not a sub-field:
  `"messagesRaw": "{{ _MSG1.outputs.result }}"` ✓ (ends at `.result`, no field
  suffix). This is **not** the flat-path bug — the anti-pattern is skipping
  `.result` entirely, e.g. `{{ _MSG1.outputs.items }}` ✗.
- **Object blob from a child callable** — input schema `type: string` (not bare
  `{}`), parameter as above; parse in JS if needed (confirmed in QA Chat Manual
  `sendAndObserve` `_CODE1`/`_CODE2`, v7).

When generating nodes programmatically, **never** emit empty property stubs
like `"timelineRaw": {}` — always `{ "type": "<type>", "title": "<Label>" }`,
plus `required`, and `additionalProperties: false` on both schemas.

### Referencing Code node outputs downstream (confirmed)

Code node outputs are **always** under `.outputs.result.*`, not flat
`.outputs.*`:

```text
{{ n_O9ZUW.outputs.result.product }}     ✓  (confirmed in 67062c3bdd29271951219f18)
{{ n_O9ZUW.outputs.product }}          ✗  (binding fails → node STATUS: FAILED)
```

Same rule applies when a Code node feeds another Code node, an IF condition, a
STOP node, or a `callables_call_automation` parameter:

```text
{{ _CODE1.outputs.result.messagesText }}
{{ _PACK0.outputs.result.reply }}
```

**Child callables** (`callables_call_automation`) follow the same convention:
`{{ _CALL1.outputs.result.reply }}`, not `{{ _CALL1.outputs.reply }}`.

**Storage fetch nodes** (`storage_by_unifyapps_fetch_records`) use
`{{ <nodeId>.outputs.objects }}` — not `.outputs.result.*`. Same for API START
bodies: `{{ n_start.outputs.body.casoDeUso }}`.

Do **not** invent paths unless you've read them from a working node in the same
tenant via `get_automation`.

**Skipped-branch gotcha:** if an upstream node was skipped (e.g. `_CALL1` when
`observeOnly=true`), any expression that references its outputs will fail — even
on a branch that "shouldn't" use them. Split pack/merge nodes by branch, or use
separate STOP nodes that only reference the pack node that actually ran on that
branch. Do not rely on `||` fallbacks across skipped node outputs unless confirmed
in the builder.

### Auditing Code nodes (QA Console pattern)

Script: `scripts/audit_code_node_schemas.py` — scans Code nodes in the QA Console
app + QA Driver agent automations for empty `{}` input properties, missing
`required`/`additionalProperties`, and flat `.outputs.<field>` paths (missing
`.result.`). Report: `scripts/_audit_code_nodes_report.json`.

**QA Console / QA Driver audit (Sep 2026, post–sendAndObserve v7):**

| Automation | ID | Code-node issues | Action |
|---|---|---|---|
| sendAndObserve | `6a94abf7…` | None (v7 fix OK) | — |
| startConversation | `6a87b2c1…` | No Code nodes | HTTP paths use `.outputs.result.*` ✓ |
| sendMessage | `6a87b2ca…` | No Code nodes | HTTP paths use `.outputs.result.*` ✓ |
| closeConversation | `6a87b2c9…` | No Code nodes | HTTP paths use `.outputs.result.*` ✓ |
| pingCloudflare | `6a9091ea…` | No Code nodes | — |
| Conversation API | `6a8dab06…` | 3 JS nodes missing `output.required` | Works deployed; cosmetic schema gap |
| observability messages | `69c3712f…` | Platform Groovy node missing `required` | Platform-owned; don't patch locally |
| trace timeline | `680cdbca…` | Platform Groovy nodes | Platform-owned; paths OK from child calls |

App data sources (`sendAndObserve`, `refreshObserve`) call automation
`6a94abf7…` with correct parameter wiring — no Code-node path issues there.

Re-run after any scripted automation change:
`python scripts/audit_code_node_schemas.py`

## CSV iterate-rows node (used after a page FileUpload)

The **FileUpload block** itself is in [applications.md](applications.md).
This is the automation-side loop that processes the uploaded file.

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

## Unconfirmed / gaps (automations)

- Other branch/parallel constructs (switch / parallel) were **not** captured;
  if needed, capture the builder creating one and mirror its shape.
- `validate_automation` does **not** verify that `resourceName` exists.
- Helpers/Internal `resourceName` values: try `list_app_actions(app_name)`
  before guessing. Switch/parallel graph authoring from scratch is still
  uncaptured.
