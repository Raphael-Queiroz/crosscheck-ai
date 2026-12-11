"""Acceptance tests for T-033: the free-trial routes (R-SBX-01, R-SBX-02, R-SBX-03, R-SBX-06)
and the owner decisions of D-037 points 4 to 8.

Uses the real test Postgres (`db` fixture) and fake providers; no paid call. The TestClient is
used without `with`, so the API lifespan (and its ingestion worker) does not start.
"""

import hashlib
import math
import multiprocessing
import os
import re
import time
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from app import main
from app.config import Settings, get_settings
from app.pdf import extract_pages
from app.providers import EmbedResult, Generation
from app.visitors import issue_token

from . import sandbox_readers
from .pdf_fixtures import write_image_pdf, write_pdf
from .test_providers import settings as provider_settings
from .test_providers import slot

SECRET = "test-session-secret-sandbox"
MODEL = "embed-sandbox-test"
MIB = 1024 * 1024
SHORT = "Torque check."
LONG = "Inspect the safety wire on every castellated nut before each flight."
DEFAULT_LIMITS = {
    "sbx_max_files": 5,
    "sbx_max_file_mb": 10,
    "sbx_max_pages_per_file": 40,
    "sbx_max_pages_total": 100,
    "sbx_max_chars_per_page": 6000,
    "sbx_max_chars_total": 300000,
    "sbx_ttl_hours": 24,
    "sbx_parse_timeout_seconds": 20,
    "global_upload_chars_per_day": 5_000_000,
}


class CountingProviders:
    """Stands in for ProviderLayer and records every provider call."""

    def __init__(self, dim: int):
        self.settings = provider_settings([slot("a")], embed_model=MODEL, embed_dim=dim)
        self.dim = dim
        self.calls: list[str] = []

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls.append("embed_documents")
        return [[0.5] * self.dim for _ in texts]

    def embed_query(self, text: str) -> EmbedResult:
        self.calls.append("embed_query")
        return EmbedResult([0.5] * self.dim, "free", 0.0)

    def generate(self, messages, schema, slots=None) -> Generation:
        self.calls.append("generate")
        return Generation(outcome="error")


class Api:
    def __init__(self, db, tmp_path):
        self.db = db
        self.tmp = tmp_path
        self.data_dir = tmp_path / "data"
        self.data_dir.mkdir()
        self.fake = CountingProviders(db.embed_dim)
        self.visitors: list[uuid.UUID] = []
        self.tenants: list[uuid.UUID] = []

    def client(self, data_dir=None, **limits) -> TestClient:
        values = {**DEFAULT_LIMITS, **limits}
        settings = Settings(
            database_url=self.db.app,
            session_secret=SECRET,
            turnstile_secret="turnstile-test-secret",
            visitor_token_ttl_hours=24,
            data_dir=data_dir or self.data_dir,
            **values,
        )
        main.app.dependency_overrides[get_settings] = lambda: settings
        main.app.dependency_overrides[main.get_providers] = lambda: self.fake
        return TestClient(main.app)

    def visitor(self) -> tuple[uuid.UUID, dict[str, str]]:
        with psycopg.connect(self.db.admin) as connection:
            visitor_id = connection.execute(
                "INSERT INTO visitor (ip_hash) VALUES ('hash') RETURNING id"
            ).fetchone()[0]
        self.visitors.append(visitor_id)
        token = issue_token(visitor_id, SECRET, int(time.time()))
        return visitor_id, {"Authorization": f"Bearer {token}"}

    def pdf(self, pages: list[str]) -> bytes:
        return write_pdf(self.tmp / f"{uuid.uuid4().hex}.pdf", pages).read_bytes()

    def close(self) -> None:
        main.app.dependency_overrides.clear()
        with psycopg.connect(self.db.admin) as connection:
            connection.execute(
                "DELETE FROM tenant WHERE owner_visitor_id = ANY(%s) OR id = ANY(%s)",
                (self.visitors, self.tenants),
            )
            connection.execute("DELETE FROM visitor WHERE id = ANY(%s)", (self.visitors,))


@pytest.fixture
def api(db, tmp_path):
    state = Api(db, tmp_path)
    yield state
    state.close()


def page_chars(path_pages: list[str], tmp_path) -> list[int]:
    """Character count of each page, as the worker reads it (app/pdf.py)."""
    path = write_pdf(tmp_path / f"count-{uuid.uuid4().hex}.pdf", path_pages)
    return [len(text) for text in extract_pages(path)]


def create_trial(client: TestClient, auth: dict, **body) -> dict:
    reply = client.post("/v1/sandboxes", json={"accept_notice": True, **body}, headers=auth)
    assert reply.status_code == 201, reply.text
    return reply.json()


def multipart(filename: str, data: bytes) -> tuple[bytes, str]:
    boundary = f"crosscheck-{uuid.uuid4().hex}"
    head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        "Content-Type: application/pdf\r\n\r\n"
    ).encode()
    return head + data + f"\r\n--{boundary}--\r\n".encode(), (
        f"multipart/form-data; boundary={boundary}"
    )


def upload(client, key, auth, data: bytes, filename="file.pdf", stream=False):
    body, content_type = multipart(filename, data)
    content = iter([body[i : i + 65536] for i in range(0, len(body), 65536)]) if stream else body
    return client.post(
        f"/v1/sandboxes/{key}/documents",
        content=content,
        headers={**auth, "Content-Type": content_type},
    )


def reason(reply) -> str:
    return reply.json()["reason"]


def tenant_of(db, key: str) -> uuid.UUID:
    with psycopg.connect(db.admin) as connection:
        return connection.execute("SELECT id FROM tenant WHERE public_key = %s", (key,)).fetchone()[
            0
        ]


def documents_of(db, key: str) -> list[tuple]:
    with psycopg.connect(db.admin) as connection:
        return connection.execute(
            "SELECT document.id, document.status FROM document "
            "JOIN tenant ON tenant.id = document.tenant_id "
            "WHERE tenant.public_key = %s ORDER BY document.created_at",
            (key,),
        ).fetchall()


def upload_chars_today(db) -> int:
    day = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    with psycopg.connect(db.admin) as connection:
        row = connection.execute(
            "SELECT count FROM usage_counter "
            "WHERE scope = 'upload_chars' AND key = 'day' AND window_start = %s",
            (day,),
        ).fetchone()
    return row[0] if row else 0


def files_on_disk(data_dir) -> list:
    return [path for path in data_dir.rglob("*") if path.is_file()]


# --- Creating a trial (R-SBX-01, D-037 point 8) --------------------------------------------


def test_a_trial_needs_the_notice_accepted(api, db):
    client = api.client()
    visitor_id, auth = api.visitor()

    for body in (
        {},
        {"accept_notice": False},
        {"accept_notice": None},
        {"accept_notice": "true"},
        {"accept_notice": 1},
    ):
        reply = client.post("/v1/sandboxes", json=body, headers=auth)
        assert reply.status_code == 422, (body, reply.text)

    with psycopg.connect(db.admin) as connection:
        count = connection.execute(
            "SELECT count(*) FROM tenant WHERE owner_visitor_id = %s", (visitor_id,)
        ).fetchone()[0]
    assert count == 0

    created = create_trial(client, auth)
    with psycopg.connect(db.admin) as connection:
        rows = connection.execute(
            "SELECT kind, public_key, expires_at, default_locale FROM tenant "
            "WHERE owner_visitor_id = %s",
            (visitor_id,),
        ).fetchall()
    assert len(rows) == 1
    kind, public_key, expires_at, locale = rows[0]
    assert kind == "sandbox"
    assert public_key == created["key"]
    assert locale == "en"
    expected = datetime.now(UTC) + timedelta(hours=DEFAULT_LIMITS["sbx_ttl_hours"])
    assert abs((expires_at - expected).total_seconds()) < 60
    assert abs((datetime.fromisoformat(created["expires_at"]) - expires_at).total_seconds()) < 1


def test_creating_a_trial_needs_a_visitor_token(api):
    client = api.client()
    assert client.post("/v1/sandboxes", json={"accept_notice": True}).status_code == 401
    forged = {"Authorization": f"Bearer {issue_token(uuid.uuid4(), 'wrong-secret', 0)}"}
    assert (
        client.post("/v1/sandboxes", json={"accept_notice": True}, headers=forged).status_code
        == 401
    )


def test_trial_keys_are_random_and_not_the_tenant_id(api, db):
    client = api.client()
    _, auth = api.visitor()
    keys = [create_trial(client, auth)["key"] for _ in range(2)]
    assert keys[0] != keys[1]
    for key in keys:
        assert re.fullmatch(r"sbx_[A-Za-z0-9_-]{22,}", key), key
        tenant_id = tenant_of(db, key)
        assert tenant_id.hex not in key and str(tenant_id) not in key


# --- Accepted upload -----------------------------------------------------------------------


def test_an_accepted_pdf_is_stored_pending_in_the_trial_folder(api, db, tmp_path):
    client = api.client()
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]
    pages = [SHORT, LONG]
    data = api.pdf(pages)
    chars = sum(page_chars(pages, tmp_path))
    before = upload_chars_today(db)

    reply = upload(client, key, auth, data, filename="Manual.pdf")

    assert reply.status_code == 201, reply.text
    body = reply.json()
    assert body["status"] == "pending"
    assert body["title"] == "Manual.pdf"
    assert body["page_count"] == 2
    assert body["char_count"] == chars
    tenant_id = tenant_of(db, key)
    with psycopg.connect(db.admin) as connection:
        row = connection.execute(
            "SELECT tenant_id, status, sha256, file_path, page_count, char_count, title "
            "FROM document WHERE id = %s",
            (uuid.UUID(body["id"]),),
        ).fetchone()
    assert row[0] == tenant_id
    assert row[1] == "pending"
    assert row[2] == hashlib.sha256(data).hexdigest()
    stored = api.data_dir / row[3]
    assert stored.parent == api.data_dir / str(tenant_id)
    assert stored.read_bytes() == data
    assert (row[4], row[5], row[6]) == (2, chars, "Manual.pdf")
    assert upload_chars_today(db) == before + chars
    assert api.fake.calls == []

    status = client.get(f"/v1/sandboxes/{key}", headers=auth)
    assert status.status_code == 200, status.text
    state = status.json()
    assert state["key"] == key
    assert len(state["files"]) == 1
    listed = state["files"][0]
    assert listed["id"] == body["id"]
    assert listed["title"] == "Manual.pdf"
    assert listed["status"] == "pending"
    assert listed["failure_reason"] is None
    assert (listed["page_count"], listed["char_count"]) == (2, chars)
    assert state["budget"] == {
        "files": {"used": 1, "max": DEFAULT_LIMITS["sbx_max_files"]},
        "pages": {"used": 2, "max": DEFAULT_LIMITS["sbx_max_pages_total"]},
        "chars": {"used": chars, "max": DEFAULT_LIMITS["sbx_max_chars_total"]},
    }


# --- One test per limit (R-SBX-02) -------------------------------------------------------


def test_limit_sbx_max_files(api, db):
    client = api.client(sbx_max_files=2)
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]
    for _ in range(2):
        assert upload(client, key, auth, api.pdf([SHORT])).status_code == 201

    reply = upload(client, key, auth, api.pdf([SHORT]))

    assert reply.status_code == 422
    assert reason(reply) == "too_many_files"
    assert len(documents_of(db, key)) == 2


@pytest.mark.parametrize("stream", [False, True], ids=["declared", "streamed"])
def test_limit_sbx_max_file_mb(api, db, stream):
    client = api.client(sbx_max_file_mb=1)
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]
    before = upload_chars_today(db)
    oversized = api.pdf([SHORT]) + b"%" + b"x" * MIB

    reply = upload(client, key, auth, oversized, stream=stream)

    assert reply.status_code == 413, reply.text
    assert reason(reply) == "file_too_large"
    assert documents_of(db, key) == []
    assert files_on_disk(api.data_dir) == []
    assert upload_chars_today(db) == before
    assert api.fake.calls == []  # R-SBX-03: no AI call
    assert upload(client, key, auth, api.pdf([SHORT]), stream=stream).status_code == 201


def test_limit_sbx_max_pages_per_file(api, db):
    client = api.client(sbx_max_pages_per_file=2)
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]

    reply = upload(client, key, auth, api.pdf([SHORT, SHORT, SHORT]))

    assert reply.status_code == 422
    assert reason(reply) == "too_many_pages"
    assert documents_of(db, key) == []
    assert upload(client, key, auth, api.pdf([SHORT, SHORT])).status_code == 201


def test_limit_sbx_max_pages_total(api, db):
    client = api.client(sbx_max_pages_total=3)
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]
    assert upload(client, key, auth, api.pdf([SHORT, SHORT])).status_code == 201

    reply = upload(client, key, auth, api.pdf([SHORT, SHORT]))

    assert reply.status_code == 422
    assert reason(reply) == "page_budget"
    assert len(documents_of(db, key)) == 1
    assert upload(client, key, auth, api.pdf([SHORT])).status_code == 201


def test_limit_sbx_max_chars_per_page(api, db, tmp_path):
    long_chars = page_chars([LONG], tmp_path)[0]
    client = api.client(sbx_max_chars_per_page=long_chars - 1)
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]

    reply = upload(client, key, auth, api.pdf([SHORT, LONG]))

    assert reply.status_code == 422
    assert reason(reply) == "page_too_long"
    assert documents_of(db, key) == []  # D-037 point 5: rejected, not cut
    assert files_on_disk(api.data_dir) == []


def test_limit_sbx_max_chars_total(api, db, tmp_path):
    short_chars = page_chars([SHORT], tmp_path)[0]
    client = api.client(sbx_max_chars_total=2 * short_chars - 1)
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]
    assert upload(client, key, auth, api.pdf([SHORT])).status_code == 201

    reply = upload(client, key, auth, api.pdf([SHORT]))

    assert reply.status_code == 422
    assert reason(reply) == "text_budget"
    assert len(documents_of(db, key)) == 1


def test_limit_global_upload_chars_per_day(api, db, tmp_path):
    chars = page_chars([SHORT], tmp_path)[0]
    _, auth = api.visitor()
    key = create_trial(api.client(), auth)["key"]
    before = upload_chars_today(db)
    client = api.client(global_upload_chars_per_day=before + chars - 1)

    reply = upload(client, key, auth, api.pdf([SHORT]))

    assert reply.status_code == 429
    assert reason(reply) == "limit_reached"
    assert documents_of(db, key) == []
    assert files_on_disk(api.data_dir) == []
    assert upload_chars_today(db) == before


# --- Order of the validation chain (R-SBX-03) ---------------------------------------------


def test_validation_stops_at_the_first_failure_in_order(api, db, tmp_path):
    short_chars = page_chars([SHORT], tmp_path)[0]
    long_chars = page_chars([LONG], tmp_path)[0]
    assert short_chars < long_chars - 1
    client = api.client(
        sbx_max_file_mb=1,
        sbx_max_pages_per_file=2,
        sbx_max_pages_total=3,
        sbx_max_chars_per_page=long_chars - 1,
        sbx_max_chars_total=3 * short_chars - 1,
    )
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]
    # Two pages and 2 * short_chars used; one page and short_chars - 1 characters left.
    assert upload(client, key, auth, api.pdf([SHORT, SHORT])).status_code == 201
    image_pdf = write_image_pdf(tmp_path / "scan.pdf", 1).read_bytes()

    cases = [
        # (file, the first check it fails); comments name the later checks it also fails
        (b"not a pdf " * MIB, "file_too_large"),  # also not a PDF
        (b"Plain text, not a PDF at all.", "not_pdf"),
        (api.pdf([LONG, LONG, LONG]), "too_many_pages"),  # also over page budget, pages too long
        (api.pdf([LONG, LONG]), "page_budget"),  # also pages too long, text budget
        (api.pdf([LONG]), "page_too_long"),  # also over the text budget
        (image_pdf, "no_text"),
        (api.pdf([SHORT]), "text_budget"),
    ]
    for data, expected in cases:
        reply = upload(client, key, auth, data)
        assert reply.status_code in (413, 422), (expected, reply.status_code, reply.text)
        assert reason(reply) == expected

    assert len(documents_of(db, key)) == 1
    assert api.fake.calls == []  # R-SBX-03: no AI call before all checks pass


# --- Budgets count accepted files only (D-037 point 7) ------------------------------------


def test_rejected_files_do_not_count_and_failed_files_do(api, db, tmp_path):
    client = api.client(sbx_max_files=2)
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]
    assert reason(upload(client, key, auth, b"Plain text, not a PDF.")) == "not_pdf"
    state = client.get(f"/v1/sandboxes/{key}", headers=auth).json()
    assert state["files"] == []
    assert state["budget"]["files"]["used"] == 0
    assert state["budget"]["pages"]["used"] == 0
    assert state["budget"]["chars"]["used"] == 0

    pages = [SHORT, LONG]
    first = upload(client, key, auth, api.pdf(pages))
    assert first.status_code == 201
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "UPDATE document SET status = 'failed', failure_reason = 'embedding_failed' "
            "WHERE id = %s",
            (uuid.UUID(first.json()["id"]),),
        )

    state = client.get(f"/v1/sandboxes/{key}", headers=auth).json()
    assert [(f["status"], f["failure_reason"]) for f in state["files"]] == [
        ("failed", "embedding_failed")
    ]
    assert state["budget"]["files"]["used"] == 1
    assert state["budget"]["pages"]["used"] == 2
    assert state["budget"]["chars"]["used"] == sum(page_chars(pages, tmp_path))
    assert upload(client, key, auth, api.pdf([SHORT])).status_code == 201
    assert reason(upload(client, key, auth, api.pdf([SHORT]))) == "too_many_files"


# --- Who may use a trial (D-037 point 8) --------------------------------------------------


def test_only_the_creator_uploads_and_reads_status(api, db):
    client = api.client()
    _, owner = api.visitor()
    _, other = api.visitor()
    key = create_trial(client, owner)["key"]
    showcase_id = uuid.uuid4()
    showcase_key = f"pk_{showcase_id.hex}"
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key) "
            "VALUES (%s, %s, 'Showcase', 'showcase', 'en', %s)",
            (showcase_id, f"s-{showcase_id.hex[:12]}", showcase_key),
        )
    api.tenants.append(showcase_id)
    expired_key = create_trial(client, owner)["key"]
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "UPDATE tenant SET expires_at = now() - interval '1 minute' WHERE public_key = %s",
            (expired_key,),
        )
    data = api.pdf([SHORT])

    refusals = [
        client.get(f"/v1/sandboxes/{key}", headers=other),
        upload(client, key, other, data),
        client.get("/v1/sandboxes/sbx_unknown_key_0000000000", headers=owner),
        upload(client, "sbx_unknown_key_0000000000", owner, data),
        client.get(f"/v1/sandboxes/{showcase_key}", headers=owner),
        upload(client, showcase_key, owner, data),
        client.get(f"/v1/sandboxes/{expired_key}", headers=owner),
        upload(client, expired_key, owner, data),
    ]

    assert [reply.status_code for reply in refusals] == [404] * len(refusals)
    assert len({reply.content for reply in refusals}) == 1
    assert documents_of(db, key) == []
    assert documents_of(db, showcase_key) == []
    assert documents_of(db, expired_key) == []
    assert client.get(f"/v1/sandboxes/{key}").status_code == 401
    assert upload(client, key, {}, data).status_code == 401
    assert client.get(f"/v1/sandboxes/{key}", headers=owner).status_code == 200


def test_questions_to_a_trial_stay_open_to_any_visitor(api):
    client = api.client()
    _, owner = api.visitor()
    _, other = api.visitor()
    key = create_trial(client, owner)["key"]

    reply = client.post(
        f"/v1/assistants/{key}/messages", json={"question": "What is inside?"}, headers=other
    )

    assert reply.status_code == 200, reply.text


# --- Contained reading (R-SBX-06, D-037 point 6) -----------------------------------------


def test_an_upload_while_a_pdf_is_read_gets_busy(api, db):
    from app import sandbox

    client = api.client(sbx_parse_timeout_seconds=7)
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]
    data = api.pdf([SHORT])
    before = upload_chars_today(db)

    assert sandbox.PDF_LOCK.acquire(blocking=False)
    try:
        reply = upload(client, key, auth, data)
    finally:
        sandbox.PDF_LOCK.release()

    assert reply.status_code == 429
    assert reason(reply) == "busy"
    assert reply.headers["Retry-After"] == str(math.ceil(7))
    assert documents_of(db, key) == []
    assert upload_chars_today(db) == before
    state = client.get(f"/v1/sandboxes/{key}", headers=auth).json()
    assert state["budget"]["files"]["used"] == 0
    assert upload(client, key, auth, data).status_code == 201


def test_a_pdf_that_reads_too_long_is_stopped(api, db, tmp_path, monkeypatch):
    from app import sandbox

    timeout = 3
    pid_file = tmp_path / "reader.pid"
    monkeypatch.setenv(sandbox_readers.PID_FILE_ENV, str(pid_file))
    monkeypatch.setattr(sandbox, "PDF_READER", sandbox_readers.slow_reader)
    client = api.client(sbx_parse_timeout_seconds=timeout)
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]
    data = api.pdf([SHORT])

    started = time.monotonic()
    reply = upload(client, key, auth, data)
    elapsed = time.monotonic() - started

    assert reply.status_code == 422, reply.text
    assert reason(reply) == "parse_timeout"
    assert timeout - 0.1 <= elapsed < timeout + 15
    assert pid_file.exists(), "the slow reader never ran"
    assert int(pid_file.read_text()) != os.getpid()  # read in a child process
    assert multiprocessing.active_children() == []  # and that child was ended
    assert not sandbox.PDF_LOCK.locked()
    assert documents_of(db, key) == []
    assert api.fake.calls == []

    monkeypatch.undo()
    client = api.client()
    assert upload(client, key, auth, data).status_code == 201


# --- Storage -------------------------------------------------------------------------------


def test_an_unwritable_data_folder_stores_nothing(api, db, tmp_path):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("a file where the data folder should be")
    _, auth = api.visitor()
    key = create_trial(api.client(), auth)["key"]
    before = upload_chars_today(db)
    client = api.client(data_dir=blocker)

    reply = upload(client, key, auth, api.pdf([SHORT]))

    assert reply.status_code == 503
    assert reason(reply) == "storage_unavailable"
    assert documents_of(db, key) == []
    assert upload_chars_today(db) == before


def test_uploads_write_no_temporary_file(api, db, monkeypatch):
    import tempfile

    import starlette.formparsers

    def refuse(*args, **kwargs):
        raise AssertionError("the upload was spooled to a temporary file")

    monkeypatch.setattr(tempfile, "SpooledTemporaryFile", refuse)
    monkeypatch.setattr(starlette.formparsers, "SpooledTemporaryFile", refuse)
    client = api.client(sbx_max_file_mb=1)
    _, auth = api.visitor()
    key = create_trial(client, auth)["key"]

    too_big = upload(client, key, auth, api.pdf([SHORT]) + b"%" + b"x" * MIB)
    accepted = upload(client, key, auth, api.pdf([SHORT]))

    assert too_big.status_code == 413
    assert accepted.status_code == 201, accepted.text


# --- Roles (R-TEN-05) ----------------------------------------------------------------------


def test_sandbox_routes_never_use_the_maintenance_role(api, monkeypatch):
    client = api.client()
    _, auth = api.visitor()
    users: list[str | None] = []
    real_connect = psycopg.connect

    def spy(conninfo="", *args, **kwargs):
        users.append(kwargs.get("user") or conninfo_to_dict(conninfo).get("user"))
        return real_connect(conninfo, *args, **kwargs)

    monkeypatch.setattr(psycopg, "connect", spy)
    key = create_trial(client, auth)["key"]
    assert upload(client, key, auth, api.pdf([SHORT])).status_code == 201
    assert client.get(f"/v1/sandboxes/{key}", headers=auth).status_code == 200

    assert users and "maintenance" not in users
