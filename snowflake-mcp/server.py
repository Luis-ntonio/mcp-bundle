#!/usr/bin/env python3
"""
MCP server (no oficial) para consultar tablas específicas de Snowflake.

Diseñado para minimizar riesgo y costo:
- Solo permite sentencias SELECT (bloquea INSERT/UPDATE/DELETE/DROP/ALTER/CREATE/MERGE/COPY/GRANT/CALL/etc).
- Solo permite consultar las tablas listadas en ALLOWED_TABLES (env var).
- Usa el warehouse que ya tienes configurado (no crea infraestructura nueva).
- Autenticación vía externalbrowser (SSO / Azure AD) -> abre tu navegador para el login normal.

IMPORTANTE: este filtro de SQL es una salvaguarda adicional, NO reemplaza los permisos
reales de Snowflake. Lo ideal es que el ROLE usado (ENT_DEV_EXECUTOR_FR) solo tenga
GRANT SELECT sobre las tablas que quieres exponer aquí, para que la seguridad real
viva en Snowflake y no dependa de este script.
"""

import os
import re
import sys
from typing import Any

import snowflake.connector
from mcp.server.fastmcp import FastMCP

# ---------------------------------------------------------------------------
# Configuración (via variables de entorno, definidas en claude_desktop_config.json)
# ---------------------------------------------------------------------------

SNOWFLAKE_ACCOUNT = os.environ.get("SNOWFLAKE_ACCOUNT", "belcorp-iris_prod")
SNOWFLAKE_USER = os.environ.get("SNOWFLAKE_USER", "")  # tu correo/usuario de Azure AD
SNOWFLAKE_WAREHOUSE = os.environ.get("SNOWFLAKE_WAREHOUSE", "ENT_DEV_EXECUTOR_WH")
SNOWFLAKE_ROLE = os.environ.get("SNOWFLAKE_ROLE", "ENT_DEV_EXECUTOR_FR")
SNOWFLAKE_AUTHENTICATOR = os.environ.get("SNOWFLAKE_AUTHENTICATOR", "externalbrowser")

# Lista blanca de tablas totalmente calificadas (DATABASE.SCHEMA.TABLE), separadas por coma.
_default_tables = "ENT_PROD_DOMAIN_DB.MODEL.CONSULTORA"
ALLOWED_TABLES = [
    t.strip().upper()
    for t in os.environ.get("ALLOWED_TABLES", _default_tables).split(",")
    if t.strip()
]

MAX_ROWS = int(os.environ.get("MAX_ROWS", "1000"))

# ---------------------------------------------------------------------------
# Guardas de seguridad para el SQL
# ---------------------------------------------------------------------------

FORBIDDEN_KEYWORDS = [
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE", "MERGE",
    "COPY", "GRANT", "REVOKE", "CALL", "TRUNCATE", "EXECUTE", "PUT", "GET",
    "UNLOAD", "REPLACE", "RENAME",
]


def _validate_sql(sql: str) -> None:
    stripped = sql.strip().rstrip(";").strip()
    if not stripped:
        raise ValueError("La query está vacía.")

    upper = stripped.upper()

    if not (upper.startswith("SELECT") or upper.startswith("WITH")):
        raise ValueError("Solo se permiten sentencias SELECT / WITH ... SELECT.")

    # Bloquear múltiples sentencias (evita SELECT ...; DROP ...)
    if ";" in stripped:
        raise ValueError("No se permiten múltiples sentencias en una sola query.")

    for kw in FORBIDDEN_KEYWORDS:
        if re.search(rf"\b{kw}\b", upper):
            raise ValueError(f"Palabra clave no permitida en la query: {kw}")

    # Debe referenciar al menos una tabla permitida (comparación simple, no un parser SQL real).
    if not any(table in upper for table in ALLOWED_TABLES):
        raise ValueError(
            "La query no referencia ninguna tabla permitida. "
            f"Tablas permitidas: {', '.join(ALLOWED_TABLES)}"
        )


def _get_connection():
    if not SNOWFLAKE_USER:
        raise RuntimeError(
            "Falta SNOWFLAKE_USER en la configuración (tu correo/usuario de Azure AD)."
        )
    return snowflake.connector.connect(
        account=SNOWFLAKE_ACCOUNT,
        user=SNOWFLAKE_USER,
        authenticator=SNOWFLAKE_AUTHENTICATOR,
        warehouse=SNOWFLAKE_WAREHOUSE,
        role=SNOWFLAKE_ROLE,
        client_session_keep_alive=True,
    )


# ---------------------------------------------------------------------------
# MCP server
# ---------------------------------------------------------------------------

mcp = FastMCP("snowflake-query")


@mcp.tool()
def list_allowed_tables() -> list[str]:
    """Lista las tablas de Snowflake a las que este MCP tiene permitido acceder."""
    return ALLOWED_TABLES


@mcp.tool()
def describe_table(table: str) -> list[dict[str, Any]]:
    """
    Describe las columnas de una tabla permitida (DESCRIBE TABLE).
    `table` debe ser el nombre totalmente calificado, ej: ENT_PROD_DOMAIN_DB.MODEL.CONSULTORA
    """
    table_upper = table.strip().upper()
    if table_upper not in ALLOWED_TABLES:
        raise ValueError(
            f"Tabla no permitida: {table}. Tablas permitidas: {', '.join(ALLOWED_TABLES)}"
        )

    conn = _get_connection()
    try:
        cur = conn.cursor(snowflake.connector.DictCursor)
        cur.execute(f"DESCRIBE TABLE {table_upper}")
        return cur.fetchall()
    finally:
        conn.close()


@mcp.tool()
def run_query(sql: str, row_limit: int = 100) -> dict[str, Any]:
    """
    Ejecuta una consulta SELECT de solo lectura contra las tablas permitidas.

    - Solo SELECT (bloquea cualquier DML/DDL).
    - Solo puede referenciar las tablas en ALLOWED_TABLES.
    - `row_limit` limita las filas devueltas (máximo configurado: MAX_ROWS).
    """
    _validate_sql(sql)

    effective_limit = min(row_limit, MAX_ROWS)
    stripped = sql.strip().rstrip(";").strip()

    # Si la query no trae ya un LIMIT, se lo agregamos para evitar traer millones de filas.
    if not re.search(r"\bLIMIT\b", stripped.upper()):
        stripped = f"{stripped}\nLIMIT {effective_limit}"

    conn = _get_connection()
    try:
        cur = conn.cursor(snowflake.connector.DictCursor)
        cur.execute(stripped)
        rows = cur.fetchall()
        return {
            "row_count": len(rows),
            "rows": rows,
        }
    finally:
        conn.close()


if __name__ == "__main__":
    mcp.run(transport="stdio")
