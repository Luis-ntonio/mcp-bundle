# Bundle: MCPs no oficiales (Snowflake + ISA conversación + UnifyApps + Workato) + skills

Contenido de este repo:

```
mcp.json                    <- config lista para Cursor (o como base para Claude Desktop)
snowflake-mcp/               <- MCP de solo lectura sobre Snowflake (Python)
  server.py
  requirements.txt
  README.md
isa-conversation-mcp/        <- MCP de login + conversación con ISA (Node.js)
  server.js
  portal.js
  package.json
  README.md
unifyapps-mcp/                <- MCP que maneja el builder de UnifyApps (agentes, automations,
  server.py                     applications/páginas, objects, changesets, governance...) — el
  requirements.txt               más grande de los cuatro, ~60 tools. Python.
  README.md
skills/                       <- skills que se suben al repo (fuente de verdad)
  unifyapps/                  <- split SKILL.md + automations/agents/applications/platform
workato-mcp/                  <- MCP sobre la API interna de Workato (proyectos, recetas, conexiones,
  server.py                     jobs; escrituras apagadas por defecto). Python.
  requirements.txt
  README.md
unifyapps-skill-split.md      <- cómo copiar el split a Cursor/Claude + catálogo de cada tool
isa-eval-skill/               <- skill que orquesta snowflake + isa-conversation para evaluar a ISA
  SKILL.md
```

## 0. Requisito común: VPN corporativa

**Los cuatro** componentes le hablan a infraestructura interna de Belcorp
(`*.belcorp.biz`, `somosbelcorp.com`, Snowflake vía SSO de Azure AD corporativo).
Nada de esto funciona solo por tener acceso a internet — la máquina donde corras
estos MCPs necesita estar conectada a la VPN de Belcorp (o en su red interna).
"Otra máquina con acceso web" no alcanza si esa máquina no puede entrar a la VPN.

## 1. Instalar cada MCP

**Snowflake** (necesita Python 3.10+):

```bash
cd snowflake-mcp
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

**ISA conversación** (necesita Node.js 18+):

```bash
cd isa-conversation-mcp
npm install
npx playwright install chromium
# copia aquí tu external-login-private-key.pem — NUNCA la subas al repo (ver .gitignore)
```

**UnifyApps** (necesita Python 3.10+ — puede reusar el mismo venv que Snowflake):

```bash
cd unifyapps-mcp
python3 -m venv venv          # o reusa el venv de snowflake-mcp
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

## 2. Configurar en Cursor

Cursor lee la config de MCP desde:

- **Global** (todos tus proyectos): `~/.cursor/mcp.json`
- **Por proyecto**: `<tu-proyecto>/.cursor/mcp.json`

Copia el `mcp.json` de este zip a una de esas rutas y **reemplaza las rutas
`/RUTA/A/...`** por las rutas reales donde dejaste cada carpeta (por ejemplo,
`/RUTA/A/snowflake-mcp/venv/bin/python` → la ruta real al Python del venv que
creaste arriba), y `SNOWFLAKE_USER` por tu correo. Reinicia Cursor.

## 3. Configurar en Claude Desktop

Es el mismo formato — solo cambia dónde vive el archivo:

- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

Copia el contenido de `mcp.json` (el bloque `"mcpServers": {...}`) dentro de
ese archivo — si ya tienes otros MCPs configurados ahí, solo agrega las
entradas `"snowflake"`, `"isa-conversation"`, `"unifyapps-uat"` y
`"unifyapps-prod"` sin borrar las que ya existan. Para cada `unifyapps-*`,
además necesitas pegar la `UNIFYAPPS_COOKIE` vigente de **ese** entorno (ver
`unifyapps-mcp/README.md`). Reinicia Claude Desktop.

## 4. Registrar `unifyapps-mcp` en Claude Code

A diferencia de los otros dos, este también se puede registrar directo con la
CLI (ver `unifyapps-mcp/README.md` para el detalle completo):

Se registra **una vez por entorno** (UAT y PROD tienen URL y cookie distintas;
la cookie de uno no sirve en el otro):

```bash
# UAT
claude mcp add -s user unifyapps-uat -e UNIFYAPPS_COOKIE="..." \
  -e UNIFYAPPS_BASE_URL="https://unifyapps.uat.belcorp.biz" \
  -e UNIFYAPPS_PROJECT_ID="0" -- \
  /RUTA/A/unifyapps-mcp/venv/bin/python /RUTA/A/unifyapps-mcp/server.py

# PROD
claude mcp add -s user unifyapps-prod -e UNIFYAPPS_COOKIE="..." \
  -e UNIFYAPPS_BASE_URL="https://unifyapps.prod.belcorp.biz" \
  -e UNIFYAPPS_PROJECT_ID="0" -- \
  /RUTA/A/unifyapps-mcp/venv/bin/python /RUTA/A/unifyapps-mcp/server.py
```

Las tools quedan como `mcp__unifyapps-uat__*` y `mcp__unifyapps-prod__*`.
En PowerShell usa comillas simples para la cookie si tiene `$`, y la ruta del
Python del venv es `venv\Scripts\python.exe`.

**Cambiar de URL o de cookie** (la cookie `_at` expira): vuelve a registrar solo
ese entorno y reinicia la sesión:

```bash
claude mcp remove unifyapps-prod -s user
claude mcp add -s user unifyapps-prod ...   # con la cookie/URL nuevas
```

**Ojo:** los ids (agentes, tasks, automations) pueden ser distintos entre UAT y
PROD, y toda escritura en PROD se confirma antes de ejecutarla.

`-s user` lo deja disponible en cualquier proyecto/directorio, no solo en el
que estabas parado al correr el comando.

## 4b. Registrar `workato-mcp` (Claude Code y Cursor)

Usa la **cookie de sesión** de Workato (no un token): DevTools → Network →
cualquier request a `app.workato.com` → Request Headers → `Cookie`. Debe incluir
`XSRF-TOKEN-V2` y `_workato_app_session_v2`. Caduca; si las tools dan 401, vuelve
a copiarla. El entorno al que apunta es el de esa cookie. Las **escrituras vienen
apagadas**: para habilitarlas pon `WORKATO_ALLOW_WRITES=true` (ver `workato-mcp/README.md`).
Reusa el venv de `unifyapps-mcp` (ya trae `mcp` y `httpx`).

**Claude Code:**

```bash
claude mcp add -s user workato -e WORKATO_COOKIE="..."   -e WORKATO_ALLOW_WRITES="false" --   /RUTA/A/unifyapps-mcp/venv/bin/python /RUTA/A/workato-mcp/server.py
```

**Cursor:** agrega la entrada `"workato"` de `mcp.json` a `~/.cursor/mcp.json`
(o `<proyecto>/.cursor/mcp.json`), reemplaza las rutas `/RUTA/A/...` y pega la
cookie. En Windows usa `C:\ruta\unifyapps-mcp\venv\Scripts\python.exe` (barras
dobles en JSON). Reinicia Cursor y revisa en *Settings → MCP* que salga `workato`
en verde; la primera tool a llamar es `whoami`.

## 5. Las skills

- `isa-eval-skill/SKILL.md` — orquesta `snowflake` + `isa-conversation` para
  correr evaluaciones conversacionales end-to-end.
- **UnifyApps (split)** — vive en **`skills/unifyapps/`** (eso es lo que se
  sube al repo). Índice + `automations.md` / `agents.md` /
  `applications.md` / `platform.md`. Cómo copiarlo a
  `~/.cursor/skills/unifyapps/` (y al proyecto), cómo agregar un módulo, y
  la descripción de **cada** tool del MCP:
  **[unifyapps-skill-split.md](unifyapps-skill-split.md)**.

Ninguna se "instala" como un MCP — son la receta que le dice al agente cómo
usar las tools. Tras clonar o hacer pull, copia `skills/unifyapps/` a las
rutas de Cursor/Claude (paso 1.1 del `.md` de arriba).

## Notas rápidas

- El MCP de Snowflake solo permite `SELECT` sobre `ENT_PROD_DOMAIN_DB.MODEL.CONSULTORA`
  (agrega más tablas en `ALLOWED_TABLES` si necesitas). Usa tu SSO de Azure AD
  (`authenticator=externalbrowser`), así que te abrirá el navegador la primera
  vez que se use.
- El MCP de ISA nunca expone tu `authToken` real al modelo, solo un `sessionId`
  interno en memoria. Necesita `external-login-private-key.pem` (nunca subirla)
  y las env vars `UA_ISA_API_TOKEN`/`PORTAL_UAT_PASSWORD` (sin default a
  propósito — son credenciales reales).
- El MCP de UnifyApps usa una cookie de sesión de browser (`UNIFYAPPS_COOKIE`)
  que expira — reléela de DevTools cuando empiece a fallar con `auth_failed`.
- Los tres corren en tu computadora, no en la nube — por los logins interactivos
  y porque así el billing/tráfico queda bajo tu control.
