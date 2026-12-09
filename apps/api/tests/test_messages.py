"""Acceptance tests for T-026: POST /v1/assistants/{key}/messages end to end (D-024, D-025)."""

import io
import json
import logging
import re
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
    LimitReached,
    ProviderError,
    ProviderSettings,
    Slot,
)
from app.visitors import issue_token

SECRET = "test-session-secret"
MODEL = "embed-v1"
EMBED_COST = 0.000005

RECORD_TEXT = (
    "Each person who maintains, performs preventive maintenance, rebuilds, or alters an "
    "aircraft shall make an entry in the maintenance record of that equipment containing a "
    "description of work performed, the date of completion, and the name of the person "
    "performing the work."
)
RETENTION_TEXT = (
    "The owner or operator shall retain the records of maintenance until the work is "
    "repeated or superseded by other work or for 1 year after the work is performed."
)
HOURS_TEXT = (
    "A Clínica Serra Clara atende de segunda a sexta-feira, das 7h às 19h, e aos sábados, "
    "das 8h às 12h. Não há atendimento aos domingos e feriados."
)

EN_QUESTION = "What must a mechanic write in the maintenance record after working on an aircraft?"
PT_QUESTION = "Em que horário a clínica atende aos sábados?"

FREE_GEMINI = Slot(
    name="free-gemini",
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
    model="gemini-3.5-flash-lite",
    api_key_env="GEMINI_FREE_API_KEY",
    paid=False,
    price_in=0,
    price_out=0,
    reasoning_params={"reasoning_effort": "low"},
)
FREE_GROQ = Slot(
    name="free-groq",
    base_url="https://api.groq.com/openai/v1",
    model="openai/gpt-oss-120b",
    api_key_env="GROQ_API_KEY",
    paid=False,
    price_in=0,
    price_out=0,
)


def vec(dim, *pairs):
    vector = [0.0] * dim
    for index, value in pairs:
        vector[index] = value
    return vector


def literal(vector):
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


# --- World: tenants, documents, chunks, visitors ---------------------------------------------


@pytest.fixture
def world(db):
    dim = db.embed_dim
    made = {"tenants": [], "visitors": []}

    def tenant(locale, llm_profile=None):
        tenant_id = uuid.uuid4()
        with psycopg.connect(db.admin) as connection:
            connection.execute(
                "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, "
                "llm_profile) VALUES (%s, %s, 'Test', 'showcase', %s, %s, %s)",
                (
                    tenant_id,
                    f"t-{tenant_id.hex[:12]}",
                    locale,
                    f"pk_{tenant_id.hex}",
                    json.dumps(llm_profile) if llm_profile is not None else None,
                ),
            )
        made["tenants"].append(tenant_id)
        return tenant_id

    def document(tenant_id, title, revision):
        with psycopg.connect(db.admin) as connection:
            return connection.execute(
                "INSERT INTO document (tenant_id, title, source_type, revision, sha256, status) "
                "VALUES (%s, %s, 'pdf', %s, 'x', 'ready') RETURNING id",
                (tenant_id, title, revision),
            ).fetchone()[0]

    def chunk(tenant_id, document_id, text, vector, page):
        with psycopg.connect(db.admin) as connection:
            return connection.execute(
                "INSERT INTO chunk (tenant_id, document_id, page, ordinal, text, embedding, "
                "embedding_model) VALUES (%s, %s, %s, 0, %s, %s::vector, %s) RETURNING id",
                (tenant_id, document_id, page, text, literal(vector), MODEL),
            ).fetchone()[0]

    def visitor():
        with psycopg.connect(db.admin) as connection:
            visitor_id = connection.execute(
                "INSERT INTO visitor (ip_hash) VALUES ('hash') RETURNING id"
            ).fetchone()[0]
        made["visitors"].append(visitor_id)
        return issue_token(visitor_id, SECRET, int(time.time()))

    aviation = tenant("en")
    handbook = document(aviation, "AC 43-9D", "D")
    chunk(aviation, handbook, RECORD_TEXT, vec(dim, (0, 1.0)), page=4)
    chunk(aviation, handbook, RETENTION_TEXT, vec(dim, (0, 1.0), (1, 0.3)), page=5)

    clinic = tenant("pt")
    guide = document(clinic, "Guia do paciente", "2026-01")
    chunk(clinic, guide, HOURS_TEXT, vec(dim, (0, 1.0)), page=2)

    profiled = tenant("en", llm_profile=[FREE_GROQ.model_dump()])
    manual = document(profiled, "AC 43-9D", "D")
    chunk(profiled, manual, RETENTION_TEXT, vec(dim, (0, 1.0)), page=5)

    empty = tenant("en")

    yield {
        "aviation": f"pk_{aviation.hex}",
        "aviation_id": aviation,
        "handbook": handbook,
        "clinic": f"pk_{clinic.hex}",
        "profiled": f"pk_{profiled.hex}",
        "empty": f"pk_{empty.hex}",
        "token": visitor(),
        "other_token": visitor(),
        "near": vec(dim, (0, 1.0)),
        "far": vec(dim, (7, 1.0)),
    }
    with psycopg.connect(db.admin) as connection:
        connection.execute("DELETE FROM tenant WHERE id = ANY(%s)", (made["tenants"],))
        connection.execute("DELETE FROM visitor WHERE id = ANY(%s)", (made["visitors"],))


# --- Scripted provider layer -----------------------------------------------------------------


def generation(content, slot="free-gemini", model="gemini-3.5-flash-lite"):
    return Generation(
        outcome="ok",
        slot=slot,
        model=model,
        content=content,
        tokens_in=1450,
        tokens_out=140,
        cost_usd=0.0,
        latency_ms=900,
    )


def answer_citing(language, *statements, answerable=True):
    """A model reply built from the request: each (text, quote) cites the chunk that holds it."""

    def reply(messages):
        chunks = json.loads(messages[1]["content"])["chunks"]

        def number(quote):
            return next((c["chunk"] for c in chunks if quote in c["text"]), len(chunks) + 1)

        content = {
            "answerable": answerable,
            "language": language,
            "statements": [
                {"text": text, "citations": [{"chunk": number(quote), "quote": quote}]}
                for text, quote in statements
            ],
        }
        return generation(json.dumps(content, ensure_ascii=False))

    return reply


class FakeLayer:
    def __init__(self, settings, vector, replies=(), embed_error=None):
        self.settings = settings
        self.vector = vector
        self.replies = list(replies)
        self.embed_error = embed_error
        self.embedded: list[str] = []
        self.calls: list[dict] = []

    def embed_query(self, text):
        self.embedded.append(text)
        if self.embed_error is not None:
            raise self.embed_error
        return EmbedResult(self.vector, "free", EMBED_COST)

    def generate(self, messages, schema, slots=None):
        self.calls.append({"messages": messages, "schema": schema, "slots": slots})
        reply = self.replies.pop(0)
        return reply(messages) if callable(reply) else reply


@pytest.fixture
def api(db, world):
    """api(replies=..., vector=..., threshold=..., embed_error=...) -> (client, layer)."""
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

    def make(replies=(), vector=None, threshold=None, embed_error=None):
        layer = FakeLayer(provider_settings, vector or world["near"], replies, embed_error)
        settings = Settings(
            database_url=db.app,
            session_secret=SECRET,
            turnstile_secret="1x0000000000000000000000000000000AA",
            visitor_token_ttl_hours=24,
            retrieval_top_k=8,
            retrieval_candidates=30,
            retrieval_rrf_k=60,
            question_max_chars=500,
            retrieval_min_similarity=threshold,
        )
        main.app.dependency_overrides[get_settings] = lambda: settings
        main.app.dependency_overrides[main.get_providers] = lambda: layer
        return TestClient(main.app), layer

    yield make
    main.app.dependency_overrides.clear()


def ask(client, key, token, question, conversation_id=None):
    body = {"question": question}
    if conversation_id is not None:
        body["conversation_id"] = conversation_id
    return client.post(
        f"/v1/assistants/{key}/messages",
        json=body,
        headers={"Authorization": f"Bearer {token}"},
    )


def stored(db, conversation_id):
    with psycopg.connect(db.admin) as connection:
        connection.row_factory = dict_row
        return {
            row["role"]: row
            for row in connection.execute(
                "SELECT * FROM message WHERE conversation_id = %s", (conversation_id,)
            ).fetchall()
        }


def count(db, table):
    with psycopg.connect(db.admin) as connection:
        return connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


RECORD_ANSWER = (
    "The entry must describe the work, give the completion date and name who did it.",
    "description of work performed, the date of completion",
)


# --- The answer ------------------------------------------------------------------------------


def test_an_english_question_gets_a_verified_answer_with_sources_and_usage(api, world):
    client, layer = api(replies=[answer_citing("en", RECORD_ANSWER)])

    response = ask(client, world["aviation"], world["token"], EN_QUESTION)

    assert response.status_code == 200, response.text
    body = response.json()
    uuid.UUID(body["conversation_id"])
    assert body["outcome"] == "answered"
    assert body["language"] == "en"
    assert body["statements"] == [{"text": RECORD_ANSWER[0], "sources": [1]}]
    # D-026 point 4: the url carries a signature before the page fragment.
    signed = body["sources"][0]["url"]
    assert re.fullmatch(rf"/v1/documents/{world['handbook']}/file\?t=f1\.[^#]+#page=4", signed)
    assert [
        {**source, "url": re.sub(r"\?t=[^#]*", "", source["url"])} for source in body["sources"]
    ] == [
        {
            "n": 1,
            "document_id": str(world["handbook"]),
            "title": "AC 43-9D",
            "page": 4,
            "quote": RECORD_ANSWER[1],
            "revision": "D",
            "url": f"/v1/documents/{world['handbook']}/file#page=4",
        }
    ]
    assert body["related"] == []
    usage = body["usage"]
    assert usage["tokens_in"] == 1450
    assert usage["tokens_out"] == 140
    assert usage["cost_usd"] == pytest.approx(EMBED_COST)
    assert usage["provider_slot"] == "free-gemini"
    assert isinstance(usage["latency_ms"], int) and usage["latency_ms"] >= 0
    assert layer.embedded == [EN_QUESTION]
    assert len(layer.calls) == 1
    assert layer.calls[0]["slots"] is None  # no profile: LLM_PIN_SLOT still applies


def test_a_portuguese_question_is_answered_in_portuguese(api, world):
    statement = ("Aos sábados, a clínica atende das 8h às 12h.", "aos sábados, das 8h às 12h")
    client, _ = api(replies=[answer_citing("pt", statement)])

    body = ask(client, world["clinic"], world["token"], PT_QUESTION).json()

    assert body["outcome"] == "answered"
    assert body["language"] == "pt"
    assert body["sources"][0]["quote"] == "aos sábados, das 8h às 12h"
    assert body["sources"][0]["title"] == "Guia do paciente"


def test_the_exchange_is_stored_with_its_usage(api, world, db):
    client, _ = api(replies=[answer_citing("en", RECORD_ANSWER)])

    body = ask(client, world["aviation"], world["token"], EN_QUESTION).json()

    rows = stored(db, body["conversation_id"])
    assert set(rows) == {"user", "assistant"}
    assert rows["user"]["text"] == EN_QUESTION
    assert rows["user"]["tenant_id"] == world["aviation_id"]
    assistant = rows["assistant"]
    assert assistant["outcome"] == "answered"
    assert assistant["language"] == "en"
    assert assistant["text"] == RECORD_ANSWER[0]
    assert assistant["statements"] == body["statements"]
    # D-026 point 4: the response signs each url, the stored message keeps it unsigned.
    assert assistant["sources"] == [
        {**source, "url": re.sub(r"\?t=[^#]*", "", source["url"])} for source in body["sources"]
    ]
    assert assistant["provider_slot"] == "free-gemini"
    assert assistant["model"] == "gemini-3.5-flash-lite"
    assert (assistant["tokens_in"], assistant["tokens_out"]) == (1450, 140)
    assert assistant["cost_usd"] == pytest.approx(Decimal(str(EMBED_COST)))
    assert assistant["latency_ms"] == body["usage"]["latency_ms"]
    retrieved = assistant["retrieved"]
    assert len(retrieved) == 2
    assert {"chunk_id", "document_id", "page", "similarity", "score"} <= set(retrieved[0])
    assert sorted(r["page"] for r in retrieved) == [4, 5]


# --- Conversations ---------------------------------------------------------------------------


def test_a_follow_up_question_continues_the_conversation(api, world, db):
    retention = (
        "Records are kept for one year or until the work is repeated.",
        "for 1 year after the work is performed",
    )
    client, _ = api(replies=[answer_citing("en", RECORD_ANSWER), answer_citing("en", retention)])

    first = ask(client, world["aviation"], world["token"], EN_QUESTION).json()
    second = ask(
        client,
        world["aviation"],
        world["token"],
        "And for how long does the owner have to keep that record?",
        conversation_id=first["conversation_id"],
    )

    assert second.status_code == 200, second.text
    assert second.json()["conversation_id"] == first["conversation_id"]
    with psycopg.connect(db.admin) as connection:
        messages = connection.execute(
            "SELECT count(*) FROM message WHERE conversation_id = %s",
            (first["conversation_id"],),
        ).fetchone()[0]
    assert messages == 4


def test_a_conversation_of_another_visitor_is_not_found(api, world, db):
    client, layer = api(replies=[answer_citing("en", RECORD_ANSWER)])
    first = ask(client, world["aviation"], world["token"], EN_QUESTION).json()
    before = count(db, "message")

    response = ask(
        client,
        world["aviation"],
        world["other_token"],
        "Can I read the previous answer?",
        conversation_id=first["conversation_id"],
    )

    assert response.status_code == 404
    assert count(db, "message") == before
    assert len(layer.calls) == 1


def test_a_conversation_id_that_does_not_exist_is_not_found(api, world):
    client, layer = api()

    response = ask(
        client, world["aviation"], world["token"], EN_QUESTION, conversation_id=str(uuid.uuid4())
    )

    assert response.status_code == 404
    assert layer.embedded == []


# --- Refusals and the evidence check ---------------------------------------------------------


def test_an_unverified_answer_is_refused_with_related_pages(api, world, db):
    invented = ("Records must be kept for ten years.", "for 10 years after the work")
    client, _ = api(replies=[answer_citing("en", invented)])

    body = ask(client, world["aviation"], world["token"], EN_QUESTION).json()

    assert body["outcome"] == "refused_unverified"
    assert body["statements"] == []
    assert body["sources"] == []
    assert sorted(r["page"] for r in body["related"]) == [4, 5]
    assert all(set(r) == {"title", "page", "url"} for r in body["related"])
    assert stored(db, body["conversation_id"])["assistant"]["text"] == ""


def test_below_the_evidence_threshold_the_model_is_not_called(api, world):
    client, layer = api(vector=world["far"], threshold=0.5)

    body = ask(client, world["aviation"], world["token"], "Who won the 1998 football world cup?")

    assert body.status_code == 200
    body = body.json()
    assert body["outcome"] == "refused_no_evidence"
    assert body["statements"] == []
    assert layer.calls == []
    assert body["usage"]["provider_slot"] is None
    assert body["usage"]["tokens_in"] is None
    assert body["usage"]["cost_usd"] == pytest.approx(EMBED_COST)
    assert body["language"] == "en"  # the tenant's default locale


def test_without_a_threshold_the_model_is_called(api, world):
    client, layer = api(
        replies=[answer_citing("en", answerable=False)], vector=world["far"], threshold=None
    )

    body = ask(client, world["aviation"], world["token"], "Who won the 1998 football world cup?")

    assert body.json()["outcome"] == "refused_no_evidence"
    assert len(layer.calls) == 1


def test_a_tenant_without_documents_is_refused_without_calling_the_model(api, world):
    client, layer = api()

    body = ask(client, world["empty"], world["token"], EN_QUESTION).json()

    assert body["outcome"] == "refused_no_evidence"
    assert body["related"] == []
    assert layer.calls == []


def test_the_tenant_provider_profile_is_used(api, world):
    retention = ("Records are kept for one year.", "for 1 year after the work is performed")
    client, layer = api(replies=[answer_citing("en", retention)])

    body = ask(client, world["profiled"], world["token"], "How long are maintenance records kept?")

    assert body.json()["outcome"] == "answered"
    assert [slot.name for slot in layer.calls[0]["slots"]] == ["free-groq"]


# --- Limits and failures ---------------------------------------------------------------------


def test_a_limit_on_the_answer_model_is_limit_reached_with_status_200(api, world, db):
    client, _ = api(replies=[Generation(outcome="limit_reached")])

    response = ask(client, world["aviation"], world["token"], EN_QUESTION)

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "limit_reached"
    assert body["statements"] == [] and body["sources"] == [] and body["related"] == []
    assert stored(db, body["conversation_id"])["assistant"]["outcome"] == "limit_reached"


def test_a_limit_on_the_embedding_stops_before_search(api, world):
    client, layer = api(embed_error=LimitReached("paid spending cap"))

    response = ask(client, world["aviation"], world["token"], EN_QUESTION)

    assert response.status_code == 200
    assert response.json()["outcome"] == "limit_reached"
    assert layer.calls == []


def test_an_embedding_failure_is_an_error_with_status_200(api, world, db):
    client, layer = api(embed_error=ProviderError("paid embedding request failed"))

    response = ask(client, world["clinic"], world["token"], PT_QUESTION)

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "error"
    assert body["language"] == "pt"
    assert layer.calls == []
    assert stored(db, body["conversation_id"])["assistant"]["outcome"] == "error"


# --- Validation and access -------------------------------------------------------------------

INVALID_BODIES = {
    "missing question": {},
    "empty": {"question": ""},
    "blank": {"question": "   \n\t "},
    "one character too long": {"question": "Q" * 501},
    "NUL byte": {"question": "What time does the clinic\x00 open on Saturdays?"},
    "extra field": {"question": EN_QUESTION, "debug": True},
}


@pytest.mark.parametrize("body", INVALID_BODIES.values(), ids=INVALID_BODIES.keys())
def test_invalid_questions_are_rejected_before_any_provider_call(api, world, db, body):
    client, layer = api()
    before = count(db, "conversation")

    response = client.post(
        f"/v1/assistants/{world['aviation']}/messages",
        json=body,
        headers={"Authorization": f"Bearer {world['token']}"},
    )

    assert response.status_code == 422
    assert layer.embedded == []
    assert count(db, "conversation") == before


def test_a_question_of_exactly_the_maximum_length_is_accepted(api, world):
    sentence = "What must the maintenance record say about the work done on the aircraft? "
    question = (sentence * 10)[:499] + "?"
    client, layer = api(replies=[answer_citing("en", RECORD_ANSWER)])

    response = ask(client, world["aviation"], world["token"], question)

    assert len(question) == 500
    assert response.status_code == 200, response.text
    assert layer.embedded == [question]


def test_a_question_without_a_token_is_rejected(api, world):
    client, layer = api()

    response = client.post(
        f"/v1/assistants/{world['aviation']}/messages", json={"question": EN_QUESTION}
    )

    assert response.status_code == 401
    assert layer.embedded == []


def test_a_question_to_an_unknown_assistant_is_not_found(api, world):
    client, layer = api()

    response = ask(client, "pk_does_not_exist", world["token"], EN_QUESTION)

    assert response.status_code == 404
    assert layer.embedded == []


# --- R-OPS-02 --------------------------------------------------------------------------------


def test_every_log_line_of_a_question_is_json_with_the_tenant_id(api, world):
    assert any(isinstance(h.formatter, JsonFormatter) for h in logging.getLogger().handlers)
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(lambda record: record.name.startswith("app"))
    root = logging.getLogger()
    root.addHandler(handler)
    previous = root.level
    root.setLevel(logging.INFO)
    try:
        client, _ = api(replies=[answer_citing("en", RECORD_ANSWER)])
        ask(client, world["aviation"], world["token"], EN_QUESTION)
    finally:
        root.removeHandler(handler)
        root.setLevel(previous)

    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert lines, "the route logs at least one line per question"
    assert all(line["tenant_id"] == str(world["aviation_id"]) for line in lines)
    assert all({"time", "level", "logger", "message"} <= set(line) for line in lines)
    assert not any(EN_QUESTION in json.dumps(line) for line in lines)
    assert not any(RECORD_ANSWER[0] in json.dumps(line) for line in lines)
