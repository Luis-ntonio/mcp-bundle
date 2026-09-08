# UnifyApps — Agents

Read this when inspecting or editing **AI agents**, Tasks (topics), Tools
(global or task-scoped), governance, knowledge documents, or conversation
traces. Session / version / deploy rules live in [SKILL.md](SKILL.md).

ISA **content** (prompts, routing map, per-task instructions) is the
**isa-agent** skill — this file is platform mechanics only.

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

## Saving task instructions can silently delete the task's tools
`save_task_instructions` sends a `toolIds` list, and that list **replaces** the
task's tools. If you pass an empty/partial list, you drop tools.

**Always do this:**
```
existing = list_task_tools(topic_id)        # or list_tools(agent_id, topic_id)
save_task_instructions(..., tool_ids=[t["id"] for t in existing["tools"]])
```
Never call `save_task_instructions` without first reading the current tools,
unless the user has explicitly said they want to replace the tool list.

## ISA is a production agent
The ISA agent serves thousands of daily interactions across 16 markets.
`save_agent_instructions`, `save_task_instructions`, `add_automation_as_tool`,
`remove_task_tool`, `deploy_automation`, `deploy_agent`, and `set_tool_governance`
are **write operations with real consequences**.

**Confirm with the user before any write to a production agent.** Prefer a test
agent/topic. Reads (`get_*`, `list_*`, `whoami`) are always safe.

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

## Unconfirmed / gaps (agents)

- `remove_task_tool` — tries two conventions (bulk delete, then REST DELETE).
- `save_entity` — generic bulk save; for topics prefer `save_task_instructions`.
- Creating a **new Task**, **new agent**, or **new template** from scratch
  (edit/save of existing ones is confirmed; create is not).
- **Uploading a NEW knowledge file** — the S3 multipart binary upload (init →
  PUT parts → complete) isn't automated; `register_knowledge_from_source` only
  registers a doc from an already-uploaded `source`.
- Native UnifyApps `e_skill_ai_agent` / `e_mcp_server` entity types exist on
  the tenant and are not yet captured as a first-class workflow. See
  [platform.md](platform.md).
