# workato-mcp

An MCP server over Workato's **undocumented internal API**, driven by a browser
session cookie. Built by intercepting the app's own network traffic — see
`workato-web-api-recon.md` for how every endpoint was confirmed.

## Read this first

If your workspace has the **documented Developer API** available, use it
instead. It is token-authenticated, supported, stable, and Workato ships its
own MCP server on top of it. This project exists only for the case where that
API is not in the contract.

Two questions for whoever owns the Workato relationship, before you deploy
this anywhere:

1. Does the plan include the Developer API, and can an API client be issued?
2. Is building against the internal API acceptable under the agreement?

The second one is not the engineer's call to make alone.

## Setup

```bash
pip install -r requirements.txt
```

Get the cookie: open Workato in Chrome, DevTools → Application → Cookies →
`app.workato.com`. Copy the **whole** cookie header (DevTools → Network → any
request → Request Headers → `Cookie` → Copy value). It must contain both the
session cookie and `XSRF-TOKEN-V2`; the server derives the CSRF header from the
latter.

```jsonc
{
  "mcpServers": {
    "workato": {
      "command": "python",
      "args": ["/absolute/path/to/workato_mcp/server.py"],
      "env": {
        "WORKATO_COOKIE": "<the full Cookie header>",
        "WORKATO_ALLOW_WRITES": "false"
      }
    }
  }
}
```

| Variable | Required | Notes |
|---|---|---|
| `WORKATO_COOKIE` | yes | Full Cookie header. Expires — re-copy when tools start returning 401. |
| `WORKATO_ALLOW_WRITES` | no | Must be exactly `true` to enable any write tool. Default is read-only. |
| `WORKATO_HOST` | no | Default `https://app.workato.com`. Change for another data center. |
| `WORKATO_CSRF` | no | Override if the token cannot be parsed from the cookie. |

## Register it

Reuses the `unifyapps-mcp` venv (it already has `mcp` and `httpx`).

**Claude Code**

```bash
claude mcp add -s user workato -e WORKATO_COOKIE="<Cookie header>"   -e WORKATO_ALLOW_WRITES=false --   /PATH/TO/unifyapps-mcp/venv/bin/python /PATH/TO/workato-mcp/server.py
```

**Cursor** — add this to `~/.cursor/mcp.json` (or `<project>/.cursor/mcp.json`) and restart Cursor:

```json
{
  "mcpServers": {
    "workato": {
      "command": "C:\path\to\unifyapps-mcp\venv\Scripts\python.exe",
      "args": ["C:\path\to\workato-mcp\server.py"],
      "env": { "WORKATO_COOKIE": "<Cookie header>", "WORKATO_ALLOW_WRITES": "false" }
    }
  }
}
```

Check *Settings → MCP* shows `workato` green, then call `whoami`. To change the
cookie or enable writes, re-register (Claude Code: `claude mcp remove workato -s user`
and add again) or edit the JSON, then restart the client.

## Tools

**Start with `whoami()`** (which account/workspace this cookie is, and whether writes are on), then `get_privileges()`. It returns the full RBAC matrix, so the
agent knows what it may attempt instead of discovering limits through 403s.

| Tool | |
|---|---|
| `whoami` | account, workspace name, environments, trial/Airo flags, host, writes on/off; never returns the cookie |
| `get_privileges` | RBAC matrix; also the session health check |
| `list_projects` / `get_project` | read |
| `create_project` / `update_project` / `delete_project` | write |
| `list_assets` | recipes, genies, connections, skills, tables — the only recipe listing there is; `asset_type=recipe\|table` narrows it |
| `list_adapters` | connector identifiers |
| `get_recipe` | metadata + `allowed_operations` |
| `get_recipe_code` | the definition, parsed |
| `create_recipe` | write — new recipe in a folder (default: scheduler trigger, no steps; or pass a full `code`) |
| `save_recipe_code` | write — replaces the whole definition; sends the UI's `flow` envelope, recomputes `config`, returns `code_errors` |
| `test_recipe` | write — runs the recipe once (the *Test recipe* button) |
| `start_recipe` / `stop_recipe` | write — async (`enqueued`); poll `get_recipe_status` |
| `get_recipe_status` | state, running, `allowed_operations` (cheap; use it to poll) |
| `delete_recipe` | write — soft delete to Trash |
| `list_recipe_jobs` / `list_recipe_versions` | read; `test_jobs_only=True` for test runs |
| `get_job` / `get_job_line_details` | read — job result and each step's input/output (how to debug a failed run) |
| `create_table` / `get_table` / `delete_table` | data tables (Workato DB): create, read schema, delete (`confirm=True`) |
| `add_table_column` / `remove_table_column` | write — types: `short-text`, `long-text`, `integer`, `number`, `boolean`, `date`, `file`; removing needs `confirm=True` |
| `query_table_records` | read — works with writes disabled |
| `list_connections` | read; ~700 in this tenant, so paginate |
| `list_tags` / `recent_activity` | read |

## Safety design

- **Writes are off by default.** Reads work out of the box; writes refuse until
  `WORKATO_ALLOW_WRITES=true`.
- **Destructive tools need `confirm=True`.** `delete_project`, `delete_recipe`
  and `save_recipe_code` refuse without it, and the refusal names what would
  have been affected so the agent can show the user before asking.
- **Read before write.** `save_recipe_code` replaces the entire definition —
  always `get_recipe_code` first, mutate, send back. Never build one from
  memory.
- **Environment.** Workato's environment switcher is per-session UI state, not
  a header. Whatever environment the cookie belongs to is what every call hits.
  Capture the cookie in Development.

## Gotchas the code already handles

- **Two surfaces, no rule.** Some routes are root-level (`/recipes/…`,
  `/connections.json`), others under `/web_api/`. `/web_api/connections` 404s;
  root-level `/recipes/{id}/jobs.json` also 404s. Don't infer — harvest.
- **The `{result}` envelope is not universal.** Jobs and versions return bare
  objects. `_request(unwrap=False)` handles those.
- **Project paths use `f` + `folder_id`**, not the project `id`. Using `id`
  silently 404s.
- **Recipe `code` is a JSON string**, not an object, and the parameter is
  top-level. `{recipe: {code}}` returns 400.

## Not implemented, on purpose

Still **not captured** — each needs a HAR of that action in the UI, and guessing
the route is not an acceptable workaround:

- **Recipes:** clone, move to another folder, restore from Trash, rename, version restore.
- **Data tables:** insert / update / delete **records**, rename the table, import/export. Only
  *query* was captured, so a table can be created and shaped but not filled.
- **Connections:** create / test / reauthorize. Because of this, `create_recipe` and
  `save_recipe_code` only work for connector-less apps (`clock`, `logger`, logic steps
  such as `if`); a recipe that uses an app needing a connection also carries an
  account reference in `config` that was never seen.
- **LLM / AI actions, Genies, Lookup tables** (`/lookup_tables.json` exists and
  lists, nothing else known), folder create/move, MCP server CRUD, job detail beyond
  what `get_job` returns.

Deployments / recipe lifecycle — the account used for the capture has every
`deployments` privilege set to `false`. Check `get_privileges()` before
building these.

## Maintenance

All HTTP goes through one `_request()` function. When Workato changes
something, that is the only place transport behavior lives — fix it there, not
across the tools.
