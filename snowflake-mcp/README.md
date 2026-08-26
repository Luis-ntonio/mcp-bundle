# MCP no oficial de Snowflake (solo lectura, tabla acotada)

Este MCP corre **en tu computadora** (necesita abrir el navegador para el login SSO con
Azure AD), no en la nube. Solo permite `SELECT` y solo sobre las tablas que definas en
`ALLOWED_TABLES` — por defecto, únicamente `ENT_PROD_DOMAIN_DB.MODEL.CONSULTORA`.

## 1. Instalar dependencias

Necesitas Python 3.10+ instalado. Desde una terminal, dentro de esta carpeta:

```bash
python3 -m venv venv
source venv/bin/activate        # en Windows: venv\Scripts\activate
pip install -r requirements.txt
```

Anota la ruta completa al Python del entorno virtual (la vas a necesitar en el paso 3):

```bash
which python        # macOS/Linux
where python         # Windows
```

## 2. Probar la conexión manualmente (opcional pero recomendado)

```bash
export SNOWFLAKE_ACCOUNT=belcorp-iris_prod
export SNOWFLAKE_USER=tu_correo@belcorp.com
export SNOWFLAKE_WAREHOUSE=ENT_DEV_EXECUTOR_WH
export SNOWFLAKE_ROLE=ENT_DEV_EXECUTOR_FR
python3 -c "
import snowflake.connector, os
conn = snowflake.connector.connect(
    account=os.environ['SNOWFLAKE_ACCOUNT'],
    user=os.environ['SNOWFLAKE_USER'],
    authenticator='externalbrowser',
    warehouse=os.environ['SNOWFLAKE_WAREHOUSE'],
    role=os.environ['SNOWFLAKE_ROLE'],
)
print('Conectado OK')
conn.close()
"
```

Esto debería abrir tu navegador para el login de Azure AD (igual que cuando entras a
`app.snowflake.com`). Si conecta e imprime "Conectado OK", vamos bien.

## 3. Registrar el MCP en Claude Desktop

Edita (o crea) el archivo de configuración de Claude Desktop:

- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

Y agrega esta entrada dentro de `"mcpServers"` (ajusta las rutas y tu correo):

```json
{
  "mcpServers": {
    "snowflake": {
      "command": "/RUTA/A/ESTA/CARPETA/venv/bin/python",
      "args": ["/RUTA/A/ESTA/CARPETA/server.py"],
      "env": {
        "SNOWFLAKE_ACCOUNT": "belcorp-iris_prod",
        "SNOWFLAKE_USER": "tu_correo@belcorp.com",
        "SNOWFLAKE_WAREHOUSE": "ENT_DEV_EXECUTOR_WH",
        "SNOWFLAKE_ROLE": "ENT_DEV_EXECUTOR_FR",
        "ALLOWED_TABLES": "ENT_PROD_DOMAIN_DB.MODEL.CONSULTORA"
      }
    }
  }
}
```

Reinicia Claude Desktop. La primera vez que uses una herramienta del MCP, se abrirá tu
navegador para el login SSO (igual que hoy).

## 4. Agregar más tablas después

Solo edita `ALLOWED_TABLES` en el config, separando con comas:

```
"ALLOWED_TABLES": "ENT_PROD_DOMAIN_DB.MODEL.CONSULTORA,ENT_PROD_DOMAIN_DB.MODEL.OTRA_TABLA"
```

## Herramientas expuestas

- `list_allowed_tables()` — lista las tablas habilitadas.
- `describe_table(table)` — columnas/tipos de una tabla habilitada.
- `run_query(sql, row_limit=100)` — ejecuta un `SELECT` de solo lectura (bloquea
  INSERT/UPDATE/DELETE/DDL, y solo permite referenciar tablas de la lista blanca).

## Nota sobre costos y seguridad

- El billing de Snowflake se cobra por el warehouse mientras está activo — este MCP no
  crea warehouses nuevos, reutiliza `ENT_DEV_EXECUTOR_WH` (el que ya usas hoy).
- El filtro de SQL en `server.py` es una salvaguarda adicional, **no reemplaza** los
  permisos reales de Snowflake. Idealmente el role `ENT_DEV_EXECUTOR_FR` solo debería
  tener `GRANT SELECT` sobre las tablas que quieres exponer aquí — así la seguridad real
  vive en Snowflake, no solo en este script.
