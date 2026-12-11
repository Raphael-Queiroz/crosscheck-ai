"""T-027b: one copy of each duplicated helper (audit A5).

The shared helpers are imported inside each test, so a missing module fails only the
tests that need it. The two guard tests at the end pass before and after this task.
"""

import hashlib
import json
import re
import uuid

import psycopg
import pytest

import app.accent_check as accent_check_mod
import app.eval as eval_mod
import app.golden_check as golden_check_mod
import app.ingest as ingest_mod
import app.migrate as migrate_mod
import app.search as search_mod
import app.seed as seed_mod
from app.answer import build_messages
from app.config import Settings
from app.search import Hit

# --- Redaction ------------------------------------------------------------------------------


def test_redact_text_removes_every_form_of_a_secret():
    from app.redact import redact_text

    url = "postgresql://app:p%40ss@127.0.0.1:5432/crosscheck"
    conninfo = "host=127.0.0.1 dbname=crosscheck user=maint password=kv-secret"
    text = f"url={url} raw=p%40ss decoded=p@ss kv=kv-secret key=plain-key"

    redacted = redact_text(text, url, conninfo, "plain-key", "")

    for leaked in (url, "p%40ss", "p@ss", "kv-secret", "plain-key"):
        assert leaked not in redacted
    assert redacted.startswith("url=*** ")


def test_redact_text_ignores_empty_secrets_and_replaces_the_longest_first():
    from app.redact import redact_text

    assert redact_text("nothing to hide", "", "") == "nothing to hide"
    assert redact_text("x abcdef y", "abc", "abcdef") == "x *** y"


def test_every_module_uses_the_shared_redaction():
    from app.redact import redact_text

    for module in (ingest_mod, migrate_mod, seed_mod, eval_mod, accent_check_mod):
        assert module.redact_text is redact_text, module.__name__
    assert not hasattr(ingest_mod, "_redact_url")
    assert not hasattr(migrate_mod, "_redact")
    assert not hasattr(migrate_mod, "_secrets_to_redact")
    assert not hasattr(seed_mod, "_redact_text")


def test_migrate_redacts_a_password_given_in_key_value_form(monkeypatch, capsys):
    env = {
        "DATABASE_URL_ADMIN": "host=127.0.0.1 port=5432 dbname=crosscheck "
        "user=postgres password=kv-admin-pw",
        "APP_DB_PASSWORD": "app-pw-test",
        "MAINTENANCE_DB_PASSWORD": "maint-pw-test",
        "EMBED_DIM": "768",
    }

    def failing_migrate(*args, **kwargs):
        raise psycopg.OperationalError("password authentication failed: kv-admin-pw")

    monkeypatch.setattr(migrate_mod, "migrate", failing_migrate)

    code = migrate_mod.main(env=env)

    captured = capsys.readouterr()
    assert code == 1
    assert captured.err.startswith("Migration failed: OperationalError:")
    assert "kv-admin-pw" not in captured.err
    assert "***" in captured.err


def test_ingest_cli_redacts_a_password_given_in_key_value_form(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://app:app_secret@127.0.0.1:5432/crosscheck")
    monkeypatch.setenv(
        "DATABASE_URL_MAINTENANCE",
        "host=127.0.0.1 dbname=crosscheck user=maintenance password=kv-maint-pw",
    )

    def boom(conninfo):
        raise RuntimeError("password authentication failed: kv-maint-pw")

    monkeypatch.setattr(psycopg, "connect", boom)

    code = ingest_mod.main(["reembed", "aviation"])

    captured = capsys.readouterr()
    assert code == 1
    assert captured.err.startswith("Failed to resolve tenant: RuntimeError:")
    assert "kv-maint-pw" not in captured.err
    assert "***" in captured.err


# --- Slug rule ------------------------------------------------------------------------------


def test_every_module_uses_one_slug_rule():
    from app.text import is_valid_slug

    for module in (golden_check_mod, seed_mod, eval_mod, accent_check_mod):
        assert module.is_valid_slug is is_valid_slug, module.__name__
        assert not hasattr(module, "_is_valid_slug"), module.__name__


@pytest.mark.parametrize("good", ["aviation", "clinic", "faa-h-8083-30b", "guia_do_paciente"])
def test_slug_rule_accepts_plain_slugs(good):
    from app.text import is_valid_slug

    assert is_valid_slug(good)


@pytest.mark.parametrize(
    "bad",
    [" aviation", "aviation ", "", "   ", "a/b", "a\\b", "C:doc", "a\x00b", ".", "..", 1, None],
)
def test_slug_rule_rejects_spaces_around_paths_and_non_strings(bad):
    from app.text import is_valid_slug

    assert not is_valid_slug(bad)


# --- Vector literal -------------------------------------------------------------------------


def test_ingest_uses_the_search_vector_literal():
    assert ingest_mod._vector_literal is search_mod._vector_literal
    with pytest.raises(ValueError, match="must not be all zeros"):
        ingest_mod._vector_literal([0.0, 0.0])


# --- Guards: no change to search, prompt or threshold (T-029 baseline) -----------------------


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        ([], "query_vector must be a non-empty sequence of finite numbers"),
        ("ab", "query_vector must be a non-empty sequence of finite numbers"),
        ([0, 0.0], "query_vector must not be all zeros"),
        ([float("nan")], "query_vector values must be finite numbers"),
        ([float("inf")], "query_vector values must be finite numbers"),
        ([True], "query_vector values must be finite numbers"),
        ([None], "query_vector values must be finite numbers"),
    ],
)
def test_search_vector_literal_messages_are_unchanged(bad, message):
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        search_mod._vector_literal(bad)


def test_search_vector_literal_output_is_unchanged():
    assert search_mod._vector_literal([1, 0.25, -0.5]) == "[1.0,0.25,-0.5]"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_prompt_search_query_and_threshold_default_are_unchanged():
    """The aviation and clinic runs of T-029 must use the same prompt, query and threshold.

    The pinned values are those of the aviation rerun of 2026-12-10. Change them only with
    an owner decision recorded in `docs/decisions.md`.
    """
    hit = Hit(
        chunk_id=uuid.UUID(int=1),
        document_id=uuid.UUID(int=2),
        title="Handbook",
        revision="B",
        page=3,
        ordinal=0,
        text="Check the oil.",
        similarity=0.7,
        score=0.5,
    )
    messages = build_messages("How do I check the oil?", [hit])

    assert _sha256(json.dumps(messages, ensure_ascii=False, sort_keys=True)) == PROMPT_SHA256
    assert _sha256(search_mod._SEARCH_SQL) == SEARCH_SQL_SHA256
    assert Settings.model_fields["retrieval_min_similarity"].default == 0.60


PROMPT_SHA256 = "1448141be406a0b3f960641bac1562eece7454853272580ccdda382917eb4b97"
SEARCH_SQL_SHA256 = "d317fe01c39976e9da8e4e603834414e978a9a158a514b386b4f7593649b14b4"
