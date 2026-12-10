"""Implementer tests for T-028b partial evaluation results (real Postgres via `db`)."""

import io
import json
import logging
import uuid
from datetime import UTC, date, datetime

import psycopg
import pytest

from app import eval as eval_mod
from app.eval import EvalError, main, render_markdown, run_eval, summarize
from app.logs import JsonFormatter
from app.providers import ProviderLayer
from tests import test_eval_runner_db as runner
from tests.provider_fakes import StubTransport, chat_ok, respond
from tests.test_eval_db import GOLDEN, JUDGE_GEMINI, JUDGE_GROQ, TITLE, verdict
from tests.test_eval_runner_db import (
    FREE_GROQ,
    ScriptedEvalLayer,
    _eval_settings,
    _provider_settings,
    _settings,
    _write_golden,
)
from tests.test_messages_db import FREE_GEMINI, MODEL, RECORD_TEXT, SECRET, literal, make_reply, vec

TODAY = date(2026, 12, 9)
LEAK = "secret-SHOULD-NOT-LEAK"
E1_REPLY = ("Make an entry after the work.", "make an entry in the maintenance")
E2_REPLY = ("Keep them for 1 year.", "retain the records of maintenance for 1 year")

eval_tenant = runner.eval_tenant


def _run(
    db,
    public_key,
    golden_path,
    layer,
    out_dir,
    *,
    interval: float = 0,
    sleep=lambda _: None,
    limit: int | None = None,
):
    return run_eval(
        golden_path,
        tenant="aviation",
        public_key=public_key,
        titles={"ac-43-9d": TITLE},
        settings=_settings(db),
        providers=layer,
        eval_settings=_eval_settings(interval=interval),
        out_dir=out_dir,
        today=TODAY,
        sleep=sleep,
        limit=limit,
    )


def _layer(db, answers, judges=(), *, slots=None):
    return ScriptedEvalLayer(
        _provider_settings(db, slots=slots), vec(db.embed_dim, (0, 1.0)), answers, judges
    )


def test_judge_failure_excludes_unfinished_model_and_preserves_exception_object(
    db, eval_tenant, tmp_path
):
    tenant_id, public_key = eval_tenant()
    golden_path = _write_golden(tmp_path / "golden.jsonl", GOLDEN[:2])
    out_dir = tmp_path / "results"
    orig_exc = ValueError(f"judge boom {LEAK}")

    def fail_judge(_messages):
        raise orig_exc

    layer = _layer(
        db,
        slots=[FREE_GEMINI, FREE_GROQ],
        answers=[
            make_reply(
                "en",
                E1_REPLY,
                slot="free-gemini",
                model="gemini-3.5-flash-lite",
            ),
            make_reply(
                "en",
                E2_REPLY,
                slot="free-groq",
                model="openai/gpt-oss-120b",
            ),
        ],
        judges=[verdict(True), verdict(True), verdict(True), fail_judge],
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
        with pytest.raises(ValueError) as exc_info:
            _run(db, public_key, golden_path, layer, out_dir, interval=4)
    finally:
        root.removeHandler(handler)
        root.setLevel(previous_level)

    assert exc_info.value is orig_exc

    partial_json = out_dir / "2026-12-09-aviation-partial.json"
    partial_md = out_dir / "2026-12-09-aviation-partial.md"
    assert partial_json.is_file() and partial_md.is_file()
    assert not (out_dir / "2026-12-09-aviation.json").exists()

    report = json.loads(partial_json.read_text(encoding="utf-8"))
    meta = report["meta"]
    assert set(meta) == {
        "tenant",
        "date",
        "answer_models",
        "embedding_model",
        "golden_version",
        "items",
        "limit",
        "item_interval_seconds",
        "complete",
        "items_planned",
        "error",
    }
    assert meta["complete"] is False
    assert meta["items"] == 1
    assert meta["items_planned"] == 2
    assert meta["error"] == "ValueError"
    assert meta["item_interval_seconds"] == 4
    # Item 2 failed in the judge step, so its answer slot must not appear in answer_models.
    assert meta["answer_models"] == ["free-gemini (gemini-3.5-flash-lite)"]
    assert [item["id"] for item in report["items"]] == ["e1"]

    md_lines = partial_md.read_text(encoding="utf-8").splitlines()
    interval_idx = md_lines.index("- **Item interval:** 4 s")
    assert md_lines[interval_idx + 1] == (
        "- **Incomplete run:** 1 of 2 items finished; stopped by ValueError."
    )

    log_lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    warnings = [line for line in log_lines if line["level"] == "WARNING"]
    assert len(warnings) == 1
    assert warnings[0]["tenant_id"] == str(tenant_id)
    assert "2026-12-09-aviation-partial.json" in warnings[0]["message"]
    assert "1" in warnings[0]["message"] and "2" in warnings[0]["message"]
    for forbidden in (LEAK, GOLDEN[0]["question"], GOLDEN[1]["question"], E1_REPLY[0], E2_REPLY[0]):
        assert forbidden not in warnings[0]["message"]


def test_score_item_failure_keeps_earlier_items_and_propagates_original_error(
    db, eval_tenant, tmp_path, monkeypatch
):
    _, public_key = eval_tenant()
    golden_path = _write_golden(tmp_path / "golden.jsonl", GOLDEN[:2])
    out_dir = tmp_path / "results"
    orig_exc = LookupError(f"score boom {LEAK}")
    real_score_item = eval_mod.score_item
    calls = 0

    def failing_score_item(item, result, titles):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise orig_exc
        return real_score_item(item, result, titles)

    monkeypatch.setattr(eval_mod, "score_item", failing_score_item)
    layer = _layer(
        db,
        slots=[FREE_GEMINI, FREE_GROQ],
        answers=[
            make_reply("en", E1_REPLY, slot="free-gemini", model="gemini-3.5-flash-lite"),
            make_reply("en", E2_REPLY, slot="free-groq", model="openai/gpt-oss-120b"),
        ],
        judges=[verdict(True), verdict(True), verdict(True), verdict(True)],
    )

    with pytest.raises(LookupError) as exc_info:
        _run(db, public_key, golden_path, layer, out_dir)

    assert exc_info.value is orig_exc
    report = json.loads((out_dir / "2026-12-09-aviation-partial.json").read_text(encoding="utf-8"))
    assert report["meta"]["complete"] is False
    assert report["meta"]["items"] == 1
    assert report["meta"]["items_planned"] == 2
    assert report["meta"]["error"] == "LookupError"
    assert report["meta"]["answer_models"] == ["free-gemini (gemini-3.5-flash-lite)"]
    assert [item["id"] for item in report["items"]] == ["e1"]
    assert LEAK not in (out_dir / "2026-12-09-aviation-partial.json").read_text(encoding="utf-8")


def test_database_connection_drop_mid_run_writes_partial_file(
    db, eval_tenant, tmp_path, monkeypatch
):
    """Terminates the real Postgres backend between item 1 and item 2."""
    _, public_key = eval_tenant()
    golden_path = _write_golden(tmp_path / "golden.jsonl", GOLDEN[:2])
    out_dir = tmp_path / "results"
    real_connect = psycopg.connect
    eval_pids: list[int] = []

    def tracking_connect(*args, **kwargs):
        conn = real_connect(*args, **kwargs)
        eval_pids.append(conn.info.backend_pid)
        return conn

    def terminate_eval_backend(_seconds):
        assert len(eval_pids) == 1
        with real_connect(db.admin) as admin:
            terminated = admin.execute(
                "SELECT pg_terminate_backend(%s)", (eval_pids[0],)
            ).fetchone()[0]
        assert terminated is True

    monkeypatch.setattr(eval_mod.psycopg, "connect", tracking_connect)
    layer = _layer(
        db,
        answers=[make_reply("en", E1_REPLY), make_reply("en", E2_REPLY)],
        judges=[verdict(True), verdict(True)],
    )

    with pytest.raises(psycopg.OperationalError) as exc_info:
        _run(db, public_key, golden_path, layer, out_dir, sleep=terminate_eval_backend)

    partial_json = out_dir / "2026-12-09-aviation-partial.json"
    partial_md = out_dir / "2026-12-09-aviation-partial.md"
    assert partial_json.is_file() and partial_md.is_file()
    assert not (out_dir / "2026-12-09-aviation.json").exists()
    report = json.loads(partial_json.read_text(encoding="utf-8"))
    assert report["meta"]["complete"] is False
    assert report["meta"]["items"] == 1
    assert report["meta"]["items_planned"] == 2
    assert report["meta"]["error"] == type(exc_info.value).__name__
    assert [item["id"] for item in report["items"]] == ["e1"]


def test_database_connection_drop_on_exit_after_last_item_writes_partial_file(
    db, eval_tenant, tmp_path, monkeypatch
):
    """If the DB session drops during the final judge call, commit-on-exit fails cleanly."""
    _, public_key = eval_tenant()
    golden_path = _write_golden(tmp_path / "golden.jsonl", GOLDEN[:1])
    out_dir = tmp_path / "results"
    real_connect = psycopg.connect
    eval_pids: list[int] = []

    def tracking_connect(*args, **kwargs):
        conn = real_connect(*args, **kwargs)
        eval_pids.append(conn.info.backend_pid)
        return conn

    def judge_then_drop_db(_messages):
        assert len(eval_pids) == 1
        with real_connect(db.admin) as admin:
            terminated = admin.execute(
                "SELECT pg_terminate_backend(%s)", (eval_pids[0],)
            ).fetchone()[0]
        assert terminated is True
        return verdict(True)

    monkeypatch.setattr(eval_mod.psycopg, "connect", tracking_connect)
    layer = _layer(
        db,
        answers=[make_reply("en", E1_REPLY)],
        judges=[verdict(True), judge_then_drop_db],
    )

    with pytest.raises(psycopg.OperationalError) as exc_info:
        _run(db, public_key, golden_path, layer, out_dir)

    partial_json = out_dir / "2026-12-09-aviation-partial.json"
    assert partial_json.is_file()
    assert not (out_dir / "2026-12-09-aviation.json").exists()
    report = json.loads(partial_json.read_text(encoding="utf-8"))
    assert report["meta"]["complete"] is False
    assert report["meta"]["items"] == 1
    assert report["meta"]["items_planned"] == 1
    assert report["meta"]["error"] == type(exc_info.value).__name__
    assert [item["id"] for item in report["items"]] == ["e1"]


def test_later_partial_replaces_earlier_partial_and_complete_preserves_partial(
    db, eval_tenant, tmp_path
):
    _, public_key = eval_tenant()
    golden_path = _write_golden(tmp_path / "golden.jsonl", GOLDEN[:3])
    out_dir = tmp_path / "results"

    def explode(_messages):
        raise RuntimeError("boom")

    # First partial run finishes 1 of 3.
    layer1 = _layer(db, answers=[make_reply("en", E1_REPLY), explode], judges=[verdict(True)] * 2)
    with pytest.raises(RuntimeError, match="boom"):
        _run(db, public_key, golden_path, layer1, out_dir)

    partial_json = out_dir / "2026-12-09-aviation-partial.json"
    partial_md = out_dir / "2026-12-09-aviation-partial.md"
    first_partial = json.loads(partial_json.read_text(encoding="utf-8"))
    assert [item["id"] for item in first_partial["items"]] == ["e1"]
    assert first_partial["meta"]["items"] == 1

    # Second partial run on the same date replaces the earlier partial files with 2 of 3.
    layer2 = _layer(
        db,
        answers=[make_reply("en", E1_REPLY), make_reply("en", E2_REPLY), explode],
        judges=[verdict(True)] * 4,
    )
    with pytest.raises(RuntimeError, match="boom"):
        _run(db, public_key, golden_path, layer2, out_dir)

    second_partial_json_bytes = partial_json.read_bytes()
    second_partial_md_bytes = partial_md.read_bytes()
    second_partial = json.loads(second_partial_json_bytes.decode("utf-8"))
    assert [item["id"] for item in second_partial["items"]] == ["e1", "e2"]
    assert second_partial["meta"]["items"] == 2
    assert "2 of 3 items finished" in second_partial_md_bytes.decode("utf-8")

    # Later complete run writes complete files (without partial keys) and keeps partial files.
    layer3 = _layer(db, answers=[make_reply("en", E1_REPLY)], judges=[verdict(True)] * 2)
    json_path, md_path = _run(db, public_key, golden_path, layer3, out_dir, limit=1)

    complete = json.loads(json_path.read_text(encoding="utf-8"))
    assert complete["meta"]["complete"] is True
    assert "items_planned" not in complete["meta"]
    assert "error" not in complete["meta"]
    assert md_path.is_file()
    assert partial_json.read_bytes() == second_partial_json_bytes
    assert partial_md.read_bytes() == second_partial_md_bytes


@pytest.mark.parametrize("fail_on_call", [1, 2])
def test_partial_write_failure_logs_type_only_without_message_and_preserves_original_error(
    db, eval_tenant, tmp_path, monkeypatch, caplog, fail_on_call
):
    _, public_key = eval_tenant()
    golden_path = _write_golden(tmp_path / "golden.jsonl", GOLDEN[:2])
    out_dir = tmp_path / "results"
    orig_exc = RuntimeError(f"orig boom {LEAK}")
    write_secret = "write-secret-SHOULD-NOT-LEAK"
    real_write = eval_mod._write_bytes_atomic
    write_calls = 0

    def flaky_write(dest, content):
        nonlocal write_calls
        write_calls += 1
        if write_calls == fail_on_call:
            raise OSError(f"disk full {write_secret}")
        return real_write(dest, content)

    def explode(_messages):
        raise orig_exc

    monkeypatch.setattr(eval_mod, "_write_bytes_atomic", flaky_write)
    layer = _layer(db, answers=[make_reply("en", E1_REPLY), explode], judges=[verdict(True)] * 2)

    caplog.set_level(logging.WARNING, logger="app.eval")
    with pytest.raises(RuntimeError) as exc_info:
        _run(db, public_key, golden_path, layer, out_dir)

    assert exc_info.value is orig_exc
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "OSError" in warnings[0]
    assert write_secret not in warnings[0]
    assert LEAK not in warnings[0]
    assert "partial result written" not in warnings[0]


def test_pre_loop_errors_write_nothing(db, tmp_path):
    golden_path = _write_golden(tmp_path / "golden.jsonl", GOLDEN[:1])
    out_dir = tmp_path / "results"
    layer = _layer(db, answers=[])

    with pytest.raises(EvalError, match="Tenant not found"):
        _run(db, "pk_nonexistent_tenant", golden_path, layer, out_dir)
    assert not out_dir.exists()

    with pytest.raises(EvalError, match="Invalid tenant slug"):
        run_eval(
            golden_path,
            tenant="../evil",
            public_key="pk_nonexistent",
            titles={"ac-43-9d": TITLE},
            settings=_settings(db),
            providers=layer,
            eval_settings=_eval_settings(interval=0),
            out_dir=out_dir,
            today=TODAY,
        )
    assert not out_dir.exists()

    with pytest.raises(ValueError, match="limit"):
        _run(db, "pk_nonexistent_tenant", golden_path, layer, out_dir, limit=0)
    assert not out_dir.exists()

    with pytest.raises(EvalError, match="Golden file not found"):
        _run(db, "pk_nonexistent_tenant", tmp_path / "missing.jsonl", layer, out_dir)
    assert not out_dir.exists()


def test_cli_main_keeps_partial_result_on_mid_run_failure(
    db, tmp_path, monkeypatch, capsys, caplog
):
    tenant_id = uuid.uuid4()
    public_key = f"pk_cli_partial_{tenant_id.hex[:12]}"
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key) "
            "VALUES (%s, %s, 'CLI Partial', 'showcase', 'en', %s)",
            (tenant_id, f"clip-{tenant_id.hex[:12]}", public_key),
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
            f"    name: CLI Partial\n"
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

        answer_calls = 0
        api_secret = "secret-cli-key-99999"

        def handler(url, headers, body):
            nonlocal answer_calls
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
            answer_calls += 1
            if answer_calls == 2:
                raise RuntimeError(f"provider exploded {api_secret}")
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
            "GEMINI_FREE_API_KEY": api_secret,
            "GROQ_API_KEY": "groq-key",
            "GEMINI_PAID_API_KEY": "paid-key",
            "EMBED_API_KEY": "free-embed-key",
        }
        for key, value in env.items():
            monkeypatch.setenv(key, value)

        today_str = datetime.now(UTC).date().isoformat()
        caplog.set_level(logging.WARNING, logger="app.eval")
        exit_code = main(["run", "aviation"])
        assert exit_code == 1

        captured = capsys.readouterr()
        assert captured.err.strip().startswith("Evaluation failed: RuntimeError:")
        assert api_secret not in captured.err
        assert api_secret not in captured.out

        warnings = [
            record.getMessage()
            for record in caplog.records
            if record.name == "app.eval" and record.levelno == logging.WARNING
        ]
        assert len(warnings) == 1
        assert f"{today_str}-aviation-partial.json" in warnings[0]
        assert "1 of 2" in warnings[0]
        assert api_secret not in warnings[0]

        results_dir = tmp_path / "eval" / "results"
        partial_json = results_dir / f"{today_str}-aviation-partial.json"
        partial_md = results_dir / f"{today_str}-aviation-partial.md"
        assert partial_json.is_file() and partial_md.is_file()
        assert not (results_dir / f"{today_str}-aviation.json").exists()
        report = json.loads(partial_json.read_text(encoding="utf-8"))
        assert report["meta"]["complete"] is False
        assert report["meta"]["items"] == 1
        assert report["meta"]["items_planned"] == 2
        assert report["meta"]["error"] == "RuntimeError"
        assert api_secret not in partial_json.read_text(encoding="utf-8")
        assert api_secret not in partial_md.read_text(encoding="utf-8")
    finally:
        with psycopg.connect(db.admin) as connection:
            connection.execute("DELETE FROM usage_counter WHERE scope = 'paid_usd_micro'")
            connection.execute("DELETE FROM tenant WHERE id = %s", (tenant_id,))


def test_render_markdown_incomplete_line_placement_and_limit():
    summary = summarize([], 20)
    base = {
        "tenant": "clinic",
        "date": "2026-12-10",
        "answer_models": ["free-gemini (gemini-3.5-flash-lite)"],
        "embedding_model": "gemini-embedding-001",
        "golden_version": "0123456789ab",
        "items": 1,
        "limit": 2,
    }

    # With item_interval_seconds present, Incomplete run appears right after Item interval.
    with_interval = render_markdown(
        {
            **base,
            "item_interval_seconds": 4,
            "complete": False,
            "items_planned": 2,
            "error": "KeyboardInterrupt",
        },
        summary,
    ).splitlines()
    assert with_interval[0] == "# Evaluation — clinic (2026-12-10) — incomplete"
    items_idx = with_interval.index("- **Items:** 1 (limit 2)")
    assert with_interval[items_idx + 1] == "- **Item interval:** 4 s"
    assert with_interval[items_idx + 2] == (
        "- **Incomplete run:** 1 of 2 items finished; stopped by KeyboardInterrupt."
    )

    # Without item_interval_seconds (or when None), Incomplete run appears right after Items.
    for extra in ({}, {"item_interval_seconds": None}):
        no_interval = render_markdown(
            {
                **base,
                **extra,
                "complete": False,
                "items_planned": 2,
                "error": "RuntimeError",
            },
            summary,
        ).splitlines()
        items_idx = no_interval.index("- **Items:** 1 (limit 2)")
        assert no_interval[items_idx + 1] == (
            "- **Incomplete run:** 1 of 2 items finished; stopped by RuntimeError."
        )

    # complete=True and missing complete render identically.
    assert render_markdown({**base, "item_interval_seconds": 4, "complete": True}, summary) == (
        render_markdown({**base, "item_interval_seconds": 4}, summary)
    )
