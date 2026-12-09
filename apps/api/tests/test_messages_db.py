"""Postgres-backed tests for T-026 edge cases (uses the real `db` fixture, no fake DB)."""

import io
import json
import logging
import time
import uuid
from decimal import Decimal

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from app import main
from app.config import Settings, get_settings
from app.logs import JsonFormatter
from app.providers import (
    EmbedResult,
    Generation,
    ProviderSettings,
    Slot,
)
from app.visitors import issue_token

SECRET = "test-session-secret-extra"
MODEL = "embed-v1"
EMBED_COST = 0.000005

RECORD_TEXT = (
    "Each person who maintains, performs preventive maintenance, rebuilds, or alters an "
    "aircraft shall make an entry in the maintenance record containing a description of "
    "work performed and the date of completion."
)
RETENTION_TEXT = (
    "The owner or operator shall retain the records of maintenance for 1 year after the "
    "work is performed."
)
HOURS_TEXT = "A Clínica Serra Clara atende de segunda a sexta-feira, das 7h às 19h."

FREE_GEMINI = Slot(
    name="free-gemini",
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
    model="gemini-3.5-flash-lite",
    api_key_env="GEMINI_FREE_API_KEY",
    paid=False,
    price_in=0,
    price_out=0,
)


def vec(dim: int, *pairs: tuple[int, float]) -> list[float]:
    vector = [0.0] * dim
    for index, value in pairs:
        vector[index] = value
    return vector


def literal(vector: list[float]) -> str:
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


@pytest.fixture
def world(db):
    dim = db.embed_dim
    made: dict[str, list[uuid.UUID]] = {"tenants": [], "visitors": []}

    def make_tenant(locale: str) -> uuid.UUID:
        tenant_id = uuid.uuid4()
        with psycopg.connect(db.admin) as connection:
            connection.execute(
                "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key) "
                "VALUES (%s, %s, 'Test', 'showcase', %s, %s)",
                (tenant_id, f"x-{tenant_id.hex[:12]}", locale, f"pk_{tenant_id.hex}"),
            )
        made["tenants"].append(tenant_id)
        return tenant_id

    def make_document(tenant_id: uuid.UUID, title: str, revision: str | None) -> uuid.UUID:
        with psycopg.connect(db.admin) as connection:
            return connection.execute(
                "INSERT INTO document (tenant_id, title, source_type, revision, sha256, status) "
                "VALUES (%s, %s, 'pdf', %s, 'x', 'ready') RETURNING id",
                (tenant_id, title, revision),
            ).fetchone()[0]

    def make_chunk(
        tenant_id: uuid.UUID,
        document_id: uuid.UUID,
        text: str,
        vector: list[float],
        page: int,
    ) -> uuid.UUID:
        with psycopg.connect(db.admin) as connection:
            return connection.execute(
                "INSERT INTO chunk (tenant_id, document_id, page, ordinal, text, embedding, "
                "embedding_model) VALUES (%s, %s, %s, 0, %s, %s::vector, %s) RETURNING id",
                (tenant_id, document_id, page, text, literal(vector), MODEL),
            ).fetchone()[0]

    def make_visitor() -> str:
        with psycopg.connect(db.admin) as connection:
            visitor_id = connection.execute(
                "INSERT INTO visitor (ip_hash) VALUES ('hash') RETURNING id"
            ).fetchone()[0]
        made["visitors"].append(visitor_id)
        return issue_token(visitor_id, SECRET, int(time.time()))

    aviation = make_tenant("en")
    handbook = make_document(aviation, "AC 43-9D", "D")
    make_chunk(aviation, handbook, RECORD_TEXT, vec(dim, (0, 1.0)), page=4)
    make_chunk(aviation, handbook, RETENTION_TEXT, vec(dim, (0, 1.0), (1, 0.2)), page=5)

    no_rev_tenant = make_tenant("en")
    no_rev_doc = make_document(no_rev_tenant, "Unversioned Guide", None)
    make_chunk(no_rev_tenant, no_rev_doc, RECORD_TEXT, vec(dim, (0, 1.0)), page=1)

    clinic = make_tenant("pt")
    guide = make_document(clinic, "Guia do paciente", "2026-01")
    make_chunk(clinic, guide, HOURS_TEXT, vec(dim, (0, 1.0)), page=2)

    yield {
        "aviation": f"pk_{aviation.hex}",
        "aviation_id": aviation,
        "no_rev": f"pk_{no_rev_tenant.hex}",
        "clinic": f"pk_{clinic.hex}",
        "token": make_visitor(),
        "near": vec(dim, (0, 1.0)),
        "far": vec(dim, (7, 1.0)),
    }
    with psycopg.connect(db.admin) as connection:
        connection.execute("DELETE FROM tenant WHERE id = ANY(%s)", (made["tenants"],))
        connection.execute("DELETE FROM visitor WHERE id = ANY(%s)", (made["visitors"],))


class ScriptedLayer:
    def __init__(self, settings: ProviderSettings, vector: list[float], replies=()):
        self.settings = settings
        self.vector = vector
        self.replies = list(replies)
        self.embedded: list[str] = []
        self.calls: list[dict] = []

    def embed_query(self, text: str) -> EmbedResult:
        self.embedded.append(text)
        return EmbedResult(self.vector, "free", EMBED_COST)

    def generate(self, messages, schema, slots=None) -> Generation:
        self.calls.append({"messages": messages, "schema": schema, "slots": slots})
        reply = self.replies.pop(0)
        return reply(messages) if callable(reply) else reply


def make_reply(
    language: str,
    *statements: tuple[str, str],
    slot: str = "free-gemini",
    model: str = "gemini-3.5-flash-lite",
    tokens_in: int | None = 1000,
    tokens_out: int | None = 100,
    cost_usd: float = 0.0,
):
    def reply(messages):
        chunks = json.loads(messages[1]["content"])["chunks"]

        def chunk_num(quote: str) -> int:
            return next((c["chunk"] for c in chunks if quote in c["text"]), len(chunks) + 1)

        content = {
            "answerable": True,
            "language": language,
            "statements": [
                {"text": text, "citations": [{"chunk": chunk_num(quote), "quote": quote}]}
                for text, quote in statements
            ],
        }
        return Generation(
            outcome="ok",
            slot=slot,
            model=model,
            content=json.dumps(content, ensure_ascii=False),
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            latency_ms=100,
        )

    return reply


@pytest.fixture
def api(db, world):
    provider_settings = ProviderSettings(
        llm_slots=[FREE_GEMINI],
        llm_pin_slot=None,
        llm_slot_cooldown_seconds=60,
        llm_request_timeout_seconds=10,
        embed_base_url="https://embed.example/v1",
        embed_model=MODEL,
        embed_dim=db.embed_dim,
        embed_paid_price_in=0.15,
    )

    def make(
        replies=(),
        vector=None,
        threshold=None,
        question_max_chars=500,
        raise_server_exceptions=True,
    ):
        layer = ScriptedLayer(provider_settings, vector or world["near"], replies)
        settings = Settings(
            database_url=db.app,
            session_secret=SECRET,
            turnstile_secret="1x0000000000000000000000000000000AA",
            visitor_token_ttl_hours=24,
            retrieval_top_k=8,
            retrieval_candidates=30,
            retrieval_rrf_k=60,
            question_max_chars=question_max_chars,
            retrieval_min_similarity=threshold,
        )
        main.app.dependency_overrides[get_settings] = lambda: settings
        main.app.dependency_overrides[main.get_providers] = lambda: layer
        return TestClient(main.app, raise_server_exceptions=raise_server_exceptions), layer

    yield make
    main.app.dependency_overrides.clear()


def stored_messages(db, conversation_id: str) -> dict[str, dict]:
    with psycopg.connect(db.admin) as connection:
        connection.row_factory = dict_row
        return {
            row["role"]: row
            for row in connection.execute(
                "SELECT * FROM message WHERE conversation_id = %s", (conversation_id,)
            ).fetchall()
        }


def test_conversation_of_same_visitor_on_another_tenant_is_not_found(api, world):
    stmt = ("Entry needs work description.", "description of work performed")
    client, layer = api(replies=[make_reply("en", stmt)])

    first = client.post(
        f"/v1/assistants/{world['aviation']}/messages",
        json={"question": "What goes in the maintenance record?"},
        headers={"Authorization": f"Bearer {world['token']}"},
    ).json()

    second = client.post(
        f"/v1/assistants/{world['clinic']}/messages",
        json={"question": "Horário?", "conversation_id": first["conversation_id"]},
        headers={"Authorization": f"Bearer {world['token']}"},
    )

    assert second.status_code == 404
    assert len(layer.embedded) == 1
    assert len(layer.calls) == 1


def test_auth_and_key_and_question_validation_order(api, world):
    client, layer = api()

    no_token = client.post(f"/v1/assistants/{world['aviation']}/messages", json={})
    unknown_key = client.post(
        "/v1/assistants/pk_missing/messages",
        json={},
        headers={"Authorization": f"Bearer {world['token']}"},
    )
    bad_question_and_missing_conv = client.post(
        f"/v1/assistants/{world['aviation']}/messages",
        json={"question": "   ", "conversation_id": str(uuid.uuid4())},
        headers={"Authorization": f"Bearer {world['token']}"},
    )

    assert no_token.status_code == 401
    assert unknown_key.status_code == 404
    assert bad_question_and_missing_conv.status_code == 422
    assert layer.embedded == []


def test_question_max_chars_comes_from_settings(api, world):
    stmt = ("Entry needs work description.", "description of work performed")
    client, layer = api(replies=[make_reply("en", stmt)], question_max_chars=15)

    too_long = client.post(
        f"/v1/assistants/{world['aviation']}/messages",
        json={"question": "Q" * 16},
        headers={"Authorization": f"Bearer {world['token']}"},
    )
    exact = client.post(
        f"/v1/assistants/{world['aviation']}/messages",
        json={"question": "Q" * 15},
        headers={"Authorization": f"Bearer {world['token']}"},
    )

    assert too_long.status_code == 422
    assert exact.status_code == 200, exact.text
    assert layer.embedded == ["Q" * 15]


def test_explicit_null_conversation_id_starts_a_new_conversation(api, world):
    stmt = ("Entry needs work description.", "description of work performed")
    client, _ = api(replies=[make_reply("en", stmt)])

    response = client.post(
        f"/v1/assistants/{world['aviation']}/messages",
        json={"question": "Maintenance record?", "conversation_id": None},
        headers={"Authorization": f"Bearer {world['token']}"},
    )

    assert response.status_code == 200, response.text
    uuid.UUID(response.json()["conversation_id"])


def test_retry_sums_tokens_and_costs_and_uses_last_slot_and_model(api, world, db):
    stmt = ("Entry needs work description.", "description of work performed")
    bad_first = Generation(
        outcome="ok",
        slot="free-gemini",
        model="gemini-3.5-flash-lite",
        content="{not json",
        tokens_in=1000,
        tokens_out=50,
        cost_usd=0.0001,
        latency_ms=80,
    )
    good_second = make_reply(
        "en",
        stmt,
        slot="free-groq",
        model="openai/gpt-oss-120b",
        tokens_in=1200,
        tokens_out=110,
        cost_usd=0.0002,
    )
    client, _ = api(replies=[bad_first, good_second])

    body = client.post(
        f"/v1/assistants/{world['aviation']}/messages",
        json={"question": "Maintenance record?"},
        headers={"Authorization": f"Bearer {world['token']}"},
    ).json()

    assert body["outcome"] == "answered"
    assert body["usage"]["tokens_in"] == 2200
    assert body["usage"]["tokens_out"] == 160
    assert body["usage"]["cost_usd"] == pytest.approx(EMBED_COST + 0.0003)
    assert body["usage"]["provider_slot"] == "free-groq"

    assistant = stored_messages(db, body["conversation_id"])["assistant"]
    assert assistant["provider_slot"] == "free-groq"
    assert assistant["model"] == "openai/gpt-oss-120b"
    assert (assistant["tokens_in"], assistant["tokens_out"]) == (2200, 160)
    assert assistant["cost_usd"] == pytest.approx(Decimal("0.000305"))


def test_two_invalid_outputs_fall_back_to_default_locale_and_refuse_unverified(api, world, db):
    bad = Generation(
        outcome="ok",
        slot="free-gemini",
        model="gemini-3.5-flash-lite",
        content="not json",
        tokens_in=500,
        tokens_out=20,
        cost_usd=0.0,
        latency_ms=40,
    )
    client, _ = api(replies=[bad, bad])

    body = client.post(
        f"/v1/assistants/{world['clinic']}/messages",
        json={"question": "Horário?"},
        headers={"Authorization": f"Bearer {world['token']}"},
    ).json()

    assert body["outcome"] == "refused_unverified"
    assert body["language"] == "pt"
    assert body["usage"]["tokens_in"] == 1000
    assert body["usage"]["tokens_out"] == 40
    assert stored_messages(db, body["conversation_id"])["assistant"]["text"] == ""


def test_partially_verified_joins_kept_statements_with_newline(api, world, db):
    kept_one = ("Describe the work done.", "description of work performed")
    kept_two = ("Keep records for one year.", "for 1 year after the work is performed")
    dropped = ("Unverified claim.", "quote that does not exist anywhere")
    client, _ = api(replies=[make_reply("en", kept_one, dropped, kept_two)])

    body = client.post(
        f"/v1/assistants/{world['aviation']}/messages",
        json={"question": "What are the record rules?"},
        headers={"Authorization": f"Bearer {world['token']}"},
    ).json()

    assert body["outcome"] == "partially_verified"
    assert body["related"] == []
    assert [s["text"] for s in body["statements"]] == [kept_one[0], kept_two[0]]
    assert stored_messages(db, body["conversation_id"])["assistant"]["text"] == (
        f"{kept_one[0]}\n{kept_two[0]}"
    )


def test_model_error_returns_200_and_stores_exchange(api, world, db):
    client, _ = api(replies=[Generation(outcome="error")])

    response = client.post(
        f"/v1/assistants/{world['aviation']}/messages",
        json={"question": "Maintenance record?"},
        headers={"Authorization": f"Bearer {world['token']}"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "error"
    assert body["language"] == "en"
    assert body["statements"] == [] and body["sources"] == [] and body["related"] == []
    assert stored_messages(db, body["conversation_id"])["assistant"]["outcome"] == "error"


def test_document_without_revision_returns_null_revision_in_source(api, world):
    stmt = ("Entry needs work description.", "description of work performed")
    client, _ = api(replies=[make_reply("en", stmt)])

    body = client.post(
        f"/v1/assistants/{world['no_rev']}/messages",
        json={"question": "Maintenance record?"},
        headers={"Authorization": f"Bearer {world['token']}"},
    ).json()

    assert body["outcome"] == "answered"
    assert body["sources"][0]["revision"] is None


def test_below_threshold_refusal_stores_retrieved_and_returns_related(api, world, db):
    client, _ = api(vector=world["far"], threshold=0.5)

    body = client.post(
        f"/v1/assistants/{world['aviation']}/messages",
        json={"question": "Completely off-topic question?"},
        headers={"Authorization": f"Bearer {world['token']}"},
    ).json()

    assert body["outcome"] == "refused_no_evidence"
    assert sorted(r["page"] for r in body["related"]) == [4, 5]
    retrieved = stored_messages(db, body["conversation_id"])["assistant"]["retrieved"]
    assert sorted(r["page"] for r in retrieved) == [4, 5]


def test_provider_warnings_inherit_tenant_scope_and_do_not_leak_after_request(api, world):
    stmt = ("Entry needs work description.", "description of work performed")
    provider_logger = logging.getLogger("app.providers")

    def warning_reply(messages):
        provider_logger.warning("slot free-gemini: rate limited")
        return make_reply("en", stmt)(messages)

    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(lambda record: record.name.startswith("app"))
    root = logging.getLogger()
    root.addHandler(handler)
    previous = root.level
    root.setLevel(logging.INFO)
    try:
        client, _ = api(replies=[warning_reply])
        client.post(
            f"/v1/assistants/{world['aviation']}/messages",
            json={"question": "Maintenance record?"},
            headers={"Authorization": f"Bearer {world['token']}"},
        )
        logging.getLogger("app.main").info("outside request")
    finally:
        root.removeHandler(handler)
        root.setLevel(previous)

    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    in_request = [line for line in lines if line["message"] != "outside request"]
    after_request = [line for line in lines if line["message"] == "outside request"]
    assert any(line["logger"] == "app.providers" for line in in_request)
    assert all(line["tenant_id"] == str(world["aviation_id"]) for line in in_request)
    assert len(after_request) == 1
    assert "tenant_id" not in after_request[0]


def test_a_failing_commit_does_not_return_200_and_stores_nothing(api, world, db, monkeypatch):
    stmt = ("Entry needs work description.", "description of work performed")
    armed = False
    commit_attempts = 0

    class FailingCommitConnection(psycopg.Connection):
        def commit(self) -> None:
            nonlocal commit_attempts
            if armed:
                commit_attempts += 1
                raise psycopg.OperationalError("simulated commit failure")
            super().commit()

    def arm_commit_failure(messages):
        nonlocal armed
        armed = True
        return make_reply("en", stmt)(messages)

    with psycopg.connect(db.admin) as connection:
        before_conversations = connection.execute("SELECT count(*) FROM conversation").fetchone()[0]
        before_messages = connection.execute("SELECT count(*) FROM message").fetchone()[0]

    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(lambda record: record.name == "app.main")
    root = logging.getLogger()
    root.addHandler(handler)
    previous = root.level
    root.setLevel(logging.INFO)
    try:
        client, _ = api(replies=[arm_commit_failure], raise_server_exceptions=False)
        with monkeypatch.context() as mp:
            mp.setattr(main.psycopg, "connect", FailingCommitConnection.connect)
            response = client.post(
                f"/v1/assistants/{world['aviation']}/messages",
                json={"question": "What goes in the maintenance record?"},
                headers={"Authorization": f"Bearer {world['token']}"},
            )
    finally:
        root.removeHandler(handler)
        root.setLevel(previous)

    assert commit_attempts == 1
    assert response.status_code == 500
    assert not any(
        "question handled" in json.loads(line)["message"] for line in stream.getvalue().splitlines()
    )
    with psycopg.connect(db.admin) as connection:
        assert (
            connection.execute("SELECT count(*) FROM conversation").fetchone()[0]
            == before_conversations
        )
        assert connection.execute("SELECT count(*) FROM message").fetchone()[0] == before_messages
