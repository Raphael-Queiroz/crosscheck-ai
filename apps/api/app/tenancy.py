import uuid

import psycopg


def set_tenant(connection: psycopg.Connection, tenant_id: uuid.UUID | str) -> None:
    """Scope the current transaction to one tenant; row-level security does the rest."""
    tenant_id = uuid.UUID(str(tenant_id))  # raises ValueError for anything else
    if connection.autocommit:
        raise ValueError("set_tenant needs a transaction; the connection is in autocommit mode")
    connection.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant_id),))
