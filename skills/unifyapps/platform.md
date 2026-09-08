# UnifyApps — Platform

Objects/tables, templates, changesets (UAT→PROD), entity encoding, and
cross-cutting gaps that don't belong to automations, agents, or applications.
Session / version / deploy rules live in [SKILL.md](SKILL.md).

## Entity responses are base64-encoded
`/api/entity/...` GETs return base64 JSON. The MCP decodes this transparently —
no action needed, but don't be surprised by it if debugging raw responses.

## Unify-side validation can reject a correct call
Some saves fail with server-side validation errors (e.g. `defaultTools invalid`).
That's a UnifyApps platform rule, not an MCP bug. Report the message; don't
retry blindly or "fix" the payload by guessing.

## Templates

**Templates** (reusable message/content templates)
```
list_templates()                 # name, id, channel
get_template(template_id)        # properties: name, channel, type, content, inputSchema
save_template(template_entity)   # full entity + version
```

## Objects / tables

```
list_projects()                  # pick a real project id — do not guess
create_object(..., project_id=N) # N from list_projects; never rely on the default
get_object(id) → add_object_column(...)   # safe, one column at a time
query_object_records(object_id)  |  delete_object(object_id)
```

`delete_object` exists. There is **no** `create_project` in the MCP — the
project must already exist in the UI.

### Project scoping (confirmed, Ricardo Malca 2026-08-27 + UI 2026-09)

- `create_object` has `project_id` with **MCP default `20`**. That default is
  not a real project in every tenant (review tenant had 15/16, not 20). Always
  `list_projects` first and pass an id that exists. A silent default can land
  the object in an invalid or foreign project.
- Unique keys work (`uniqueKeyFields`, `uniqueKeySupported: true` on MONGO).
- New objects are born `auditable: false` and `versioningEnabled: false`. The
  MCP does not expose those as `create_object` params — do not assume an audit
  trail exists.

### Schema writes — never trust HTTP 200 (B1)

The platform can **discard fields silently**: `update_object_schema` accepted
`metadata.dateFields`, returned 200, bumped `version`, and sent back
`dateFields: []` (2/2 objects). String columns are not enough for date
semantics; the server may drop the declaration instead of erroring.

**Agent rule:** after any schema write, `get_object` and **diff** what you
sent vs what came back. If a field vanished, report a warning — do not treat
the save as proof it stuck. Same class of bug as any other metadata the
server strips.

Related:
- `nameField` comes back **duplicated** inside `metadata.searchableFields`
  (3/3). Deduplicate before the next save or the list grows each edit.
- `update_object_schema` needs **two mirrored copies** of the column schema
  (`input.schema.properties` and `schema.schema.properties`). If they diverge,
  the update **silently corrupts** the object. Prefer `add_object_column` /
  `remove_object_column`, which keep both copies in sync.
- `add_object_column` is read-before-write on `version`. Two parallel calls on
  the **same** object will stomp each other — serialize per object.

`generate_json_schema(sample)` is still useful to draft properties; it does
not replace the post-save diff.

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

## Native UnifyApps MCP / skills

The tenant exposes native `e_mcp_server` and `e_skill_ai_agent` entity types —
UnifyApps has its own MCP/skill concepts. Worth exploring before extending the
reverse-engineered MCP much further; an official path may already exist.

## Unconfirmed / gaps (platform)

- **Downloading the changeset zip** — `export_changeset` triggers the export,
  but retrieving the actual password-zip download URL wasn't captured; the
  download and the PROD import remain manual UI steps.
- Creating a **new template** from scratch is not confirmed (edit/save of
  existing ones is).
- No `create_project` / no native date-column type via MCP (date semantics on
  `string` columns were silently dropped — see B1 above).
- UnifyApps **CO_PILOT** (natural-language authoring) exists in the tenant and
  is **not** exposed by this MCP. Do not claim the MCP can "build from NL"
  through that module.
- MCP now requires `create_object.project_id` (no default 20). Still open:
  request/response schema-write warnings (B1), `add_object_columns` bulk,
  native date columns, `create_project`.
