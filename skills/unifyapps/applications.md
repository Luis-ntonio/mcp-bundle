# UnifyApps — Applications

Read this when building or editing **low-code apps**: app shell, pages, layout
blocks, navigation, data sources, UI events, deploy. Session / version / deploy
rules live in [SKILL.md](SKILL.md).

A page button does **not** call an automation directly — it triggers a Data
Source that wraps `callables_call_automation`. The automation graph itself is
in [automations.md](automations.md).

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

  **2026-09-08 Overview HARs:** `qa-console` now has `metadata.logo` and
  `har/overview application.har` (UAT
  `/p/0/interfaces/qa-console/overview`) loads Test Cases. The only HTTP
  failure there is `GET /api/entity/e_theme/e_6966190f3d99d61567a86ad3`
  → 404 `Entity not found` — a **tenant-wide dangling theme id** (same 404
  while editing page styles). It does **not** blank Overview.

  **Reactor Overview crash is real, and it is not an API 4xx/5xx.**
  `har/overview application with error.har` is PROD
  `ai-agents.prod.belcorp.biz/.../interfaces/reactor/overview`. Builder and
  the published app (Login) work; the Applications **Overview tab** shows
  the platform error boundary (`Something went wrong` / `Failed to load`).
  The document HTML is 200 and does **not** contain that copy — React
  hydrates, then throws. Every `/api/*` in the capture is 200 (encrypted
  logo files 303). Reactor already has `metadata.logo`.

  Cause (same session as `har/delete a page.har`): after deleting page
  `e_6a99cb60ad14a21ce8f3335e`, the builder's own `postUpdateEntities`
  **left that id in `properties.paths.f_root.children`** while removing it
  from `navigation.primary`, `interfacePageIdVsSlugMap`, and
  `entityDetailsMap`. `_counter._pageCount` stayed at 4. Overview walks the
  path tree and reads `entityDetailsMap[id]` / the slug map without a
  null-check; Builder and Preview/runtime use `navigation.primary` +
  `defaultPageId`, which were cleaned, so they keep working. Fix is a
  hierarchical UPDATE on `e_interface` that drops the ghost id from
  `paths.f_root.children` (and optionally decrements `_pageCount`). Do not
  treat the captured delete payload as Overview-safe — mirror it **and**
  strip `paths`. Weaker alternate (not required to explain this crash):
  Reactor `theme` is `{customColors:["#D5B337FF"]}` with no
  `defaultThemeId`; qa-console has a `defaultThemeId` even though the
  theme 404s.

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

**Block appearance styles — backgrounds & borders (confirmed, 2026-09-03).**
Styles live under `component.appearance.styles` (layout tokens like `w-full`,
`gap-md`, `p-lg` go here too). For **background colors** on page blocks
(`Stack`, `Typography`, etc.):

| Approach | Saved shape | Renders? |
|---|---|---|
| Custom hex (builder "Custom color" picker) | `"backgroundColor": {"custom": "#AF6AFE"}` or 8-digit `#RRGGBBAA` (HAR 2026-09-08: `"#F4ECFFFF"` on a Stack) | **Yes** |
| Plain hex string | `"backgroundColor": "#AF6AFE"` | **No** — saves but page stays white |
| Theme token string | `"backgroundColor": "bg-violet-50"` | **Unreliable** — often no visible change |
| Wrong property name | `"background": {"all": "bg-violet-50"}` | **No** — ignored entirely |

**Rule:** for any non-default background color, always use
`backgroundColor: {"custom": "<#RRGGBB or #RRGGBBAA>"}`. If a scripted edit
"saved" but the preview is still all white, `get_component` the block and check
whether the value came back as a bare string or a theme token — the builder may
normalize manual hex entry into a token that doesn't paint. Re-save with the
`{"custom": ...}` wrapper.

**Borders** — same `styles` object, separate keys (not a single `border` key):
```json
"styles": {
  "borderWidth": {"all": "border"},
  "borderColor": {"all": "border-tertiary"},
  "borderRadius": {"all": "rounded-md"},
  "padding": {"all": "p-md"}
}
```
`border: {"all": "border"}` does **not** render borders on blocks — use
`borderWidth` + `borderColor`.

**Typical page restyle pattern (QA Console, Belcorp lilac palette):** set
`backgroundColor` on the page root `Stack` (`root_id`), column `Stack`s, and
highlight `Typography` cards — then `deploy_application`. Reference palette
(scripts `apply_qa_console_belcorp_palette.py`,
`build_chat_manual_send_and_observe.py`):

| Role | Hex (`custom`) |
|---|---|
| Page/workspace background | `#F7F1FF` |
| White panel | `#FFFFFF` |
| Lilac panel | `#F4ECFF` |
| Soft info card | `#FFF9FF` |
| Accent card | `#EBDDFF` / `#F0E2FF` |

Minimal helper when scripting:
```python
def set_bg(blocks, block_id, color):
    styles = blocks[block_id]["component"].setdefault("appearance", {}).setdefault("styles", {})
    styles["backgroundColor"] = {"custom": color}
```

After `edit_page_blocks`, **deploy** — style-only edits don't show in preview
until `deploy_application(interface_id)`.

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
   block's event (or a Data Source On-Success callback — see below) can carry
   a `navigateToPage` action:
   ```json
   {"eventType": "onClick", "action": {"actionType": "navigateToPage",
     "payload": {"history": "push", "pageId": "<e_component id>",
                 "target": "_self",
                 "pageInputs": {"<key>": "{{ <expr> }}"}}}}
   ```
   **`payload.pageId` is the destination page's `e_component` id** (e.g.
   `"e_6a99aea54ae63c6a8872bc86"`), same as nav-menu entries — confirmed
   2026-09-03 via a builder-saved Data Source `callbacks.successEvents`
   entry and multiple live apps (WM / replenishment). Do **not** put the
   slug here (`"dashboard"`); the builder writes the component id. Older
   notes that claimed slug-vs-id were wrong for this path. `pageInputs`
   passes data to the destination page — readable there via
   `pageInputs['<key>']` bindings.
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

**Delete a page (HAR 2026-09-08, `har/delete a page.har`, Reactor PROD).**
`POST /api/entity/create-update-or-delete/hierarchical` with
`requestType: "DELETED"`, `entity: {id, entityType: "e_component"}`, plus
`parentEntities: [{type: "e_interface", id: "<appId>"}]` and
`postUpdateEntities: [<full e_interface after removing that page from
navigation / paths / slug map / entityDetailsMap>]`. The builder also sent
`ignoreVersion: true`. MCP `hierarchical_entity` today only sends
entity + requestType — do **not** assume a bare DELETED drops nav entries;
mirror this payload or UPDATE the app nav after. **Also strip the deleted
id from `paths.f_root.children`.** The captured builder `postUpdateEntities`
did **not** — slug map / `entityDetailsMap` / `navigation.primary` were
cleaned, `paths` still listed `e_6a99cb60ad14a21ce8f3335e`, and that is
what blanks the Overview tab (see Overview crash note above). Sidecar 500s
in that HAR (`callables_call_automation` `68fcad84dede0b5c299e1cc8` →
`DEPLOYED_WORKFLOW_DEFINITION_MAPPING … not found`) are Interface
Copilot / page-score, **not** the delete itself (delete returned 200).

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
   target block (e.g. a Button or Table row action), put `events` as a
   **sibling of `component`** (block-level), **not** inside
   `component.events` — nesting under `component` silently no-ops the click
   (confirmed 2026-09-03 on Reactor Login):
   ```json
   {
     "id": "b_btn",
     "parentId": "b_card",
     "component": {
       "componentType": "Button",
       "content": {"type": "default", "value": "Ingresar"},
       "appearance": {"color": "brand", "size": "md", "variant": "solid"}
     },
     "events": [{
       "id": "evt_login",
       "eventType": "onClick",
       "action": {
         "id": "act_login",
         "actionType": "controlDataSource",
         "payload": {"dataSourceId": "<ds_id>", "method": "trigger"}
       }
     }],
     "visibility": {"value": true},
     "dataSourceIds": ["<ds_id>"]
   }
   ```
   `targetId` is only needed when the event belongs to a sub-element of the
   block (e.g. one specific row-action button on a Table), not the block
   itself. Prefer omitting `executionType: "delay"` unless a live app you
   copied from uses it — working builder-saved buttons often don't have it.
3. **Post-callable redirect / On Success = `callbacks.successEvents` on the
   Data Source** (confirmed 2026-09-03 — builder UI "Events → On success"
   read back via `get_data_source` after a manual save). This is how you do
   "when the callable finishes successfully, go to page" — **not** by
   putting `navigateToPage` on the button, and **not** via a top-level
   `properties.events` array (that field is ignored by the builder/runtime).
   Shape:
   ```json
   "callbacks": {
     "successEvents": [{
       "id": "evt_8Hx9a",
       "eventType": "onSuccess",
       "action": {
         "id": "act_H5x0b",
         "actionType": "navigateToPage",
         "payload": {
           "pageId": "<destination e_component id>",
           "target": "_self",
           "history": "push",
           "pageInputs": {
             "username": "{{ <ds_id>['username'] }}"
           }
         }
       }
     }],
     "failureEvents": []
   }
   ```
   Set it with `hierarchical_entity` (`request_type: "UPDATED"`) on the
   `e_data_source` — merge the full current properties, replace/add
   `callbacks`, and **omit** any leftover `events` key. Flow:
   Button `onClick` → `controlDataSource` → automation runs → DS
   `callbacks.successEvents` → `navigateToPage`. The button itself stays a
   thin trigger. `onSuccess` here means the Data Source call completed (the
   automation returned), not a business-level `ok: true` field — if you need
   that gate, add a `runCondition` on the success action, or make the
   automation fail on bad credentials.
4. **Binding a parameter to row/block context**: the expression syntax is the
   same one page blocks use elsewhere, e.g.
   `"{{ <tableBlockId>['selectedRow']['properties']['<field>'] }}"` for a
   Table's selected row, `"{{ <textInputBlockId>['value'] }}"` for a
   TextInput's live value (**confirmed** 2026-09-03 — Login DS
   `{{ b_user['value'] }}` / `{{ b_pass['value'] }}` worked end-to-end), or
   `"{{ <variableId>['value'] }}"` for a page Variable. Also set matching
   `dpOn` / `dP` on the Data Source (builder does this when you pick pills):
   ```json
   "dpOn": [{"id": "b_user", "p": ["b_user['value']"]}],
   "dP": [{"p": "inputs.parameters.username"}]
   ```
   A wrong key doesn't error, it just resolves to `undefined` — after
   saving, re-fetch with `get_data_source`/`get_component` and sanity-check.
5. **Deleting a stale/misconfigured data source**: `delete_data_source`. It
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
  Live value binds as `{{ b_XXXXX['value'] }}` (confirmed). **Wrong shapes
  that render as `[object Object]` / `undefined`:**
  - TextInput `placeholder: {value: "..."}` or top-level `label: {value}` —
    must be string placeholder + `addOns.label`.
  - Button `content.text: {value: "..."}` — must be
    `content: {"type": "default", "value": "<label>"}` with
    `appearance.variant` / `color` / `size` (not `content.variant`).
  - Typography `content.text: {value, variant}` — must be
    `content: {"type": "PLAIN_TEXT", "value": "..."}` with variant/weight/
    color under `appearance`; dynamic bindings use `dP: [{p: "content.value"}]`.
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

## FileUpload block (page → automation)

The CSV iterate-rows **automation** node is in [automations.md](automations.md).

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

## Unconfirmed / gaps (applications)

- i18n (`e_i18n_namespace`), custom components (`e_custom_component`), page
  templates, and domain mapping weren't fully captured. Overview loads
  `POST /api/entity/e_i18n_namespace` filtered by `interfaceId` + locale
  (HAR 2026-09-08) — read exists; write of a new namespace was not the
  goal of that capture.
- `showNotification` and `submitForm` event `actionType`s were seen in the
  wild but not captured with their full `payload` shape.
- `controlBlockMethod` method names are likely block-type specific;
  unconfirmed which methods exist on which `componentType`s.
- Building rich page `blocks` trees from scratch is unreliable — always
  `get_component` on an existing page and mirror its structure.
- `har/create datasource for app with events trigger on success and failure.har`
  created then deleted a stub `e_data_source` (`storage_by_unifyapps` only,
  `e_global_qa-console`); On success/failure `callbacks` never appeared in
  an API body. Keep using the 2026-09-03 `callbacks.successEvents` shape.
- No MCP `delete_page` helper that sends `parentEntities` /
  `postUpdateEntities`. No MCP `list_agents` (builder aggregation is in
  `har/Agents list.har`: `entityType: ai_agent`).
