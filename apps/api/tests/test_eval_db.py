"""T-028 acceptance on the test Postgres: a five-item run through the real pipeline (R-EVL-03)."""

import hashlib
import json
import uuid
from datetime import date

import psycopg
import pytest

from app.answer import AnswerResult, parse_answer
from app.config import Settings
from app.eval import EvalSettings, run_eval
from app.providers import EmbedResult, Generation, ProviderSettings, Slot
from app.search import Hit
from app.verify import verify
from tests.test_messages_db import (
    FREE_GEMINI,
    MODEL,
    RECORD_TEXT,
    RETENTION_TEXT,
    SECRET,
    literal,
    make_reply,
    vec,
)

JUDGE_GROQ = Slot(
    name="judge-groq",
    base_url="https://api.groq.com/openai/v1",
    model="openai/gpt-oss-120b",
    api_key_env="GROQ_API_KEY",
    paid=False,
    price_in=0,
    price_out=0,
    max_output_tokens=300,
)
JUDGE_GEMINI = Slot(
    name="judge-gemini",
    base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
    model="gemini-3-flash-preview",
    api_key_env="GEMINI_PAID_API_KEY",
    paid=True,
    price_in=0.5,
    price_out=3.0,
    max_output_tokens=300,
)
TITLE = "AC 43-9D"


def refusal(language: str):
    content = {"answerable": False, "language": language, "statements": []}
    return Generation(
        outcome="ok", slot="free-gemini", model="gemini-3.5-flash-lite",
        content=json.dumps(content), tokens_in=900, tokens_out=20, latency_ms=100,
    )  # fmt: skip


def verdict(correct: bool) -> Generation:
    return Generation(
        outcome="ok", slot="judge", model="judge-model",
        content=json.dumps({"correct": correct, "reason": "compared with the reference"}),
        tokens_in=1000, tokens_out=40, latency_ms=50,
    )  # fmt: skip


GOLDEN = [
    {
        "id": "e1", "question": "When must a mechanic make an entry in the maintenance record?",
        "language": "en", "type": "direct", "answerable": True,
        "reference_answer": "After maintaining, rebuilding or altering an aircraft.",
        "sources": [{"document_slug": "ac-43-9d", "page": 4,
                     "supporting_quote": "shall make an entry in the maintenance record"}],
    },
    {
        "id": "e2", "question": "How long must maintenance records be kept?",
        "language": "en", "type": "direct", "answerable": True,
        "reference_answer": "For 1 year after the work is performed.",
        "sources": [{"document_slug": "ac-43-9d", "page": 5,
                     "supporting_quote": "retain the records of maintenance for 1 year"}],
    },
    {
        "id": "e3", "question": "Who signs the return to service after an alteration?",
        "language": "en", "type": "hard", "answerable": True,
        "reference_answer": "The person who performed the work.",
        "sources": [{"document_slug": "ac-43-9d", "page": 4,
                     "supporting_quote": "shall make an entry"}],
    },
    {
        "id": "e4", "question": "How much does a new tire for a Cessna 172 cost?",
        "language": "en", "type": "unanswerable", "answerable": False,
        "reference_answer": "Not in the documents.", "sources": [],
    },
    {
        "id": "e5", "question": "Quando o mecânico registra o serviço no registro de manutenção?",
        "language": "pt", "type": "cross_language", "answerable": True,
        "reference_answer": "Depois de manutenção, reconstrução ou alteração.",
        "sources": [{"document_slug": "ac-43-9d", "page": 4,
                     "supporting_quote": "shall make an entry in the maintenance record"}],
    },
]  # fmt: skip

ANSWERS = {
    "e1": make_reply("en", ("Make an entry after the work.", "make an entry in the maintenance")),
    "e2": make_reply(
        "en",
        ("Keep them for one year.", "retain the records of maintenance for 1 year"),
        ("Keep them in a fireproof safe.", "a quote that is in no chunk"),
    ),
    "e3": refusal("en"),
    "e4": refusal("en"),
    "e5": make_reply("pt", ("Depois do serviço.", "make an entry in the maintenance record")),
}
VERDICTS = {"e1": (True, True), "e2": (True, False), "e5": (True, True)}


class EvalLayer:
    """Answers by question and judges by item, recording every call."""

    def __init__(self, settings: ProviderSettings, vector: list[float]):
        self.settings = settings
        self.vector = vector
        self.answer_calls: list[str] = []
        self.judge_calls: list[tuple[str, str]] = []
        self.judge_citations: dict[tuple[str, str], list] = {}
        self.by_question = {item["question"]: item["id"] for item in GOLDEN}

    def embed_query(self, text: str) -> EmbedResult:
        return EmbedResult(self.vector, "free", 0.000005)

    def generate(self, messages, schema, slots=None) -> Generation:
        if slots and slots[0].name.startswith("judge"):
            text = " ".join(str(message["content"]) for message in messages)
            item_id = next(i for q, i in self.by_question.items() if q in text)
            self.judge_calls.append((item_id, slots[0].name))
            payload = json.loads(messages[1]["content"])
            self.judge_citations[(item_id, slots[0].name)] = payload.get("citations")
            groq, gemini = VERDICTS[item_id]
            return verdict(groq if slots[0].name == "judge-groq" else gemini)
        question = json.loads(messages[1]["content"])["question"]
        item_id = self.by_question[question]
        self.answer_calls.append(item_id)
        reply = ANSWERS[item_id]
        return reply(messages) if callable(reply) else reply


@pytest.fixture
def tenant(db):
    tenant_id = uuid.uuid4()
    public_key = f"pk_{tenant_id.hex}"
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key) "
            "VALUES (%s, %s, 'Eval', 'showcase', 'en', %s)",
            (tenant_id, f"e-{tenant_id.hex[:12]}", public_key),
        )
        document_id = connection.execute(
            "INSERT INTO document (tenant_id, title, source_type, revision, sha256, status) "
            "VALUES (%s, %s, 'pdf', 'D', 'x', 'ready') RETURNING id",
            (tenant_id, TITLE),
        ).fetchone()[0]
        for page, text, vector in (
            (4, RECORD_TEXT, vec(db.embed_dim, (0, 1.0))),
            (5, RETENTION_TEXT, vec(db.embed_dim, (0, 1.0), (1, 0.2))),
        ):
            connection.execute(
                "INSERT INTO chunk (tenant_id, document_id, page, ordinal, text, embedding, "
                "embedding_model) VALUES (%s, %s, %s, 0, %s, %s::vector, %s)",
                (tenant_id, document_id, page, text, literal(vector), MODEL),
            )
    yield public_key
    with psycopg.connect(db.admin) as connection:
        connection.execute("DELETE FROM tenant WHERE id = %s", (tenant_id,))


def test_five_item_run_writes_json_and_markdown_through_the_real_pipeline(db, tenant, tmp_path):
    golden_path = tmp_path / "golden.jsonl"
    golden_path.write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in GOLDEN), encoding="utf-8"
    )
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
    settings = Settings(
        database_url=db.app,
        session_secret=SECRET,
        turnstile_secret="1x0000000000000000000000000000000AA",
        visitor_token_ttl_hours=24,
        retrieval_top_k=8,
        retrieval_candidates=30,
        retrieval_rrf_k=60,
        question_max_chars=500,
        retrieval_min_similarity=None,
    )
    eval_settings = EvalSettings(
        judge_slots=[JUDGE_GROQ, JUDGE_GEMINI],
        eval_item_interval_seconds=4,
        eval_short_quote_chars=20,
    )
    layer = EvalLayer(provider_settings, vec(db.embed_dim, (0, 1.0)))
    pauses: list[float] = []

    json_path, md_path = run_eval(
        golden_path,
        tenant="aviation",
        public_key=tenant,
        titles={"ac-43-9d": TITLE},
        settings=settings,
        providers=layer,
        eval_settings=eval_settings,
        out_dir=tmp_path / "results",
        today=date(2026, 12, 9),
        sleep=pauses.append,
    )

    assert json_path == tmp_path / "results" / "2026-12-09-aviation.json"
    assert md_path == tmp_path / "results" / "2026-12-09-aviation.md"
    assert pauses == [4, 4, 4, 4]
    assert layer.answer_calls == ["e1", "e2", "e3", "e4", "e5"]
    # Judges only for answerable items that were answered, each judge once.
    assert sorted(layer.judge_calls) == sorted(
        (item_id, judge)
        for item_id in ("e1", "e2", "e5")
        for judge in ("judge-groq", "judge-gemini")
    )

    report = json.loads(json_path.read_text(encoding="utf-8"))
    meta = report["meta"]
    assert meta["tenant"] == "aviation"
    assert meta["date"] == "2026-12-09"
    assert meta["embedding_model"] == MODEL
    assert meta["answer_models"] == ["free-gemini (gemini-3.5-flash-lite)"]
    assert meta["golden_version"] == hashlib.sha256(golden_path.read_bytes()).hexdigest()[:12]
    assert meta["items"] == 5
    # T-028a / D-029: the result records the item interval it ran with.
    assert meta["item_interval_seconds"] == 4

    items = {entry["id"]: entry for entry in report["items"]}
    assert items["e2"]["result"]["outcome"] == "partially_verified"
    assert items["e2"]["dropped_citations"] == 1
    assert items["e2"]["judges_disagree"] is True
    assert items["e3"]["undue_refusal"] is True
    assert items["e4"]["correct_refusal"] is True
    assert items["e1"]["citation_correct"] is True
    assert items["e1"]["accepted_quote_chars"] == [len("make an entry in the maintenance")]

    # T-028a / D-029 (R-EVL-05): both judges get the answer's verified citations, as
    # title, page and quote only; a citation that verification dropped is not sent.
    for item_id in ("e1", "e2", "e5"):
        expected = [
            {"title": src["title"], "page": src["page"], "quote": src["quote"]}
            for src in items[item_id]["result"]["sources"]
        ]
        assert expected, item_id
        assert layer.judge_citations[(item_id, "judge-groq")] == expected
        assert layer.judge_citations[(item_id, "judge-gemini")] == expected
    assert len(layer.judge_citations[("e2", "judge-groq")]) == 1
    assert "a quote that is in no chunk" not in json.dumps(list(layer.judge_citations.values()))
    assert {"title": TITLE, "page": 4, "quote": "make an entry in the maintenance"} in (
        layer.judge_citations[("e1", "judge-groq")]
    )

    metrics = report["summary"]["metrics"]
    assert (metrics["answer_correct"]["count"], metrics["answer_correct"]["n"]) == (1, 3)
    assert (metrics["undue_refusal"]["count"], metrics["undue_refusal"]["n"]) == (1, 3)
    assert (metrics["correct_refusal"]["count"], metrics["correct_refusal"]["n"]) == (1, 1)
    assert (metrics["citation_correct"]["count"], metrics["citation_correct"]["n"]) == (2, 2)
    assert report["summary"]["cross_language"]["answer_correct"] == {"count": 1, "n": 1}
    assert report["summary"]["disagreements"] == 1
    assert report["summary"]["dropped_citations"] == 1

    text = md_path.read_text(encoding="utf-8")
    assert "produced by AI agents" in text
    assert meta["golden_version"] in text


def test_verify_counts_dropped_citations():
    hit = Hit(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        title=TITLE,
        revision="D",
        page=4,
        ordinal=0,
        text=RECORD_TEXT,
        similarity=0.9,
        score=0.1,
    )
    content = {
        "answerable": True,
        "language": "en",
        "statements": [
            {
                "text": "Make an entry.",
                "citations": [
                    {"chunk": 1, "quote": "make an entry"},
                    {"chunk": 1, "quote": "not in the chunk"},
                    {"chunk": 2, "quote": "make an entry"},
                ],
            },
            {"text": "Unsupported.", "citations": [{"chunk": 1, "quote": "also missing"}]},
        ],
    }
    answer = parse_answer(json.dumps(content))
    verified = verify(AnswerResult(outcome="ok", answer=answer, generations=()), [hit])
    assert verified.outcome == "partially_verified"
    assert verified.dropped_citations == 3

    refused = verify(AnswerResult(outcome="invalid", answer=None, generations=()), [hit])
    assert refused.dropped_citations == 0
