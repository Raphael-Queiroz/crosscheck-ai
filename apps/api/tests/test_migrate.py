import psycopg
import pytest

import app.migrate as migrate_mod
from app.migrate import REQUIRED_ENV_KEYS, main, migrate, render_migration


def _valid_env(**overrides: str) -> dict[str, str]:
    env = {
        "DATABASE_URL_ADMIN": "postgresql://postgres:adm%21pw@127.0.0.1:5432/crosscheck",
        "APP_DB_PASSWORD": "app-pw-test",
        "MAINTENANCE_DB_PASSWORD": "maint-pw-test",
        "EMBED_DIM": "768",
    }
    env.update(overrides)
    return env


def test_render_migration_replaces_embed_dim_placeholder():
    sql_text = "ALTER TABLE chunk ADD COLUMN a vector({{EMBED_DIM}}), b vector({{EMBED_DIM}});"

    rendered = render_migration(sql_text, 768)

    assert rendered == "ALTER TABLE chunk ADD COLUMN a vector(768), b vector(768);"


@pytest.mark.parametrize("bad_dim", [0, -1, True, False, "768", 768.0, None])
def test_render_migration_rejects_invalid_embed_dim(bad_dim):
    with pytest.raises(ValueError, match="positive integer"):
        render_migration("SELECT vector({{EMBED_DIM}});", bad_dim)


@pytest.mark.parametrize(
    ("kwargs", "pattern"),
    [
        (
            {
                "admin_url": "",
                "app_password": "app",
                "maintenance_password": "maint",
                "embed_dim": 768,
            },
            "admin_url",
        ),
        (
            {
                "admin_url": "postgresql://postgres@localhost/db",
                "app_password": "",
                "maintenance_password": "maint",
                "embed_dim": 768,
            },
            "app_password",
        ),
        (
            {
                "admin_url": "postgresql://postgres@localhost/db",
                "app_password": "app",
                "maintenance_password": "",
                "embed_dim": 768,
            },
            "maintenance_password",
        ),
        (
            {
                "admin_url": "postgresql://postgres@localhost/db",
                "app_password": "app",
                "maintenance_password": "maint",
                "embed_dim": 0,
            },
            "positive integer",
        ),
    ],
)
def test_migrate_rejects_invalid_arguments(kwargs, pattern):
    with pytest.raises(ValueError, match=pattern):
        migrate(**kwargs)


def test_main_reports_all_missing_env_keys(capsys):
    code = main(env={})

    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    for key in REQUIRED_ENV_KEYS:
        assert key in captured.err


def test_main_reports_only_missing_or_blank_env_keys(capsys):
    env = _valid_env(EMBED_DIM="   ")
    del env["APP_DB_PASSWORD"]

    code = main(env=env)

    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert "APP_DB_PASSWORD" in captured.err
    assert "EMBED_DIM" in captured.err
    assert "DATABASE_URL_ADMIN" not in captured.err
    assert "MAINTENANCE_DB_PASSWORD" not in captured.err


@pytest.mark.parametrize("raw_dim", ["abc", "0", "-8", "768.5"])
def test_main_rejects_invalid_embed_dim(raw_dim, monkeypatch, capsys):
    def fail_if_called(*args, **kwargs):
        pytest.fail("migrate should not be called when EMBED_DIM is invalid")

    monkeypatch.setattr(migrate_mod, "migrate", fail_if_called)

    code = main(env=_valid_env(EMBED_DIM=raw_dim))

    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert "EMBED_DIM must be a positive integer" in captured.err


def test_main_prints_applied_migrations(monkeypatch, capsys):
    seen = {}

    def fake_migrate(admin_url, *, app_password, maintenance_password, embed_dim):
        seen.update(
            admin_url=admin_url,
            app_password=app_password,
            maintenance_password=maintenance_password,
            embed_dim=embed_dim,
        )
        return ["0001_initial.sql", "0002_rls.sql"]

    monkeypatch.setattr(migrate_mod, "migrate", fake_migrate)
    env = _valid_env(EMBED_DIM=" 768 ")

    code = main(env=env)

    captured = capsys.readouterr()
    assert code == 0
    assert captured.out == "0001_initial.sql\n0002_rls.sql\n"
    assert captured.err == ""
    assert seen == {
        "admin_url": env["DATABASE_URL_ADMIN"],
        "app_password": env["APP_DB_PASSWORD"],
        "maintenance_password": env["MAINTENANCE_DB_PASSWORD"],
        "embed_dim": 768,
    }


def test_main_prints_notice_when_no_new_migrations(monkeypatch, capsys):
    monkeypatch.setattr(migrate_mod, "migrate", lambda *args, **kwargs: [])

    code = main(env=_valid_env())

    captured = capsys.readouterr()
    assert code == 0
    assert captured.out == "No new migrations.\n"
    assert captured.err == ""


def test_main_redacts_admin_url_and_passwords_on_failure(monkeypatch, capsys):
    env = _valid_env()
    admin_url = env["DATABASE_URL_ADMIN"]
    app_pw = env["APP_DB_PASSWORD"]
    maint_pw = env["MAINTENANCE_DB_PASSWORD"]

    def failing_migrate(*args, **kwargs):
        raise psycopg.OperationalError(
            f"failed url={admin_url} raw=adm%21pw decoded=adm!pw app={app_pw} maint={maint_pw}"
        )

    monkeypatch.setattr(migrate_mod, "migrate", failing_migrate)

    code = main(env=env)

    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert captured.err.startswith("Migration failed: OperationalError:")
    assert "***" in captured.err
    for leaked in (admin_url, "adm%21pw", "adm!pw", app_pw, maint_pw):
        assert leaked not in captured.err


def test_main_redacts_secrets_when_admin_url_is_malformed(monkeypatch, capsys):
    malformed_url = "postgresql://postgres:raw-admin-pw@[invalid/crosscheck"
    env = _valid_env(DATABASE_URL_ADMIN=malformed_url)

    def failing_migrate(*args, **kwargs):
        raise RuntimeError(
            f"bad url={malformed_url} app={env['APP_DB_PASSWORD']} "
            f"maint={env['MAINTENANCE_DB_PASSWORD']}"
        )

    monkeypatch.setattr(migrate_mod, "migrate", failing_migrate)

    code = main(env=env)

    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert captured.err.startswith("Migration failed: RuntimeError:")
    for leaked in (malformed_url, env["APP_DB_PASSWORD"], env["MAINTENANCE_DB_PASSWORD"]):
        assert leaked not in captured.err
