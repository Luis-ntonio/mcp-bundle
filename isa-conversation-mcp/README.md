# MCP no oficial: conversación completa con ISA

Este MCP envuelve tu flujo ya probado: login real como consultora (Playwright
headless contra el portal) → resolver su `documentoToken` real → login vía JWT
RS256 firmado con tu llave privada → crear/obtener caso → conversar (con
polling) → cerrar caso. Queda expuesto como 3 herramientas MCP en vez de un
proxy HTTP + script de terminal.

## 1. Instalar

Necesitas Node.js 18+.

```bash
npm install
npx playwright install chromium
```

El paso de `playwright install` descarga el binario de Chromium para tu SO —
hay que correrlo una vez en cada máquina donde corra este MCP (Windows, Mac,
Linux; cada una tiene su propia caché de binarios).

## 2. Poner tu llave privada

Copia tu `external-login-private-key.pem` dentro de esta carpeta, o apunta
`PRIVATE_KEY_PATH` a donde la tengas. **Nunca la subas al repo** — ya está en
el `.gitignore` de la raíz del bundle, pero si la copiaste con otro nombre
verifica que también quede ignorada.

## 3. Registrar el MCP en Claude Desktop

Agrega esto en `claude_desktop_config.json` (junto al de Snowflake si ya lo
tienes):

```json
{
  "mcpServers": {
    "isa-conversation": {
      "command": "node",
      "args": ["/RUTA/A/ESTA/CARPETA/server.js"],
      "env": {
        "PRIVATE_KEY_PATH": "/RUTA/A/ESTA/CARPETA/external-login-private-key.pem",
        "UA_ISA_API_TOKEN": "tu_token_real",
        "PORTAL_UAT_PASSWORD": "tu_password_real"
      }
    }
  }
}
```

`UA_ISA_API_TOKEN` y `PORTAL_UAT_PASSWORD` son obligatorias — a propósito no
tienen default hardcodeado en `server.js`/`portal.js` (son credenciales reales,
no algo que deba quedar en el código). El resto de las variables
(`UA_HOST_NAME`, IDs de automation, etc.) sí tienen como default los mismos
valores que usabas antes — solo necesitas sobreescribirlas si cambian entre
ambientes.

## Herramientas expuestas

- **`start_conversation({ documento, paisIso })`**
  Hace login real como esa consultora (documento + país) en el portal vía
  Chromium headless, resuelve su `documentoToken` real, inicia sesión en
  UnifyApps y crea/obtiene un caso. Devuelve un `sessionId` (no expone el
  `authToken` real ni el `documentoToken` al modelo). Países soportados: BO,
  CL, CO, CR, EC, SV, GT, MX, PA, PE, PR, DO.

- **`send_message({ sessionId, message })`**
  Manda un mensaje en esa sesión y espera la respuesta de ISA (con el mismo
  polling que ya tenías).

- **`close_conversation({ sessionId })`**
  Cierra el caso y libera la sesión.

## Sobre `documentoToken`

Es el JWT `{documento: "..."}` que antes se pasaba (u omitía) a mano. **No lo
genera el cliente** — sale de `GET /api/user/unify-info` una vez que ya existe
una sesión real autenticada (login real con documento + contraseña "1" fija de
UAT en la página de consultoras). Antes esta tool lo recibía como parámetro
opcional y, si no se pasaba, cada conversación arrancaba sin token real (o con
uno reusado a mano) — es decir, ISA podía responder con datos de la consultora
equivocada. Ahora `start_conversation` resuelve el token real por sí sola en
cada llamada (vía Playwright) y `doLogin` lanza error si por algún motivo no
llega, en vez de caer en un valor por defecto vacío.

## Notas de seguridad

- El `authToken` real nunca se le entrega al modelo — vive solo en memoria de
  este proceso, indexado por `sessionId`.
- Este MCP hace acciones reales contra el ambiente UAT (crea y cierra casos).
  No apunta a producción salvo que cambies `UA_HOST_NAME` explícitamente.
