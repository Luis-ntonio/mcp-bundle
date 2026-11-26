# UnifyApps skill split + catálogo de tools

El skill operativo de UnifyApps **ya no es un solo `SKILL.md`**. Está partido
en un índice + cuatro módulos, para que el agente no cargue todo el dominio
en cada turno.

Este archivo es la receta para **instalar ese split**, **extenderlo**, y un
catálogo de **cada tool del MCP** (`unifyapps-mcp/server.py`). La guía
operativa (gotchas, formas confirmadas) vive en los módulos, no aquí.

| Qué | Dónde |
|---|---|
| Índice (reglas de sesión, versionado, deploy, qué módulo leer) | `SKILL.md` |
| Grafos, HTTP, IF_ELSE, code nodes, runs, tests | `automations.md` |
| Agentes, Tasks/topics, Tools, governance, knowledge, traces | `agents.md` |
| Apps, páginas, blocks, nav, data sources, eventos UI | `applications.md` |
| Objects, templates, changesets, encoding | `platform.md` |
| Prompts / routing **de ISA** (contenido, no mecánica) | skill **`isa-agent`** (otro directorio) |

Copia canónica — **esto es lo que se sube al repo**:

```
mcp-bundle/skills/unifyapps/
  SKILL.md
  automations.md
  agents.md
  applications.md
  platform.md
```

Cursor **no** lee `mcp-bundle/skills/` por sí solo. Hay que copiar esa carpeta
a una ruta de skills (abajo). No edites solo el destino: el origen a commitear
es siempre `mcp-bundle/skills/unifyapps/`.

El MCP en sí **no cambia** con el split. Solo cambia qué markdown lee el
agente antes de llamar las tools.

---

## 1. Instalar el split (paso a paso)

Cursor busca skills en:

| Tipo | Ruta | Alcance |
|---|---|---|
| Proyecto | `<tu-proyecto>/.cursor/skills/unifyapps/` | Solo ese repo |
| Personal | `~/.cursor/skills/unifyapps/` | Todos tus proyectos Cursor |
| Claude Code | `~/.claude/skills/unifyapps/` | CLI / Claude Code |

**No** pongas skills en `~/.cursor/skills-cursor/` — esa carpeta es de Cursor.

### 1.1 Copiar desde `mcp-bundle/skills/`

Desde la raíz de **`mcp-bundle`** (PowerShell):

```powershell
$src = ".\skills\unifyapps"
$dests = @(
  "$env:USERPROFILE\.cursor\skills\unifyapps",
  "$env:USERPROFILE\.claude\skills\unifyapps"
)
foreach ($d in $dests) {
  New-Item -ItemType Directory -Force -Path $d | Out-Null
  Copy-Item "$src\SKILL.md","$src\automations.md","$src\agents.md","$src\applications.md","$src\platform.md" -Destination $d -Force
}
```

Si además trabajas en el repo `UnifyApps` y quieres el skill a nivel proyecto:

```powershell
$proj = "..\.cursor\skills\unifyapps"   # relativo a mcp-bundle, si mcp-bundle vive dentro de UnifyApps
New-Item -ItemType Directory -Force -Path $proj | Out-Null
Copy-Item ".\skills\unifyapps\*" -Destination $proj -Force
```

En macOS/Linux:

```bash
SRC="skills/unifyapps"
for DEST in "$HOME/.cursor/skills/unifyapps" "$HOME/.claude/skills/unifyapps"; do
  mkdir -p "$DEST"
  cp "$SRC/SKILL.md" "$SRC/automations.md" "$SRC/agents.md" \
     "$SRC/applications.md" "$SRC/platform.md" "$DEST/"
done
```

La fuente es **siempre** `mcp-bundle/skills/unifyapps/`. Tras un `git pull`,
vuelve a copiar para refrescar `~/.cursor` / `~/.claude`.

### 1.2 Comprobar el frontmatter del índice

`SKILL.md` debe empezar así (el `name` es el id que Cursor usa):

```yaml
---
name: unifyapps
description: Domain knowledge for the UnifyApps MCP (internal API). Session/VPN, versioned saves, and where to read automations, agents, applications, or platform modules. Use when working with UnifyApps, ...
---
```

Los módulos (`automations.md`, etc.) **no** llevan frontmatter `name:` —
solo el índice es una skill.

### 1.3 Recargar

- Cursor: recarga la ventana o reabre el chat. El agente debe leer
  `SKILL.md` y **un** módulo, no los cuatro.
- Claude Code: `claude` vuelve a indexar skills al arrancar.

### 1.4 Qué no hacer

- No dejes un `SKILL.md` monolítico viejo al lado del split (el agente
  puede cargar el archivo enorme).
- No dejes una segunda copia de los módulos en `unifyapps-mcp/skills/` —
  ahí solo hay un README que apunta a `mcp-bundle/skills/unifyapps/`.
- No mezcles mecánica UnifyApps (este split) con contenido ISA
  (`isa-agent`). El índice ya redirige ISA-prompt a `isa-agent`.

---

## 2. Extender el split (cuando agregas conocimiento o una tool nueva)

### 2.1 Nueva gotcha / forma confirmada (lo más común)

1. Identifica el **módulo**:
   - grafo / HTTP / runs → `automations.md`
   - agent / task / tool / knowledge / traces → `agents.md`
   - app / page / data source / nav → `applications.md`
   - object / template / changeset / encoding → `platform.md`
   - sesión, VPN, save≠deploy, “lee un módulo” → `SKILL.md`
2. `get_*` del entity real **antes** de documentar. No inventes shapes.
3. Escribe en el módulo: confirmado vs guessed, HAR/fecha si aplica,
   mensaje de error real si falló.
4. Si la gotcha es **transversal** (cookie, version, deploy), una línea
   en `SKILL.md` y el detalle en el módulo.
5. Edita en `mcp-bundle/skills/unifyapps/` y vuelve a copiar (paso 1.1).

### 2.2 Nuevo módulo (otro `.md` hermano)

Solo si un tema crece tanto que el agente no debería cargar el módulo
actual entero.

1. Crea `foo.md` junto a `SKILL.md` en `mcp-bundle/skills/unifyapps/`.
2. Primera línea: título `# UnifyApps — Foo` y un párrafo “Read this
   when…”. Apunta de vuelta a `SKILL.md` para sesión/deploy.
3. En `SKILL.md`, agrega una fila a la tabla **Work | Read**.
4. Si hay un cruce (ej. botón de app que llama automation), agrega una
   fila a **When to read a second module**.
5. Amplía el `description` del frontmatter de `SKILL.md` con 2–3
   palabras trigger del tema nuevo (así Cursor sabe cuándo cargar la
   skill).
6. Instala de nuevo (paso 1.1).

No pongas `name:` en el módulo. Cursor solo indexa `SKILL.md`.

### 2.3 Nueva tool en `server.py`

El split **no se actualiza solo**. Cuando agregas un `@mcp.tool()`:

1. Implementa y documenta el docstring en `server.py`.
2. Una fila en `unifyapps-mcp/README.md` (mapa de capabilities).
3. Una fila en la tabla de **este archivo** (§3).
4. Si hay gotcha de uso, el párrafo va al **módulo** correcto (§2.1),
   no al README.
5. Recarga el MCP en Cursor (Settings → MCP) para que el cliente vea
   el schema nuevo.

---

## 3. Catálogo de tools (`user-unifyapps`)

Todas viven en `mcp-bundle/unifyapps-mcp/server.py`. Auth: cookie
`UNIFYAPPS_COOKIE` + VPN. `whoami` → `auth_failed` = refrescar cookie.

**Entornos:** el MCP se registra una vez por entorno, como `unifyapps-uat` y
`unifyapps-prod` (tools `mcp__unifyapps-uat__*` / `mcp__unifyapps-prod__*`),
cada uno con su URL y su cookie. Ver el README raíz §4 y la sección
"Environments" de `skills/unifyapps/SKILL.md`. Los ids no son portables entre
entornos.

**Writes de producción** (confirmar con el usuario): `deploy_*`,
`save_agent_instructions`, `save_task_instructions`,
`add_automation_as_tool`, `remove_task_tool`, `set_tool_governance`,
`delete_knowledge`, `delete_automation`, `delete_object`,
`deploy_application`.

### Sesión / lookup

| Tool | Qué hace |
|---|---|
| `whoami` | Health check: usuario, customer, environment. Si `auth_failed`, refrescar `UNIFYAPPS_COOKIE`. |
| `lookup` | Pass-through a `POST /api/lookup` (motor genérico). Úsalo cuando no hay tool específica. |
| `list_projects` | Workspaces del tenant. Obligatorio antes de `create_object` / `create_automation(..., project_id=)`. |

### Automations — módulo `automations.md`

| Tool | Qué hace |
|---|---|
| `list_automations` | Lista grafos (`platform_automation`) por query. |
| `create_automation` | Crea un draft. `project_id` / `tags` opcionales; si create los ignora, relocaliza con `update_automation_meta`. |
| `get_automation` | Definición completa + `version`. **Siempre** antes de guardar. |
| `validate_automation` | Valida sin guardar. `[]` = limpio. |
| `save_automation` | Guarda nodos/edges. Optimistic concurrency con `version`. **No** envía `projectId`/`tags`. No publica. |
| `update_automation_meta` | Mueve de proyecto y/o pone tags / nombre (`POST .../update/{id}`). |
| `delete_automation` | Borra el grafo. Irreversible. |
| `edit_and_save` | `get_automation` → mutaciones top-level → `save_automation` (maneja `version`). |
| `deploy_automation` | Publica. Guardar primero. Producción. |
| `open_editing_session` | Lock colaborativo del builder. |
| `run_automation` | **Rota / mal etiquetada.** No ejecuta el `automation_id` que pasas; llama un wrapper hardcoded. No usar para correr un flujo. |
| `execute_automation` | Sí llama `callables_call_automation` con el `automation_id` dado (`POST /api/workflow/execute/node`). |
| `get_node_catalog` | Apps/conectores del builder. `filter_name` recorta el catálogo. |
| `list_app_actions` | Acciones (o `TRIGGER`) de **un** conector, p.ej. `amazon_s3`, `callables`. |
| `get_node_schema` | JSON Schema input/output de una acción (`app_name` + `resource_name`). Léelo antes de armar un nodo. |
| `get_automation_start_schema` | Schema de parámetros del START CALLABLE. Para Data Sources / callers. |
| `list_runs` | Runs de un workflow. Ventana de tiempo (default 7 días); vacío suele ser ventana corta, no “no hay runs”. |
| `get_run_node_executions` | Status/timing por nodo. Necesita `workflow_id` + `deployed_workflow_id`. |
| `get_run_node_error` | Texto de error de un nodo (`WORKFLOW_VARIABLE` / `payload.message`). |
| `get_executed_definition` | Definición que **corrió** (deployed), no el draft. |
| `initiate_test` | Test MOCK async. Poll con `get_test_run_status`. |
| `get_test_run_status` | Estado del test mock. |

### Agents — módulo `agents.md`

ISA **prompts** → skill `isa-agent`. Estas tools son la mecánica de
plataforma.

| Tool | Qué hace |
|---|---|
| `get_agent` | Agente (`ai_agent`). `deployed=true` = versión publicada. |
| `get_topic` | Task (`e_topic_ai_agent`). |
| `save_agent_instructions` | System instructions del agente. Entity completo de `get_agent` + `version`. Producción en ISA. |
| `deploy_agent` | Publica el agente (automation interna). Producción. |
| `list_tools` | Tools de un Task, o las GLOBAL del agente (`topic_id="GLOBAL"` + `agent_id`). |
| `list_task_tools` | Igual, scoped a un `topic_id`. |
| `get_task_tool` | Un `e_action_ai_agent`. |
| `add_automation_as_tool` | Registra una automation como tool. `topic_id` real = task; `"GLOBAL"` + `agent_id` = tab Tools. |
| `remove_task_tool` | Quita una tool. **Unconfirmed** (bulk delete → REST DELETE). |
| `save_task_instructions` | Instrucciones del Task. **`tool_ids` reemplaza la lista** — siempre `list_task_tools` primero. |
| `save_entity` | `saveBulkEntities` genérico. Para topics, preferir `save_task_instructions`. |
| `get_tool_governance` | Filtro de cuándo se ofrece la tool. |
| `set_tool_governance` | Escribe `governanceConfig`. Producción. |
| `build_governance_filter` | Helper local (no llama API) para armar un filtro de una condición. |
| `list_knowledge` | Docs de knowledge del agente. |
| `get_knowledge` | Un doc. |
| `delete_knowledge` | Borra el doc. Producción. |
| `set_knowledge_enabled` | Enable/disable. |
| `register_knowledge_from_source` | Registra un archivo **ya subido** a S3. El multipart upload no está en el MCP. |
| `list_conversations` | Sesiones de chat (automation OBS, id env-overridable). |
| `get_conversation_messages` | Mensajes de un `case_id` / session. |
| `get_trace_timeline` | Esqueleto CoT de un `traceId`. |
| `get_trace_node_io` | Input/output de un paso del trace. |
| `find_user_by_contact` | Lookup de usuario por contacto. |

### Applications — módulo `applications.md`

| Tool | Qué hace |
|---|---|
| `list_applications` | Apps (`e_interface` tipo application). |
| `get_application` | Shell: nav, metadata, locale, paths. `deployed=true` = publicado. |
| `list_components` | Páginas de un `interface_id`. |
| `get_component` | Página (`blocks` + `layout`). Léela antes de editar. |
| `create_application` | Shell mínimo. **Hay que setear `metadata.logo`** o Overview/Preview pueden crashear. |
| `create_page` | Página vacía. No la mete al sidebar. |
| `add_page_to_navigation` | Nav + slug map + `paths` + `entityDetailsMap`. |
| `edit_page_blocks` | Reemplaza el árbol `blocks` (y `layout` si se pasa). |
| `hierarchical_entity` | CREATE/UPDATE/DELETE genérico (`e_interface`, `e_component`, `e_data_source`). |
| `get_data_source` | `e_data_source` (los blocks solo guardan el id). |
| `save_data_source` | Crea/actualiza DS. Default `run_behaviour=manual` (el UI default es automatic). El automation target debe estar **deployed**. |
| `delete_data_source` | Borra el DS. No limpia `dataSourceId` en los blocks. |
| `deploy_application` | Publica la app. Producción. |

### Platform — módulo `platform.md`

| Tool | Qué hace |
|---|---|
| `create_object` | Tabla custom. **`project_id` obligatorio** (`list_projects`). |
| `get_object` | Schema completo. |
| `update_object_schema` | Update crudo del entity-type. Forma exacta aún rough. |
| `add_object_column` | Una columna a la vez (camino seguro). |
| `remove_object_column` | Quita una columna. |
| `delete_object` | Borra la tabla. |
| `query_object_records` | Lista records. No hay tool MCP de **write** record (eso es un nodo `storage_by_unifyapps_create_record` en un automation). |
| `generate_json_schema` | Infere schema de un sample. `http_node=True` lo envuelve como `bodySchema` / `responseSchema` del nodo HTTP. |
| `list_templates` | Templates de mensaje/contenido. |
| `get_template` | Un template. |
| `save_template` | Guarda template + `version`. |
| `list_changesets` | Changesets UAT→PROD. |
| `list_changeset_asset_classes` | Clases de asset que un changeset admite. |
| `create_changeset` | Crea (tipo `EXPORT` por default) + password. |
| `add_changeset_assets` | Agrega ids de **una** clase. Llamar una vez por clase. |
| `get_changeset` | Detalle. |
| `resolve_changeset_dependencies` | Resolver deps **antes** de export. |
| `export_changeset` | Empieza el export async. Zip + import PROD siguen siendo UI. |

---

## 4. Mapa rápido skill ↔ tools

| El usuario pide… | Lee | Tools típicas |
|---|---|---|
| Editar un grafo / HTTP / debug de run | `SKILL.md` + `automations.md` | `get_automation`, `save_automation`, `get_node_schema`, `list_runs`, `get_run_node_error` |
| Registrar esa automation en ISA | + `agents.md` | `deploy_automation`, `add_automation_as_tool` |
| Cambiar prompt / routing de ISA | skill **`isa-agent`** + `agents.md` | `get_agent`, `save_task_instructions`, `list_task_tools` |
| Por qué ISA contestó X en un chat | `agents.md` | `list_conversations`, `get_conversation_messages`, `get_trace_timeline` — **no** `list_runs` |
| Botón de una app que dispara un flujo | `applications.md` + `automations.md` | `save_data_source`, `edit_page_blocks`, `get_automation` |
| Object / changeset | `platform.md` | `create_object`, `add_changeset_assets` |

Un botón **nunca** llama un automation solo: el page tiene un Data Source
`callables_call_automation`. Un automation **no** es visible a un agente
hasta `add_automation_as_tool`.
