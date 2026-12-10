"""Postgres-backed implementer tests for T-026b (uses the real `db` fixture, no fake DB)."""

import io
import json
import logging
import time
import uuid
from datetime import date
from urllib.parse import parse_qs, urlsplit

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import get_settings
from app.eval import EvalError, run_eval
from app.files import read_file_token, sign_file_token
from app.logs import JsonFormatter, _tenant_id
from app.providers import Generation
from app.visitors import issue_token
from tests.test_eval_db import GOLDEN, TITLE
from tests.test_eval_runner_db import (
    FREE_GROQ,
    _eval_settings,
    _provider_settings,
    _write_golden,
)
from tests.test_messages_db import (
    HOURS_TEXT,
    MODEL,
    RECORD_TEXT,
    SECRET,
    ScriptedLayer,
    literal,
    make_reply,
    vec,
)
from tests.test_tenant_reads_db import RefusingLayer, bypass_settings


def _extract_token(url: str) -> tuple[uuid.UUID, str]:
    parsed = urlsplit(url)
    document_id = uuid.UUID(parsed.path.split("/")[3])
    token = parse_qs(parsed.query)["t"][0]
    return document_id, token


def _refusal_generation(language: str) -> Generation:
    return Generation(
        outcome="ok",
        slot="free-gemini",
        model="gemini-3.5-flash-lite",
        content=json.dumps({"answerable": False, "language": language, "statements": []}),
        tokens_in=100,
        tokens_out=20,
        cost_usd=0.0,
        latency_ms=10,
    )


def test_messages_under_bypass_rls_isolates_chunks_profiles_signed_urls_and_conversations(
    db, tmp_path
):
    tenant_a = uuid.uuid4()
    tenant_b = uuid.uuid4()
    key_a = f"pk_{tenant_a.hex}"
    key_b = f"pk_{tenant_b.hex}"
    doc_a = uuid.uuid4()
    doc_b = uuid.uuid4()
    pdf_a = b"%PDF-1.4\n%Tenant A PDF\n%%EOF\n"
    pdf_b = b"%PDF-1.4\n%Tenant B PDF\n%%EOF\n"
    rel_a = f"{tenant_a}/{doc_a}.pdf"
    rel_b = f"{tenant_b}/{doc_b}.pdf"
    for rel, content in ((rel_a, pdf_a), (rel_b, pdf_b)):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    same_vector = vec(db.embed_dim, (0, 1.0))
    visitor_id: uuid.UUID | None = None
    try:
        with psycopg.connect(db.admin) as connection:
            for tid, slug, name, locale, key, profile in (
                (
                    tenant_a,
                    f"xa-{tenant_a.hex[:12]}",
                    "Aviation A",
                    "en",
                    key_a,
                    [FREE_GROQ.model_dump()],
                ),
                (tenant_b, f"xb-{tenant_b.hex[:12]}", "Clinic B", "pt", key_b, None),
            ):
                connection.execute(
                    "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, "
                    "llm_profile) VALUES (%s, %s, %s, 'showcase', %s, %s, %s)",
                    (
                        tid,
                        slug,
                        name,
                        locale,
                        key,
                        json.dumps(profile) if profile is not None else None,
                    ),
                )
            for did, tid, title, rel, page, text in (
                (doc_a, tenant_a, "AC 43-9D", rel_a, 4, RECORD_TEXT),
                (doc_b, tenant_b, "Guia do paciente", rel_b, 2, HOURS_TEXT),
            ):
                connection.execute(
                    "INSERT INTO document (id, tenant_id, title, source_type, revision, sha256, "
                    "status, file_path) VALUES (%s, %s, %s, 'pdf', '1', 'x', 'ready', %s)",
                    (did, tid, title, rel),
                )
                connection.execute(
                    "INSERT INTO chunk (tenant_id, document_id, page, ordinal, text, embedding, "
                    "embedding_model) VALUES (%s, %s, %s, 0, %s, %s::vector, %s)",
                    (tid, did, page, text, literal(same_vector), MODEL),
                )
            visitor_id = connection.execute(
                "INSERT INTO visitor (ip_hash) VALUES ('hash') RETURNING id"
            ).fetchone()[0]

        token = issue_token(visitor_id, SECRET, int(time.time()))
        headers = {"Authorization": f"Bearer {token}"}
        settings = bypass_settings(db, data_dir=tmp_path)
        layer = ScriptedLayer(
            _provider_settings(db),
            same_vector,
            replies=[
                make_reply("en", ("Make an entry.", "make an entry in the maintenance")),
                make_reply("pt", ("Atende das 7h às 19h.", "segunda a sexta-feira, das 7h às 19h")),
                _refusal_generation("en"),
                _refusal_generation("pt"),
            ],
        )

        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(JsonFormatter())
        handler.addFilter(lambda record: record.name == "app.main")
        root = logging.getLogger()
        root.addHandler(handler)
        previous_level = root.level
        root.setLevel(logging.INFO)
        main.app.dependency_overrides[get_settings] = lambda: settings
        main.app.dependency_overrides[main.get_providers] = lambda: layer
        try:
            client = TestClient(main.app)
            ans_a = client.post(
                f"/v1/assistants/{key_a}/messages",
                json={"question": "What goes in the maintenance record?"},
                headers=headers,
            )
            ans_b = client.post(
                f"/v1/assistants/{key_b}/messages",
                json={"question": "Qual o horário de atendimento?"},
                headers=headers,
            )
            ref_a = client.post(
                f"/v1/assistants/{key_a}/messages",
                json={"question": "Unrelated question for A?"},
                headers=headers,
            )
            ref_b = client.post(
                f"/v1/assistants/{key_b}/messages",
                json={"question": "Pergunta fora do escopo para B?"},
                headers=headers,
            )
            assert ans_a.status_code == 200, ans_a.text
            assert ans_b.status_code == 200, ans_b.text
            assert ans_a.json()["outcome"] == "answered"
            assert ans_b.json()["outcome"] == "answered"

            cross_conv_b = client.post(
                f"/v1/assistants/{key_b}/messages",
                json={"question": "Follow-up?", "conversation_id": ans_a.json()["conversation_id"]},
                headers=headers,
            )
            cross_conv_a = client.post(
                f"/v1/assistants/{key_a}/messages",
                json={"question": "Follow-up?", "conversation_id": ans_b.json()["conversation_id"]},
                headers=headers,
            )

            # Each key searched only its own chunks and passed its own llm_profile slots.
            chunks_a = json.loads(layer.calls[0]["messages"][1]["content"])["chunks"]
            chunks_b = json.loads(layer.calls[1]["messages"][1]["content"])["chunks"]
            assert [c["text"] for c in chunks_a] == [RECORD_TEXT]
            assert [c["text"] for c in chunks_b] == [HOURS_TEXT]
            assert [slot.name for slot in layer.calls[0]["slots"]] == [FREE_GROQ.name]
            assert layer.calls[1]["slots"] is None

            # Source URLs are signed with each key's own tenant_id and open each tenant's own PDF.
            now = int(time.time())
            src_a_url = ans_a.json()["sources"][0]["url"]
            src_b_url = ans_b.json()["sources"][0]["url"]
            src_a_doc, src_a_tok = _extract_token(src_a_url)
            src_b_doc, src_b_tok = _extract_token(src_b_url)
            assert src_a_doc == doc_a
            assert src_b_doc == doc_b
            assert read_file_token(src_a_tok, doc_a, SECRET, now) == tenant_a
            assert read_file_token(src_b_tok, doc_b, SECRET, now) == tenant_b
            file_a = client.get(src_a_url.partition("#")[0])
            file_b = client.get(src_b_url.partition("#")[0])
            assert file_a.status_code == 200 and file_a.content == pdf_a
            assert file_b.status_code == 200 and file_b.content == pdf_b

            # Related URLs on refusals are signed with each key's own tenant_id.
            assert ref_a.status_code == 200 and ref_a.json()["outcome"] == "refused_no_evidence"
            assert ref_b.status_code == 200 and ref_b.json()["outcome"] == "refused_no_evidence"
            rel_a_doc, rel_a_tok = _extract_token(ref_a.json()["related"][0]["url"])
            rel_b_doc, rel_b_tok = _extract_token(ref_b.json()["related"][0]["url"])
            assert rel_a_doc == doc_a
            assert rel_b_doc == doc_b
            assert read_file_token(rel_a_tok, doc_a, SECRET, now) == tenant_a
            assert read_file_token(rel_b_tok, doc_b, SECRET, now) == tenant_b

            # Each tenant rejects the other's conversation_id before any provider call.
            assert cross_conv_b.status_code == 404
            assert cross_conv_a.status_code == 404
            assert len(layer.embedded) == 4
            assert len(layer.calls) == 4
        finally:
            main.app.dependency_overrides.clear()
            root.removeHandler(handler)
            root.setLevel(previous_level)

        log_tenants = [
            json.loads(line)["tenant_id"]
            for line in stream.getvalue().splitlines()
            if "question handled" in json.loads(line)["message"]
        ]
        assert log_tenants == [str(tenant_a), str(tenant_b), str(tenant_a), str(tenant_b)]
        assert _tenant_id.get() is None
    finally:
        with psycopg.connect(db.admin) as connection:
            connection.execute("DELETE FROM tenant WHERE id = ANY(%s)", ([tenant_a, tenant_b],))
            if visitor_id is not None:
                connection.execute("DELETE FROM visitor WHERE id = %s", (visitor_id,))


def test_expired_sandbox_is_refused_across_routes_and_eval_under_bypass_rls(db, tmp_path, caplog):
    active_tenant = uuid.uuid4()
    expired_sandbox = uuid.uuid4()
    active_key = f"pk_{active_tenant.hex}"
    expired_key = f"pk_{expired_sandbox.hex}"
    active_doc = uuid.uuid4()
    expired_doc = uuid.uuid4()
    active_rel = f"{active_tenant}/{active_doc}.pdf"
    expired_rel = f"{expired_sandbox}/{expired_doc}.pdf"
    for rel, body in (
        (active_rel, b"%PDF-1.4\n%active\n%%EOF\n"),
        (expired_rel, b"%PDF-1.4\n%exp\n%%EOF\n"),
    ):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)

    visitor_id: uuid.UUID | None = None
    try:
        with psycopg.connect(db.admin) as connection:
            connection.execute(
                "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key) "
                "VALUES (%s, %s, 'Active Showcase', 'showcase', 'en', %s)",
                (active_tenant, f"act-{active_tenant.hex[:12]}", active_key),
            )
            connection.execute(
                "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, expires_at) "
                "VALUES (%s, %s, 'Expired Trial', 'sandbox', 'en', %s, now() - interval '1 hour')",
                (expired_sandbox, f"exp-{expired_sandbox.hex[:12]}", expired_key),
            )
            for did, tid, title, rel in (
                (active_doc, active_tenant, "Active PDF", active_rel),
                (expired_doc, expired_sandbox, "Expired PDF", expired_rel),
            ):
                connection.execute(
                    "INSERT INTO document (id, tenant_id, title, source_type, revision, sha256, "
                    "status, file_path) VALUES (%s, %s, %s, 'pdf', '1', 'x', 'ready', %s)",
                    (did, tid, title, rel),
                )
            visitor_id = connection.execute(
                "INSERT INTO visitor (ip_hash) VALUES ('hash') RETURNING id"
            ).fetchone()[0]

        token = issue_token(visitor_id, SECRET, int(time.time()))
        headers = {"Authorization": f"Bearer {token}"}
        settings = bypass_settings(db, data_dir=tmp_path)
        layer = ScriptedLayer(_provider_settings(db), vec(db.embed_dim, (0, 1.0)))
        main.app.dependency_overrides[get_settings] = lambda: settings
        main.app.dependency_overrides[main.get_providers] = lambda: layer
        try:
            client = TestClient(main.app)
            config_resp = client.get(f"/v1/assistants/{expired_key}", headers=headers)
            msg_resp = client.post(
                f"/v1/assistants/{expired_key}/messages",
                json={"question": "Anything?"},
                headers=headers,
            )
            expires = int(time.time()) + 3600
            own_file_tok = sign_file_token(expired_sandbox, expired_doc, SECRET, expires)
            other_file_tok = sign_file_token(expired_sandbox, active_doc, SECRET, expires)
            with caplog.at_level(logging.WARNING):
                own_file_resp = client.get(f"/v1/documents/{expired_doc}/file?t={own_file_tok}")
                other_file_resp = client.get(f"/v1/documents/{active_doc}/file?t={other_file_tok}")
        finally:
            main.app.dependency_overrides.clear()

        assert config_resp.status_code == 404
        assert msg_resp.status_code == 404
        assert layer.embedded == []
        assert layer.calls == []
        assert own_file_resp.status_code == 404
        assert other_file_resp.status_code == 404
        assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []

        golden_path = _write_golden(tmp_path / "golden.jsonl", [GOLDEN[0]])
        with pytest.raises(EvalError, match="Tenant not found"):
            run_eval(
                golden_path,
                tenant="aviation",
                public_key=expired_key,
                titles={"ac-43-9d": TITLE},
                settings=settings,
                providers=RefusingLayer(_provider_settings(db), vec(db.embed_dim, (0, 1.0))),
                eval_settings=_eval_settings(interval=0),
                out_dir=tmp_path / "out",
                today=date(2026, 12, 10),
                sleep=lambda _: None,
            )
    finally:
        with psycopg.connect(db.admin) as connection:
            connection.execute(
                "DELETE FROM tenant WHERE id = ANY(%s)", ([active_tenant, expired_sandbox],)
            )
            if visitor_id is not None:
                connection.execute("DELETE FROM visitor WHERE id = %s", (visitor_id,))


def test_document_file_under_bypass_rls_rejects_cross_tenant_row_even_in_same_folder(
    db, tmp_path, caplog
):
    tenant_a = uuid.uuid4()
    tenant_b = uuid.uuid4()
    document_b = uuid.uuid4()
    # Path intentionally sits under tenant_a so tenant_file alone would allow it without SQL check.
    misplaced_relative = f"{tenant_a}/{document_b}.pdf"
    target = tmp_path / misplaced_relative
    target.parent.mkdir(parents=True)
    target.write_bytes(b"%PDF-1.4\n%B secret\n%%EOF\n")

    try:
        with psycopg.connect(db.admin) as connection:
            for tid, slug, name in (
                (tenant_a, f"fa-{tenant_a.hex[:12]}", "Files A"),
                (tenant_b, f"fb-{tenant_b.hex[:12]}", "Files B"),
            ):
                connection.execute(
                    "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key) "
                    "VALUES (%s, %s, %s, 'showcase', 'en', %s)",
                    (tid, slug, name, f"pk_{tid.hex}"),
                )
            connection.execute(
                "INSERT INTO document (id, tenant_id, title, source_type, revision, sha256, "
                "status, file_path) VALUES (%s, %s, 'B doc', 'pdf', '1', 'x', 'ready', %s)",
                (document_b, tenant_b, misplaced_relative),
            )

        settings = bypass_settings(db, data_dir=tmp_path)
        main.app.dependency_overrides[get_settings] = lambda: settings
        token = sign_file_token(tenant_a, document_b, SECRET, int(time.time()) + 3600)
        try:
            with caplog.at_level(logging.WARNING):
                response = TestClient(main.app).get(f"/v1/documents/{document_b}/file?t={token}")
        finally:
            main.app.dependency_overrides.clear()

        assert response.status_code == 404
        assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []
    finally:
        with psycopg.connect(db.admin) as connection:
            connection.execute("DELETE FROM tenant WHERE id = ANY(%s)", ([tenant_a, tenant_b],))
