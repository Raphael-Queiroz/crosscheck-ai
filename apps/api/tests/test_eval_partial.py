"""T-028b acceptance: a failed evaluation run keeps its finished items (audit A4, R-EVL-03)."""

import json
import logging
from datetime import date

import pytest

from app.eval import render_markdown, run_eval, summarize
from tests import test_eval_runner_db as runner
from tests.test_eval_db import GOLDEN, TITLE, verdict
from tests.test_eval_runner_db import (
    ScriptedEvalLayer,
    _eval_settings,
    _provider_settings,
    _settings,
    _write_golden,
)
from tests.test_messages_db import make_reply, vec

TODAY = date(2026, 12, 9)
LEAK = "token-SHOULD-NOT-LEAK"
E1_REPLY = ("Make an entry after the work.", "make an entry in the maintenance")
E2_REPLY = ("Keep them for 1 year.", "retain the records of maintenance for 1 year")

eval_tenant = runner.eval_tenant  # shared fixture


def _explode(_messages):
    raise RuntimeError(f"boom {LEAK}")


def _run(db, public_key, golden_path, layer, out_dir, *, sleep=lambda _: None, limit=None):
    return run_eval(
        golden_path,
        tenant="aviation",
        public_key=public_key,
        titles={"ac-43-9d": TITLE},
        settings=_settings(db),
        providers=layer,
        eval_settings=_eval_settings(interval=0),
        out_dir=out_dir,
        today=TODAY,
        sleep=sleep,
        limit=limit,
    )


def _layer(db, answers, judges):
    return ScriptedEvalLayer(_provider_settings(db), vec(db.embed_dim, (0, 1.0)), answers, judges)


def test_failed_run_writes_finished_items_to_the_partial_file(db, eval_tenant, tmp_path, caplog):
    _, public_key = eval_tenant()
    golden_path = _write_golden(tmp_path / "golden.jsonl", GOLDEN[:3])
    out_dir = tmp_path / "results"
    layer = _layer(
        db,
        answers=[make_reply("en", E1_REPLY), make_reply("en", E2_REPLY), _explode],
        judges=[verdict(True), verdict(True), verdict(True), verdict(True)],
    )

    caplog.set_level(logging.WARNING, logger="app.eval")
    with pytest.raises(RuntimeError, match="boom"):
        _run(db, public_key, golden_path, layer, out_dir)

    partial_json = out_dir / "2026-12-09-aviation-partial.json"
    partial_md = out_dir / "2026-12-09-aviation-partial.md"
    assert partial_json.is_file(), "a failed run must write its finished items"
    assert partial_md.is_file()
    assert not (out_dir / "2026-12-09-aviation.json").exists()
    assert not (out_dir / "2026-12-09-aviation.md").exists()

    report = json.loads(partial_json.read_text(encoding="utf-8"))
    meta = report["meta"]
    assert meta["complete"] is False
    assert meta["items"] == 2
    assert meta["items_planned"] == 3
    assert meta["error"] == "RuntimeError"
    assert meta["tenant"] == "aviation"
    assert meta["date"] == "2026-12-09"
    assert meta["limit"] is None
    assert [item["id"] for item in report["items"]] == ["e1", "e2"]
    assert report["summary"]["metrics"]["answer_correct"]["count"] == 2
    assert report["summary"]["metrics"]["answer_correct"]["n"] == 2

    md_text = partial_md.read_text(encoding="utf-8")
    assert md_text.splitlines()[0] == "# Evaluation — aviation (2026-12-09) — incomplete"
    assert "- **Incomplete run:** 2 of 3 items finished; stopped by RuntimeError." in md_text

    # The exception message may hold secrets: only its type is recorded.
    assert LEAK not in partial_json.read_text(encoding="utf-8")
    assert LEAK not in md_text
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("2026-12-09-aviation-partial.json" in message for message in warnings)
    assert not any(LEAK in message for message in warnings)


def test_partial_file_never_overwrites_a_complete_result_of_the_same_date(
    db, eval_tenant, tmp_path
):
    _, public_key = eval_tenant()
    out_dir = tmp_path / "results"
    complete_layer = _layer(
        db, answers=[make_reply("en", E1_REPLY)], judges=[verdict(True), verdict(True)]
    )
    json_path, md_path = _run(
        db, public_key, _write_golden(tmp_path / "one.jsonl", GOLDEN[:1]), complete_layer, out_dir
    )
    complete_json = json_path.read_bytes()
    complete_md = md_path.read_bytes()

    failing_layer = _layer(
        db,
        answers=[make_reply("en", E1_REPLY), _explode],
        judges=[verdict(True), verdict(True)],
    )
    with pytest.raises(RuntimeError, match="boom"):
        _run(
            db,
            public_key,
            _write_golden(tmp_path / "two.jsonl", GOLDEN[:2]),
            failing_layer,
            out_dir,
        )

    assert json_path.read_bytes() == complete_json
    assert md_path.read_bytes() == complete_md
    partial = json.loads((out_dir / "2026-12-09-aviation-partial.json").read_text(encoding="utf-8"))
    assert partial["meta"]["complete"] is False
    assert partial["meta"]["items"] == 1


def test_complete_run_is_marked_complete_and_writes_no_partial_file(db, eval_tenant, tmp_path):
    _, public_key = eval_tenant()
    out_dir = tmp_path / "results"
    layer = _layer(db, answers=[make_reply("en", E1_REPLY)], judges=[verdict(True), verdict(True)])

    json_path, md_path = _run(
        db, public_key, _write_golden(tmp_path / "golden.jsonl", GOLDEN[:1]), layer, out_dir
    )

    assert json.loads(json_path.read_text(encoding="utf-8"))["meta"].get("complete") is True
    assert not (out_dir / "2026-12-09-aviation-partial.json").exists()
    assert not (out_dir / "2026-12-09-aviation-partial.md").exists()
    assert "incomplete" not in md_path.read_text(encoding="utf-8").lower()


def test_interrupt_during_the_item_interval_keeps_the_finished_items(db, eval_tenant, tmp_path):
    _, public_key = eval_tenant()
    out_dir = tmp_path / "results"
    layer = _layer(db, answers=[make_reply("en", E1_REPLY)], judges=[verdict(True), verdict(True)])

    def interrupted(_seconds):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        _run(
            db,
            public_key,
            _write_golden(tmp_path / "golden.jsonl", GOLDEN),
            layer,
            out_dir,
            sleep=interrupted,
            limit=2,
        )

    report = json.loads((out_dir / "2026-12-09-aviation-partial.json").read_text(encoding="utf-8"))
    assert report["meta"]["complete"] is False
    assert report["meta"]["items"] == 1
    assert report["meta"]["items_planned"] == 2
    assert report["meta"]["limit"] == 2
    assert report["meta"]["error"] == "KeyboardInterrupt"
    assert [item["id"] for item in report["items"]] == ["e1"]


def test_failure_before_any_item_finishes_writes_nothing(db, eval_tenant, tmp_path):
    """Guard: passes before and after the change."""
    _, public_key = eval_tenant()
    out_dir = tmp_path / "results"
    layer = _layer(db, answers=[_explode], judges=[])

    with pytest.raises(RuntimeError, match="boom"):
        _run(db, public_key, _write_golden(tmp_path / "golden.jsonl", GOLDEN[:2]), layer, out_dir)

    assert not out_dir.exists() or not any(out_dir.iterdir())


def test_a_failed_partial_write_does_not_hide_the_original_error(db, eval_tenant, tmp_path):
    """Guard: passes before and after the change."""
    _, public_key = eval_tenant()
    out_dir = tmp_path / "results"
    out_dir.write_text("not a directory", encoding="utf-8")
    layer = _layer(
        db,
        answers=[make_reply("en", E1_REPLY), _explode],
        judges=[verdict(True), verdict(True)],
    )

    with pytest.raises(RuntimeError, match="boom"):
        _run(db, public_key, _write_golden(tmp_path / "golden.jsonl", GOLDEN[:2]), layer, out_dir)


def _meta(**extra):
    return {
        "tenant": "aviation",
        "date": "2026-12-09",
        "answer_models": [],
        "embedding_model": "embed-model",
        "golden_version": "abc123def456",
        "items": 2,
        "limit": None,
        **extra,
    }


def test_render_markdown_marks_an_incomplete_run():
    summary = summarize([], 20)
    text = render_markdown(_meta(complete=False, items_planned=3, error="RuntimeError"), summary)
    lines = text.splitlines()
    assert lines[0] == "# Evaluation — aviation (2026-12-09) — incomplete"
    assert "- **Incomplete run:** 2 of 3 items finished; stopped by RuntimeError." in lines

    for meta in (_meta(complete=True), _meta()):
        complete_text = render_markdown(meta, summary)
        assert complete_text.splitlines()[0] == "# Evaluation — aviation (2026-12-09)"
        assert "incomplete" not in complete_text.lower()
