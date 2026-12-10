"""Acceptance tests for T-026b: tenant reads name the resolved tenant id.

The API and `eval run` normally connect as `app`, under row-level security. These tests connect
as the superuser of the test database (`db.admin`), which bypasses row-level security even with
`FORCE`, so a read of `tenant` with no `WHERE` returns whichever row comes first. Each test asks
for two tenants; one first row cannot be right for both, so the tests fail until every read names
the id that `resolve_tenant` returned.
"""

import json
import logging
import time
import uuid
from datetime import date

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import Settings, get_settings
from app.eval import run_eval
from app.files import sign_file_token
from app.providers import EmbedResult, Generation
from app.visitors import issue_token
from tests.test_eval_db import GOLDEN, TITLE, verdict
from tests.test_eval_runner_db import (
    FREE_GROQ,
    ScriptedEvalLayer,
    _eval_settings,
    _provider_settings,
    _write_golden,
)
from tests.test_messages_db import MODEL, RECORD_TEXT, SECRET, literal, make_reply, vec


def bypass_settings(db, **overrides) -> Settings:
    """API settings that connect as the superuser, which row-level security does not bind."""
    return Settings(
        **overrides,
        database_url=db.admin,
        session_secret=SECRET,
        turnstile_secret="1x0000000000000000000000000000000AA",
        visitor_token_ttl_hours=24,
        retrieval_top_k=8,
        retrieval_candidates=30,
        retrieval_rrf_k=60,
        question_max_chars=500,
        retrieval_min_similarity=None,
    )


@pytest.fixture
def tenants(db):
    """make(name, locale, suggested, llm_profile, with_chunk) -> (tenant id, public key).

    `with_chunk` adds one ready document titled TITLE with RECORD_TEXT on page 4. Rows are
    removed after the test.
    """
    made: dict[str, list[uuid.UUID]] = {"tenants": [], "visitors": []}

    def make(name: str, locale: str, suggested: list[str], llm_profile=None, with_chunk=False):
        tenant_id = uuid.uuid4()
        modules = {"suggested_questions": suggested, "notices": [f"Notice of {name}"]}
        with psycopg.connect(db.admin) as connection:
            connection.execute(
                "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, modules, "
                "llm_profile) VALUES (%s, %s, %s, 'showcase', %s, %s, %s, %s)",
                (
                    tenant_id,
                    f"tr-{tenant_id.hex[:12]}",
                    name,
                    locale,
                    f"pk_{tenant_id.hex}",
                    json.dumps(modules),
                    json.dumps(llm_profile) if llm_profile is not None else None,
                ),
            )
            if with_chunk:
                document_id = connection.execute(
                    "INSERT INTO document (tenant_id, title, source_type, revision, sha256, "
                    "status) VALUES (%s, %s, 'pdf', 'D', 'x', 'ready') RETURNING id",
                    (tenant_id, TITLE),
                ).fetchone()[0]
                connection.execute(
                    "INSERT INTO chunk (tenant_id, document_id, page, ordinal, text, embedding, "
                    "embedding_model) VALUES (%s, %s, 4, 0, %s, %s::vector, %s)",
                    (
                        tenant_id,
                        document_id,
                        RECORD_TEXT,
                        literal(vec(db.embed_dim, (0, 1.0))),
                        MODEL,
                    ),
                )
        made["tenants"].append(tenant_id)
        return tenant_id, f"pk_{tenant_id.hex}"

    def visitor_token() -> str:
        with psycopg.connect(db.admin) as connection:
            visitor_id = connection.execute(
                "INSERT INTO visitor (ip_hash) VALUES ('hash') RETURNING id"
            ).fetchone()[0]
        made["visitors"].append(visitor_id)
        return issue_token(visitor_id, SECRET, int(time.time()))

    make.visitor_token = visitor_token
    yield make
    with psycopg.connect(db.admin) as connection:
        connection.execute("DELETE FROM tenant WHERE id = ANY(%s)", (made["tenants"],))
        connection.execute("DELETE FROM visitor WHERE id = ANY(%s)", (made["visitors"],))


class RefusingLayer:
    """Embeds every question; the answer model, if reached, finds no answer."""

    def __init__(self, settings, vector: list[float]):
        self.settings = settings
        self.vector = vector

    def embed_query(self, text: str) -> EmbedResult:
        return EmbedResult(self.vector, "free", 0.000005)

    def generate(self, messages, schema, slots=None) -> Generation:
        return Generation(
            outcome="ok",
            slot="free-gemini",
            model="gemini-3.5-flash-lite",
            content=json.dumps({"answerable": False, "language": "en", "statements": []}),
            tokens_in=10,
            tokens_out=5,
            cost_usd=0.0,
            latency_ms=1,
        )


@pytest.fixture
def bypass_api(db):
    settings = bypass_settings(db)
    layer = RefusingLayer(_provider_settings(db), vec(db.embed_dim, (0, 1.0)))
    main.app.dependency_overrides[get_settings] = lambda: settings
    main.app.dependency_overrides[main.get_providers] = lambda: layer
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def test_assistant_config_answers_with_the_tenant_of_the_key(bypass_api, tenants):
    _, key_a = tenants("Tenant A", "en", ["Question of A?"])
    _, key_b = tenants("Tenant B", "pt", ["Pergunta de B?"])
    token = tenants.visitor_token()
    headers = {"Authorization": f"Bearer {token}"}

    config_a = bypass_api.get(f"/v1/assistants/{key_a}", headers=headers)
    config_b = bypass_api.get(f"/v1/assistants/{key_b}", headers=headers)

    assert config_a.status_code == 200, config_a.text
    assert config_b.status_code == 200, config_b.text
    assert config_a.json() == {
        "name": "Tenant A",
        "locale": "en",
        "suggested_questions": ["Question of A?"],
        "notices": ["Notice of Tenant A"],
    }
    assert config_b.json() == {
        "name": "Tenant B",
        "locale": "pt",
        "suggested_questions": ["Pergunta de B?"],
        "notices": ["Notice of Tenant B"],
    }


def test_messages_route_stores_and_answers_under_the_tenant_of_the_key(db, bypass_api, tenants):
    tenant_a, key_a = tenants("Tenant A", "en", [])
    tenant_b, key_b = tenants("Tenant B", "pt", [])
    token = tenants.visitor_token()
    headers = {"Authorization": f"Bearer {token}"}

    reply_a = bypass_api.post(
        f"/v1/assistants/{key_a}/messages", json={"question": "Question?"}, headers=headers
    )
    reply_b = bypass_api.post(
        f"/v1/assistants/{key_b}/messages", json={"question": "Pergunta?"}, headers=headers
    )

    assert reply_a.status_code == 200, reply_a.text
    assert reply_b.status_code == 200, reply_b.text
    with psycopg.connect(db.admin) as connection:
        stored = dict(
            connection.execute(
                "SELECT id, tenant_id FROM conversation WHERE id = ANY(%s)",
                ([reply_a.json()["conversation_id"], reply_b.json()["conversation_id"]],),
            ).fetchall()
        )
        message_tenants = dict(
            connection.execute(
                "SELECT conversation_id, array_agg(DISTINCT tenant_id) FROM message "
                "WHERE conversation_id = ANY(%s) GROUP BY conversation_id",
                ([reply_a.json()["conversation_id"], reply_b.json()["conversation_id"]],),
            ).fetchall()
        )

    conversation_a = uuid.UUID(reply_a.json()["conversation_id"])
    conversation_b = uuid.UUID(reply_b.json()["conversation_id"])
    assert stored == {conversation_a: tenant_a, conversation_b: tenant_b}
    assert message_tenants == {conversation_a: [tenant_a], conversation_b: [tenant_b]}
    # Neither tenant has a searchable chunk: the refusal is in the tenant's default locale.
    assert reply_a.json()["language"] == "en"
    assert reply_b.json()["language"] == "pt"


def test_eval_run_uses_the_llm_profile_of_the_key_tenant(db, tenants, tmp_path):
    _, key_a = tenants("Eval A", "en", [], llm_profile=[FREE_GROQ.model_dump()], with_chunk=True)
    _, key_b = tenants("Eval B", "en", [], llm_profile=None, with_chunk=True)
    golden_path = _write_golden(tmp_path / "golden.jsonl", [GOLDEN[0]])

    def run(public_key: str) -> ScriptedEvalLayer:
        layer = ScriptedEvalLayer(
            _provider_settings(db),
            vec(db.embed_dim, (0, 1.0)),
            answers=[make_reply("en", ("Make an entry.", "make an entry in the maintenance"))],
            judges=[verdict(True), verdict(True)],
        )
        run_eval(
            golden_path,
            tenant="aviation",
            public_key=public_key,
            titles={"ac-43-9d": TITLE},
            settings=bypass_settings(db),
            providers=layer,
            eval_settings=_eval_settings(interval=0),
            out_dir=tmp_path / public_key,
            today=date(2026, 12, 10),
            sleep=lambda _: None,
        )
        return layer

    layer_a = run(key_a)
    layer_b = run(key_b)

    # A tenant profile gives its own slots; no profile gives None (global slots, LLM_PIN_SLOT).
    assert [slot.name for slot in layer_a.answer_calls[0]["slots"]] == [FREE_GROQ.name]
    assert layer_b.answer_calls[0]["slots"] is None


def test_file_link_signed_for_one_tenant_does_not_reach_a_document_of_another(
    db, tenants, tmp_path, caplog
):
    tenant_a, _ = tenants("Files A", "en", [])
    tenant_b, _ = tenants("Files B", "en", [])
    document_b = uuid.uuid4()
    relative = f"{tenant_b}/{document_b}.pdf"
    target = tmp_path / relative
    target.parent.mkdir(parents=True)
    target.write_bytes(b"%PDF-1.4\n%B\n%%EOF\n")
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "INSERT INTO document (id, tenant_id, title, source_type, revision, sha256, status, "
            "file_path) VALUES (%s, %s, 'B file', 'pdf', 'A', 'x', 'ready', %s)",
            (document_b, tenant_b, relative),
        )
    settings = bypass_settings(db, data_dir=tmp_path)
    main.app.dependency_overrides[get_settings] = lambda: settings
    token = sign_file_token(tenant_a, document_b, SECRET, int(time.time()) + 3600)
    try:
        with caplog.at_level(logging.WARNING):
            response = TestClient(main.app).get(f"/v1/documents/{document_b}/file?t={token}")
    finally:
        main.app.dependency_overrides.clear()

    assert response.status_code == 404
    # As under the app role: the other tenant's document is never read, so nothing about it
    # reaches the log (a warning would tell that the document exists and is ready).
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert warnings == []
