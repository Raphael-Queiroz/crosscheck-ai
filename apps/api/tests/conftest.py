import os
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

# Dropped and created again at the start of every test session.
TEST_DATABASE = "crosscheck_test"


@pytest.fixture(scope="session")
def db():
    """A fresh test database with every migration applied.

    Needs DATABASE_URL_ADMIN (a superuser URL), APP_DB_PASSWORD, MAINTENANCE_DB_PASSWORD
    and EMBED_DIM in the environment. Only tests that ask for this fixture need Postgres.
    """
    from app.migrate import migrate

    missing = [
        key
        for key in ("DATABASE_URL_ADMIN", "APP_DB_PASSWORD", "MAINTENANCE_DB_PASSWORD", "EMBED_DIM")
        if not os.environ.get(key)
    ]
    if missing:
        pytest.fail(f"Database tests need these environment variables: {missing}")

    server_admin = os.environ["DATABASE_URL_ADMIN"]
    with psycopg.connect(server_admin, autocommit=True) as connection:
        connection.execute(f"DROP DATABASE IF EXISTS {TEST_DATABASE} WITH (FORCE)")
        connection.execute(f"CREATE DATABASE {TEST_DATABASE}")

    admin = make_conninfo(server_admin, dbname=TEST_DATABASE)
    embed_dim = int(os.environ["EMBED_DIM"])
    applied = migrate(
        admin,
        app_password=os.environ["APP_DB_PASSWORD"],
        maintenance_password=os.environ["MAINTENANCE_DB_PASSWORD"],
        embed_dim=embed_dim,
    )
    return SimpleNamespace(
        admin=admin,
        app=make_conninfo(admin, user="app", password=os.environ["APP_DB_PASSWORD"]),
        maintenance=make_conninfo(
            admin, user="maintenance", password=os.environ["MAINTENANCE_DB_PASSWORD"]
        ),
        applied=applied,
        embed_dim=embed_dim,
        app_password=os.environ["APP_DB_PASSWORD"],
        maintenance_password=os.environ["MAINTENANCE_DB_PASSWORD"],
    )
