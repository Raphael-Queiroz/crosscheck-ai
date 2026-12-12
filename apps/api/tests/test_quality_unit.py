"""Acceptance tests for T-035a: `GET /v1/quality` (R-UI-05, R-EVL-05..07, D-040).

The route reads `eval run` results from `EVAL_RESULTS_DIR` and returns, per showcase tenant, the
summary of its latest complete run. No database and no provider are involved.
"""

import copy
import json
import logging
import shutil
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import main
from app.config import Settings, get_settings

REPO = Path(__file__).resolve().parents[3]
STATEMENT = "The golden sets and the judging were produced by AI agents. No person reviewed them."
METRICS = (
    "correct_refusal",
    "undue_refusal",
    "citation_correct",
    "language_correct",
    "answer_correct",
)
RESULT_KEYS = {
    "tenant",
    "date",
    "answer_models",
    "embedding_model",
    "golden_version",
    "items",
    "metrics",
    "disagreements",
    "cross_language",
}
SECRET = "golden-item-text-that-must-not-leave-the-api"


def _required() -> dict:
    return {
        "database_url": "postgresql://unused@127.0.0.1:1/unused",
        "session_secret": "t035a-session-secret-0123456789abcdef",
        "turnstile_secret": "1x0000000000000000000000000000000AA",
        "visitor_token_ttl_hours": 24,
    }


def _result(tenant: str, day: str, *, complete: bool = True, limit: int | None = None) -> dict:
    metric = {"count": 9, "n": 10, "rate": 0.9, "low": 0.5958, "high": 0.9821}
    return {
        "meta": {
            "tenant": tenant,
            "date": day,
            "answer_models": ["free-gemini (gemini-3.5-flash-lite)"],
            "embedding_model": "gemini-embedding-001",
            "golden_version": f"{tenant}-v",
            "items": 10,
            "limit": limit,
            "item_interval_seconds": 20.0,
            "complete": complete,
        },
        "summary": {
            "metrics": {name: dict(metric) for name in METRICS},
            "cross_language": {name: {"count": 1, "n": 2} for name in METRICS},
            "errors": 0,
            "disagreements": 3,
            "judge_unavailable": 0,
            "dropped_citations": 0,
            "short_quote_answers": {"count": 0, "n": 10, "chars": 20},
        },
        "items": [
            {
                "id": "q1",
                "question": SECRET,
                "reference_answer": SECRET,
                "result": {"statements": [SECRET], "judge_reasons": {"j": SECRET}},
            }
        ],
    }


def _write(folder: Path, name: str, content: dict | bytes) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    data = content if isinstance(content, bytes) else json.dumps(content).encode("utf-8")
    (folder / name).write_bytes(data)


@pytest.fixture
def get_quality():
    def get(results_dir: Path, **kwargs) -> object:
        settings = Settings(**_required(), eval_results_dir=results_dir)
        main.app.dependency_overrides[get_settings] = lambda: settings
        return TestClient(main.app).get("/v1/quality", **kwargs)

    yield get
    main.app.dependency_overrides.clear()


def _picked(body: dict) -> list[tuple[str, str]]:
    return [(result["tenant"], result["date"]) for result in body["results"]]


def test_latest_complete_result_per_showcase_tenant(get_quality, tmp_path, caplog):
    folder = tmp_path / "results"
    _write(folder, "2026-12-09-aviation.json", _result("aviation", "2026-12-09"))
    _write(folder, "2026-12-10-aviation.json", _result("aviation", "2026-12-10"))
    _write(folder, "2026-12-12-clinic.json", _result("clinic", "2026-12-12"))
    # Newer files that must not win:
    _write(
        folder, "2026-12-13-clinic-partial.json", _result("clinic", "2026-12-13", complete=False)
    )
    _write(folder, "2026-12-14-clinic-accents.json", {"meta": {"date": "2026-12-14"}, "items": []})
    _write(folder, "2026-12-15-clinic.json", _result("clinic", "2026-12-15", complete=False))
    _write(folder, "2026-12-16-clinic.json", _result("clinic", "2026-12-16", limit=5))
    _write(folder, "2026-12-17-clinic.md", b"# not a result\n")
    _write(folder / "older", "2026-12-18-clinic.json", _result("clinic", "2026-12-18"))
    # Written before T-028b: no `complete` key, so not complete, and skipped without a warning.
    no_flag = _result("aviation", "2026-12-11")
    del no_flag["meta"]["complete"]
    _write(folder, "2026-12-11-aviation.json", no_flag)

    with caplog.at_level(logging.WARNING):
        response = get_quality(folder)

    assert response.status_code == 200
    assert _picked(response.json()) == [("aviation", "2026-12-10"), ("clinic", "2026-12-12")]
    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]


def test_response_holds_only_the_page_fields(get_quality, tmp_path):
    folder = tmp_path / "results"
    _write(folder, "2026-12-12-clinic.json", _result("clinic", "2026-12-12"))

    response = get_quality(folder)

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"statement", "results"}
    assert body["statement"] == STATEMENT
    (result,) = body["results"]
    assert set(result) == RESULT_KEYS
    assert set(result["metrics"]) == set(METRICS)
    for row in result["metrics"].values():
        assert set(row) == {"count", "n", "rate", "low", "high"}
    assert set(result["cross_language"]) == set(METRICS)
    for row in result["cross_language"].values():
        assert set(row) == {"count", "n"}
    assert SECRET not in response.text


def test_baseline_results_are_served_as_stored(get_quality, tmp_path):
    folder = tmp_path / "results"
    folder.mkdir()
    names = ["2026-12-10-aviation.json", "2026-12-12-clinic.json"]
    stored = {}
    for name in names:
        shutil.copyfile(REPO / "eval" / "results" / name, folder / name)
        report = json.loads((folder / name).read_text(encoding="utf-8"))
        stored[report["meta"]["tenant"]] = report

    response = get_quality(folder)

    assert response.status_code == 200
    results = response.json()["results"]
    assert [result["tenant"] for result in results] == ["aviation", "clinic"]
    for result in results:
        meta = stored[result["tenant"]]["meta"]
        summary = stored[result["tenant"]]["summary"]
        assert result == {
            "tenant": meta["tenant"],
            "date": meta["date"],
            "answer_models": meta["answer_models"],
            "embedding_model": meta["embedding_model"],
            "golden_version": meta["golden_version"],
            "items": meta["items"],
            "metrics": summary["metrics"],
            "disagreements": summary["disagreements"],
            "cross_language": summary["cross_language"],
        }


def _bad(change) -> dict:
    report = copy.deepcopy(_result("clinic", "2026-12-13"))
    change(report)
    return report


def _set(path: tuple, value) -> object:
    def change(report: dict) -> None:
        target = report
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value

    return change


def _drop_metric(report: dict) -> None:
    del report["summary"]["metrics"]["answer_correct"]


BAD_FILES = {
    "not_json": b'{"meta": ',
    "not_utf8": b"\xff\xfe\x00{}",
    "a_list": b"[]",
    "metric_missing": _bad(_drop_metric),
    "count_above_n": _bad(_set(("summary", "metrics", "undue_refusal", "count"), 11)),
    "bool_count": _bad(_set(("summary", "cross_language", "answer_correct", "count"), True)),
    "bool_items": _bad(_set(("meta", "items"), True)),
    "impossible_date": None,  # built in the test: name and meta both say 2026-02-30
    "date_not_in_name": _bad(_set(("meta", "date"), "2026-12-12")),
    "tenant_not_in_name": _bad(_set(("meta", "tenant"), "aviation")),
    "interval_without_n": _bad(
        _set(
            ("summary", "metrics", "correct_refusal"),
            {"count": 0, "n": 0, "rate": 0.0, "low": 0.0, "high": 0.0},
        )
    ),
    "rate_above_one": _bad(_set(("summary", "metrics", "answer_correct", "rate"), 1.5)),
}


@pytest.mark.parametrize("case", sorted(BAD_FILES))
def test_bad_newest_file_is_skipped_with_a_warning(get_quality, tmp_path, caplog, case):
    folder = tmp_path / "results"
    _write(folder, "2026-12-12-clinic.json", _result("clinic", "2026-12-12"))
    bad_name = "2026-12-13-clinic.json"
    if case == "impossible_date":
        bad_name = "2026-02-30-clinic.json"
        _write(folder, "2026-12-01-clinic.json", _result("clinic", "2026-12-01"))
        _write(folder, bad_name, _result("clinic", "2026-02-30"))
    else:
        _write(folder, bad_name, BAD_FILES[case])

    with caplog.at_level(logging.WARNING):
        response = get_quality(folder)

    assert response.status_code == 200
    assert _picked(response.json()) == [("clinic", "2026-12-12")]
    warnings = [
        record.getMessage() for record in caplog.records if record.levelno == logging.WARNING
    ]
    assert any(bad_name in message for message in warnings), warnings
    assert not any(SECRET in message for message in warnings)


def test_no_qualifying_result_gives_an_empty_list(get_quality, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()

    for folder in (empty, tmp_path / "missing"):
        response = get_quality(folder)

        assert response.status_code == 200
        assert response.json() == {"statement": STATEMENT, "results": []}


def test_the_request_cannot_choose_the_folder(get_quality, tmp_path):
    configured = tmp_path / "configured"
    other = tmp_path / "other"
    _write(configured, "2026-12-12-clinic.json", _result("clinic", "2026-12-12"))
    _write(other, "2026-12-20-clinic.json", _result("clinic", "2026-12-20"))

    response = get_quality(
        configured,
        params={"dir": str(other), "path": str(other), "eval_results_dir": str(other)},
    )

    assert response.status_code == 200
    assert _picked(response.json()) == [("clinic", "2026-12-12")]


def test_eval_results_dir_defaults_and_refuses_blank(monkeypatch):
    monkeypatch.delenv("EVAL_RESULTS_DIR", raising=False)
    assert Settings(**_required()).eval_results_dir == Path("/eval-results")

    for blank in ("", "   ", "."):
        monkeypatch.setenv("EVAL_RESULTS_DIR", blank)
        with pytest.raises(ValidationError):
            Settings(**_required())


def test_compose_mounts_the_results_read_only():
    compose = yaml.safe_load((REPO / "docker-compose.yml").read_text(encoding="utf-8"))
    api = compose["services"]["api"]

    assert api["environment"]["EVAL_RESULTS_DIR"] == "/eval-results"
    assert "./eval/results:/eval-results:ro" in api["volumes"]
