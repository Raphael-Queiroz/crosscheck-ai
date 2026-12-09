"""Acceptance tests for T-010: schema, migrations and database roles.

Every test runs inside a transaction that is rolled back, so tests do not see each other's rows.
"""

import uuid

import psycopg
import pytest
from psycopg import errors

from app.migrate import migrate

TABLES = {
    "tenant",
    "visitor",
    "document",
    "chunk",
    "conversation",
    "message",
    "usage_counter",
    "block_log",
}
TENANT_SCOPED = {"document", "chunk", "conversation", "message"}


def connect(url):
    connection = psycopg.connect(url)
    try:
        yield connection
    finally:
        connection.rollback()
        connection.close()


@pytest.fixture
def admin(db):
    yield from connect(db.admin)


@pytest.fixture
def app_conn(db):
    yield from connect(db.app)


def vector_literal(dim, value=0.1):
    return "[" + ",".join([str(value)] * dim) + "]"


def insert_tenant(connection, tenant_id=None, kind="showcase", expires_at=None):
    tenant_id = tenant_id or uuid.uuid4()
    connection.execute(
        """
        INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, expires_at)
        VALUES (%s, %s, %s, %s, 'en', %s, %s)
        """,
        (tenant_id, f"t-{tenant_id}", "Test tenant", kind, f"pk_{tenant_id.hex}", expires_at),
    )
    return tenant_id


def insert_document(connection, tenant_id):
    return connection.execute(
        """
        INSERT INTO document (tenant_id, title, source_type, sha256)
        VALUES (%s, 'Doc', 'pdf', 'abc') RETURNING id
        """,
        (tenant_id,),
    ).fetchone()[0]


def insert_visitor(connection):
    return connection.execute(
        "INSERT INTO visitor (ip_hash) VALUES ('hash') RETURNING id"
    ).fetchone()[0]


def insert_conversation(connection, tenant_id, visitor_id):
    return connection.execute(
        """
        INSERT INTO conversation (tenant_id, visitor_id, channel)
        VALUES (%s, %s, 'web_widget') RETURNING id
        """,
        (tenant_id, visitor_id),
    ).fetchone()[0]


def test_migrations_apply_on_an_empty_database(db):
    assert db.applied[0] == "0001_initial.sql"


def test_migrate_is_idempotent(db):
    again = migrate(
        db.admin,
        app_password=db.app_password,
        maintenance_password=db.maintenance_password,
        embed_dim=db.embed_dim,
    )

    assert again == []


def test_every_table_exists_and_is_owned_by_the_owner_role(admin):
    rows = admin.execute(
        "SELECT tablename, tableowner FROM pg_tables WHERE schemaname = 'public'"
    ).fetchall()
    owners = dict(rows)

    assert TABLES <= owners.keys()
    assert set(owners.values()) == {"owner"}


def test_tenant_scoped_tables_have_a_not_null_tenant_id_referencing_tenant(admin):
    for table in TENANT_SCOPED:
        column = admin.execute(
            """
            SELECT data_type, is_nullable FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = %s AND column_name = 'tenant_id'
            """,
            (table,),
        ).fetchone()
        assert column == ("uuid", "NO"), table

        referenced = admin.execute(
            """
            SELECT confrelid::regclass::text FROM pg_constraint
            WHERE conrelid = %s::regclass AND contype = 'f'
              AND conkey @> ARRAY[(SELECT attnum FROM pg_attribute
                                   WHERE attrelid = %s::regclass AND attname = 'tenant_id')]
            """,
            (table, table),
        ).fetchall()
        assert ("tenant",) in referenced, table


def test_app_role_does_not_own_tables_and_cannot_bypass_rls(admin):
    role = admin.execute(
        """
        SELECT rolsuper, rolbypassrls, rolcanlogin, pg_has_role('app', 'owner', 'MEMBER')
        FROM pg_roles WHERE rolname = 'app'
        """
    ).fetchone()
    owned = admin.execute("SELECT count(*) FROM pg_tables WHERE tableowner = 'app'").fetchone()[0]

    assert role == (False, False, True, False)
    assert owned == 0


def test_maintenance_role_bypasses_rls_without_owning_tables(admin):
    role = admin.execute(
        """
        SELECT rolsuper, rolbypassrls, rolcanlogin, pg_has_role('maintenance', 'owner', 'MEMBER')
        FROM pg_roles WHERE rolname = 'maintenance'
        """
    ).fetchone()

    assert role == (False, True, True, False)


def test_owner_role_cannot_log_in(admin):
    can_login = admin.execute(
        "SELECT rolcanlogin FROM pg_roles WHERE rolname = 'owner'"
    ).fetchone()[0]

    assert can_login is False


def test_app_role_reads_and_writes_every_tenant_table(app_conn, db):
    tenant_id = uuid.uuid4()
    # Set the tenant context the way requests will, so this test still holds once RLS is on.
    app_conn.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant_id),))

    insert_tenant(app_conn, tenant_id)
    document_id = insert_document(app_conn, tenant_id)
    app_conn.execute(
        """
        INSERT INTO chunk (tenant_id, document_id, page, ordinal, text, embedding)
        VALUES (%s, %s, 1, 0, 'text', %s::vector)
        """,
        (tenant_id, document_id, vector_literal(db.embed_dim)),
    )
    visitor_id = insert_visitor(app_conn)
    conversation_id = insert_conversation(app_conn, tenant_id, visitor_id)
    app_conn.execute(
        """
        INSERT INTO message (tenant_id, conversation_id, role, text)
        VALUES (%s, %s, 'user', 'question')
        """,
        (tenant_id, conversation_id),
    )
    app_conn.execute(
        "INSERT INTO usage_counter (scope, key, window_start, count) VALUES ('ip', 'k', now(), 1)"
    )
    app_conn.execute("INSERT INTO block_log (reason, scope) VALUES ('limit', 'ip')")

    for table in TABLES:
        count = app_conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        assert count >= 1, table


def test_app_role_cannot_read_the_migration_table(app_conn):
    with pytest.raises(errors.InsufficientPrivilege):
        app_conn.execute("SELECT * FROM schema_migrations")


def test_chunk_cannot_point_to_a_document_of_another_tenant(admin):
    tenant_a = insert_tenant(admin)
    tenant_b = insert_tenant(admin)
    document_a = insert_document(admin, tenant_a)

    with pytest.raises(errors.ForeignKeyViolation):
        admin.execute(
            """
            INSERT INTO chunk (tenant_id, document_id, page, ordinal, text)
            VALUES (%s, %s, 1, 0, 'text')
            """,
            (tenant_b, document_a),
        )


def test_message_cannot_point_to_a_conversation_of_another_tenant(admin):
    tenant_a = insert_tenant(admin)
    tenant_b = insert_tenant(admin)
    conversation_a = insert_conversation(admin, tenant_a, insert_visitor(admin))

    with pytest.raises(errors.ForeignKeyViolation):
        admin.execute(
            """
            INSERT INTO message (tenant_id, conversation_id, role, text)
            VALUES (%s, %s, 'user', 'question')
            """,
            (tenant_b, conversation_a),
        )


def test_embedding_dimension_comes_from_configuration(admin, db):
    tenant_id = insert_tenant(admin)
    document_id = insert_document(admin, tenant_id)

    with pytest.raises(errors.DataException):
        admin.execute(
            """
            INSERT INTO chunk (tenant_id, document_id, page, ordinal, text, embedding)
            VALUES (%s, %s, 1, 0, 'text', %s::vector)
            """,
            (tenant_id, document_id, vector_literal(db.embed_dim + 1)),
        )


def test_sandbox_tenant_requires_an_expiry(admin):
    with pytest.raises(errors.CheckViolation):
        insert_tenant(admin, kind="sandbox", expires_at=None)
