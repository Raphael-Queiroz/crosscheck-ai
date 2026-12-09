"""Acceptance tests for T-011: row-level security and tenant isolation.

Rows are created with the admin (superuser) connection, which bypasses row-level security,
then read and written through the `app` role. Every test rolls back what it created.
"""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
from psycopg import errors
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.config import Settings
from app.migrate import migrate
from app.tenancy import set_tenant

TENANT_TABLES = ["tenant", "document", "chunk", "conversation", "message"]
APP_DIR = Path(__file__).resolve().parents[1] / "app"
# Modules allowed to read the admin or maintenance credentials (R-TEN-05).
CREDENTIAL_READERS = {"migrate.py", "ingest.py", "seed.py"}  # R-TEN-05: worker and seed


@pytest.fixture
def admin(db):
    connection = psycopg.connect(db.admin)
    yield connection
    connection.rollback()
    connection.close()


@pytest.fixture
def seeded(db):
    """Two showcase tenants and two sandboxes, each with one row in every tenant table.

    Committed so the app connection can see them; deleted again after the test.
    """
    tenants = {}
    with psycopg.connect(db.admin) as connection:
        visitor_id = connection.execute(
            "INSERT INTO visitor (ip_hash) VALUES ('h') RETURNING id"
        ).fetchone()[0]
        for name, kind in [
            ("a", "showcase"),
            ("b", "showcase"),
            ("x", "sandbox"),
            ("y", "sandbox"),
        ]:
            tenant_id = uuid.uuid4()
            expires_at = datetime.now(UTC) + timedelta(hours=1) if kind == "sandbox" else None
            connection.execute(
                """
                INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, expires_at)
                VALUES (%s, %s, %s, %s, 'en', %s, %s)
                """,
                (tenant_id, f"s-{tenant_id}", name, kind, f"pk_{tenant_id.hex}", expires_at),
            )
            document_id = connection.execute(
                "INSERT INTO document (tenant_id, title, source_type, sha256) "
                "VALUES (%s, 'Doc', 'pdf', 'x') RETURNING id",
                (tenant_id,),
            ).fetchone()[0]
            connection.execute(
                "INSERT INTO chunk (tenant_id, document_id, page, ordinal, text) "
                "VALUES (%s, %s, 1, 0, 'text')",
                (tenant_id, document_id),
            )
            conversation_id = connection.execute(
                "INSERT INTO conversation (tenant_id, visitor_id, channel) "
                "VALUES (%s, %s, 'web_widget') RETURNING id",
                (tenant_id, visitor_id),
            ).fetchone()[0]
            connection.execute(
                "INSERT INTO message (tenant_id, conversation_id, role, text) "
                "VALUES (%s, %s, 'user', 'q')",
                (tenant_id, conversation_id),
            )
            tenants[name] = {
                "id": tenant_id,
                "public_key": f"pk_{tenant_id.hex}",
                "document_id": document_id,
                "conversation_id": conversation_id,
            }
    yield tenants
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "DELETE FROM tenant WHERE id = ANY(%s)", ([t["id"] for t in tenants.values()],)
        )
        connection.execute("DELETE FROM visitor WHERE id = %s", (visitor_id,))


@pytest.fixture
def app_conn(db):
    connection = psycopg.connect(db.app)
    yield connection
    connection.rollback()
    connection.close()


def tenant_ids_in(connection, table):
    column = "id" if table == "tenant" else "tenant_id"
    return {row[0] for row in connection.execute(f"SELECT {column} FROM {table}").fetchall()}


def insert_row(connection, table, target):
    """Insert one row into `table` that claims to belong to `target` (a seeded tenant)."""
    if table == "tenant":
        connection.execute(
            "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key) "
            "VALUES (%s, %s, 'n', 'showcase', 'en', %s)",
            (target["id"], f"i-{uuid.uuid4()}", f"pk_{uuid.uuid4().hex}"),
        )
    elif table == "document":
        connection.execute(
            "INSERT INTO document (tenant_id, title, source_type, sha256) "
            "VALUES (%s, 'D', 'pdf', 'x')",
            (target["id"],),
        )
    elif table == "chunk":
        connection.execute(
            "INSERT INTO chunk (tenant_id, document_id, page, ordinal, text) "
            "VALUES (%s, %s, 1, 1, 't')",
            (target["id"], target["document_id"]),
        )
    elif table == "conversation":
        visitor_id = connection.execute(
            "INSERT INTO visitor (ip_hash) VALUES ('h') RETURNING id"
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO conversation (tenant_id, visitor_id, channel) "
            "VALUES (%s, %s, 'web_widget')",
            (target["id"], visitor_id),
        )
    elif table == "message":
        connection.execute(
            "INSERT INTO message (tenant_id, conversation_id, role, text) "
            "VALUES (%s, %s, 'user', 'q')",
            (target["id"], target["conversation_id"]),
        )


# R-TEN-02: no tenant context, no tenant row.
@pytest.mark.parametrize("table", TENANT_TABLES)
def test_no_tenant_context_sees_no_rows(seeded, app_conn, table):
    assert tenant_ids_in(app_conn, table) == set()


# R-TEN-01: reads are restricted to the current tenant.
@pytest.mark.parametrize("table", TENANT_TABLES)
def test_tenant_a_sees_only_its_own_rows(seeded, app_conn, table):
    set_tenant(app_conn, seeded["a"]["id"])

    assert tenant_ids_in(app_conn, table) == {seeded["a"]["id"]}


# R-TEN-01: writes claiming another tenant are rejected.
@pytest.mark.parametrize("table", TENANT_TABLES)
def test_insert_with_another_tenants_id_is_rejected(seeded, app_conn, table):
    set_tenant(app_conn, seeded["a"]["id"])

    with pytest.raises(errors.InsufficientPrivilege):
        insert_row(app_conn, table, seeded["b"])


@pytest.mark.parametrize("table", TENANT_TABLES)
def test_insert_in_the_current_tenant_is_allowed(seeded, app_conn, table):
    # A new tenant row is created under its own id, the way a sandbox will be.
    target = {"id": uuid.uuid4()} if table == "tenant" else seeded["a"]
    set_tenant(app_conn, target["id"])

    insert_row(app_conn, table, target)


@pytest.mark.parametrize("table", TENANT_TABLES)
def test_update_and_delete_cannot_reach_another_tenant(seeded, app_conn, table):
    column = "id" if table == "tenant" else "tenant_id"
    set_tenant(app_conn, seeded["a"]["id"])

    updated = app_conn.execute(
        f"UPDATE {table} SET created_at = now() WHERE {column} = %s", (seeded["b"]["id"],)
    ).rowcount
    deleted = app_conn.execute(
        f"DELETE FROM {table} WHERE {column} = %s", (seeded["b"]["id"],)
    ).rowcount

    assert (updated, deleted) == (0, 0)


def test_a_row_cannot_be_moved_to_another_tenant(seeded, app_conn):
    set_tenant(app_conn, seeded["a"]["id"])

    with pytest.raises(errors.InsufficientPrivilege):
        app_conn.execute(
            "UPDATE document SET tenant_id = %s WHERE tenant_id = %s",
            (seeded["b"]["id"], seeded["a"]["id"]),
        )


# R-TEN-03, SQL part: a sandbox is isolated like any tenant.
@pytest.mark.parametrize("table", TENANT_TABLES)
def test_sandbox_sees_neither_another_sandbox_nor_a_showcase(seeded, app_conn, table):
    set_tenant(app_conn, seeded["x"]["id"])

    assert tenant_ids_in(app_conn, table) == {seeded["x"]["id"]}


def test_tenant_context_ends_with_the_transaction(seeded, app_conn):
    set_tenant(app_conn, seeded["a"]["id"])
    assert tenant_ids_in(app_conn, "document") == {seeded["a"]["id"]}

    app_conn.commit()

    assert tenant_ids_in(app_conn, "document") == set()


def test_set_tenant_refuses_a_value_that_is_not_a_uuid(app_conn):
    with pytest.raises(ValueError):
        set_tenant(app_conn, "not-a-uuid")


def test_set_tenant_refuses_an_autocommit_connection(db):
    # SET LOCAL would end with the statement, so the context would silently not apply.
    with psycopg.connect(db.app, autocommit=True) as connection:
        with pytest.raises(ValueError):
            set_tenant(connection, uuid.uuid4())


# R-TEN-06 guard: every tenant table has row-level security enabled and forced.
def test_row_level_security_is_enabled_and_forced_on_every_tenant_table(admin):
    rows = admin.execute(
        """
        SELECT relname, relrowsecurity, relforcerowsecurity,
               (SELECT count(*) FROM pg_policy WHERE polrelid = c.oid)
        FROM pg_class c
        WHERE relnamespace = 'public'::regnamespace AND relname = ANY(%s)
        """,
        (TENANT_TABLES,),
    ).fetchall()

    assert {row[0] for row in rows} == set(TENANT_TABLES)
    for name, enabled, forced, policies in rows:
        assert enabled and forced and policies >= 1, name


# Architecture section 3: the public key is resolved without a tenant context.
def test_resolve_tenant_returns_only_the_id_for_a_public_key(seeded, app_conn):
    resolved = app_conn.execute(
        "SELECT resolve_tenant(%s)", (seeded["a"]["public_key"],)
    ).fetchone()[0]

    assert resolved == seeded["a"]["id"]
    assert tenant_ids_in(app_conn, "tenant") == set()


def test_resolve_tenant_returns_null_for_an_unknown_key(app_conn):
    assert app_conn.execute("SELECT resolve_tenant('pk_unknown')").fetchone()[0] is None


def test_resolve_tenant_returns_null_for_an_expired_sandbox(seeded, admin, app_conn):
    admin.execute(
        "UPDATE tenant SET expires_at = now() - interval '1 minute' WHERE id = %s",
        (seeded["x"]["id"],),
    )
    admin.commit()

    resolved = app_conn.execute(
        "SELECT resolve_tenant(%s)", (seeded["x"]["public_key"],)
    ).fetchone()[0]

    assert resolved is None


def test_resolve_tenant_is_the_only_definer_function(admin):
    functions = admin.execute(
        """
        SELECT proname FROM pg_proc
        WHERE pronamespace = 'public'::regnamespace AND prosecdef
        """
    ).fetchall()

    assert functions == [("resolve_tenant",)]


# The maintenance role reads across tenants (worker and seed, architecture section 4).
def test_maintenance_role_sees_every_tenant(seeded, db):
    with psycopg.connect(db.maintenance) as connection:
        seen = tenant_ids_in(connection, "document")

    assert {t["id"] for t in seeded.values()} <= seen


# R-TEN-05: the API process holds no admin or maintenance credentials.
def test_settings_hold_no_admin_or_maintenance_credentials():
    fields = {name.lower() for name in Settings.model_fields}

    assert not [name for name in fields if "admin" in name or "maintenance" in name]


def test_only_the_migration_command_reads_admin_or_maintenance_credentials():
    readers = {
        path.name
        for path in APP_DIR.rglob("*.py")
        if any(
            key in path.read_text(encoding="utf-8")
            for key in ("DATABASE_URL_ADMIN", "DATABASE_URL_MAINTENANCE", "MAINTENANCE_DB_PASSWORD")
        )
    }

    assert readers <= CREDENTIAL_READERS


# An admin URL that logs in as one of the application roles would demote it or hand the app
# superuser rights; migrate refuses it before connecting.
@pytest.mark.parametrize("role", ["app", "owner", "maintenance"])
def test_migrate_refuses_an_admin_url_that_uses_an_application_role(role):
    with pytest.raises(ValueError, match=role):
        migrate(
            f"postgresql://{role}:pw@127.0.0.1:1/db",
            app_password="a",
            maintenance_password="m",
            embed_dim=8,
        )


# Rework round 1 (AGY review findings).
def test_resolve_tenant_returns_the_id_for_an_active_sandbox(seeded, app_conn):
    resolved = app_conn.execute(
        "SELECT resolve_tenant(%s)", (seeded["x"]["public_key"],)
    ).fetchone()[0]

    assert resolved == seeded["x"]["id"]


def test_resolve_tenant_is_owned_by_owner_with_a_fixed_search_path_and_app_only(admin):
    owner, config = admin.execute(
        """
        SELECT pg_get_userbyid(proowner), proconfig FROM pg_proc
        WHERE oid = 'resolve_tenant(text)'::regprocedure
        """
    ).fetchone()
    can_execute = {
        role: admin.execute(
            "SELECT has_function_privilege(%s, 'resolve_tenant(text)', 'EXECUTE')", (role,)
        ).fetchone()[0]
        for role in ("app", "maintenance")
    }
    public_grant = admin.execute(
        """
        SELECT count(*) FROM pg_proc, aclexplode(proacl) AS acl
        WHERE oid = 'resolve_tenant(text)'::regprocedure AND acl.grantee = 0
        """
    ).fetchone()[0]

    assert owner == "owner"
    assert config == ["search_path=public, pg_temp"]
    assert can_execute == {"app": True, "maintenance": False}
    assert public_grant == 0


def test_set_tenant_accepts_a_uuid_string(seeded, app_conn):
    set_tenant(app_conn, str(seeded["a"]["id"]))

    assert tenant_ids_in(app_conn, "document") == {seeded["a"]["id"]}


def test_insert_with_no_tenant_context_is_rejected(seeded, app_conn):
    with pytest.raises(errors.InsufficientPrivilege):
        insert_row(app_conn, "document", seeded["a"])


def test_migrate_refuses_an_application_role_reached_through_pguser(db, monkeypatch):
    # No user in the URL: libpq falls back to PGUSER, which the pre-connect check cannot see.
    params = conninfo_to_dict(db.admin)
    params.pop("user", None)
    params.pop("password", None)
    monkeypatch.setenv("PGUSER", "app")
    monkeypatch.setenv("PGPASSWORD", db.app_password)

    with pytest.raises(ValueError, match="app"):
        migrate(
            make_conninfo(**params),
            app_password=db.app_password,
            maintenance_password=db.maintenance_password,
            embed_dim=db.embed_dim,
        )
