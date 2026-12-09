import os
import sys
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import unquote, urlsplit

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
EMBED_DIM_PLACEHOLDER = "{{EMBED_DIM}}"
APPLICATION_ROLES = ("app", "owner", "maintenance")
REQUIRED_ENV_KEYS = (
    "DATABASE_URL_ADMIN",
    "APP_DB_PASSWORD",
    "MAINTENANCE_DB_PASSWORD",
    "EMBED_DIM",
)


def _validate_embed_dim(embed_dim: int) -> int:
    if isinstance(embed_dim, bool) or not isinstance(embed_dim, int) or embed_dim <= 0:
        raise ValueError("embed_dim must be a positive integer")
    return embed_dim


def render_migration(sql_text: str, embed_dim: int) -> str:
    """Substitute the configured embedding dimension into a migration script."""
    dim = _validate_embed_dim(embed_dim)
    return sql_text.replace(EMBED_DIM_PLACEHOLDER, str(dim))


def _role_exists(conn: psycopg.Connection, role_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM pg_roles WHERE rolname = %s",
        (role_name,),
    ).fetchone()
    return row is not None


def _ensure_roles(
    conn: psycopg.Connection,
    *,
    app_password: str,
    maintenance_password: str,
) -> None:
    if _role_exists(conn, "owner"):
        conn.execute(
            "ALTER ROLE owner WITH NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"
        )
    else:
        conn.execute(
            "CREATE ROLE owner WITH NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"
        )

    if _role_exists(conn, "app"):
        app_stmt = sql.SQL(
            "ALTER ROLE app WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}"
        ).format(sql.Literal(app_password))
    else:
        app_stmt = sql.SQL(
            "CREATE ROLE app WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}"
        ).format(sql.Literal(app_password))
    conn.execute(app_stmt)

    if _role_exists(conn, "maintenance"):
        maint_stmt = sql.SQL(
            "ALTER ROLE maintenance WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
            "BYPASSRLS PASSWORD {}"
        ).format(sql.Literal(maintenance_password))
    else:
        maint_stmt = sql.SQL(
            "CREATE ROLE maintenance WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
            "BYPASSRLS PASSWORD {}"
        ).format(sql.Literal(maintenance_password))
    conn.execute(maint_stmt)

    # Postgres 15+ revokes CREATE on schema public from PUBLIC, so owner needs it explicitly.
    conn.execute("GRANT USAGE, CREATE ON SCHEMA public TO owner")
    conn.execute("GRANT USAGE ON SCHEMA public TO app, maintenance")


def migrate(
    admin_url: str,
    *,
    app_password: str,
    maintenance_password: str,
    embed_dim: int,
) -> list[str]:
    """Create roles and apply pending SQL migrations as the owner role."""
    _validate_embed_dim(embed_dim)
    if not admin_url:
        raise ValueError("admin_url must not be empty")
    if not app_password:
        raise ValueError("app_password must not be empty")
    if not maintenance_password:
        raise ValueError("maintenance_password must not be empty")
    # Running as one of these roles would demote the admin or leave app a superuser.
    admin_user = conninfo_to_dict(admin_url).get("user")
    if admin_user in APPLICATION_ROLES:
        raise ValueError(f"admin_url must not log in as the application role {admin_user!r}")

    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"), key=lambda path: path.name)

    with psycopg.connect(admin_url, autocommit=True) as conn:
        # libpq may take the user from PGUSER, which the check above cannot see.
        if conn.info.user in APPLICATION_ROLES:
            raise ValueError(
                f"admin_url must not log in as the application role {conn.info.user!r}"
            )
        with conn.transaction():
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            _ensure_roles(
                conn,
                app_password=app_password,
                maintenance_password=maintenance_password,
            )

        with conn.transaction():
            conn.execute("SET LOCAL ROLE owner")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS public.schema_migrations (
                    name text PRIMARY KEY,
                    applied_at timestamptz NOT NULL DEFAULT now()
                )
                """
            )
            conn.execute(
                "REVOKE ALL ON TABLE public.schema_migrations FROM PUBLIC, app, maintenance"
            )

        already_applied = {
            row[0] for row in conn.execute("SELECT name FROM public.schema_migrations").fetchall()
        }

        applied: list[str] = []
        for path in migration_files:
            if path.name in already_applied:
                continue
            sql_text = render_migration(path.read_text(encoding="utf-8"), embed_dim)
            with conn.transaction():
                conn.execute("SET LOCAL ROLE owner")
                conn.execute(sql_text, prepare=False)
                conn.execute(
                    "INSERT INTO public.schema_migrations (name) VALUES (%s)",
                    (path.name,),
                )
            applied.append(path.name)

    return applied


def _secrets_to_redact(
    admin_url: str, app_password: str, maintenance_password: str
) -> tuple[str, ...]:
    secrets = [admin_url, app_password, maintenance_password]
    try:
        parsed = urlsplit(admin_url)
    except ValueError:
        parsed = None
    if parsed and parsed.password:
        secrets.append(parsed.password)
        secrets.append(unquote(parsed.password))
    return tuple(sorted({secret for secret in secrets if secret}, key=len, reverse=True))


def _redact(text: str, secrets: tuple[str, ...]) -> str:
    redacted = text
    for secret in secrets:
        redacted = redacted.replace(secret, "***")
    return redacted


def main(env: Mapping[str, str] | None = None) -> int:
    source = os.environ if env is None else env
    missing = [key for key in REQUIRED_ENV_KEYS if not (source.get(key) or "").strip()]
    if missing:
        print(
            f"Missing required environment variables: {', '.join(missing)}",
            file=sys.stderr,
        )
        return 1

    admin_url = source["DATABASE_URL_ADMIN"]
    app_password = source["APP_DB_PASSWORD"]
    maintenance_password = source["MAINTENANCE_DB_PASSWORD"]
    raw_embed_dim = source["EMBED_DIM"].strip()

    try:
        embed_dim = int(raw_embed_dim)
        _validate_embed_dim(embed_dim)
    except ValueError:
        print("EMBED_DIM must be a positive integer", file=sys.stderr)
        return 1

    try:
        applied = migrate(
            admin_url,
            app_password=app_password,
            maintenance_password=maintenance_password,
            embed_dim=embed_dim,
        )
    except Exception as exc:
        secrets = _secrets_to_redact(admin_url, app_password, maintenance_password)
        message = _redact(f"{type(exc).__name__}: {exc}", secrets)
        print(f"Migration failed: {message}", file=sys.stderr)
        return 1

    if applied:
        for name in applied:
            print(name)
    else:
        print("No new migrations.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
