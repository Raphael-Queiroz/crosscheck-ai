"""Extra unit tests for T-029a pure helpers, summary/Markdown rendering, and CLI guards."""

import math
import unicodedata
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import accent_check
from app.accent_check import (
    main,
    reference_rank,
    render_markdown,
    strip_accents,
    summarize_accent_check,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_strip_accents_edge_cases():
    assert strip_accents("") == ""
    assert strip_accents("ÇÃÕÉÊÍÓÔÚÀÜçãõéêíóôúàü") == "CAOEEIOOUAUcaoeeioouau"
    # Pre-decomposed NFD input produces the same plain NFC string.
    nfd = unicodedata.normalize("NFD", "Recepção e horário")
    assert strip_accents(nfd) == "Recepcao e horario"


def test_reference_rank_edge_cases():
    titles = {"guia": "Guia do Paciente", "preparo": "Preparo de Exames"}
    hits = [
        SimpleNamespace(title="Guia do Paciente", page=1),
        SimpleNamespace(title="Guia do Paciente", page=2),
        SimpleNamespace(title="Guia do Paciente", page=1),
    ]
    assert reference_rank(hits, [], titles) is None
    assert reference_rank(hits, [{"document_slug": "guia", "page": 1}], titles) == 1
    # Unknown slug fails even when hits is empty or an earlier source already matches.
    with pytest.raises(ValueError, match="missing"):
        reference_rank([], [{"document_slug": "missing", "page": 1}], titles)
    with pytest.raises(ValueError, match="missing"):
        reference_rank(
            hits,
            [
                {"document_slug": "guia", "page": 1},
                {"document_slug": "missing", "page": 2},
            ],
            titles,
        )


def test_summarize_and_render_markdown_with_unset_threshold_and_empty_diff():
    items = [
        {
            "id": "q1",
            "type": "direct",
            "language": "pt",
            "answerable": True,
            "question": "Qual é o horário?",
            "question_without_accents": "Qual e o horario?",
            "had_accents": True,
            "with_accents": {
                "best_similarity": 0.8123,
                "rank": 1,
                "below_threshold": None,
                "embedding_key": "free",
            },
            "without_accents": {
                "best_similarity": 0.7901,
                "rank": 1,
                "below_threshold": None,
                "embedding_key": "free",
            },
        },
        {
            "id": "q2",
            "type": "unanswerable",
            "language": "en",
            "answerable": False,
            "question": "What is the price of a jet?",
            "question_without_accents": "What is the price of a jet?",
            "had_accents": False,
            "with_accents": {
                "best_similarity": 0.25,
                "rank": None,
                "below_threshold": None,
                "embedding_key": "free",
            },
            "without_accents": {
                "best_similarity": 0.25,
                "rank": None,
                "below_threshold": None,
                "embedding_key": "free",
            },
        },
    ]
    meta = {
        "tenant": "clinic",
        "date": "2026-12-09",
        "golden_version": "abcdef012345",
        "embedding_model": "embed-v1",
        "top_k": 8,
        "threshold": None,
        "items": 2,
        "embedding_calls": {"free": 3, "paid": 0, "total": 3},
        "paid_cost_usd": 0.0,
    }
    summary = summarize_accent_check(items, threshold=None)
    assert summary["in_top_k"] == {"with_accents": 1, "without_accents": 1, "n": 1}
    assert summary["rank_changes"] == {"worse": 0, "better": 0, "lost": 0, "found": 0}
    assert summary["below_threshold"] == {
        "answerable": {"with_accents": None, "without_accents": None, "n": 1},
        "unanswerable": {"with_accents": None, "without_accents": None, "n": 1},
    }
    assert summary["questions_without_accents"] == 1
    assert summary["changed_items"] == 0

    md = render_markdown(meta, summary, items)
    assert "- **Threshold:** unset" in md
    assert "| Below threshold (answerable) — with accents | — |" in md
    assert "| Below threshold (unanswerable) — without accents | — |" in md
    assert "| Questions without accents | 1/2 |" in md
    assert "No items changed rank or crossed the threshold." in md
    assert "q1" not in md


def test_render_markdown_formats_missing_similarity_and_all_diff_rows():
    items = [
        {
            "id": "q-lost",
            "type": "direct",
            "language": "pt",
            "answerable": True,
            "question": "Horário?",
            "question_without_accents": "Horario?",
            "had_accents": True,
            "with_accents": {
                "best_similarity": 0.72,
                "rank": 2,
                "below_threshold": False,
                "embedding_key": "free",
            },
            "without_accents": {
                "best_similarity": None,
                "rank": None,
                "below_threshold": True,
                "embedding_key": "paid",
            },
        }
    ]
    meta = {
        "tenant": "clinic",
        "date": "2026-12-09",
        "golden_version": "0123456789ab",
        "embedding_model": "embed-v1",
        "top_k": 8,
        "threshold": 0.6,
        "items": 1,
        "embedding_calls": {"free": 1, "paid": 1, "total": 2},
        "paid_cost_usd": 0.000003,
    }
    summary = summarize_accent_check(items, threshold=0.6)
    assert summary["rank_changes"] == {"worse": 0, "better": 0, "lost": 1, "found": 0}
    assert summary["changed_items"] == 1

    md = render_markdown(meta, summary, items)
    assert "- **Threshold:** 0.6" in md
    assert "- **Paid cost:** US$ 0.000003" in md
    assert "| q-lost | 2 | — | 0.7200 | — | no | yes |" in md


def test_cli_rejects_zero_and_nonfinite_flags_before_reading_configuration(monkeypatch, capsys):
    # Ensure config env vars are absent so reaching Settings() would fail differently.
    for key in ("DATABASE_URL", "SESSION_SECRET", "TURNSTILE_SECRET", "LLM_SLOTS"):
        monkeypatch.delenv(key, raising=False)

    for argv in (
        ["does-not-exist", "--max-paid-usd", "0", "--interval-seconds", "1"],
        ["clinic", "--max-paid-usd", "nan", "--interval-seconds", "1"],
        ["clinic", "--max-paid-usd", "inf", "--interval-seconds", "1"],
        ["clinic", "--max-paid-usd", "0.001", "--interval-seconds", "nan"],
        ["clinic", "--max-paid-usd", "0.001", "--interval-seconds", "inf"],
    ):
        assert main(argv) == 1
        err = capsys.readouterr().err.strip()
        assert err and "\n" not in err
        assert "Invalid --" in err


def test_cli_exits_one_with_single_redacted_line_on_bad_tenant_missing_golden_and_config(
    tmp_path, monkeypatch, capsys
):
    assert main(["does-not-exist", "--max-paid-usd", "0.001", "--interval-seconds", "0"]) == 1
    err = capsys.readouterr().err.strip()
    assert "Unknown tenant" in err and "\n" not in err

    seed_dir = tmp_path / "seed"
    (seed_dir / "clinic").mkdir(parents=True)
    (seed_dir / "tenants.yaml").write_text(
        (REPO_ROOT / "seed" / "tenants.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (seed_dir / "clinic" / "documents.yaml").write_text(
        (REPO_ROOT / "seed" / "clinic" / "documents.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    monkeypatch.setattr(accent_check, "REPO_ROOT", tmp_path)

    assert main(["clinic", "--max-paid-usd", "0.001", "--interval-seconds", "0"]) == 1
    err = capsys.readouterr().err.strip()
    assert "Golden file not found" in err and "\n" not in err

    golden_dir = tmp_path / "eval" / "golden"
    golden_dir.mkdir(parents=True)
    (golden_dir / "clinic.jsonl").write_text("{}\n", encoding="utf-8")

    for key in (
        "DATABASE_URL",
        "SESSION_SECRET",
        "TURNSTILE_SECRET",
        "VISITOR_TOKEN_TTL_HOURS",
        "LLM_SLOTS",
        "EMBED_BASE_URL",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://app:top_secret_pw@127.0.0.1/db")
    monkeypatch.setenv("EMBED_API_KEY", "secret-free-embed-key")

    assert main(["clinic", "--max-paid-usd", "0.001", "--interval-seconds", "0"]) == 1
    err = capsys.readouterr().err.strip()
    assert "Invalid configuration" in err
    assert "\n" not in err
    assert "top_secret_pw" not in err
    assert "secret-free-embed-key" not in err


def test_validate_flag_values_rejects_booleans_and_nonfinite():
    with pytest.raises(ValueError):
        accent_check._validate_flag_values(True, 0)
    with pytest.raises(ValueError):
        accent_check._validate_flag_values(0.01, False)
    with pytest.raises(ValueError):
        accent_check._validate_flag_values(math.nan, 0)
    with pytest.raises(ValueError):
        accent_check._validate_flag_values(0.01, math.inf)
