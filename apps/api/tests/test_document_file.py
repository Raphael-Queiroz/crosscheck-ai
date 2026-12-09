"""Acceptance tests for T-026a: GET /v1/documents/{id}/file behind a signed link (D-026)."""

import json
import logging
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from pydantic import ValidationError

from app import main
from app.config import Settings, get_settings
from app.files import sign_file_token
from app.providers import ProviderSettings
from app.visitors import issue_token
from tests.test_messages import FREE_GEMINI, MODEL, SECRET, FakeLayer, answer_citing, literal, vec

COMPOSE = Path(__file__).parents[3] / "docker-compose.yml"
TTL_HOURS = 24

RECORD_TEXT = (
    "Each person who maintains, performs preventive maintenance, rebuilds, or alters an "
    "aircraft shall make an entry in the maintenance record of that equipment containing a "
    "description of work performed, the date of completion, and the name of the person "
    "performing the work."
)
RECORD_ANSWER = (
    "The entry must describe the work, give the completion date and name who did it.",
    "description of work performed, the date of completion",
)
TRIAL_TEXT = (
    "Nossa garantia cobre defeitos de fabricação por doze meses a partir da data da compra, "
    "mediante apresentação da nota fiscal."
)
QUESTION_EN = "What must a mechanic write in the maintenance record after working on an aircraft?"
QUESTION_PT = "Por quanto tempo vale a garantia contra defeitos de fabricação?"


def pdf_bytes(label: str) -> bytes:
    """A distinct file per document, large enough for a range request."""
    return b"%PDF-1.4\n%" + label.encode() + b"\n" + bytes(range(256)) * 40 + b"\n%%EOF\n"


def now() -> int:
    return int(time.time())


# --- World -----------------------------------------------------------------------------------


@pytest.fixture
def world(db, tmp_path):
    data_dir = tmp_path / "data"
    made = {"tenants": [], "visitors": []}

    def tenant(kind, locale, expires_at=None):
        tenant_id = uuid.uuid4()
        with psycopg.connect(db.admin) as connection:
            connection.execute(
                "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, expires_at) "
                "VALUES (%s, %s, 'Test', %s, %s, %s, %s)",
                (
                    tenant_id,
                    f"t-{tenant_id.hex[:12]}",
                    kind,
                    locale,
                    f"pk_{tenant_id.hex}",
                    expires_at,
                ),
            )
        made["tenants"].append(tenant_id)
        return tenant_id

    def document(tenant_id, title, text=None, status="ready", file_path=None, write=True):
        document_id = uuid.uuid4()
        relative = file_path or f"{tenant_id}/{document_id}.pdf"
        if write:
            target = data_dir / str(tenant_id) / f"{document_id}.pdf"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(pdf_bytes(str(document_id)))
        with psycopg.connect(db.admin) as connection:
            connection.execute(
                "INSERT INTO document (id, tenant_id, title, source_type, revision, sha256, "
                "status, file_path) VALUES (%s, %s, %s, 'pdf', 'A', 'x', %s, %s)",
                (document_id, tenant_id, title, status, relative),
            )
            if text is not None:
                connection.execute(
                    "INSERT INTO chunk (tenant_id, document_id, page, ordinal, text, embedding, "
                    "embedding_model) VALUES (%s, %s, 4, 0, %s, %s::vector, %s)",
                    (tenant_id, document_id, text, literal(vec(db.embed_dim, (0, 1.0))), MODEL),
                )
        return document_id

    def visitor():
        with psycopg.connect(db.admin) as connection:
            visitor_id = connection.execute(
                "INSERT INTO visitor (ip_hash) VALUES ('hash') RETURNING id"
            ).fetchone()[0]
        made["visitors"].append(visitor_id)
        return issue_token(visitor_id, SECRET, now())

    later = datetime.now(UTC) + timedelta(hours=2)
    showcase = tenant("showcase", "en")
    sandbox_x = tenant("sandbox", "pt", expires_at=later)
    sandbox_y = tenant("sandbox", "pt", expires_at=later)
    expired = tenant("sandbox", "pt", expires_at=datetime.now(UTC) - timedelta(minutes=1))

    w = {
        "data_dir": data_dir,
        "showcase": showcase,
        "sandbox_x": sandbox_x,
        "sandbox_y": sandbox_y,
        "expired": expired,
        "handbook": document(showcase, "AC 43-9D", text=RECORD_TEXT),
        "x_doc": document(sandbox_x, "Manual do forno", text="O forno aquece em dez minutos."),
        "y_doc": document(sandbox_y, "Termo de garantia", text=TRIAL_TEXT),
        "expired_doc": document(expired, "Old trial"),
        "token": visitor(),
        "document": document,
    }
    yield w
    with psycopg.connect(db.admin) as connection:
        connection.execute("DELETE FROM tenant WHERE id = ANY(%s)", (made["tenants"],))
        connection.execute("DELETE FROM visitor WHERE id = ANY(%s)", (made["visitors"],))


@pytest.fixture
def api(db, world):
    """api(replies=...) -> (client, layer), with DATA_DIR in the test's temporary folder."""
    provider_settings = ProviderSettings(
        llm_slots=[FREE_GEMINI],
        llm_pin_slot=None,
        llm_slot_cooldown_seconds=60,
        llm_request_timeout_seconds=10,
        embed_base_url="https://embed.example/v1",
        embed_model=MODEL,
        embed_dim=db.embed_dim,
        embed_paid_price_in=0.15,
    )

    def make(replies=()):
        layer = FakeLayer(provider_settings, vec(db.embed_dim, (0, 1.0)), replies)
        settings = Settings(
            database_url=db.app,
            session_secret=SECRET,
            turnstile_secret="1x0000000000000000000000000000000AA",
            visitor_token_ttl_hours=TTL_HOURS,
            retrieval_top_k=8,
            retrieval_candidates=30,
            retrieval_rrf_k=60,
            question_max_chars=500,
            retrieval_min_similarity=None,
            data_dir=world["data_dir"],
        )
        main.app.dependency_overrides[get_settings] = lambda: settings
        main.app.dependency_overrides[main.get_providers] = lambda: layer
        return TestClient(main.app), layer

    yield make
    main.app.dependency_overrides.clear()


def link(tenant_id, document_id, expires_at=None):
    expires_at = now() + 3600 if expires_at is None else expires_at
    token = sign_file_token(tenant_id, document_id, SECRET, expires_at)
    return f"/v1/documents/{document_id}/file?t={token}", token


def ask(client, tenant_id, token, question):
    return client.post(
        f"/v1/assistants/pk_{tenant_id.hex}/messages",
        json={"question": question},
        headers={"Authorization": f"Bearer {token}"},
    )


def file_of(world, document_id, tenant_id):
    return (world["data_dir"] / str(tenant_id) / f"{document_id}.pdf").read_bytes()


# --- R-ANS-07 and D-026 points 3 and 4 -------------------------------------------------------


def test_a_source_link_from_an_answer_opens_the_pdf_without_any_header(api, world):
    client, _ = api(replies=[answer_citing("en", RECORD_ANSWER)])
    body = ask(client, world["showcase"], world["token"], QUESTION_EN).json()
    url = body["sources"][0]["url"]
    path, fragment = url.split("#")

    assert path.startswith(f"/v1/documents/{world['handbook']}/file?t=")
    assert fragment == "page=4"

    response = TestClient(main.app).get(path)  # a new tab: no Authorization header

    assert response.status_code == 200
    assert response.content == file_of(world, world["handbook"], world["showcase"])
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"].startswith("inline")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["cache-control"] == "private, no-store"


def test_related_links_of_a_refusal_are_signed_too(api, world):
    invented = ("Records must be kept for ten years.", "for 10 years after the work")
    client, _ = api(replies=[answer_citing("en", invented)])

    body = ask(client, world["showcase"], world["token"], QUESTION_EN).json()

    assert body["outcome"] == "refused_unverified"
    url = body["related"][0]["url"]
    assert "?t=" in url and url.endswith("#page=4")
    assert TestClient(main.app).get(url.split("#")[0]).status_code == 200


def test_the_stored_message_keeps_unsigned_urls(api, world, db):
    client, _ = api(replies=[answer_citing("en", RECORD_ANSWER)])

    body = ask(client, world["showcase"], world["token"], QUESTION_EN).json()

    with psycopg.connect(db.admin) as connection:
        connection.row_factory = dict_row
        row = connection.execute(
            "SELECT sources FROM message WHERE conversation_id = %s AND role = 'assistant'",
            (body["conversation_id"],),
        ).fetchone()
    assert row["sources"][0]["url"] == f"/v1/documents/{world['handbook']}/file#page=4"
    assert "?t=" in body["sources"][0]["url"]


def test_a_range_request_gets_only_the_asked_bytes(api, world):
    api()
    path, _ = link(world["showcase"], world["handbook"])
    whole = file_of(world, world["handbook"], world["showcase"])

    response = TestClient(main.app).get(path, headers={"Range": "bytes=0-99"})

    assert response.status_code == 206
    assert response.headers["content-range"] == f"bytes 0-99/{len(whole)}"
    assert response.content == whole[:100]


# --- R-TEN-04 --------------------------------------------------------------------------------


def test_a_link_signed_for_one_tenant_does_not_open_a_document_of_another(api, world):
    client, _ = api()
    signed_for_showcase, _ = link(world["showcase"], world["y_doc"])

    assert client.get(signed_for_showcase).status_code == 404
    own, _ = link(world["sandbox_y"], world["y_doc"])
    assert client.get(own).status_code == 200


def test_an_expired_link_is_not_found(api, world):
    client, _ = api()
    path, _ = link(world["showcase"], world["handbook"], expires_at=now() - 1)

    assert client.get(path).status_code == 404


def _altered(world):
    tenant, document = world["showcase"], world["handbook"]
    _, token = link(tenant, document)
    prefix, tenant_part, expiry, signature = token.split(".")
    flipped = signature[:-1] + ("A" if signature[-1] != "A" else "B")
    base = f"/v1/documents/{document}/file"
    return {
        "signature changed": f"{base}?t={prefix}.{tenant_part}.{expiry}.{flipped}",
        "expiry pushed later": f"{base}?t={prefix}.{tenant_part}.{int(expiry) + 86400}.{signature}",
        "tenant swapped": f"{base}?t={prefix}.{world['sandbox_y']}.{expiry}.{signature}",
        "no token": base,
        "empty token": f"{base}?t=",
        "garbage": f"{base}?t=not-a-token",
        "visitor token instead": f"{base}?t={world['token']}",
    }


ALTERATIONS = [
    "signature changed",
    "expiry pushed later",
    "tenant swapped",
    "no token",
    "empty token",
    "garbage",
    "visitor token instead",
]


@pytest.mark.parametrize("alteration", ALTERATIONS)
def test_an_altered_link_is_not_found(api, world, alteration):
    client, _ = api()

    response = client.get(_altered(world)[alteration])

    assert response.status_code == 404
    assert b"%PDF" not in response.content


def test_a_link_for_one_document_does_not_open_another_of_the_same_tenant(api, world):
    client, _ = api()
    second = world["document"](world["showcase"], "AC 120-16G")
    _, token = link(world["showcase"], world["handbook"])

    assert client.get(f"/v1/documents/{second}/file?t={token}").status_code == 404


def test_a_valid_link_of_an_expired_sandbox_is_not_found(api, world):
    client, _ = api()
    path, _ = link(world["expired"], world["expired_doc"])

    assert client.get(path).status_code == 404


# --- R-TEN-03 --------------------------------------------------------------------------------


def test_a_sandbox_link_opens_neither_another_sandbox_nor_a_showcase_file(api, world):
    client, _ = api()
    own, _ = link(world["sandbox_x"], world["x_doc"])

    assert client.get(own).status_code == 200
    for other in (world["y_doc"], world["handbook"]):
        path, _ = link(world["sandbox_x"], other)
        assert client.get(path).status_code == 404


def test_a_question_through_one_sandbox_never_sees_another_sandbox(api, world):
    # Sandbox Y holds the answer; the visitor asks through sandbox X.
    warranty = ("A garantia vale doze meses.", "defeitos de fabricação por doze meses")
    client, layer = api(replies=[answer_citing("pt", warranty)])

    body = ask(client, world["sandbox_x"], world["token"], QUESTION_PT).json()

    assert body["outcome"] == "refused_unverified"
    sent = json.loads(layer.calls[0]["messages"][1]["content"])["chunks"]
    assert [chunk["text"] for chunk in sent] == ["O forno aquece em dez minutos."]
    assert str(world["y_doc"]) not in json.dumps(body)
    assert [related["title"] for related in body["related"]] == ["Manual do forno"]


# --- D-026 point 2 ---------------------------------------------------------------------------


def test_a_document_that_is_not_ready_is_not_served(api, world):
    client, _ = api()
    for status in ("pending", "processing", "failed"):
        document = world["document"](world["showcase"], f"Draft {status}", status=status)
        path, _ = link(world["showcase"], document)
        assert client.get(path).status_code == 404, status


def test_a_missing_file_is_not_found(api, world):
    client, _ = api()
    document = world["document"](world["showcase"], "Never copied", write=False)
    path, _ = link(world["showcase"], document)

    assert client.get(path).status_code == 404


@pytest.mark.parametrize("where", ["another tenant's folder", "above the data folder"])
def test_a_file_path_outside_the_tenant_directory_is_not_served(api, world, where):
    client, _ = api()
    outside = world["data_dir"].parent / "outside.pdf"
    outside.write_bytes(pdf_bytes("outside"))
    file_path = {
        "another tenant's folder": f"{world['sandbox_y']}/{world['y_doc']}.pdf",
        "above the data folder": f"{world['sandbox_x']}/../../outside.pdf",
    }[where]
    document = world["document"](world["sandbox_x"], "Escape", file_path=file_path, write=False)
    path, _ = link(world["sandbox_x"], document)

    response = client.get(path)

    assert response.status_code == 404
    assert b"%PDF" not in response.content


# --- D-026 point 5 ---------------------------------------------------------------------------


def test_the_access_log_line_hides_the_token(world):
    path, token = link(world["showcase"], world["handbook"])
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:52100", "GET", path, "1.1", 200),
        None,
    )

    kept = logging.getLogger("uvicorn.access").filter(record)

    assert kept
    record = kept if isinstance(kept, logging.LogRecord) else record
    message = record.getMessage()
    assert token not in message
    assert f"/v1/documents/{world['handbook']}/file?t=[redacted]" in message
    assert message.startswith('127.0.0.1:52100 - "GET ') and message.endswith('HTTP/1.1" 200')


def test_the_file_route_logs_no_token(api, world, caplog):
    client, _ = api()
    good, token = link(world["showcase"], world["handbook"])
    expired, old_token = link(world["showcase"], world["handbook"], expires_at=now() - 1)

    with caplog.at_level(logging.DEBUG):
        client.get(good)
        client.get(expired)
        client.get(f"/v1/documents/{world['handbook']}/file?t={token}x")

    # The test client logs its own requests (httpx); only the server side is checked.
    server = [record for record in caplog.records if not record.name.startswith("httpx")]
    lines = " ".join(record.getMessage() for record in server)
    assert token not in lines
    assert old_token not in lines


# --- D-026 point 6 ---------------------------------------------------------------------------

REQUIRED = {
    "database_url": "postgresql://app@localhost/x",
    "session_secret": "s",
    "turnstile_secret": "t",
    "visitor_token_ttl_hours": 24,
}


def test_the_data_dir_setting_defaults_to_slash_data(monkeypatch):
    monkeypatch.delenv("DATA_DIR", raising=False)

    assert Settings(**REQUIRED).data_dir == Path("/data")
    monkeypatch.setenv("DATA_DIR", "/srv/files")
    assert Settings(**REQUIRED).data_dir == Path("/srv/files")
    with pytest.raises(ValidationError):
        Settings(**REQUIRED, data_dir=None)


def test_the_api_container_mounts_the_files_read_only():
    text = COMPOSE.read_text(encoding="utf-8")
    api = text.split("\n  api:\n", 1)[1].split("\n  web:\n", 1)[0]
    volumes = text.split("\nvolumes:\n", 1)[1]

    assert "      - files-data:/data:ro" in api
    assert "      DATA_DIR: /data" in api
    assert "  files-data:" in volumes
