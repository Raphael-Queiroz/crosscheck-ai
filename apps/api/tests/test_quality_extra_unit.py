"""Implementer unit tests for T-035a: edge cases in GET /v1/quality and app.quality."""

import copy
import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import main
from app.config import Settings, get_settings
from app.eval import METRIC_NAMES
from app.quality import QUALITY_STATEMENT, load_latest_results

REPO = Path(__file__).resolve().parents[3]
SECRET = "secret-value-that-must-never-appear-in-logs-or-responses"


def _required() -> dict:
    return {
        "database_url": "postgresql://unused@127.0.0.1:1/unused",
        "session_secret": "t035a-extra-session-secret-0123456789",
        "turnstile_secret": "1x0000000000000000000000000000000AA",
        "visitor_token_ttl_hours": 24,
    }


def _valid_report(
    tenant: str = "clinic",
    day: str = "2026-12-12",
    *,
    complete: bool | object = True,
    limit: object = None,
) -> dict:
    metric = {"count": 4, "n": 5, "rate": 0.8, "low": 0.3755, "high": 0.9638}
    meta: dict = {
        "tenant": tenant,
        "date": day,
        "answer_models": ["free-gemini (gemini-3.5-flash-lite)"],
        "embedding_model": "gemini-embedding-001",
        "golden_version": "abc123def456",
        "items": 5,
        "limit": limit,
    }
    if complete is not ...:
        meta["complete"] = complete
    return {
        "meta": meta,
        "summary": {
            "metrics": {name: dict(metric) for name in METRIC_NAMES},
            "cross_language": {name: {"count": 0, "n": 0} for name in METRIC_NAMES},
            "disagreements": 0,
            "errors": 0,
        },
        "items": [{"question": SECRET}],
    }


def _write(folder: Path, name: str, content: dict | bytes) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    data = content if isinstance(content, bytes) else json.dumps(content).encode("utf-8")
    target = folder / name
    target.write_bytes(data)
    return target


@pytest.fixture
def get_quality():
    def get(results_dir: Path, **kwargs):
        settings = Settings(**_required(), eval_results_dir=results_dir)
        main.app.dependency_overrides[get_settings] = lambda: settings
        return TestClient(main.app).get("/v1/quality", **kwargs)

    yield get
    main.app.dependency_overrides.clear()


# --- Configuration ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad", ["", "   ", ".", " . ", "./", Path(""), Path(".")])
def test_eval_results_dir_rejects_blank_and_current_dir_forms(bad):
    with pytest.raises(ValidationError):
        Settings(**_required(), eval_results_dir=bad)


def test_eval_results_dir_accepts_env_override_and_stays_off_indexing_settings(monkeypatch):
    from app.config import IndexingSettings

    assert "eval_results_dir" not in IndexingSettings.model_fields
    monkeypatch.setenv("EVAL_RESULTS_DIR", "/custom/results")
    assert Settings(**_required()).eval_results_dir == Path("/custom/results")


def test_env_example_and_compose_comment():
    env_text = (REPO / ".env.example").read_text(encoding="utf-8")
    assert "EVAL_RESULTS_DIR=/eval-results" in env_text

    compose_text = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    assert "./eval/results:/eval-results:ro" in compose_text
    # Spec point 2: comment notes that production is decided in M5 (T-050).
    ro_line_index = next(
        idx
        for idx, line in enumerate(compose_text.splitlines())
        if "./eval/results:/eval-results:ro" in line
    )
    comment_line = compose_text.splitlines()[ro_line_index - 1]
    assert comment_line.strip().startswith("#")
    assert "T-050" in comment_line


# --- Real committed eval/results folder ------------------------------------------------------


def test_committed_eval_results_folder_serves_both_baselines_with_no_warnings(get_quality, caplog):
    with caplog.at_level(logging.WARNING):
        response = get_quality(REPO / "eval" / "results")

    assert response.status_code == 200
    body = response.json()
    assert body["statement"] == QUALITY_STATEMENT
    assert [(row["tenant"], row["date"]) for row in body["results"]] == [
        ("aviation", "2026-12-10"),
        ("clinic", "2026-12-12"),
    ]
    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]


# --- Folder & file-discovery edge cases ------------------------------------------------------


def test_missing_or_file_path_folder_returns_empty_with_one_warning(get_quality, tmp_path, caplog):
    missing = tmp_path / "does-not-exist"
    not_a_dir = tmp_path / "file.txt"
    not_a_dir.write_text("not a directory", encoding="utf-8")

    for path in (missing, not_a_dir):
        caplog.clear()
        with caplog.at_level(logging.WARNING):
            response = get_quality(path)
        assert response.status_code == 200
        assert response.json() == {"statement": QUALITY_STATEMENT, "results": []}
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1


def test_empty_folder_emits_no_warning(get_quality, tmp_path, caplog):
    empty = tmp_path / "empty"
    empty.mkdir()

    with caplog.at_level(logging.WARNING):
        response = get_quality(empty)

    assert response.status_code == 200
    assert response.json() == {"statement": QUALITY_STATEMENT, "results": []}
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_non_candidate_names_corrupt_ignored_suffixes_and_matching_subdir_are_silent(
    get_quality, tmp_path, caplog
):
    folder = tmp_path / "results"
    _write(folder, "2026-12-12-clinic.json", _valid_report("clinic", "2026-12-12"))
    # Corrupt ignored suffixes must never be opened or logged.
    _write(folder, "2026-12-13-clinic-partial.json", b"\xff\xfe{not json")
    _write(folder, "2026-12-13-clinic-accents.json", b"\xff\xfe{not json")
    _write(folder, "2026-12-13-partial.json", b"not json")
    _write(folder, "2026-12-13-accents.json", b"not json")
    # Non-matching names and Unicode digits are ignored without a warning.
    _write(folder, "notes.json", b"not json")
    _write(folder, "2026-12-13-.json", b"not json")
    _write(folder, "2026-12-1-clinic.json", b"not json")
    _write(folder, "\u0662\u0660\u0662\u0666-\u0661\u0662-\u0661\u0663-clinic.json", b"not json")
    # A directory whose name matches the candidate pattern is not a regular file.
    (folder / "2026-12-14-clinic.json").mkdir()

    with caplog.at_level(logging.WARNING):
        response = get_quality(folder)

    assert response.status_code == 200
    assert [(r["tenant"], r["date"]) for r in response.json()["results"]] == [
        ("clinic", "2026-12-12")
    ]
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_unreadable_candidate_file_is_skipped_without_leaking_error_text(
    tmp_path, monkeypatch, caplog
):
    folder = tmp_path / "results"
    _write(folder, "2026-12-10-clinic.json", _valid_report("clinic", "2026-12-10"))
    blocked = _write(folder, "2026-12-12-clinic.json", _valid_report("clinic", "2026-12-12"))

    real_read_bytes = Path.read_bytes

    def guarded_read_bytes(self: Path) -> bytes:
        if self == blocked:
            raise PermissionError(f"denied reading {SECRET}")
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", guarded_read_bytes)

    with caplog.at_level(logging.WARNING):
        results = load_latest_results(folder)

    assert [(r["tenant"], r["date"]) for r in results] == [("clinic", "2026-12-10")]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "2026-12-12-clinic.json" in warnings[0]
    assert "PermissionError" in warnings[0]
    assert SECRET not in warnings[0]


# --- Route behavior: no cache, no token, sorting, edge valid values --------------------------


def test_route_reads_folder_fresh_on_every_request_without_caching(get_quality, tmp_path):
    folder = tmp_path / "results"
    _write(folder, "2026-12-10-clinic.json", _valid_report("clinic", "2026-12-10"))

    first = get_quality(folder)
    assert [(r["tenant"], r["date"]) for r in first.json()["results"]] == [("clinic", "2026-12-10")]

    newer = _write(folder, "2026-12-12-clinic.json", _valid_report("clinic", "2026-12-12"))
    second = get_quality(folder)
    assert [(r["tenant"], r["date"]) for r in second.json()["results"]] == [
        ("clinic", "2026-12-12")
    ]

    newer.unlink()
    third = get_quality(folder)
    assert [(r["tenant"], r["date"]) for r in third.json()["results"]] == [("clinic", "2026-12-10")]


def test_valid_edge_cases_zero_n_empty_models_leap_day_hyphen_slug_and_sorting(
    get_quality, tmp_path, caplog
):
    folder = tmp_path / "results"

    zero_report = _valid_report("my-clinic", "2024-02-29")
    zero_report["meta"]["answer_models"] = []
    zero_report["meta"]["items"] = 0
    for name in METRIC_NAMES:
        zero_report["summary"]["metrics"][name] = {
            "count": 0,
            "n": 0,
            "rate": None,
            "low": None,
            "high": None,
            # Extra key inside a metric row must not leak into the response.
            "extra_secret": SECRET,
        }
        zero_report["summary"]["cross_language"][name] = {
            "count": 0,
            "n": 0,
            "extra_secret": SECRET,
        }
    _write(folder, "2024-02-29-my-clinic.json", zero_report)

    int_rate_report = _valid_report("zeta", "2026-12-10")
    int_rate_report["summary"]["metrics"]["correct_refusal"] = {
        "count": 1,
        "n": 1,
        "rate": 1,
        "low": 0,
        "high": 1,
    }
    _write(folder, "2026-12-10-zeta.json", int_rate_report)
    _write(folder, "2026-12-10-aviation.json", _valid_report("aviation", "2026-12-10"))
    # Tenant with only non-qualifying results must be omitted cleanly.
    _write(folder, "2026-12-10-draft.json", _valid_report("draft", "2026-12-10", complete=False))
    _write(folder, "2026-12-11-draft.json", _valid_report("draft", "2026-12-11", limit=0))
    _write(folder, "2026-12-12-draft.json", _valid_report("draft", "2026-12-12", complete=...))

    with caplog.at_level(logging.WARNING):
        response = get_quality(folder, headers={"Authorization": "Bearer not-a-valid-token"})

    assert response.status_code == 200
    body = response.json()
    assert [r["tenant"] for r in body["results"]] == ["aviation", "my-clinic", "zeta"]
    assert SECRET not in response.text
    my_clinic = body["results"][1]
    assert my_clinic["date"] == "2024-02-29"
    assert my_clinic["items"] == 0
    assert my_clinic["answer_models"] == []
    assert my_clinic["metrics"]["correct_refusal"] == {
        "count": 0,
        "n": 0,
        "rate": None,
        "low": None,
        "high": None,
    }
    assert set(my_clinic["cross_language"]["answer_correct"]) == {"count", "n"}
    zeta = body["results"][2]
    assert zeta["metrics"]["correct_refusal"] == {
        "count": 1,
        "n": 1,
        "rate": 1,
        "low": 0,
        "high": 1,
    }
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


# --- Additional validation failure branches --------------------------------------------------


def _mutated(fn) -> dict:
    report = copy.deepcopy(_valid_report("clinic", "2026-12-13"))
    fn(report)
    return report


def _extra_bad_cases() -> dict[str, dict | bytes]:
    def set_meta(key: str, value: object):
        def change(r: dict) -> None:
            r["meta"][key] = value

        return change

    def del_meta(key: str):
        def change(r: dict) -> None:
            del r["meta"][key]

        return change

    def set_summary(key: str, value: object):
        def change(r: dict) -> None:
            r["summary"][key] = value

        return change

    def add_extra_metric(section: str):
        def change(r: dict) -> None:
            r["summary"][section]["extra_metric"] = {"count": 0, "n": 0}

        return change

    def drop_cross_metric(r: dict) -> None:
        del r["summary"]["cross_language"]["answer_correct"]

    def set_metric(value: object):
        def change(r: dict) -> None:
            r["summary"]["metrics"]["answer_correct"] = value

        return change

    def set_cross(value: object):
        def change(r: dict) -> None:
            r["summary"]["cross_language"]["answer_correct"] = value

        return change

    nan_json = (
        json.dumps(_valid_report("clinic", "2026-12-13")).replace("0.8", "NaN", 1).encode("utf-8")
    )
    inf_json = (
        json.dumps(_valid_report("clinic", "2026-12-13"))
        .replace("0.8", "Infinity", 1)
        .encode("utf-8")
    )

    return {
        "missing_meta": {"summary": _valid_report()["summary"]},
        "missing_summary": {"meta": _valid_report()["meta"]},
        "answer_models_string": _mutated(set_meta("answer_models", SECRET)),
        "answer_models_non_str_item": _mutated(set_meta("answer_models", ["ok", 1])),
        "embedding_model_not_str": _mutated(set_meta("embedding_model", 123)),
        "golden_version_not_str": _mutated(set_meta("golden_version", None)),
        "negative_items": _mutated(set_meta("items", -1)),
        "float_items": _mutated(set_meta("items", 5.0)),
        "complete_null": _mutated(set_meta("complete", None)),
        "complete_int": _mutated(set_meta("complete", 1)),
        "limit_missing": _mutated(del_meta("limit")),
        "limit_bool": _mutated(set_meta("limit", False)),
        "limit_float": _mutated(set_meta("limit", 5.0)),
        "basic_iso_date": _mutated(set_meta("date", "20261213")),
        "extra_metric_name": _mutated(add_extra_metric("metrics")),
        "extra_cross_metric_name": _mutated(add_extra_metric("cross_language")),
        "missing_cross_metric": _mutated(drop_cross_metric),
        "metric_not_dict": _mutated(set_metric("bad")),
        "metric_missing_high": _mutated(set_metric({"count": 1, "n": 2, "rate": 0.5, "low": 0.1})),
        "metric_negative_count": _mutated(
            set_metric({"count": -1, "n": 2, "rate": 0.5, "low": 0.1, "high": 0.9})
        ),
        "metric_float_n": _mutated(
            set_metric({"count": 1, "n": 2.0, "rate": 0.5, "low": 0.1, "high": 0.9})
        ),
        "metric_null_low_when_n_positive": _mutated(
            set_metric({"count": 1, "n": 2, "rate": 0.5, "low": None, "high": 0.9})
        ),
        "metric_non_null_high_when_n_zero": _mutated(
            set_metric({"count": 0, "n": 0, "rate": None, "low": None, "high": 0.0})
        ),
        "metric_negative_low": _mutated(
            set_metric({"count": 1, "n": 2, "rate": 0.5, "low": -0.01, "high": 0.9})
        ),
        "metric_bool_rate": _mutated(
            set_metric({"count": 1, "n": 2, "rate": True, "low": 0.1, "high": 0.9})
        ),
        "cross_not_dict": _mutated(set_cross([])),
        "cross_missing_n": _mutated(set_cross({"count": 0})),
        "cross_count_above_n": _mutated(set_cross({"count": 3, "n": 2})),
        "cross_negative_count": _mutated(set_cross({"count": -1, "n": 2})),
        "cross_bool_n": _mutated(set_cross({"count": 0, "n": True})),
        "disagreements_negative": _mutated(set_summary("disagreements", -1)),
        "disagreements_bool": _mutated(set_summary("disagreements", True)),
        "disagreements_float": _mutated(set_summary("disagreements", 1.0)),
        "json_nan": nan_json,
        "json_infinity": inf_json,
        "incomplete_but_invalid_metrics": _mutated(
            lambda r: (
                r["meta"].__setitem__("complete", False),
                r["summary"]["metrics"].pop("answer_correct"),
            )
        ),
    }


EXTRA_BAD = _extra_bad_cases()


@pytest.mark.parametrize("case", sorted(EXTRA_BAD))
def test_additional_invalid_files_are_skipped_with_a_clean_warning(
    get_quality, tmp_path, caplog, case
):
    folder = tmp_path / "results"
    _write(folder, "2026-12-12-clinic.json", _valid_report("clinic", "2026-12-12"))
    bad_name = "2026-12-13-clinic.json"
    _write(folder, bad_name, EXTRA_BAD[case])

    with caplog.at_level(logging.WARNING):
        response = get_quality(folder)

    assert response.status_code == 200
    assert [(r["tenant"], r["date"]) for r in response.json()["results"]] == [
        ("clinic", "2026-12-12")
    ]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert bad_name in warnings[0]
    assert SECRET not in warnings[0]


def test_invalid_slug_in_filename_and_meta_is_skipped_with_warning(get_quality, tmp_path, caplog):
    folder = tmp_path / "results"
    _write(folder, "2026-12-12-clinic.json", _valid_report("clinic", "2026-12-12"))
    # Filename `<date>-..json` has `<rest> == "."`, which is not a valid tenant slug.
    bad_report = _valid_report(".", "2026-12-13")
    bad_name = "2026-12-13-..json"
    _write(folder, bad_name, bad_report)

    with caplog.at_level(logging.WARNING):
        response = get_quality(folder)

    assert response.status_code == 200
    assert [(r["tenant"], r["date"]) for r in response.json()["results"]] == [
        ("clinic", "2026-12-12")
    ]
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert bad_name in warnings[0]
