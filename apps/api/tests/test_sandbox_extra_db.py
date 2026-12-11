"""Implementer DB integration tests for T-033 (real test Postgres via `db` fixture, fakes only).

Covers edge cases beyond `test_sandbox_db.py`: locale/TTL/FK races, oldest-first ordering,
NUL in `{key}`, superuser RLS-bypass tenant reads, Step 9 `FOR UPDATE` concurrency,
non-blocking event loop during slow parsing, mid-upload expiry, partial-write and commit
failure cleanup, and refusal log hygiene.
"""

import io
import json
import logging
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import main, sandbox
from app.config import Settings, get_settings
from app.logs import JsonFormatter
from app.tenancy import set_tenant
from app.visitors import issue_token

from . import sandbox_extra_readers
from .test_sandbox_db import (
    DEFAULT_LIMITS,
    LONG,
    SECRET,
    SHORT,
    Api,
    create_trial,
    documents_of,
    files_on_disk,
    multipart,
    page_chars,
    reason,
    tenant_of,
    upload,
    upload_chars_today,
)


@pytest.fixture
def api(db, tmp_path):
    state = Api(db, tmp_path)
    yield state
    state.close()


# --- POST /v1/sandboxes edge cases ----------------------------------------------------------


def test_create_sandbox_locale_ttl_and_strict_body(api, db):
    client = api.client(sbx_ttl_hours=48)
    visitor_id, auth = api.visitor()

    for bad in (
        {"accept_notice": True, "locale": "fr"},
        {"accept_notice": True, "locale": None},
        {"accept_notice": True, "extra_field": 1},
    ):
        reply = client.post("/v1/sandboxes", json=bad, headers=auth)
        assert reply.status_code == 422, (bad, reply.text)

    created = create_trial(client, auth, locale="pt")
    with psycopg.connect(db.admin) as connection:
        locale, expires_at = connection.execute(
            "SELECT default_locale, expires_at FROM tenant WHERE public_key = %s",
            (created["key"],),
        ).fetchone()
    assert locale == "pt"
    expected = datetime.now(UTC) + timedelta(hours=48)
    assert abs((expires_at - expected).total_seconds()) < 60
    parsed = datetime.fromisoformat(created["expires_at"])
    assert parsed.utcoffset() == timedelta(0)

    # Expired visitor token gets 401.
    expired_token = issue_token(visitor_id, SECRET, int(time.time()) - 25 * 3600)
    reply = client.post(
        "/v1/sandboxes",
        json={"accept_notice": True},
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert reply.status_code == 401


def test_create_sandbox_foreign_key_violation_returns_401(api):
    client = api.client()
    # Simulate visitor deleted between require_visitor and INSERT INTO tenant.
    missing_visitor = uuid.uuid4()
    main.app.dependency_overrides[main.require_visitor] = lambda: missing_visitor

    reply = client.post("/v1/sandboxes", json={"accept_notice": True})

    assert reply.status_code == 401
    assert reply.headers.get("www-authenticate") == "Bearer"


# --- GET /v1/sandboxes/{key}, ordering, NUL key, RLS-bypass --------------------------------


def test_status_empty_and_oldest_first_tie_break(api, db):
    client = api.client()
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]

    empty = client.get(f"/v1/sandboxes/{key}", headers=auth)
    assert empty.status_code == 200
    body = empty.json()
    assert body["files"] == []
    assert body["budget"] == {
        "files": {"used": 0, "max": DEFAULT_LIMITS["sbx_max_files"]},
        "pages": {"used": 0, "max": DEFAULT_LIMITS["sbx_max_pages_total"]},
        "chars": {"used": 0, "max": DEFAULT_LIMITS["sbx_max_chars_total"]},
    }
    assert datetime.fromisoformat(body["expires_at"]).utcoffset() == timedelta(0)

    first = upload(client, key, auth, api.pdf([SHORT]), filename="first.pdf").json()
    second = upload(client, key, auth, api.pdf([LONG]), filename="second.pdf").json()
    # Force identical created_at so ordering must deterministically tie-break by id.
    same_ts = datetime(2026, 12, 11, 10, 0, 0, tzinfo=UTC)
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "UPDATE document SET created_at = %s WHERE id = ANY(%s)",
            (same_ts, [uuid.UUID(first["id"]), uuid.UUID(second["id"])]),
        )

    listed = client.get(f"/v1/sandboxes/{key}", headers=auth).json()["files"]
    assert [item["id"] for item in listed] == sorted([first["id"], second["id"]])
    for item in listed:
        assert datetime.fromisoformat(item["created_at"]).utcoffset() == timedelta(0)


def test_nul_byte_in_key_gives_same_404_as_unknown_key(api):
    client = api.client()
    _, auth = api.visitor()
    data = api.pdf([SHORT])

    unknown_get = client.get("/v1/sandboxes/sbx_unknown_key_0000000000", headers=auth)
    nul_get = client.get("/v1/sandboxes/sbx_%00bad", headers=auth)
    unknown_post = upload(client, "sbx_unknown_key_0000000000", auth, data)
    nul_post = upload(client, "sbx_%00bad", auth, data)

    assert [r.status_code for r in (unknown_get, nul_get, unknown_post, nul_post)] == [404] * 4
    assert len({r.content for r in (unknown_get, nul_get, unknown_post, nul_post)}) == 1


def test_sandbox_reads_name_resolved_tenant_id_under_rls_bypass(api, db):
    """Superuser (`db.admin`) bypasses RLS; explicit WHERE clauses keep trials isolated."""
    bypass = Settings(
        database_url=db.admin,
        session_secret=SECRET,
        turnstile_secret="turnstile-test-secret",
        visitor_token_ttl_hours=24,
        data_dir=api.data_dir,
        **DEFAULT_LIMITS,
    )
    main.app.dependency_overrides[get_settings] = lambda: bypass
    main.app.dependency_overrides[main.get_providers] = lambda: api.fake
    client = TestClient(main.app)

    _, owner_a = api.visitor()
    _, owner_b = api.visitor()
    key_a = create_trial(client, owner_a)["key"]
    key_b = create_trial(client, owner_b)["key"]

    assert upload(client, key_a, owner_a, api.pdf([SHORT]), filename="a.pdf").status_code == 201
    assert upload(client, key_b, owner_b, api.pdf([LONG]), filename="b.pdf").status_code == 201

    status_a = client.get(f"/v1/sandboxes/{key_a}", headers=owner_a)
    status_b = client.get(f"/v1/sandboxes/{key_b}", headers=owner_b)
    assert status_a.status_code == 200
    assert status_b.status_code == 200
    assert [f["title"] for f in status_a.json()["files"]] == ["a.pdf"]
    assert [f["title"] for f in status_b.json()["files"]] == ["b.pdf"]
    assert client.get(f"/v1/sandboxes/{key_a}", headers=owner_b).status_code == 404
    assert upload(client, key_a, owner_b, api.pdf([SHORT])).status_code == 404


# --- Step 9 FOR UPDATE concurrency ----------------------------------------------------------


@pytest.mark.parametrize(
    ("limit_kind", "expected_reason", "expected_status"),
    [
        ("files", "too_many_files", 422),
        ("pages", "page_budget", 422),
        ("chars", "text_budget", 422),
    ],
)
def test_step_9_for_update_enforces_trial_budgets_under_concurrency(
    api, db, limit_kind, expected_reason, expected_status
):
    client = api.client()
    visitor_id, auth = api.visitor()
    key = create_trial(client, auth)["key"]
    tenant_id = tenant_of(db, key)
    pdf_bytes = api.pdf([SHORT, SHORT])
    barrier = threading.Barrier(2, timeout=5)
    results: list[tuple[str, int | str]] = []
    lock = threading.Lock()

    max_files = 1 if limit_kind == "files" else 5
    max_pages = 3 if limit_kind == "pages" else 100
    max_chars = 150 if limit_kind == "chars" else 300_000

    def worker(idx: int) -> None:
        barrier.wait()
        try:
            with psycopg.connect(db.app) as connection:
                set_tenant(connection, tenant_id)
                stored = sandbox.store_sandbox_document(
                    connection,
                    tenant_id=tenant_id,
                    visitor_id=visitor_id,
                    data_dir=api.data_dir,
                    data=pdf_bytes,
                    title=f"doc-{idx}.pdf",
                    page_count=2,
                    char_count=100,
                    max_files=max_files,
                    max_pages_total=max_pages,
                    max_chars_total=max_chars,
                    global_upload_chars_per_day=5_000_000,
                )
            outcome = ("ok", stored.id)
        except sandbox.SandboxRefusal as refusal:
            outcome = ("refusal", f"{refusal.status_code}:{refusal.reason}")
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
        assert not t.is_alive(), "concurrent worker hung"

    ok = [r for r in results if r[0] == "ok"]
    refusals = [r for r in results if r[0] == "refusal"]
    assert len(ok) == 1
    assert refusals == [("refusal", f"{expected_status}:{expected_reason}")]
    assert len(documents_of(db, key)) == 1
    assert len(files_on_disk(api.data_dir)) == 1


def test_step_10_global_daily_cap_enforced_under_concurrency_across_trials(api, db):
    client = api.client()
    visitor_a, auth_a = api.visitor()
    visitor_b, auth_b = api.visitor()
    key_a = create_trial(client, auth_a)["key"]
    key_b = create_trial(client, auth_b)["key"]
    tenant_a = tenant_of(db, key_a)
    tenant_b = tenant_of(db, key_b)
    before = upload_chars_today(db)
    pdf_bytes = api.pdf([SHORT])
    barrier = threading.Barrier(2, timeout=5)
    results: list[str] = []
    lock = threading.Lock()

    def worker(tenant_id: uuid.UUID, visitor_id: uuid.UUID) -> None:
        barrier.wait()
        try:
            with psycopg.connect(db.app) as connection:
                set_tenant(connection, tenant_id)
                sandbox.store_sandbox_document(
                    connection,
                    tenant_id=tenant_id,
                    visitor_id=visitor_id,
                    data_dir=api.data_dir,
                    data=pdf_bytes,
                    title="doc.pdf",
                    page_count=1,
                    char_count=100,
                    max_files=5,
                    max_pages_total=100,
                    max_chars_total=300_000,
                    global_upload_chars_per_day=before + 150,
                )
            tag = "ok"
        except sandbox.SandboxRefusal as refusal:
            tag = f"{refusal.status_code}:{refusal.reason}"
        with lock:
            results.append(tag)

    threads = [
        threading.Thread(target=worker, args=(tenant_a, visitor_a)),
        threading.Thread(target=worker, args=(tenant_b, visitor_b)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
        assert not t.is_alive(), "concurrent global-cap worker hung"

    assert sorted(results) == ["429:limit_reached", "ok"]
    assert upload_chars_today(db) == before + 100
    assert len(files_on_disk(api.data_dir)) == 1


# --- Non-blocking event loop during slow parse ----------------------------------------------


def test_event_loop_stays_responsive_and_second_upload_gets_busy_during_parse(
    api, tmp_path, monkeypatch
):
    marker = tmp_path / "lingering.pid"
    monkeypatch.setenv("CROSSCHECK_TEST_EXTRA_MARKER", str(marker))
    monkeypatch.setattr(sandbox, "PDF_READER", sandbox_extra_readers.lingering_reader)

    client = api.client(sbx_parse_timeout_seconds=10)
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]
    data = api.pdf([SHORT])

    first_reply: list[int] = []

    def run_first() -> None:
        reply = upload(client, key, auth, data, filename="first.pdf")
        first_reply.append(reply.status_code)

    t = threading.Thread(target=run_first)
    t.start()
    try:
        deadline = time.monotonic() + 8.0
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert marker.exists(), "lingering child reader did not start in time"

        # While the first upload parses in its child, /health and a 2nd upload answer at once.
        health_started = time.monotonic()
        health = client.get("/health")
        second = upload(client, key, auth, data, filename="second.pdf")
        elapsed = time.monotonic() - health_started

        assert health.status_code == 200
        assert second.status_code == 429
        assert reason(second) == "busy"
        assert elapsed < 1.5
    finally:
        t.join(timeout=15)
        assert not t.is_alive(), "first upload thread hung"

    assert first_reply == [201]


# --- Mid-upload expiry at Step 9 ------------------------------------------------------------


def test_trial_expiring_mid_parse_returns_404_at_step_9_without_side_effects(
    api, db, tmp_path, monkeypatch, caplog
):
    client = api.client()
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]
    before = upload_chars_today(db)
    data = api.pdf([SHORT])
    expected_chars = page_chars([SHORT], tmp_path)[0]
    unknown_404 = upload(client, "sbx_unknown_key_0000000000", auth, data)

    def expire_during_parse(*args, **kwargs):
        with psycopg.connect(db.admin) as connection:
            connection.execute(
                "UPDATE tenant SET expires_at = now() - interval '1 minute' WHERE public_key = %s",
                (key,),
            )
        return sandbox.PdfStats(page_count=1, char_count=expected_chars, has_text=True)

    monkeypatch.setattr(sandbox, "validate_pdf_bytes", expire_during_parse)
    with caplog.at_level(logging.INFO, logger="app.main"):
        reply = upload(client, key, auth, data, filename="late.pdf")

    assert reply.status_code == 404
    assert reply.content == unknown_404.content
    assert documents_of(db, key) == []
    assert files_on_disk(api.data_dir) == []
    assert upload_chars_today(db) == before
    assert [r for r in caplog.records if "sandbox upload refused" in r.getMessage()] == []


# --- Partial write & commit failure cleanup -------------------------------------------------


@contextmanager
def _capture_json_logs(logger_name: str = "app.main"):
    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    handler.setFormatter(JsonFormatter())
    target = logging.getLogger(logger_name)
    target.addHandler(handler)
    records: list[dict] = []
    try:
        yield records
    finally:
        target.removeHandler(handler)
        for line in buf.getvalue().splitlines():
            line = line.strip()
            if line.startswith("{"):
                records.append(json.loads(line))


def test_partial_write_oserror_removes_file_and_rolls_back_counter(api, db, monkeypatch):
    client = api.client()
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]
    tenant_id = tenant_of(db, key)
    before = upload_chars_today(db)
    real_open = Path.open

    class FailingWriter:
        def __init__(self, inner):
            self._inner = inner

        def __enter__(self):
            self._inner.__enter__()
            return self

        def write(self, data):
            self._inner.write(data[:10])
            raise OSError("simulated disk full")

        def __exit__(self, exc_type, exc, tb):
            return self._inner.__exit__(exc_type, exc, tb)

    def flaky_open(self, mode="r", *args, **kwargs):
        handle = real_open(self, mode, *args, **kwargs)
        if mode == "xb":
            return FailingWriter(handle)
        return handle

    monkeypatch.setattr(Path, "open", flaky_open)
    private_filename = "patient-cpf-999888777.pdf"
    with _capture_json_logs() as logs:
        reply = upload(client, key, auth, api.pdf([SHORT]), filename=private_filename)

    assert reply.status_code == 503
    assert reason(reply) == "storage_unavailable"
    assert files_on_disk(api.data_dir) == []
    assert documents_of(db, key) == []
    assert upload_chars_today(db) == before

    errors = [r for r in logs if r["level"] == "ERROR"]
    assert len(errors) == 1
    assert errors[0]["tenant_id"] == str(tenant_id)
    assert "storage_unavailable" in errors[0]["message"]
    assert "OSError" in errors[0]["message"]
    assert private_filename not in errors[0]["message"]
    assert str(api.data_dir) not in errors[0]["message"]


def test_commit_failure_unlinks_written_file_and_rolls_back_counter(api, db):
    client = api.client()
    visitor_id, auth = api.visitor()
    key = create_trial(client, auth)["key"]
    tenant_id = tenant_of(db, key)
    before = upload_chars_today(db)

    class CommitFailingConn:
        def __init__(self, inner):
            self._inner = inner

        def execute(self, *args, **kwargs):
            return self._inner.execute(*args, **kwargs)

        def commit(self):
            raise RuntimeError("commit lost connection")

        def rollback(self):
            return self._inner.rollback()

    with psycopg.connect(db.app) as real_conn:
        set_tenant(real_conn, tenant_id)
        with pytest.raises(RuntimeError, match="commit lost connection"):
            sandbox.store_sandbox_document(
                CommitFailingConn(real_conn),
                tenant_id=tenant_id,
                visitor_id=visitor_id,
                data_dir=api.data_dir,
                data=api.pdf([SHORT]),
                title="doc.pdf",
                page_count=1,
                char_count=20,
                max_files=5,
                max_pages_total=100,
                max_chars_total=300_000,
                global_upload_chars_per_day=5_000_000,
            )

    assert files_on_disk(api.data_dir) == []
    assert documents_of(db, key) == []
    assert upload_chars_today(db) == before


# --- Refusal logging hygiene & title storage ------------------------------------------------


def test_refusal_logs_include_reason_and_tenant_id_never_filename(api, db):
    client = api.client()
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]
    tenant_id = tenant_of(db, key)
    secret_name = "confidential-cpf-123456789.pdf"

    with _capture_json_logs() as logs:
        refused = upload(client, key, auth, b"not a pdf body", filename=secret_name)
        not_found = upload(
            client, "sbx_missing_00000000000000", auth, b"not a pdf", filename=secret_name
        )
        unauth = upload(client, key, {}, b"not a pdf", filename=secret_name)

    assert refused.status_code == 422
    assert reason(refused) == "not_pdf"
    assert not_found.status_code == 404
    assert unauth.status_code == 401

    refusal_records = [r for r in logs if "sandbox upload refused" in r.get("message", "")]
    assert len(refusal_records) == 1  # only the authorized refusal; nothing logged for 401/404
    assert refusal_records[0]["level"] == "INFO"
    assert refusal_records[0]["tenant_id"] == str(tenant_id)
    assert "not_pdf" in refusal_records[0]["message"]
    assert secret_name not in refusal_records[0]["message"]
    assert "not a pdf body" not in refusal_records[0]["message"]


def test_uploaded_titles_rfc5987_missing_filename_and_html_as_text(api):
    client = api.client()
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]
    pdf_bytes = api.pdf([SHORT])

    # Missing filename -> document.pdf
    body = (
        b"--bnd\r\n"
        b'Content-Disposition: form-data; name="file"\r\n\r\n' + pdf_bytes + b"\r\n--bnd--\r\n"
    )
    r1 = client.post(
        f"/v1/sandboxes/{key}/documents",
        content=body,
        headers={**auth, "Content-Type": "multipart/form-data; boundary=bnd"},
    )
    assert r1.status_code == 201, r1.text
    assert r1.json()["title"] == "document.pdf"

    # RFC 5987 Portuguese filename
    body_ext = (
        b"--bnd\r\n"
        b'Content-Disposition: form-data; name="file"; filename="plain.pdf"; '
        b"filename*=UTF-8''guia%20cl%C3%ADnica.pdf\r\n\r\n" + pdf_bytes + b"\r\n--bnd--\r\n"
    )
    r2 = client.post(
        f"/v1/sandboxes/{key}/documents",
        content=body_ext,
        headers={**auth, "Content-Type": "multipart/form-data; boundary=bnd"},
    )
    assert r2.status_code == 201, r2.text
    assert r2.json()["title"] == "guia clínica.pdf"

    # HTML metacharacters stored verbatim as plain text, directory prefix stripped
    body_html, ct_html = multipart("/tmp/<img onerror=alert(1)>.pdf", pdf_bytes)
    r3 = client.post(
        f"/v1/sandboxes/{key}/documents",
        content=body_html,
        headers={**auth, "Content-Type": ct_html},
    )
    assert r3.status_code == 201, r3.text
    assert r3.json()["title"] == "<img onerror=alert(1)>.pdf"
