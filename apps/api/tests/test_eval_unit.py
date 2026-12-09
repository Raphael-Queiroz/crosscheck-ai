"""Unit tests for T-028 branches, validators, parsers, scoring and CLI error handling (no DB)."""

import json
import uuid
from pathlib import Path

import pytest
from pydantic import ValidationError

from app import eval as eval_mod
from app.answer import Answer, AnswerResult
from app.eval import (
    AI_JUDGING_NOTICE,
    JUDGE_SYSTEM_PROMPT,
    EvalSettings,
    _load_tenant_config,
    build_judge_messages,
    main,
    parse_verdict,
    render_markdown,
    score_item,
    summarize,
    wilson_interval,
)
from app.providers import Generation, Slot
from app.search import Hit
from app.verify import refuse_no_evidence, verify

REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_EXAMPLE = REPO_ROOT / ".env.example"


def make_slot(
    name: str,
    base_url: str,
    *,
    paid: bool = False,
    max_output_tokens: int | None = 300,
) -> Slot:
    return Slot(
        name=name,
        base_url=base_url,
        model="m",
        api_key_env="K",
        paid=paid,
        price_in=0.5 if paid else 0.0,
        price_out=3.0 if paid else 0.0,
        max_output_tokens=max_output_tokens,
    )


GROQ = make_slot("judge-groq", "https://api.groq.com/openai/v1", paid=False)
GEMINI = make_slot(
    "judge-gemini", "https://generativelanguage.googleapis.com/v1beta/openai/", paid=True
)


# --- EvalSettings and .env.example -----------------------------------------------------------


def test_eval_settings_defaults_and_env_parsing(monkeypatch):
    monkeypatch.delenv("EVAL_ITEM_INTERVAL_SECONDS", raising=False)
    monkeypatch.delenv("EVAL_SHORT_QUOTE_CHARS", raising=False)
    monkeypatch.setenv("JUDGE_SLOTS", json.dumps([GROQ.model_dump(), GEMINI.model_dump()]))

    settings = EvalSettings()
    assert [slot.name for slot in settings.judge_slots] == ["judge-groq", "judge-gemini"]
    assert settings.eval_item_interval_seconds == 4
    assert settings.eval_short_quote_chars == 20

    monkeypatch.setenv("EVAL_ITEM_INTERVAL_SECONDS", "0")
    monkeypatch.setenv("EVAL_SHORT_QUOTE_CHARS", "12")
    custom = EvalSettings()
    assert custom.eval_item_interval_seconds == 0.0
    assert custom.eval_short_quote_chars == 12


def test_eval_settings_rejects_wrong_count_duplicate_names_hosts_and_missing_max_tokens():
    third = make_slot("judge-other", "https://openrouter.ai/api/v1")
    same_name = make_slot("judge-groq", "https://openrouter.ai/api/v1")
    upper_host = make_slot("judge-groq-2", "https://API.GROQ.COM:443/openai/v2")
    fqdn_dot = make_slot("judge-groq-3", "https://api.groq.com./openai/v1")
    no_host = make_slot("judge-bad", "/relative/path")
    ftp_scheme = make_slot("judge-ftp", "ftp://other.example/v1")
    space_url = make_slot("judge-space", "https://other.example/v1 ")
    no_limit = make_slot("judge-nolimit", "https://openrouter.ai/api/v1", max_output_tokens=None)

    for bad_slots in (
        [],
        [GROQ],
        [GROQ, GEMINI, third],
        [GROQ, same_name],
        [GROQ, upper_host],
        [GROQ, fqdn_dot],
        [GROQ, no_host],
        [GROQ, ftp_scheme],
        [GROQ, space_url],
        [GROQ, no_limit],
    ):
        with pytest.raises(ValidationError):
            EvalSettings(judge_slots=bad_slots)


@pytest.mark.parametrize(
    "override",
    [
        {"eval_item_interval_seconds": -0.1},
        {"eval_item_interval_seconds": float("nan")},
        {"eval_item_interval_seconds": float("inf")},
        {"eval_item_interval_seconds": True},
        {"eval_item_interval_seconds": False},
        {"eval_short_quote_chars": 0},
        {"eval_short_quote_chars": -5},
        {"eval_short_quote_chars": True},
        {"eval_short_quote_chars": False},
    ],
)
def test_eval_settings_rejects_invalid_numeric_bounds(override):
    with pytest.raises(ValidationError):
        EvalSettings(judge_slots=[GROQ, GEMINI], **override)


def test_env_example_lists_every_eval_setting_without_values():
    entries: dict[str, str] = {}
    for raw_line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            entries[key.strip()] = value.strip()

    for field_name in EvalSettings.model_fields:
        key = field_name.upper()
        assert key in entries, f".env.example missing {key}"
        assert entries[key] == "", f".env.example must not set a value for {key}"


# --- verify.py dropped_citations (Writer's answer 1b) ----------------------------------------


def _hit(text: str = "Keep records for one year.") -> Hit:
    return Hit(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        title="AC 43-9D",
        revision="D",
        page=4,
        ordinal=0,
        text=text,
        similarity=0.9,
        score=0.1,
    )


def _answer_result(statements: list[dict], *, answerable: bool = True) -> AnswerResult:
    answer = Answer.model_validate(
        {"answerable": answerable, "language": "en", "statements": statements}
    )
    return AnswerResult(outcome="ok", answer=answer, generations=(Generation(outcome="ok"),))


def test_verify_counts_dropped_citations_even_when_all_fail_and_zeros_when_skipped():
    hits = [_hit()]

    all_failed = verify(
        _answer_result(
            [
                {
                    "text": "Claim 1.",
                    "citations": [
                        {"chunk": 1, "quote": "not in chunk"},
                        {"chunk": 9, "quote": "Keep records"},
                    ],
                },
                {"text": "Claim 2.", "citations": [{"chunk": 0, "quote": "Keep records"}]},
            ]
        ),
        hits,
    )
    assert all_failed.outcome == "refused_unverified"
    assert all_failed.dropped_citations == 3

    # Statement kept with one good and one bad citation counts the dropped citation.
    mixed = verify(
        _answer_result(
            [
                {
                    "text": "Keep records.",
                    "citations": [
                        {"chunk": 1, "quote": "Keep records"},
                        {"chunk": 1, "quote": "invented"},
                    ],
                }
            ]
        ),
        hits,
    )
    assert mixed.outcome == "answered"
    assert mixed.dropped_citations == 1

    # Verification did not run -> dropped_citations is 0.
    assert verify(_answer_result([], answerable=True), hits).dropped_citations == 0
    model_refusal = verify(
        _answer_result(
            [{"text": "Ignored.", "citations": [{"chunk": 99, "quote": "missing"}]}],
            answerable=False,
        ),
        hits,
    )
    assert model_refusal.outcome == "refused_no_evidence"
    assert model_refusal.dropped_citations == 0
    assert refuse_no_evidence(hits).dropped_citations == 0
    assert verify(AnswerResult("error", None, ()), hits).dropped_citations == 0
    assert verify(AnswerResult("limit_reached", None, ()), hits).dropped_citations == 0


# --- Pure scoring, summary and Markdown rendering --------------------------------------------


def test_wilson_interval_edges_and_validation():
    low, high = wilson_interval(5, 5)
    assert 0.5 < low < 1.0
    assert high == pytest.approx(1.0, abs=1e-9)
    assert high <= 1.0

    for args in ((-1, 5), (6, 5), (0, -1), (1, 0), (True, 2), (1, False)):
        with pytest.raises(ValueError):
            wilson_interval(*args)


def test_score_item_ignores_diagnostics_and_handles_missing_verdicts_and_bad_outcome():
    golden = {
        "id": "g1",
        "question": "Q?",
        "language": "en",
        "type": "direct",
        "answerable": True,
        "reference_answer": "Ref.",
        "sources": [{"document_slug": "doc", "page": 2, "supporting_quote": "quote"}],
    }
    res = {
        "outcome": "answered",
        "language": "en",
        "sources": [{"title": "Doc Title", "page": 2, "quote": "exact quote text"}],
        "dropped_citations": 0,
        "verdicts": {},
        "statements": ["Verified statement."],
        "best_similarity": 0.88,
        "retrieved": [{"title": "Doc Title", "page": 2, "similarity": 0.88, "score": 0.03}],
        "judge_reasons": {},
        "usage": {"answer": {}, "judges": {}},
    }
    scored = score_item(golden, res, {"doc": "Doc Title"})
    assert scored["citation_correct"] is True
    assert scored["answer_correct"] is False
    assert scored["judge_unavailable"] is True
    assert scored["judges_disagree"] is False

    both_none = score_item(
        golden, {**res, "verdicts": {"a": None, "b": None}}, {"doc": "Doc Title"}
    )
    assert both_none["answer_correct"] is False
    assert both_none["judge_unavailable"] is True
    assert both_none["judges_disagree"] is False

    with pytest.raises(ValueError):
        score_item(golden, {**res, "outcome": "unexpected"}, {"doc": "Doc Title"})


def test_summarize_and_render_markdown_handle_empty_and_zero_denominators():
    summary = summarize([], short_quote_chars=20)
    for metric in summary["metrics"].values():
        assert metric == {"count": 0, "n": 0, "rate": None, "low": None, "high": None}
    for metric in summary["cross_language"].values():
        assert metric == {"count": 0, "n": 0}
    assert summary["short_quote_answers"] == {"count": 0, "n": 0, "chars": 20}

    meta = {
        "tenant": "clinic",
        "date": "2026-12-09",
        "answer_models": [],
        "embedding_model": "gemini-embedding-001",
        "golden_version": "abcdef012345",
        "items": 0,
        "limit": 5,
    }
    md = render_markdown(meta, summary)
    assert AI_JUDGING_NOTICE in md
    assert "none" in md
    assert "(limit 5)" in md
    assert "0/0" in md
    assert "—" in md
    assert "Short-quote answers (< 20 chars):** 0/0" in md

    # R-EVL-06: Cross-language section must publish counts only (no percentage signs).
    cross_section = md.split("## Cross-language", 1)[1].split("## Diagnostics", 1)[0]
    assert "%" not in cross_section

    for bad_chars in (0, -1, True, False):
        with pytest.raises(ValueError):
            summarize([], short_quote_chars=bad_chars)


# --- Judge prompt and strict parser ----------------------------------------------------------


def test_build_judge_messages_encodes_json_data_without_escaping_portuguese():
    citations = [
        {
            "title": "Guia do Paciente",
            "page": 8,
            "quote": "Objetos esquecidos são guardados na recepção por 30 dias.",
            "url": "/v1/documents/x/file?t=secret#page=8",
            "number": 1,
        },
        {"title": "Guia do Paciente", "page": 9, "quote": "Depois de 30 dias, são doados."},
    ]
    messages = build_judge_messages(
        "Qual é o endereço da clínica?",
        "Rua das Quaresmeiras, 410.",
        "Fica na Rua das Quaresmeiras, 410.\nBairro Jardim Serrano.",
        citations,
    )
    assert [msg["role"] for msg in messages] == ["system", "user"]
    assert messages[0]["content"] == JUDGE_SYSTEM_PROMPT
    assert "Qual é o endereço da clínica?" in messages[1]["content"]
    assert "recepção" in messages[1]["content"]
    parsed = json.loads(messages[1]["content"])
    assert list(parsed) == ["question", "reference_answer", "candidate_answer", "citations"]
    assert parsed == {
        "question": "Qual é o endereço da clínica?",
        "reference_answer": "Rua das Quaresmeiras, 410.",
        "candidate_answer": "Fica na Rua das Quaresmeiras, 410.\nBairro Jardim Serrano.",
        # D-029: title, page and quote only, in the order given; other keys are left out.
        "citations": [
            {
                "title": "Guia do Paciente",
                "page": 8,
                "quote": "Objetos esquecidos são guardados na recepção por 30 dias.",
            },
            {"title": "Guia do Paciente", "page": 9, "quote": "Depois de 30 dias, são doados."},
        ],
    }
    assert "secret" not in messages[1]["content"]

    empty = json.loads(build_judge_messages("q", "r", "c", [])[1]["content"])
    assert empty["citations"] == []


EXTRA_DETAIL_RULE = (
    "Extra details: A detail that is not in the reference answer is acceptable only if one "
    "of the citations supports it and it does not contradict the reference answer. An extra "
    "detail that no citation supports makes the answer incorrect."
)


def test_judge_prompt_names_citations_and_extra_detail_rule():
    # D-029 / R-EVL-05: the judge sees four data fields and the extra-detail rule.
    opening = JUDGE_SYSTEM_PROMPT.split("EVALUATION RUBRIC", 1)[0]
    for field in ('"question"', '"reference_answer"', '"candidate_answer"', '"citations"'):
        assert field in opening, field
    assert "three fields" not in JUDGE_SYSTEM_PROMPT
    assert EXTRA_DETAIL_RULE in JUDGE_SYSTEM_PROMPT.splitlines()
    rubric = JUDGE_SYSTEM_PROMPT.split("EVALUATION RUBRIC", 1)[1]
    assert EXTRA_DETAIL_RULE in rubric


def test_render_markdown_shows_item_interval_when_recorded():
    summary = summarize([], short_quote_chars=20)
    meta = {
        "tenant": "aviation",
        "date": "2026-12-10",
        "answer_models": [],
        "embedding_model": "gemini-embedding-001",
        "golden_version": "abcdef012345",
        "items": 50,
        "limit": None,
        "item_interval_seconds": 20.0,
    }
    lines = render_markdown(meta, summary).splitlines()
    items_at = lines.index("- **Items:** 50")
    assert lines[items_at + 1] == "- **Item interval:** 20 s"

    meta["item_interval_seconds"] = 0.5
    assert "- **Item interval:** 0.5 s" in render_markdown(meta, summary).splitlines()

    del meta["item_interval_seconds"]
    assert "Item interval" not in render_markdown(meta, summary)


def test_parse_verdict_is_strict():
    ok = parse_verdict(json.dumps({"correct": True, "reason": "Matches the reference."}))
    assert ok is not None and ok.correct is True and ok.reason == "Matches the reference."

    for invalid in (
        None,
        "",
        "not json",
        "[]",
        json.dumps({"correct": True}),
        json.dumps({"correct": True, "reason": "ok", "extra": 1}),
        json.dumps({"correct": "true", "reason": "ok"}),
        json.dumps({"correct": 1, "reason": "ok"}),
        json.dumps({"correct": False, "reason": "   "}),
    ):
        assert parse_verdict(invalid) is None


# --- Seed loader reuse & CLI error handling --------------------------------------------------


def test_load_tenant_config_reuses_seed_yaml_loaders_for_both_showcases():
    clinic_key, clinic_titles = _load_tenant_config(REPO_ROOT / "seed", "clinic")
    aviation_key, aviation_titles = _load_tenant_config(REPO_ROOT / "seed", "aviation")

    assert clinic_key == "pk_clinic_demo"
    assert len(clinic_titles) == 5
    assert clinic_titles["guia-do-paciente"] == "Guia do Paciente"
    assert aviation_key == "pk_aviation_demo"
    assert len(aviation_titles) == 3
    assert (
        aviation_titles["ac-43-9d"] == "Maintenance Records and FAA Form 8130-3 Return to Service"
    )


def test_cli_exits_nonzero_with_one_line_on_bad_tenant_missing_golden_limit_and_settings(
    tmp_path, monkeypatch, capsys
):
    # Unknown tenant
    assert main(["run", "does-not-exist"]) == 1
    err = capsys.readouterr().err.strip()
    assert "Unknown tenant" in err and "\n" not in err

    # Non-positive --limit
    assert main(["run", "clinic", "--limit", "0"]) == 1
    err = capsys.readouterr().err.strip()
    assert "--limit" in err and "\n" not in err

    # Missing golden file
    seed_dir = tmp_path / "seed"
    (seed_dir / "clinic").mkdir(parents=True)
    (seed_dir / "tenants.yaml").write_text(
        (REPO_ROOT / "seed" / "tenants.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (seed_dir / "clinic" / "documents.yaml").write_text(
        (REPO_ROOT / "seed" / "clinic" / "documents.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    monkeypatch.setattr(eval_mod, "REPO_ROOT", tmp_path)
    assert main(["run", "clinic"]) == 1
    err = capsys.readouterr().err.strip()
    assert "Golden file not found" in err and "\n" not in err

    # Missing settings: single line, no secret echoed
    golden_dir = tmp_path / "eval" / "golden"
    golden_dir.mkdir(parents=True)
    (golden_dir / "clinic.jsonl").write_text("{}\n", encoding="utf-8")
    for key in (
        "DATABASE_URL",
        "SESSION_SECRET",
        "TURNSTILE_SECRET",
        "VISITOR_TOKEN_TTL_HOURS",
        "LLM_SLOTS",
        "JUDGE_SLOTS",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://app:super_secret_pw@127.0.0.1/db")

    assert main(["run", "clinic"]) == 1
    err = capsys.readouterr().err.strip()
    assert "Invalid configuration" in err
    assert "\n" not in err
    assert "super_secret_pw" not in err
