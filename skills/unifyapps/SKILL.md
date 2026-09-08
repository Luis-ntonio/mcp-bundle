---
name: unifyapps
description: Domain knowledge for the UnifyApps MCP (internal API). Session/VPN, versioned saves, and where to read automations, agents, applications, or platform modules. Use when working with UnifyApps, ISA mechanics (not ISA prompt content), automations, HTTP nodes, IF_ELSE, code nodes, runs, agents, tasks, topics, tools, governance, knowledge, conversation traces, applications, pages, layouts, data sources, objects, templates, or changesets.
---

# UnifyApps

Drive UnifyApps via the `unifyapps` MCP (internal API, no public contract).
Needs corporate VPN and a valid `_at` session cookie.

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

1. **Check the session** — `whoami`. If `auth_failed`, tell the user to refresh
   `UNIFYAPPS_COOKIE` from DevTools; do not keep retrying.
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

## Reporting style

Be concrete about confirmed vs guessed. Show the actual server message on
write failure. Don't invent endpoint shapes.
