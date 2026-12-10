"""Postgres-backed tests for T-029a accent check (uses the real `db` fixture, no fake DB)."""

import hashlib
import io
import json
import logging
import math
import uuid
from datetime import date
from pathlib import Path
from typing import Literal

import psycopg
import pytest

from app import accent_check
from app.accent_check import AccentCheckError, PaidCapReached, main, run_accent_check
from app.config import Settings
from app.logs import JsonFormatter
from app.providers import (
    EmbedResult,
    LimitReached,
    ProviderError,
    ProviderLayer,
    ProviderSettings,
)
from tests.provider_fakes import StubTransport, respond
from tests.test_messages_db import FREE_GEMINI, MODEL, SECRET, literal, vec

GUIA_TITLE = "Guia do Paciente"
PREPARO_TITLE = "Preparo de Exames"
TITLES = {"guia": GUIA_TITLE, "preparo": PREPARO_TITLE}


def _settings(db, *, top_k: int = 2, threshold: float | None = 0.60) -> Settings:
    return Settings(
        database_url=db.app,
        session_secret=SECRET,
        turnstile_secret="1x0000000000000000000000000000000AA",
        visitor_token_ttl_hours=24,
        retrieval_top_k=top_k,
        retrieval_candidates=30,
        retrieval_rrf_k=60,
        question_max_chars=500,
        retrieval_min_similarity=threshold,
    )


def _provider_settings(db) -> ProviderSettings:
    return ProviderSettings(
        llm_slots=[FREE_GEMINI],
        llm_pin_slot=None,
        llm_slot_cooldown_seconds=60,
        llm_request_timeout_seconds=10,
        embed_base_url="https://embed.example/v1",
        embed_model=MODEL,
        embed_dim=db.embed_dim,
        embed_paid_price_in=0.15,
    )


def _sim_vec(dim: int, axis: int, similarity: float) -> list[float]:
    """Unit vector with exact cosine similarity `similarity` to basis vector `axis`."""
    other = math.sqrt(max(0.0, 1.0 - similarity * similarity))
    return vec(dim, (axis, similarity), (5, other))


def _write_golden(path: Path, items: list[dict]) -> Path:
    path.write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items),
        encoding="utf-8",
    )
    return path


def _golden_item(
    item_id: str,
    question: str,
    *,
    answerable: bool = True,
    item_type: str = "direct",
    language: str = "pt",
    sources: list[dict] | None = None,
) -> dict:
    return {
        "id": item_id,
        "question": question,
        "language": language,
        "type": item_type,
        "answerable": answerable,
        "reference_answer": "Resposta de referência.",
        "sources": sources if sources is not None else [],
    }


class StubEmbedder:
    """Stub embedder returning scripted EmbedResult values or raising scripted errors."""

    def __init__(
        self,
        settings: ProviderSettings,
        mapping: dict[str, EmbedResult | Exception] | None = None,
        sequence: list[EmbedResult | Exception] | None = None,
    ):
        self.settings = settings
        self.mapping = mapping or {}
        self.sequence = list(sequence) if sequence is not None else None
        self.calls: list[str] = []

    def embed_query(self, text: str) -> EmbedResult:
        self.calls.append(text)
        if self.sequence is not None:
            outcome = self.sequence.pop(0)
        else:
            outcome = self.mapping[text]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture
def clinic_tenant(db):
    """Create a real showcase tenant with three orthogonal chunks across two documents."""
    created: list[uuid.UUID] = []

    def make(*, with_chunks: bool = True):
        tenant_id = uuid.uuid4()
        public_key = f"pk_ac_{tenant_id.hex[:16]}"
        with psycopg.connect(db.admin) as connection:
            connection.execute(
                "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key) "
                "VALUES (%s, %s, 'Accent Check Clinic', 'showcase', 'pt', %s)",
                (tenant_id, f"ac-{tenant_id.hex[:12]}", public_key),
            )
            if with_chunks:
                guia_id = connection.execute(
                    "INSERT INTO document (tenant_id, title, source_type, revision, "
                    "sha256, status) VALUES (%s, %s, 'pdf', '1', 'a', 'ready') RETURNING id",
                    (tenant_id, GUIA_TITLE),
                ).fetchone()[0]
                preparo_id = connection.execute(
                    "INSERT INTO document (tenant_id, title, source_type, revision, "
                    "sha256, status) VALUES (%s, %s, 'pdf', '1', 'b', 'ready') RETURNING id",
                    (tenant_id, PREPARO_TITLE),
                ).fetchone()[0]
                # Disjoint topic words so vector ordering is deterministic without FTS overlap.
                rows = (
                    (guia_id, 1, "alfa primeiro cadastro", vec(db.embed_dim, (0, 1.0))),
                    (guia_id, 2, "beta segundo cadastro", vec(db.embed_dim, (1, 1.0))),
                    (preparo_id, 3, "gama terceiro cadastro", vec(db.embed_dim, (2, 1.0))),
                )
                for doc_id, page, text, vector in rows:
                    connection.execute(
                        "INSERT INTO chunk (tenant_id, document_id, page, ordinal, text, "
                        "embedding, embedding_model) VALUES (%s, %s, %s, 0, %s, %s::vector, %s)",
                        (tenant_id, doc_id, page, text, literal(vector), MODEL),
                    )
        created.append(tenant_id)
        return tenant_id, public_key

    yield make
    if created:
        with psycopg.connect(db.admin) as connection:
            connection.execute("DELETE FROM tenant WHERE id = ANY(%s)", (created,))


def test_unaccented_question_embeds_once_and_pauses_only_between_calls(db, clinic_tenant, tmp_path):
    _, public_key = clinic_tenant()
    dim = db.embed_dim
    q_accented_1 = "Qual é o horário da recepção?"
    q_plain = "What are the clinic rules?"
    q_accented_2 = "Onde fica a saída de emergência?"

    golden = [
        _golden_item("q1", q_accented_1, sources=[{"document_slug": "guia", "page": 1}]),
        _golden_item(
            "q2",
            q_plain,
            language="en",
            item_type="cross_language",
            sources=[{"document_slug": "guia", "page": 1}],
        ),
        _golden_item("q3", q_accented_2, sources=[{"document_slug": "guia", "page": 2}]),
    ]
    golden_path = _write_golden(tmp_path / "clinic.jsonl", golden)

    v_axis0 = _sim_vec(dim, 0, 0.85)
    v_axis1 = _sim_vec(dim, 1, 0.80)
    embedder = StubEmbedder(
        _provider_settings(db),
        mapping={
            q_accented_1: EmbedResult(v_axis0, "free", 0.0),
            "Qual e o horario da recepcao?": EmbedResult(v_axis0, "free", 0.0),
            q_plain: EmbedResult(v_axis0, "free", 0.0),
            q_accented_2: EmbedResult(v_axis1, "free", 0.0),
            "Onde fica a saida de emergencia?": EmbedResult(v_axis1, "free", 0.0),
        },
    )
    pauses: list[float] = []

    json_path, md_path = run_accent_check(
        golden_path,
        tenant="clinic",
        public_key=public_key,
        titles=TITLES,
        settings=_settings(db, top_k=2, threshold=0.60),
        providers=embedder,
        out_dir=tmp_path / "results",
        today=date(2026, 12, 9),
        max_paid_usd=0.001,
        interval_seconds=1.5,
        sleep=pauses.append,
    )

    # 2 calls for q1 + 1 call for plain q2 + 2 calls for q3 = 5 calls, 4 pauses between calls.
    assert embedder.calls == [
        q_accented_1,
        "Qual e o horario da recepcao?",
        q_plain,
        q_accented_2,
        "Onde fica a saida de emergencia?",
    ]
    assert pauses == [1.5, 1.5, 1.5, 1.5]

    report = json.loads(json_path.read_text(encoding="utf-8"))
    assert report["meta"]["embedding_calls"] == {"free": 5, "paid": 0, "total": 5}
    assert report["meta"]["paid_cost_usd"] == 0.0
    by_id = {entry["id"]: entry for entry in report["items"]}
    assert by_id["q2"]["had_accents"] is False
    assert by_id["q2"]["with_accents"] == by_id["q2"]["without_accents"]
    assert by_id["q2"]["with_accents"]["rank"] == 1
    assert report["summary"]["questions_without_accents"] == 1
    assert "No items changed rank or crossed the threshold." in md_path.read_text(encoding="utf-8")


def test_paid_cap_stops_before_next_call_with_no_file_and_allows_final_call_overshoot(
    db, clinic_tenant, tmp_path
):
    _, public_key = clinic_tenant()
    dim = db.embed_dim
    v0 = _sim_vec(dim, 0, 0.85)

    # Two accented items = 4 calls. Cap = 0.000006; two paid calls at 0.000003 reach the cap,
    # so call 3 must abort without sleeping, without calling embed_query again, and without files.
    golden_two = [
        _golden_item("q1", "Qual é a opção um?", sources=[{"document_slug": "guia", "page": 1}]),
        _golden_item("q2", "Qual é a opção dois?", sources=[{"document_slug": "guia", "page": 1}]),
    ]
    golden_two_path = _write_golden(tmp_path / "two.jsonl", golden_two)
    out_dir_abort = tmp_path / "abort_results"
    pauses_abort: list[float] = []
    embedder_abort = StubEmbedder(
        _provider_settings(db),
        sequence=[
            EmbedResult(v0, "paid", 0.000003),
            EmbedResult(v0, "paid", 0.000003),
            EmbedResult(v0, "paid", 0.000003),
            EmbedResult(v0, "paid", 0.000003),
        ],
    )

    with pytest.raises(PaidCapReached):
        run_accent_check(
            golden_two_path,
            tenant="clinic",
            public_key=public_key,
            titles=TITLES,
            settings=_settings(db),
            providers=embedder_abort,
            out_dir=out_dir_abort,
            today=date(2026, 12, 9),
            max_paid_usd=0.000006,
            interval_seconds=2.0,
            sleep=pauses_abort.append,
        )

    assert len(embedder_abort.calls) == 2
    assert pauses_abort == [2.0]
    assert not out_dir_abort.exists()

    # Check runs only before calls: if the LAST call of the run brings paid cost to or past the cap,
    # the run completes and writes both files (spec check 1).
    golden_one = [golden_two[0]]
    golden_one_path = _write_golden(tmp_path / "one.jsonl", golden_one)
    out_dir_ok = tmp_path / "ok_results"
    embedder_ok = StubEmbedder(
        _provider_settings(db),
        sequence=[
            EmbedResult(v0, "paid", 0.000003),
            EmbedResult(v0, "paid", 0.000005),
        ],
    )
    json_path, md_path = run_accent_check(
        golden_one_path,
        tenant="clinic",
        public_key=public_key,
        titles=TITLES,
        settings=_settings(db),
        providers=embedder_ok,
        out_dir=out_dir_ok,
        today=date(2026, 12, 9),
        max_paid_usd=0.000005,
        interval_seconds=0.0,
        sleep=lambda _: None,
    )
    assert json_path.is_file() and md_path.is_file()
    report = json.loads(json_path.read_text(encoding="utf-8"))
    assert report["meta"]["embedding_calls"] == {"free": 0, "paid": 2, "total": 2}
    assert report["meta"]["paid_cost_usd"] == pytest.approx(0.000008)

    # Free calls never count toward the paid cap even when a stub sets a non-zero cost_usd.
    embedder_free = StubEmbedder(
        _provider_settings(db),
        sequence=[
            EmbedResult(v0, "free", 0.000005),
            EmbedResult(v0, "free", 0.000005),
            EmbedResult(v0, "free", 0.000005),
            EmbedResult(v0, "free", 0.000005),
        ],
    )
    json_free, _ = run_accent_check(
        golden_two_path,
        tenant="clinic",
        public_key=public_key,
        titles=TITLES,
        settings=_settings(db),
        providers=embedder_free,
        out_dir=tmp_path / "free_results",
        today=date(2026, 12, 9),
        max_paid_usd=0.000001,
        interval_seconds=0.0,
        sleep=lambda _: None,
    )
    free_report = json.loads(json_free.read_text(encoding="utf-8"))
    assert free_report["meta"]["embedding_calls"] == {"free": 4, "paid": 0, "total": 4}
    assert free_report["meta"]["paid_cost_usd"] == 0.0


def test_json_and_markdown_cover_all_rank_and_threshold_transitions_with_no_db_writes(
    db, clinic_tenant, tmp_path
):
    tenant_id, public_key = clinic_tenant()
    # Second tenant with an identical chunk to prove RLS keeps search isolated to our tenant.
    other_tenant_id, _ = clinic_tenant()
    assert other_tenant_id != tenant_id

    dim = db.embed_dim
    # With top_k=2 and 3 chunks (axis 0 = guia p1, axis 1 = guia p2, axis 2 = preparo p3):
    v_top_0_1 = vec(dim, (0, 0.9), (1, 0.4), (2, 0.1))  # top 2: [p1, p2], best ~0.909
    v_top_1_0 = vec(dim, (1, 0.9), (0, 0.4), (2, 0.1))  # top 2: [p2, p1], best ~0.909
    v_top_1_2 = vec(dim, (1, 0.85), (2, 0.5), (0, 0.0))  # top 2: [p2, p3], best ~0.862 (p1 lost)
    v_sim_80 = _sim_vec(dim, 0, 0.80)  # rank 1 (p1), best=0.80, above 0.60
    v_sim_75 = _sim_vec(dim, 0, 0.75)  # rank 1 (p1), best=0.75, above 0.60
    v_sim_50 = _sim_vec(dim, 0, 0.50)  # rank 1 (p1), best=0.50, below 0.60
    v_sim_65 = _sim_vec(dim, 0, 0.65)  # rank 1 (p1), best=0.65, above 0.60
    v_sim_30 = _sim_vec(dim, 0, 0.30)  # rank 1 (p1), best=0.30, below 0.60

    golden = [
        # 1. Rank worse (1 -> 2), both above threshold.
        _golden_item(
            "q-worse", "Pergunta número um?", sources=[{"document_slug": "guia", "page": 1}]
        ),
        # 2. Rank better (2 -> 1), both above threshold.
        _golden_item(
            "q-better", "Pergunta número dois?", sources=[{"document_slug": "guia", "page": 1}]
        ),
        # 3. Page lost (1 -> None), both above threshold.
        _golden_item(
            "q-lost", "Pergunta número três?", sources=[{"document_slug": "guia", "page": 1}]
        ),
        # 4. Page found (None -> 2), both above threshold.
        _golden_item(
            "q-found", "Pergunta número quatro?", sources=[{"document_slug": "guia", "page": 1}]
        ),
        # 5. Similarity-only change (0.80 -> 0.75), same rank (1 -> 1) and below_threshold
        #    (False -> False): kept in JSON, excluded from Markdown diff table (spec check 2a).
        _golden_item(
            "q-sim-only", "Pergunta número cinco?", sources=[{"document_slug": "guia", "page": 1}]
        ),
        # 6. Same rank (1 -> 1), below_threshold flips (False -> True): included in diff table.
        _golden_item(
            "q-thresh-ans", "Pergunta número seis?", sources=[{"document_slug": "guia", "page": 1}]
        ),
        # 7. Unanswerable item whose below_threshold flips (True -> False): included in diff table.
        _golden_item(
            "q-thresh-unans",
            "Pergunta número sete?",
            answerable=False,
            item_type="unanswerable",
        ),
        # 8. Unanswerable item without accents: 1 embedding call, below_threshold stays True.
        _golden_item(
            "q-plain-unans",
            "Plain question eight?",
            answerable=False,
            item_type="unanswerable",
            language="en",
        ),
    ]
    golden_path = _write_golden(tmp_path / "clinic.jsonl", golden)

    embedder = StubEmbedder(
        _provider_settings(db),
        mapping={
            "Pergunta número um?": EmbedResult(v_top_0_1, "free", 0.0),
            "Pergunta numero um?": EmbedResult(v_top_1_0, "free", 0.0),
            "Pergunta número dois?": EmbedResult(v_top_1_0, "free", 0.0),
            "Pergunta numero dois?": EmbedResult(v_top_0_1, "free", 0.0),
            "Pergunta número três?": EmbedResult(v_top_0_1, "free", 0.0),
            "Pergunta numero tres?": EmbedResult(v_top_1_2, "free", 0.0),
            "Pergunta número quatro?": EmbedResult(v_top_1_2, "free", 0.0),
            "Pergunta numero quatro?": EmbedResult(v_top_1_0, "free", 0.0),
            "Pergunta número cinco?": EmbedResult(v_sim_80, "free", 0.0),
            "Pergunta numero cinco?": EmbedResult(v_sim_75, "free", 0.0),
            "Pergunta número seis?": EmbedResult(v_sim_65, "free", 0.0),
            "Pergunta numero seis?": EmbedResult(v_sim_50, "paid", 0.000003),
            "Pergunta número sete?": EmbedResult(v_sim_30, "free", 0.0),
            "Pergunta numero sete?": EmbedResult(v_sim_65, "paid", 0.000004),
            "Plain question eight?": EmbedResult(v_sim_30, "free", 0.0),
        },
    )

    with psycopg.connect(db.admin) as connection:
        before_convs = connection.execute("SELECT count(*) FROM conversation").fetchone()[0]
        before_msgs = connection.execute("SELECT count(*) FROM message").fetchone()[0]

    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(lambda record: record.name == "app.accent_check")
    root = logging.getLogger()
    root.addHandler(handler)
    previous_level = root.level
    root.setLevel(logging.INFO)
    try:
        json_path, md_path = run_accent_check(
            golden_path,
            tenant="clinic",
            public_key=public_key,
            titles=TITLES,
            settings=_settings(db, top_k=2, threshold=0.60),
            providers=embedder,
            out_dir=tmp_path / "results",
            today=date(2026, 12, 9),
            max_paid_usd=0.01,
            interval_seconds=0.0,
            sleep=lambda _: None,
        )
    finally:
        root.removeHandler(handler)
        root.setLevel(previous_level)

    # Zero writes to conversation/message tables.
    with psycopg.connect(db.admin) as connection:
        assert connection.execute("SELECT count(*) FROM conversation").fetchone()[0] == before_convs
        assert connection.execute("SELECT count(*) FROM message").fetchone()[0] == before_msgs

    # Structured logs carry tenant_id and never echo question text.
    log_lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert len(log_lines) == 8
    assert all(line["tenant_id"] == str(tenant_id) for line in log_lines)
    assert "Pergunta número" not in stream.getvalue()

    assert json_path == tmp_path / "results" / "2026-12-09-clinic-accents.json"
    assert md_path == tmp_path / "results" / "2026-12-09-clinic-accents.md"

    report = json.loads(json_path.read_text(encoding="utf-8"))
    meta = report["meta"]
    assert meta["tenant"] == "clinic"
    assert meta["date"] == "2026-12-09"
    assert meta["golden_version"] == hashlib.sha256(golden_path.read_bytes()).hexdigest()[:12]
    assert meta["embedding_model"] == MODEL
    assert meta["top_k"] == 2
    assert meta["threshold"] == 0.60
    assert meta["items"] == 8
    assert meta["embedding_calls"] == {"free": 13, "paid": 2, "total": 15}
    assert meta["paid_cost_usd"] == pytest.approx(0.000007)

    by_id = {entry["id"]: entry for entry in report["items"]}
    assert by_id["q-worse"]["with_accents"]["rank"] == 1
    assert by_id["q-worse"]["without_accents"]["rank"] == 2
    assert by_id["q-better"]["with_accents"]["rank"] == 2
    assert by_id["q-better"]["without_accents"]["rank"] == 1
    assert by_id["q-lost"]["with_accents"]["rank"] == 1
    assert by_id["q-lost"]["without_accents"]["rank"] is None
    assert by_id["q-found"]["with_accents"]["rank"] is None
    assert by_id["q-found"]["without_accents"]["rank"] == 2
    # Similarity-only item keeps both similarity values in JSON.
    assert by_id["q-sim-only"]["with_accents"]["best_similarity"] == pytest.approx(0.80)
    assert by_id["q-sim-only"]["without_accents"]["best_similarity"] == pytest.approx(0.75)
    assert by_id["q-thresh-ans"]["with_accents"]["below_threshold"] is False
    assert by_id["q-thresh-ans"]["without_accents"]["below_threshold"] is True
    assert by_id["q-thresh-ans"]["without_accents"]["embedding_key"] == "paid"
    assert by_id["q-thresh-unans"]["with_accents"]["rank"] is None
    assert by_id["q-thresh-unans"]["without_accents"]["rank"] is None
    assert by_id["q-thresh-unans"]["with_accents"]["below_threshold"] is True
    assert by_id["q-thresh-unans"]["without_accents"]["below_threshold"] is False

    summary = report["summary"]
    assert summary["in_top_k"] == {"with_accents": 5, "without_accents": 5, "n": 6}
    assert summary["rank_changes"] == {"worse": 1, "better": 1, "lost": 1, "found": 1}
    assert (
        summary["in_top_k"]["with_accents"]
        - summary["rank_changes"]["lost"]
        + summary["rank_changes"]["found"]
        == summary["in_top_k"]["without_accents"]
    )
    assert summary["below_threshold"] == {
        "answerable": {"with_accents": 0, "without_accents": 1, "n": 6},
        "unanswerable": {"with_accents": 2, "without_accents": 1, "n": 2},
    }
    assert summary["questions_without_accents"] == 1
    assert summary["changed_items"] == 6

    md = md_path.read_text(encoding="utf-8")
    assert f"`{meta['golden_version']}`" in md
    assert "| Reference page in top 2 (answerable) — with accents | 5/6 |" in md
    assert "| Reference page in top 2 (answerable) — without accents | 5/6 |" in md
    assert "| Rank worse (within top 2) | 1 |" in md
    assert "| Rank better (within top 2) | 1 |" in md
    assert "| Reference page lost (left top 2) | 1 |" in md
    assert "| Reference page found (entered top 2) | 1 |" in md
    assert "| Below threshold (answerable) — with accents | 0/6 |" in md
    assert "| Below threshold (answerable) — without accents | 1/6 |" in md
    assert "| Below threshold (unanswerable) — with accents | 2/2 |" in md
    assert "| Below threshold (unanswerable) — without accents | 1/2 |" in md
    assert "| Questions without accents | 1/8 |" in md

    # Changed-items table includes rank changes and threshold flips, not similarity-only items.
    for changed_id in (
        "q-worse",
        "q-better",
        "q-lost",
        "q-found",
        "q-thresh-ans",
        "q-thresh-unans",
    ):
        assert f"| {changed_id} |" in md
    assert "q-sim-only" not in md
    assert "q-plain-unans" not in md
    assert "| q-thresh-ans | 1 | 1 | 0.6500 | 0.5000 | no | yes |" in md
    assert "| q-thresh-unans | — | — | 0.3000 | 0.6500 | yes | no |" in md


def test_unset_threshold_and_empty_corpus_record_nulls_and_below_threshold_true(
    db, clinic_tenant, tmp_path
):
    _, public_key = clinic_tenant(with_chunks=False)
    golden_path = _write_golden(
        tmp_path / "clinic.jsonl",
        [_golden_item("q1", "Qual é o horário?", sources=[{"document_slug": "guia", "page": 1}])],
    )
    v0 = _sim_vec(db.embed_dim, 0, 0.80)

    # Unset threshold -> below_threshold is None even when no chunks exist.
    json_unset, md_unset = run_accent_check(
        golden_path,
        tenant="clinic",
        public_key=public_key,
        titles=TITLES,
        settings=_settings(db, threshold=None),
        providers=StubEmbedder(
            _provider_settings(db),
            sequence=[EmbedResult(v0, "free", 0.0), EmbedResult(v0, "free", 0.0)],
        ),
        out_dir=tmp_path / "unset",
        today=date(2026, 12, 9),
        max_paid_usd=0.01,
        interval_seconds=0.0,
        sleep=lambda _: None,
    )
    unset_report = json.loads(json_unset.read_text(encoding="utf-8"))
    assert unset_report["meta"]["threshold"] is None
    assert unset_report["items"][0]["with_accents"]["best_similarity"] is None
    assert unset_report["items"][0]["with_accents"]["below_threshold"] is None
    assert "- **Threshold:** unset" in md_unset.read_text(encoding="utf-8")

    # Set threshold with empty corpus -> lacks_evidence returns True (does not crash on None).
    json_set, _ = run_accent_check(
        golden_path,
        tenant="clinic",
        public_key=public_key,
        titles=TITLES,
        settings=_settings(db, threshold=0.60),
        providers=StubEmbedder(
            _provider_settings(db),
            sequence=[EmbedResult(v0, "free", 0.0), EmbedResult(v0, "free", 0.0)],
        ),
        out_dir=tmp_path / "set",
        today=date(2026, 12, 9),
        max_paid_usd=0.01,
        interval_seconds=0.0,
        sleep=lambda _: None,
    )
    set_report = json.loads(json_set.read_text(encoding="utf-8"))
    assert set_report["items"][0]["with_accents"]["below_threshold"] is True


@pytest.mark.parametrize(
    "error",
    [LimitReached("paid spending cap"), ProviderError("embedding request failed: HTTP 500")],
)
def test_provider_errors_abort_immediately_with_no_result_files(db, clinic_tenant, tmp_path, error):
    _, public_key = clinic_tenant()
    golden_path = _write_golden(
        tmp_path / "clinic.jsonl",
        [_golden_item("q1", "Qual é o horário?", sources=[{"document_slug": "guia", "page": 1}])],
    )
    out_dir = tmp_path / "results"
    embedder = StubEmbedder(
        _provider_settings(db),
        sequence=[EmbedResult(_sim_vec(db.embed_dim, 0, 0.8), "free", 0.0), error],
    )

    with pytest.raises(type(error)):
        run_accent_check(
            golden_path,
            tenant="clinic",
            public_key=public_key,
            titles=TITLES,
            settings=_settings(db),
            providers=embedder,
            out_dir=out_dir,
            today=date(2026, 12, 9),
            max_paid_usd=0.01,
            interval_seconds=0.0,
            sleep=lambda _: None,
        )
    assert not out_dir.exists()


def test_unknown_public_key_and_unknown_source_slug_fail_before_writing(
    db, clinic_tenant, tmp_path
):
    _, public_key = clinic_tenant()
    golden_path = _write_golden(
        tmp_path / "clinic.jsonl",
        [_golden_item("q1", "Qual é o horário?", sources=[{"document_slug": "guia", "page": 1}])],
    )
    embedder = StubEmbedder(_provider_settings(db))
    out_dir = tmp_path / "results"

    with pytest.raises(AccentCheckError, match="Tenant not found"):
        run_accent_check(
            golden_path,
            tenant="clinic",
            public_key="pk_missing_tenant",
            titles=TITLES,
            settings=_settings(db),
            providers=embedder,
            out_dir=out_dir,
            today=date(2026, 12, 9),
            max_paid_usd=0.01,
            interval_seconds=0.0,
            sleep=lambda _: None,
        )
    assert embedder.calls == []
    assert not out_dir.exists()

    bad_golden = _write_golden(
        tmp_path / "bad.jsonl",
        [
            _golden_item(
                "q1", "Qual é o horário?", sources=[{"document_slug": "unknown-doc", "page": 1}]
            )
        ],
    )
    with pytest.raises(ValueError, match="unknown-doc"):
        run_accent_check(
            bad_golden,
            tenant="clinic",
            public_key=public_key,
            titles=TITLES,
            settings=_settings(db),
            providers=embedder,
            out_dir=out_dir,
            today=date(2026, 12, 9),
            max_paid_usd=0.01,
            interval_seconds=0.0,
            sleep=lambda _: None,
        )
    assert embedder.calls == []
    assert not out_dir.exists()


def _setup_cli_workspace(tmp_path: Path, public_key: str, golden_items: list[dict]) -> None:
    seed_dir = tmp_path / "seed"
    (seed_dir / "clinic").mkdir(parents=True)
    (seed_dir / "tenants.yaml").write_text(
        f"tenants:\n"
        f"  - slug: clinic\n"
        f"    name: Accent Check Clinic\n"
        f"    kind: showcase\n"
        f"    default_locale: pt\n"
        f"    public_key: {public_key}\n"
        f"    allowed_origins: ['*']\n"
        f"    documents: clinic\n"
        f"    modules: {{}}\n",
        encoding="utf-8",
    )
    (seed_dir / "clinic" / "documents.yaml").write_text(
        f"documents:\n"
        f"  - slug: guia\n"
        f"    title: {GUIA_TITLE}\n"
        f"    source_type: pdf\n"
        f"    revision: '1'\n"
        f"    effective_date: '2026-01-01'\n"
        f"    language: pt\n"
        f"    pages: 2\n",
        encoding="utf-8",
    )
    golden_dir = tmp_path / "eval" / "golden"
    golden_dir.mkdir(parents=True)
    _write_golden(golden_dir / "clinic.jsonl", golden_items)


def test_main_end_to_end_against_postgres_with_stub_transport_and_cap_abort(
    db, clinic_tenant, tmp_path, monkeypatch, capsys
):
    _, public_key = clinic_tenant()
    _setup_cli_workspace(
        tmp_path,
        public_key,
        [
            _golden_item("q1", "Qual é o horário?", sources=[{"document_slug": "guia", "page": 1}]),
            _golden_item(
                "q2", "Qual é o endereço?", sources=[{"document_slug": "guia", "page": 2}]
            ),
        ],
    )

    dim = db.embed_dim
    mode: dict[str, Literal["free", "paid", "error"]] = {"current": "free"}

    def handler(url, headers, body):
        assert url.endswith("/embeddings")
        if mode["current"] == "error":
            return respond(400, {"error": {"message": "bad request secret-paid-embed-key"}})
        if mode["current"] == "paid" and headers.get("Authorization") == "Bearer free-embed-key":
            return respond(429, {"error": {"message": "rate limit"}})
        text = body["input"][0]
        vector = _sim_vec(dim, 0, 0.85) if "hor" in text.lower() else _sim_vec(dim, 1, 0.85)
        return respond(
            200,
            {
                "object": "list",
                "data": [{"object": "embedding", "index": 0, "embedding": vector}],
                "usage": {"prompt_tokens": 100},
            },
        )

    real_layer_cls = ProviderLayer

    def stubbed_layer(provider_settings, store):
        return real_layer_cls(provider_settings, store, transport=StubTransport(handler))

    monkeypatch.setattr(accent_check, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(accent_check, "ProviderLayer", stubbed_layer)

    env = {
        "DATABASE_URL": db.app,
        "SESSION_SECRET": SECRET,
        "TURNSTILE_SECRET": "1x0000000000000000000000000000000AA",
        "VISITOR_TOKEN_TTL_HOURS": "24",
        "RETRIEVAL_TOP_K": "2",
        "RETRIEVAL_MIN_SIMILARITY": "0.60",
        "LLM_SLOTS": json.dumps([FREE_GEMINI.model_dump()]),
        "LLM_PIN_SLOT": "",
        "LLM_SLOT_COOLDOWN_SECONDS": "60",
        "LLM_REQUEST_TIMEOUT_SECONDS": "10",
        "EMBED_BASE_URL": "https://embed.example/v1",
        "EMBED_MODEL": MODEL,
        "EMBED_DIM": str(dim),
        "EMBED_PAID_PRICE_IN": "0.15",
        "EMBED_API_KEY": "free-embed-key",
        "EMBED_PAID_API_KEY": "secret-paid-embed-key",
        "GEMINI_FREE_API_KEY": "free-key",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    try:
        # 1. Free-key end-to-end run succeeds and writes JSON + MD.
        assert main(["clinic", "--max-paid-usd", "0.001", "--interval-seconds", "0"]) == 0
        out_lines = [line.strip() for line in capsys.readouterr().out.splitlines() if line.strip()]
        json_out, md_out = Path(out_lines[-2]), Path(out_lines[-1])
        assert json_out.is_file() and json_out.name.endswith("-clinic-accents.json")
        assert md_out.is_file() and md_out.name.endswith("-clinic-accents.md")
        report = json.loads(json_out.read_text(encoding="utf-8"))
        assert report["meta"]["embedding_calls"] == {"free": 4, "paid": 0, "total": 4}
        assert report["meta"]["paid_cost_usd"] == 0.0

        # Remove outputs before testing failure paths (must write no result files).
        json_out.unlink()
        md_out.unlink()

        # 2. Paid fallback hits --max-paid-usd (100 tokens * 0.15 / 1M = 0.000015 per call).
        mode["current"] = "paid"
        assert main(["clinic", "--max-paid-usd", "0.000015", "--interval-seconds", "0"]) == 1
        err = capsys.readouterr().err.strip()
        assert "Paid embedding cap reached" in err and "\n" not in err
        assert not json_out.exists() and not md_out.exists()

        # 3. ProviderError stops with exit 1, redacts secrets, and writes no result file.
        mode["current"] = "error"
        assert main(["clinic", "--max-paid-usd", "0.01", "--interval-seconds", "0"]) == 1
        err = capsys.readouterr().err.strip()
        assert "Accent check failed:" in err and "\n" not in err
        assert "secret-paid-embed-key" not in err
        assert not json_out.exists() and not md_out.exists()
    finally:
        with psycopg.connect(db.admin) as connection:
            connection.execute(
                "DELETE FROM usage_counter WHERE scope IN ('paid_usd_micro', 'embed_free_texts')"
            )
