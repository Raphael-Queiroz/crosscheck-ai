"""Postgres-backed implementer tests for T-028 (uses the real `db` fixture, no fake DB)."""

import hashlib
import io
import json
import logging
import uuid
from datetime import date
from pathlib import Path

import psycopg
import pytest

from app import eval as eval_mod
from app.config import Settings
from app.eval import (
    EvalError,
    EvalSettings,
    build_judge_messages,
    main,
    render_markdown,
    run_eval,
    summarize,
)
from app.logs import JsonFormatter
from app.providers import (
    EmbedResult,
    Generation,
    PgUsageStore,
    ProviderLayer,
    ProviderSettings,
    Slot,
)
from tests.provider_fakes import Clock, StubTransport, chat_ok, respond
from tests.test_eval_db import GOLDEN, JUDGE_GEMINI, JUDGE_GROQ, TITLE, refusal, verdict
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

REPO_ROOT = Path(__file__).resolve().parents[3]

FREE_GROQ = Slot(
    name="free-groq",
    base_url="https://api.groq.com/openai/v1",
    model="openai/gpt-oss-120b",
    api_key_env="GROQ_API_KEY",
    paid=False,
    price_in=0,
    price_out=0,
)


def _settings(db, *, threshold: float | None = None) -> Settings:
    return Settings(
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


def _provider_settings(db, *, slots=None, paid_daily_cap_usd: float = 0.50) -> ProviderSettings:
    return ProviderSettings(
        llm_slots=slots or [FREE_GEMINI],
        llm_pin_slot=None,
        llm_slot_cooldown_seconds=60,
        llm_request_timeout_seconds=10,
        embed_base_url="https://embed.example/v1",
        embed_model=MODEL,
        embed_dim=db.embed_dim,
        embed_paid_price_in=0.15,
        paid_daily_cap_usd=paid_daily_cap_usd,
        paid_max_request_usd=0.01,
    )


def _eval_settings(interval: float = 4, short_chars: int = 20) -> EvalSettings:
    return EvalSettings(
        judge_slots=[JUDGE_GROQ, JUDGE_GEMINI],
        eval_item_interval_seconds=interval,
        eval_short_quote_chars=short_chars,
    )


@pytest.fixture
def eval_tenant(db):
    created: list[uuid.UUID] = []

    def make(*, llm_profile=None, title: str = TITLE, slug: str | None = None):
        tenant_id = uuid.uuid4()
        public_key = f"pk_{tenant_id.hex}"
        with psycopg.connect(db.admin) as connection:
            connection.execute(
                "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, "
                "llm_profile) VALUES (%s, %s, 'Eval', 'showcase', 'en', %s, %s)",
                (
                    tenant_id,
                    slug or f"ev-{tenant_id.hex[:12]}",
                    public_key,
                    json.dumps(llm_profile) if llm_profile is not None else None,
                ),
            )
            doc_id = connection.execute(
                "INSERT INTO document (tenant_id, title, source_type, revision, sha256, status) "
                "VALUES (%s, %s, 'pdf', 'D', 'x', 'ready') RETURNING id",
                (tenant_id, title),
            ).fetchone()[0]
            for page, text, vector in (
                (4, RECORD_TEXT, vec(db.embed_dim, (0, 1.0))),
                (5, RETENTION_TEXT, vec(db.embed_dim, (0, 1.0), (1, 0.2))),
            ):
                connection.execute(
                    "INSERT INTO chunk (tenant_id, document_id, page, ordinal, text, embedding, "
                    "embedding_model) VALUES (%s, %s, %s, 0, %s, %s::vector, %s)",
                    (tenant_id, doc_id, page, text, literal(vector), MODEL),
                )
        created.append(tenant_id)
        return tenant_id, public_key

    yield make
    if created:
        with psycopg.connect(db.admin) as connection:
            connection.execute("DELETE FROM tenant WHERE id = ANY(%s)", (created,))


class ScriptedEvalLayer:
    def __init__(self, settings: ProviderSettings, vector: list[float], answers, judges=None):
        self.settings = settings
        self.vector = vector
        self.answers = list(answers)
        self.judges = list(judges or ())
        self.answer_calls: list[dict] = []
        self.judge_calls: list[dict] = []

    def embed_query(self, text: str) -> EmbedResult:
        return EmbedResult(self.vector, "free", 0.000005)

    def generate(self, messages, schema, slots=None) -> Generation:
        if slots and slots[0].name.startswith("judge"):
            self.judge_calls.append({"messages": messages, "schema": schema, "slots": slots})
            reply = self.judges.pop(0)
            return reply(messages) if callable(reply) else reply
        self.answer_calls.append({"messages": messages, "schema": schema, "slots": slots})
        reply = self.answers.pop(0)
        return reply(messages) if callable(reply) else reply


def _write_golden(path: Path, items: list[dict]) -> Path:
    path.write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items),
        encoding="utf-8",
    )
    return path


def test_run_eval_persists_nothing_and_records_t029_diagnostics(db, eval_tenant, tmp_path):
    tenant_id, public_key = eval_tenant()
    golden_path = _write_golden(tmp_path / "golden.jsonl", [GOLDEN[0], GOLDEN[3]])

    with psycopg.connect(db.admin) as connection:
        before_convs = connection.execute("SELECT count(*) FROM conversation").fetchone()[0]
        before_msgs = connection.execute("SELECT count(*) FROM message").fetchone()[0]

    layer = ScriptedEvalLayer(
        _provider_settings(db),
        vec(db.embed_dim, (0, 1.0)),
        answers=[
            make_reply(
                "en",
                ("Make an entry after the work.", "make an entry in the maintenance"),
                cost_usd=0.0002,
            ),
            refusal("en"),
        ],
        judges=[
            Generation(
                outcome="ok",
                slot="judge-groq",
                model="openai/gpt-oss-120b",
                content=json.dumps({"correct": True, "reason": "Matches rule."}),
                tokens_in=600,
                tokens_out=35,
                cost_usd=0.0,
                latency_ms=42,
            ),
            Generation(
                outcome="ok",
                slot="judge-gemini",
                model="gemini-3-flash-preview",
                content=json.dumps({"correct": True, "reason": "Factually accurate."}),
                tokens_in=580,
                tokens_out=30,
                cost_usd=0.00038,
                latency_ms=95,
            ),
        ],
    )

    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(lambda record: record.name == "app.eval")
    root = logging.getLogger()
    root.addHandler(handler)
    previous_level = root.level
    root.setLevel(logging.INFO)
    try:
        json_path, _ = run_eval(
            golden_path,
            tenant="aviation",
            public_key=public_key,
            titles={"ac-43-9d": TITLE},
            settings=_settings(db),
            providers=layer,
            eval_settings=_eval_settings(interval=0),
            out_dir=tmp_path / "results",
            today=date(2026, 12, 9),
            sleep=lambda _: None,
        )
    finally:
        root.removeHandler(handler)
        root.setLevel(previous_level)

    with psycopg.connect(db.admin) as connection:
        assert connection.execute("SELECT count(*) FROM conversation").fetchone()[0] == before_convs
        assert connection.execute("SELECT count(*) FROM message").fetchone()[0] == before_msgs

    report = json.loads(json_path.read_text(encoding="utf-8"))
    first = report["items"][0]["result"]
    assert "related" not in first
    assert first["statements"] == ["Make an entry after the work."]
    assert first["best_similarity"] == pytest.approx(1.0)
    assert len(first["retrieved"]) == 2
    assert set(first["retrieved"][0]) == {"title", "page", "similarity", "score"}
    assert first["judge_reasons"] == {
        "judge-groq": "Matches rule.",
        "judge-gemini": "Factually accurate.",
    }
    answer_usage = first["usage"]["answer"]
    assert set(answer_usage) == {
        "tokens_in",
        "tokens_out",
        "cost_usd",
        "slot",
        "model",
        "latency_ms",
    }
    assert answer_usage["tokens_in"] == 1000
    assert answer_usage["tokens_out"] == 100
    assert answer_usage["cost_usd"] == pytest.approx(0.000205)
    assert answer_usage["slot"] == "free-gemini"
    assert answer_usage["model"] == "gemini-3.5-flash-lite"
    assert isinstance(answer_usage["latency_ms"], int) and answer_usage["latency_ms"] >= 0
    assert first["usage"]["judges"]["judge-gemini"] == {
        "tokens_in": 580,
        "tokens_out": 30,
        "cost_usd": pytest.approx(0.00038),
        "slot": "judge-gemini",
        "model": "gemini-3-flash-preview",
        "latency_ms": 95,
    }

    second = report["items"][1]["result"]
    assert "related" not in second
    assert second["statements"] == []
    assert second["verdicts"] == {}
    assert second["judge_reasons"] == {}
    assert second["usage"]["judges"] == {}

    # Logs carry tenant_id and never leak question or answer text.
    log_lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert len(log_lines) == 2
    assert all(line["tenant_id"] == str(tenant_id) for line in log_lines)
    assert not any(GOLDEN[0]["question"] in json.dumps(line) for line in log_lines)
    assert not any("Make an entry after the work." in json.dumps(line) for line in log_lines)


def test_run_eval_limit_and_replacing_existing_files(db, eval_tenant, tmp_path):
    _, public_key = eval_tenant()
    golden_path = _write_golden(tmp_path / "golden.jsonl", GOLDEN)
    full_version = hashlib.sha256(golden_path.read_bytes()).hexdigest()[:12]
    pauses: list[float] = []

    layer_two = ScriptedEvalLayer(
        _provider_settings(db),
        vec(db.embed_dim, (0, 1.0)),
        answers=[
            make_reply("en", ("Make an entry.", "make an entry in the maintenance")),
            make_reply("en", ("Keep 1 year.", "retain the records of maintenance for 1 year")),
        ],
        judges=[verdict(True), verdict(True), verdict(True), verdict(True)],
    )
    json_path, md_path = run_eval(
        golden_path,
        tenant="aviation",
        public_key=public_key,
        titles={"ac-43-9d": TITLE},
        settings=_settings(db),
        providers=layer_two,
        eval_settings=_eval_settings(interval=3),
        out_dir=tmp_path / "results",
        today=date(2026, 12, 9),
        sleep=pauses.append,
        limit=2,
    )
    assert pauses == [3]
    first_report = json.loads(json_path.read_text(encoding="utf-8"))
    assert first_report["meta"]["items"] == 2
    assert first_report["meta"]["limit"] == 2
    assert first_report["meta"]["golden_version"] == full_version
    assert [entry["id"] for entry in first_report["items"]] == ["e1", "e2"]

    # Second run on the same date replaces both files; limit=1 never sleeps.
    pauses.clear()
    layer_one = ScriptedEvalLayer(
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
        settings=_settings(db),
        providers=layer_one,
        eval_settings=_eval_settings(interval=3),
        out_dir=tmp_path / "results",
        today=date(2026, 12, 9),
        sleep=pauses.append,
        limit=1,
    )
    assert pauses == []
    second_report = json.loads(json_path.read_text(encoding="utf-8"))
    assert second_report["meta"]["items"] == 1
    assert second_report["meta"]["limit"] == 1
    assert "(limit 1)" in md_path.read_text(encoding="utf-8")


def test_run_eval_threshold_refusal_keeps_retrieved_hits_and_skips_model_and_judges(
    db, eval_tenant, tmp_path
):
    _, public_key = eval_tenant()
    golden_path = _write_golden(tmp_path / "golden.jsonl", [GOLDEN[3]])
    layer = ScriptedEvalLayer(_provider_settings(db), vec(db.embed_dim, (7, 1.0)), answers=[])

    json_path, _ = run_eval(
        golden_path,
        tenant="aviation",
        public_key=public_key,
        titles={"ac-43-9d": TITLE},
        settings=_settings(db, threshold=0.5),
        providers=layer,
        eval_settings=_eval_settings(interval=0),
        out_dir=tmp_path / "results",
        today=date(2026, 12, 9),
        sleep=lambda _: None,
    )

    assert layer.answer_calls == []
    assert layer.judge_calls == []
    report = json.loads(json_path.read_text(encoding="utf-8"))
    item_result = report["items"][0]["result"]
    assert item_result["outcome"] == "refused_no_evidence"
    assert item_result["best_similarity"] == pytest.approx(0.0)
    assert sorted(hit["page"] for hit in item_result["retrieved"]) == [4, 5]
    assert item_result["usage"]["answer"]["slot"] is None
    assert item_result["usage"]["answer"]["cost_usd"] == pytest.approx(0.000005)
    assert report["items"][0]["correct_refusal"] is True


def test_run_eval_records_dropped_citations_on_refused_unverified_and_skips_judges(
    db, eval_tenant, tmp_path
):
    _, public_key = eval_tenant()
    golden_path = _write_golden(tmp_path / "golden.jsonl", [GOLDEN[0]])
    layer = ScriptedEvalLayer(
        _provider_settings(db),
        vec(db.embed_dim, (0, 1.0)),
        answers=[
            make_reply(
                "en",
                ("Wrong claim one.", "quote missing one"),
                ("Wrong claim two.", "quote missing two"),
            )
        ],
    )

    json_path, _ = run_eval(
        golden_path,
        tenant="aviation",
        public_key=public_key,
        titles={"ac-43-9d": TITLE},
        settings=_settings(db),
        providers=layer,
        eval_settings=_eval_settings(interval=0),
        out_dir=tmp_path / "results",
        today=date(2026, 12, 9),
        sleep=lambda _: None,
    )

    assert layer.judge_calls == []
    report = json.loads(json_path.read_text(encoding="utf-8"))
    entry = report["items"][0]
    assert entry["result"]["outcome"] == "refused_unverified"
    assert entry["result"]["dropped_citations"] == 2
    assert entry["dropped_citations"] == 2
    assert entry["undue_refusal"] is True
    assert entry["answer_correct"] is False
    assert report["summary"]["dropped_citations"] == 2
    assert report["summary"]["short_quote_answers"]["n"] == 0


def test_run_eval_retry_invalid_judge_and_sorted_answer_models(db, eval_tenant, tmp_path):
    _, public_key = eval_tenant()
    golden_path = _write_golden(tmp_path / "golden.jsonl", [GOLDEN[0], GOLDEN[1]])
    bad_first = Generation(
        outcome="ok",
        slot="free-groq",
        model="openai/gpt-oss-120b",
        content="{broken json",
        tokens_in=800,
        tokens_out=25,
        cost_usd=0.0,
        latency_ms=40,
    )
    layer = ScriptedEvalLayer(
        _provider_settings(db, slots=[FREE_GEMINI, FREE_GROQ]),
        vec(db.embed_dim, (0, 1.0)),
        answers=[
            bad_first,
            make_reply(
                "en",
                ("Make an entry.", "make an entry in the maintenance"),
                slot="free-gemini",
                model="gemini-3.5-flash-lite",
                tokens_in=900,
                tokens_out=60,
            ),
            make_reply(
                "en",
                ("Keep 1 year.", "retain the records of maintenance for 1 year"),
                slot="free-groq",
                model="openai/gpt-oss-120b",
                tokens_in=1100,
                tokens_out=70,
            ),
        ],
        judges=[
            verdict(True),
            verdict(True),
            Generation(
                outcome="ok",
                slot="judge-groq",
                model="openai/gpt-oss-120b",
                content=json.dumps({"correct": "not-a-bool", "reason": "bad type"}),
                tokens_in=500,
                tokens_out=20,
                latency_ms=30,
            ),
            Generation(outcome="error"),
        ],
    )

    json_path, _ = run_eval(
        golden_path,
        tenant="aviation",
        public_key=public_key,
        titles={"ac-43-9d": TITLE},
        settings=_settings(db),
        providers=layer,
        eval_settings=_eval_settings(interval=0),
        out_dir=tmp_path / "results",
        today=date(2026, 12, 9),
        sleep=lambda _: None,
    )

    report = json.loads(json_path.read_text(encoding="utf-8"))
    assert report["meta"]["answer_models"] == [
        "free-gemini (gemini-3.5-flash-lite)",
        "free-groq (openai/gpt-oss-120b)",
    ]
    first, second = report["items"]
    assert first["result"]["usage"]["answer"]["tokens_in"] == 1700
    assert first["result"]["usage"]["answer"]["tokens_out"] == 85
    assert first["result"]["usage"]["answer"]["slot"] == "free-gemini"
    assert second["result"]["verdicts"] == {"judge-groq": None, "judge-gemini": None}
    assert second["result"]["judge_reasons"] == {"judge-groq": None, "judge-gemini": None}
    assert second["judge_unavailable"] is True
    assert second["judges_disagree"] is False
    assert second["answer_correct"] is False
    assert report["summary"]["judge_unavailable"] == 1


def test_run_eval_respects_tenant_llm_profile_and_rejects_unknown_key(db, eval_tenant, tmp_path):
    _, public_key = eval_tenant(llm_profile=[FREE_GROQ.model_dump()])
    golden_path = _write_golden(tmp_path / "golden.jsonl", [GOLDEN[0]])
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
        settings=_settings(db),
        providers=layer,
        eval_settings=_eval_settings(interval=0),
        out_dir=tmp_path / "results",
        today=date(2026, 12, 9),
        sleep=lambda _: None,
    )
    assert [slot.name for slot in layer.answer_calls[0]["slots"]] == ["free-groq"]

    with pytest.raises(EvalError, match="Tenant not found"):
        run_eval(
            golden_path,
            tenant="aviation",
            public_key="pk_does_not_exist",
            titles={"ac-43-9d": TITLE},
            settings=_settings(db),
            providers=layer,
            eval_settings=_eval_settings(interval=0),
            out_dir=tmp_path / "results",
            today=date(2026, 12, 9),
            sleep=lambda _: None,
        )


def test_paid_judge_counts_toward_paid_daily_cap_in_postgres(db, eval_tenant, tmp_path):
    """D-028 point 5: paid judge reservations and charges go through PgUsageStore."""
    _, public_key = eval_tenant()
    golden_path = _write_golden(tmp_path / "golden.jsonl", [GOLDEN[0], GOLDEN[1]])
    clock = Clock()

    with psycopg.connect(db.admin) as connection:
        connection.execute("DELETE FROM usage_counter WHERE scope = 'paid_usd_micro'")

    answer_body_1 = {
        "answerable": True,
        "language": "en",
        "statements": [
            {
                "text": "Make an entry after the work.",
                "citations": [{"chunk": 1, "quote": "make an entry in the maintenance"}],
            }
        ],
    }
    answer_body_2 = {
        "answerable": True,
        "language": "en",
        "statements": [
            {
                "text": "Keep records for one year.",
                "citations": [
                    {"chunk": 2, "quote": "retain the records of maintenance for 1 year"}
                ],
            }
        ],
    }
    answers_iter = iter([answer_body_1, answer_body_2])

    def handler(url, headers, body):
        if url.endswith("/embeddings"):
            return respond(
                200,
                {
                    "object": "list",
                    "data": [
                        {
                            "object": "embedding",
                            "index": 0,
                            "embedding": vec(db.embed_dim, (0, 1.0)),
                        }
                    ],
                },
            )
        schema_required = body["response_format"]["json_schema"]["schema"]["required"]
        if schema_required == ["correct", "reason"]:
            return chat_ok(
                json.dumps({"correct": True, "reason": "Matches."}),
                prompt_tokens=1000,
                completion_tokens=50,
            )
        return chat_ok(json.dumps(next(answers_iter)), prompt_tokens=1000, completion_tokens=80)

    # Cap of $0.0015 allows the first paid judge reservation (~$0.00116) and final charge
    # (1000*0.5 + 50*3.0 = 650 micro-USD = $0.00065), then blocks the second reservation
    # (650 + ~1160 = ~1810 > 1500 micro-USD).
    store = PgUsageStore(lambda: psycopg.connect(db.app))
    providers = ProviderLayer(
        _provider_settings(db, paid_daily_cap_usd=0.0015),
        store=store,
        transport=StubTransport(handler),
        now=clock,
        environ={
            "GEMINI_FREE_API_KEY": "free-key",
            "GROQ_API_KEY": "groq-key",
            "GEMINI_PAID_API_KEY": "paid-key",
            "EMBED_API_KEY": "free-embed-key",
        },
    )

    try:
        json_path, _ = run_eval(
            golden_path,
            tenant="aviation",
            public_key=public_key,
            titles={"ac-43-9d": TITLE},
            settings=_settings(db),
            providers=providers,
            eval_settings=_eval_settings(interval=0),
            out_dir=tmp_path / "results",
            today=date(2026, 12, 9),
            sleep=lambda _: None,
        )

        # Measured cost of 1 paid judge call: 1000 * 0.5 + 50 * 3.0 = 650 micro-USD.
        assert store.paid_spent_micro_usd(clock()) == 650
        report = json.loads(json_path.read_text(encoding="utf-8"))
        first, second = report["items"]
        assert first["result"]["verdicts"] == {"judge-groq": True, "judge-gemini": True}
        assert first["answer_correct"] is True
        assert second["result"]["verdicts"] == {"judge-groq": True, "judge-gemini": None}
        assert second["judge_unavailable"] is True
        assert second["answer_correct"] is False
    finally:
        with psycopg.connect(db.admin) as connection:
            connection.execute("DELETE FROM usage_counter WHERE scope = 'paid_usd_micro'")


def test_main_end_to_end_against_postgres(db, tmp_path, monkeypatch, capsys):
    tenant_id = uuid.uuid4()
    public_key = f"pk_cli_{tenant_id.hex[:12]}"
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key) "
            "VALUES (%s, %s, 'CLI Eval', 'showcase', 'en', %s)",
            (tenant_id, f"cli-{tenant_id.hex[:12]}", public_key),
        )
        doc_id = connection.execute(
            "INSERT INTO document (tenant_id, title, source_type, revision, sha256, status) "
            "VALUES (%s, %s, 'pdf', 'D', 'x', 'ready') RETURNING id",
            (tenant_id, TITLE),
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO chunk (tenant_id, document_id, page, ordinal, text, embedding, "
            "embedding_model) VALUES (%s, %s, 4, 0, %s, %s::vector, %s)",
            (tenant_id, doc_id, RECORD_TEXT, literal(vec(db.embed_dim, (0, 1.0))), MODEL),
        )

    try:
        seed_dir = tmp_path / "seed"
        (seed_dir / "clinic").mkdir(parents=True)
        (seed_dir / "tenants.yaml").write_text(
            f"tenants:\n"
            f"  - slug: aviation\n"
            f"    name: CLI Eval\n"
            f"    kind: showcase\n"
            f"    default_locale: en\n"
            f"    public_key: {public_key}\n"
            f"    allowed_origins: ['*']\n"
            f"    documents: manifest\n"
            f"    modules: {{}}\n",
            encoding="utf-8",
        )
        (seed_dir / "manifest.yaml").write_text(
            f"documents:\n"
            f"  - slug: ac-43-9d\n"
            f"    title: {TITLE}\n"
            f"    source_type: pdf\n"
            f"    url: https://example.test/ac.pdf\n"
            f"    revision: D\n"
            f"    effective_date: '2025-09-22'\n"
            f"    language: en\n"
            f"    pages: 24\n"
            f"    bytes: 100\n"
            f"    sha256: {'a' * 64}\n",
            encoding="utf-8",
        )
        golden_dir = tmp_path / "eval" / "golden"
        golden_dir.mkdir(parents=True)
        _write_golden(golden_dir / "aviation.jsonl", GOLDEN[:2])

        def handler(url, headers, body):
            if url.endswith("/embeddings"):
                return respond(
                    200,
                    {
                        "object": "list",
                        "data": [
                            {
                                "object": "embedding",
                                "index": 0,
                                "embedding": vec(db.embed_dim, (0, 1.0)),
                            }
                        ],
                    },
                )
            schema_required = body["response_format"]["json_schema"]["schema"]["required"]
            if schema_required == ["correct", "reason"]:
                return chat_ok(json.dumps({"correct": True, "reason": "Exact match."}))
            return chat_ok(
                json.dumps(
                    {
                        "answerable": True,
                        "language": "en",
                        "statements": [
                            {
                                "text": "Make an entry after the work.",
                                "citations": [
                                    {"chunk": 1, "quote": "make an entry in the maintenance"}
                                ],
                            }
                        ],
                    }
                )
            )

        real_layer_cls = ProviderLayer

        def stubbed_layer(provider_settings, store):
            return real_layer_cls(provider_settings, store, transport=StubTransport(handler))

        monkeypatch.setattr(eval_mod, "REPO_ROOT", tmp_path)
        monkeypatch.setattr(eval_mod, "ProviderLayer", stubbed_layer)
        env = {
            "DATABASE_URL": db.app,
            "SESSION_SECRET": SECRET,
            "TURNSTILE_SECRET": "1x0000000000000000000000000000000AA",
            "VISITOR_TOKEN_TTL_HOURS": "24",
            "LLM_SLOTS": json.dumps([FREE_GEMINI.model_dump()]),
            "LLM_PIN_SLOT": "",
            "LLM_SLOT_COOLDOWN_SECONDS": "60",
            "LLM_REQUEST_TIMEOUT_SECONDS": "10",
            "EMBED_BASE_URL": "https://embed.example/v1",
            "EMBED_MODEL": MODEL,
            "EMBED_DIM": str(db.embed_dim),
            "EMBED_PAID_PRICE_IN": "0.15",
            "JUDGE_SLOTS": json.dumps([JUDGE_GROQ.model_dump(), JUDGE_GEMINI.model_dump()]),
            "EVAL_ITEM_INTERVAL_SECONDS": "0",
            "EVAL_SHORT_QUOTE_CHARS": "20",
            "GEMINI_FREE_API_KEY": "free-key",
            "GROQ_API_KEY": "groq-key",
            "GEMINI_PAID_API_KEY": "paid-key",
            "EMBED_API_KEY": "free-embed-key",
        }
        for key, value in env.items():
            monkeypatch.setenv(key, value)

        exit_code = main(["run", "aviation", "--limit", "1"])
        assert exit_code == 0

        out_lines = [line.strip() for line in capsys.readouterr().out.splitlines() if line.strip()]
        # configure_logging writes JSON logs to stdout; the last two lines are the written paths.
        json_out, md_out = Path(out_lines[-2]), Path(out_lines[-1])
        assert json_out.is_file() and json_out.suffix == ".json"
        assert md_out.is_file() and md_out.suffix == ".md"
        report = json.loads(json_out.read_text(encoding="utf-8"))
        assert report["meta"]["items"] == 1
        assert report["meta"]["limit"] == 1
        assert report["items"][0]["answer_correct"] is True
    finally:
        with psycopg.connect(db.admin) as connection:
            connection.execute("DELETE FROM usage_counter WHERE scope = 'paid_usd_micro'")
            connection.execute("DELETE FROM tenant WHERE id = %s", (tenant_id,))


def test_build_judge_messages_and_render_markdown_edge_cases():
    verified_source = {
        "n": 1,
        "document_id": "doc-1",
        "quote": "Keep for 1 year.",
        "page": 5,
        "title": TITLE,
        "revision": "D",
        "url": "/v1/documents/doc-1/file#page=5",
        "text": "WHOLE CHUNK TEXT",
    }
    messages = build_judge_messages("Q?", "Ref.", "Ans.", (verified_source,))
    raw_user = messages[1]["content"]
    parsed = json.loads(raw_user)
    assert list(parsed) == ["question", "reference_answer", "candidate_answer", "citations"]
    assert len(parsed["citations"]) == 1
    assert list(parsed["citations"][0]) == ["title", "page", "quote"]
    assert parsed["citations"][0] == {"title": TITLE, "page": 5, "quote": "Keep for 1 year."}
    for forbidden in ("WHOLE CHUNK TEXT", "document_id", "/v1/documents", "revision"):
        assert forbidden not in raw_user

    summary = summarize([], short_quote_chars=20)
    meta = {
        "tenant": "aviation",
        "date": "2026-12-10",
        "answer_models": [],
        "embedding_model": MODEL,
        "golden_version": "abcdef012345",
        "items": 0,
        "limit": None,
        "item_interval_seconds": 0.0,
    }
    lines = render_markdown(meta, summary).splitlines()
    assert lines[lines.index("- **Items:** 0") + 1] == "- **Item interval:** 0 s"

    meta["item_interval_seconds"] = None
    assert "Item interval" not in render_markdown(meta, summary)


def test_run_eval_passes_verified_citations_only_and_records_item_interval(
    db, eval_tenant, tmp_path
):
    _, public_key = eval_tenant()
    golden_path = _write_golden(tmp_path / "golden.jsonl", [GOLDEN[0]])
    layer = ScriptedEvalLayer(
        _provider_settings(db),
        vec(db.embed_dim, (0, 1.0)),
        answers=[
            make_reply(
                "en",
                ("Make an entry after the work.", "make an entry in the maintenance"),
                ("Unverified extra claim.", "invented quote not in chunk"),
            )
        ],
        judges=[verdict(True), verdict(True)],
    )

    json_path, md_path = run_eval(
        golden_path,
        tenant="aviation",
        public_key=public_key,
        titles={"ac-43-9d": TITLE},
        settings=_settings(db),
        providers=layer,
        eval_settings=_eval_settings(interval=2.5),
        out_dir=tmp_path / "results",
        today=date(2026, 12, 10),
        sleep=lambda _: None,
    )

    report = json.loads(json_path.read_text(encoding="utf-8"))
    assert report["meta"]["item_interval_seconds"] == 2.5
    md_lines = md_path.read_text(encoding="utf-8").splitlines()
    assert md_lines[md_lines.index("- **Items:** 1") + 1] == "- **Item interval:** 2.5 s"

    assert len(layer.judge_calls) == 2
    assert layer.judge_calls[0]["messages"] == layer.judge_calls[1]["messages"]
    raw_user = layer.judge_calls[0]["messages"][1]["content"]
    payload = json.loads(raw_user)
    assert list(payload) == ["question", "reference_answer", "candidate_answer", "citations"]
    assert len(payload["citations"]) == 1
    assert list(payload["citations"][0]) == ["title", "page", "quote"]
    assert payload["citations"][0] == {
        "title": TITLE,
        "page": 4,
        "quote": "make an entry in the maintenance",
    }
    assert "invented quote not in chunk" not in raw_user
    # Rest of RECORD_TEXT (whole chunk text) is never sent to the judge.
    assert "date of completion" not in raw_user
