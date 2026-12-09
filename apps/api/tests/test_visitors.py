"""Acceptance tests for T-012: visitor tokens, Turnstile and tenant resolution."""

import http.client
import io
import json
import uuid
from datetime import UTC, date, datetime, timedelta
from urllib.error import URLError

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import main, turnstile
from app.config import Settings, get_settings
from app.visitors import hash_ip, issue_token, verify_token

SECRET = "test-session-secret-0123456789abcdef"
TTL_HOURS = 24
# Cloudflare's documented test secret that always fails; never reaches the network here.
TURNSTILE_TEST_SECRET = "2x0000000000000000000000000000000AA"


# --- Visitor token (architecture section 6) -------------------------------------------------


def test_token_round_trip():
    visitor_id = uuid.uuid4()

    token = issue_token(visitor_id, SECRET, issued_at=1_765_000_000)

    assert token.startswith(f"v1.{visitor_id}.1765000000.")
    assert verify_token(token, SECRET) == visitor_id


def tamper(token, index, value):
    parts = token.split(".")
    parts[index] = value
    return ".".join(parts)


@pytest.mark.parametrize(
    "make_bad",
    [
        lambda t: tamper(t, 0, "v2"),
        lambda t: tamper(t, 1, str(uuid.uuid4())),
        lambda t: tamper(t, 1, "not-a-uuid"),
        lambda t: tamper(t, 2, "1765000001"),
        lambda t: tamper(t, 2, "soon"),
        lambda t: tamper(t, 3, "0" * 64),
        lambda t: t + ".extra",
        lambda t: t.rsplit(".", 1)[0],
        lambda t: "",
        lambda t: "garbage",
    ],
)
def test_tampered_or_malformed_tokens_are_rejected(make_bad):
    token = issue_token(uuid.uuid4(), SECRET, issued_at=1_765_000_000)

    assert verify_token(make_bad(token), SECRET) is None


def test_token_signed_with_another_secret_is_rejected():
    token = issue_token(uuid.uuid4(), "another-secret-0123456789abcdef", issued_at=1)

    assert verify_token(token, SECRET) is None


# --- IP hash (keyed, daily key) -----------------------------------------------------------


def test_ip_hash_is_keyed_and_changes_every_day():
    day = date(2026, 12, 8)
    first = hash_ip("203.0.113.7", SECRET, day)

    assert first == hash_ip("203.0.113.7", SECRET, day)
    assert first != hash_ip("203.0.113.7", SECRET, day + timedelta(days=1))
    assert first != hash_ip("203.0.113.7", "another-secret-0123456789abcdef", day)
    assert first != hash_ip("203.0.113.8", SECRET, day)
    assert "203.0.113.7" not in first


# --- Turnstile siteverify -----------------------------------------------------------------


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_urlopen(body, seen):
    def urlopen(request, timeout):
        seen["url"] = request.full_url
        seen["data"] = request.data.decode()
        seen["timeout"] = timeout
        return FakeResponse(json.dumps(body).encode())

    return urlopen


def test_turnstile_passes_when_cloudflare_says_success(monkeypatch):
    seen = {}
    monkeypatch.setattr(turnstile, "urlopen", fake_urlopen({"success": True}, seen))

    assert turnstile.verify_turnstile("the-secret", "the-token", "203.0.113.7") is True
    assert seen["url"] == "https://challenges.cloudflare.com/turnstile/v0/siteverify"
    assert "secret=the-secret" in seen["data"] and "response=the-token" in seen["data"]
    assert seen["timeout"] > 0


def test_turnstile_fails_when_cloudflare_says_no(monkeypatch):
    seen = {}
    body = {"success": False, "error-codes": ["invalid-input-response"]}
    monkeypatch.setattr(turnstile, "urlopen", fake_urlopen(body, seen))

    assert turnstile.verify_turnstile("the-secret", "the-token", None) is False


@pytest.mark.parametrize("error", [URLError("down"), TimeoutError(), ValueError("bad json")])
def test_turnstile_fails_closed_when_cloudflare_cannot_be_checked(monkeypatch, error):
    def broken(request, timeout):
        raise error

    monkeypatch.setattr(turnstile, "urlopen", broken)

    assert turnstile.verify_turnstile("the-secret", "the-token", None) is False


# --- Routes -------------------------------------------------------------------------------


@pytest.fixture
def client(db):
    main.app.dependency_overrides[get_settings] = lambda: Settings(
        database_url=db.app,
        session_secret=SECRET,
        turnstile_secret=TURNSTILE_TEST_SECRET,
        visitor_token_ttl_hours=TTL_HOURS,
    )
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


@pytest.fixture
def challenge(monkeypatch):
    """Controls the Turnstile result the routes see, and records the calls."""
    state = {"result": True, "calls": []}

    def verify(secret, token, remote_ip):
        state["calls"].append((secret, token))
        return state["result"]

    monkeypatch.setattr(main, "verify_turnstile", verify)
    return state


@pytest.fixture
def tenants(db):
    """A showcase tenant and an expired sandbox, committed, removed after the test."""
    showcase, expired = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            """
            INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, modules,
                                allowed_origins, llm_profile)
            VALUES (%s, %s, 'Clínica Serra Clara', 'showcase', 'pt', %s,
                    '{"suggested_questions": ["Q1"], "notices": ["N1"]}', '{https://a.test}',
                    '{"pin": "x"}')
            """,
            (showcase, f"s-{showcase}", f"pk_{showcase.hex}"),
        )
        connection.execute(
            """
            INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, expires_at)
            VALUES (%s, %s, 'Old trial', 'sandbox', 'en', %s, %s)
            """,
            (expired, f"s-{expired}", f"pk_{expired.hex}", datetime.now(UTC) - timedelta(hours=1)),
        )
    yield {"showcase": f"pk_{showcase.hex}", "expired": f"pk_{expired.hex}"}
    with psycopg.connect(db.admin) as connection:
        connection.execute("DELETE FROM tenant WHERE id = ANY(%s)", ([showcase, expired],))


def visitor_count(db):
    with psycopg.connect(db.admin) as connection:
        return connection.execute("SELECT count(*) FROM visitor").fetchone()[0]


def new_token(client):
    response = client.post("/v1/visitors", json={"turnstile_token": "XXXX.DUMMY.TOKEN.XXXX"})
    assert response.status_code == 201, response.text
    return response.json()["visitor_token"]


# R-ABU-01: a token only after a passing challenge.
def test_a_passing_challenge_issues_a_visitor_token(client, challenge, db):
    before = visitor_count(db)

    response = client.post("/v1/visitors", json={"turnstile_token": "XXXX.DUMMY.TOKEN.XXXX"})

    assert response.status_code == 201
    token = response.json()["visitor_token"]
    visitor_id = verify_token(token, SECRET)
    assert visitor_id is not None
    assert visitor_count(db) == before + 1
    assert challenge["calls"] == [(TURNSTILE_TEST_SECRET, "XXXX.DUMMY.TOKEN.XXXX")]
    # R-WID-03: no cookie; the token travels in the body and then in a header.
    assert "set-cookie" not in response.headers


def test_a_failed_challenge_issues_no_token_and_creates_no_visitor(client, challenge, db):
    challenge["result"] = False
    before = visitor_count(db)

    response = client.post("/v1/visitors", json={"turnstile_token": "XXXX.DUMMY.TOKEN.XXXX"})

    assert response.status_code == 403
    assert "visitor_token" not in response.text
    assert visitor_count(db) == before


@pytest.mark.parametrize("body", [{}, {"turnstile_token": ""}])
def test_a_missing_challenge_token_is_rejected_without_calling_cloudflare(client, challenge, body):
    response = client.post("/v1/visitors", json=body)

    assert response.status_code == 422
    assert challenge["calls"] == []


# R-ABU-01: tenant-scoped routes need a valid token.
def test_assistant_config_without_a_token_is_rejected(client, tenants):
    response = client.get(f"/v1/assistants/{tenants['showcase']}")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "header",
    [
        "Bearer " + issue_token(uuid.uuid4(), "forged-secret-0123456789abcdef", issued_at=1),
        "Bearer garbage",
        "Basic dXNlcjpwYXNz",
        "Bearer ",
    ],
)
def test_assistant_config_with_a_forged_or_malformed_token_is_rejected(client, tenants, header):
    response = client.get(
        f"/v1/assistants/{tenants['showcase']}", headers={"Authorization": header}
    )

    assert response.status_code == 401


def test_a_well_signed_token_for_an_unknown_visitor_is_rejected(client, tenants):
    token = issue_token(uuid.uuid4(), SECRET, issued_at=1)

    response = client.get(
        f"/v1/assistants/{tenants['showcase']}", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 401


def test_the_token_is_checked_before_the_key(client, tenants):
    response = client.get("/v1/assistants/pk_does_not_exist")

    assert response.status_code == 401


# Tenant resolution and the public configuration.
def test_assistant_config_returns_only_public_fields(client, challenge, tenants):
    token = new_token(client)

    response = client.get(
        f"/v1/assistants/{tenants['showcase']}", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 200
    assert response.json() == {
        "name": "Clínica Serra Clara",
        "locale": "pt",
        "suggested_questions": ["Q1"],
        "notices": ["N1"],
    }
    assert "set-cookie" not in response.headers


@pytest.mark.parametrize("which", ["unknown", "expired"])
def test_an_unknown_or_expired_key_is_not_found(client, challenge, tenants, which):
    token = new_token(client)
    key = "pk_does_not_exist" if which == "unknown" else tenants["expired"]

    response = client.get(f"/v1/assistants/{key}", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 404


# --- Rework round 1 (AGY review findings) -------------------------------------------------


@pytest.mark.parametrize(
    "make_bad",
    [
        lambda t: tamper(t, 3, "é" * 64),
        lambda t: tamper(t, 2, "²"),
        lambda t: tamper(t, 2, "٣"),
        lambda t: tamper(t, 1, "ü" + t.split(".")[1][1:]),
    ],
)
def test_non_ascii_tokens_are_rejected_without_raising(make_bad):
    token = issue_token(uuid.uuid4(), SECRET, issued_at=1_765_000_000)

    assert verify_token(make_bad(token), SECRET) is None


def test_a_non_ascii_authorization_header_is_a_401(client, tenants):
    response = client.get(
        f"/v1/assistants/{tenants['showcase']}",
        headers={"Authorization": b"Bearer v1.x.1.\xe9"},
    )

    assert response.status_code == 401


def test_the_bearer_scheme_is_case_insensitive(client, challenge, tenants):
    token = new_token(client)

    response = client.get(
        f"/v1/assistants/{tenants['showcase']}", headers={"Authorization": f"bearer {token}"}
    )

    assert response.status_code == 200


@pytest.mark.parametrize("field", ["session_secret", "turnstile_secret"])
@pytest.mark.parametrize("value", ["", "   "])
def test_blank_secrets_are_refused(field, value):
    values = {
        "database_url": "postgresql://x/y",
        "session_secret": "s",
        "turnstile_secret": "t",
        "visitor_token_ttl_hours": 24,
    }
    values[field] = value

    with pytest.raises(ValueError):
        Settings(**values)


def test_the_stored_ip_hash_is_the_keyed_hash_not_the_ip(client, challenge, db):
    token = new_token(client)
    visitor_id = verify_token(token, SECRET)

    with psycopg.connect(db.admin) as connection:
        stored = connection.execute(
            "SELECT ip_hash FROM visitor WHERE id = %s", (visitor_id,)
        ).fetchone()[0]

    # TestClient reports its client address as "testclient".
    assert stored == hash_ip("testclient", SECRET, datetime.now(UTC).date())
    assert "testclient" not in stored


def test_turnstile_sends_remoteip_only_when_given(monkeypatch):
    seen = {}
    monkeypatch.setattr(turnstile, "urlopen", fake_urlopen({"success": True}, seen))

    turnstile.verify_turnstile("s", "t", "203.0.113.7")
    assert "remoteip=203.0.113.7" in seen["data"]

    turnstile.verify_turnstile("s", "t", None)
    assert "remoteip" not in seen["data"]


@pytest.mark.parametrize("body", [[], True, None, {}, {"success": 1}, {"success": "true"}])
def test_turnstile_requires_success_to_be_literally_true(monkeypatch, body):
    monkeypatch.setattr(turnstile, "urlopen", fake_urlopen(body, {}))

    assert turnstile.verify_turnstile("s", "t", None) is False


def test_turnstile_fails_closed_on_an_unreadable_answer(monkeypatch):
    monkeypatch.setattr(turnstile, "urlopen", lambda request, timeout: FakeResponse(b"\xff<html>"))

    assert turnstile.verify_turnstile("s", "t", None) is False


@pytest.mark.parametrize(
    "error", [http.client.IncompleteRead(b"{"), http.client.BadStatusLine("HTTP/9")]
)
def test_turnstile_fails_closed_on_a_broken_http_answer(monkeypatch, error):
    def broken(request, timeout):
        raise error

    monkeypatch.setattr(turnstile, "urlopen", broken)

    assert turnstile.verify_turnstile("s", "t", None) is False


def test_assistant_config_of_an_active_sandbox_has_empty_lists(client, challenge, db):
    sandbox = uuid.uuid4()
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            """
            INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, expires_at)
            VALUES (%s, %s, 'Trial', 'sandbox', 'en', %s, now() + interval '1 hour')
            """,
            (sandbox, f"s-{sandbox}", f"pk_{sandbox.hex}"),
        )
    try:
        token = new_token(client)
        response = client.get(
            f"/v1/assistants/pk_{sandbox.hex}", headers={"Authorization": f"Bearer {token}"}
        )
    finally:
        with psycopg.connect(db.admin) as connection:
            connection.execute("DELETE FROM tenant WHERE id = %s", (sandbox,))

    assert response.status_code == 200
    assert response.json() == {
        "name": "Trial",
        "locale": "en",
        "suggested_questions": [],
        "notices": [],
    }


# --- T-016: visitor token expiry (D-019) --------------------------------------------------

ISSUED = 1_765_000_000
MAX_AGE = TTL_HOURS * 3600


def test_a_token_younger_than_the_max_age_is_accepted():
    visitor_id = uuid.uuid4()
    token = issue_token(visitor_id, SECRET, issued_at=ISSUED)

    assert verify_token(token, SECRET, max_age_seconds=MAX_AGE, now=ISSUED + MAX_AGE - 1) == (
        visitor_id
    )


@pytest.mark.parametrize("age", [MAX_AGE, MAX_AGE + 1, 10 * MAX_AGE])
def test_a_token_at_or_past_the_max_age_is_rejected(age):
    token = issue_token(uuid.uuid4(), SECRET, issued_at=ISSUED)

    assert verify_token(token, SECRET, max_age_seconds=MAX_AGE, now=ISSUED + age) is None


def test_a_forged_token_is_rejected_even_when_young():
    token = issue_token(uuid.uuid4(), "another-secret", issued_at=ISSUED)

    assert verify_token(token, SECRET, max_age_seconds=MAX_AGE, now=ISSUED) is None


def test_an_expired_token_gets_a_401_on_a_tenant_route(client, challenge, tenants):
    visitor_id = verify_token(new_token(client), SECRET)
    old = issue_token(visitor_id, SECRET, issued_at=int(datetime.now(UTC).timestamp()) - MAX_AGE)

    response = client.get(
        f"/v1/assistants/{tenants['showcase']}", headers={"Authorization": f"Bearer {old}"}
    )

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_a_recent_token_of_the_same_visitor_still_works(client, challenge, tenants):
    visitor_id = verify_token(new_token(client), SECRET)
    recent = issue_token(visitor_id, SECRET, issued_at=int(datetime.now(UTC).timestamp()) - 3600)

    response = client.get(
        f"/v1/assistants/{tenants['showcase']}", headers={"Authorization": f"Bearer {recent}"}
    )

    assert response.status_code == 200


def test_the_ttl_comes_from_settings(client, challenge, tenants, db):
    main.app.dependency_overrides[get_settings] = lambda: Settings(
        database_url=db.app,
        session_secret=SECRET,
        turnstile_secret=TURNSTILE_TEST_SECRET,
        visitor_token_ttl_hours=1,
    )
    visitor_id = verify_token(new_token(client), SECRET)
    two_hours_old = issue_token(
        visitor_id, SECRET, issued_at=int(datetime.now(UTC).timestamp()) - 7200
    )

    response = client.get(
        f"/v1/assistants/{tenants['showcase']}",
        headers={"Authorization": f"Bearer {two_hours_old}"},
    )

    assert response.status_code == 401


def now_ts():
    return int(datetime.now(UTC).timestamp())


def test_a_young_well_signed_token_for_an_unknown_visitor_is_rejected(client, tenants):
    # Young, so only the visitor lookup can reject it (the T-012 test now also expires).
    token = issue_token(uuid.uuid4(), SECRET, issued_at=now_ts())

    response = client.get(
        f"/v1/assistants/{tenants['showcase']}", headers={"Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 401


def test_a_young_forged_token_is_rejected_on_a_tenant_route(client, challenge, tenants):
    visitor_id = verify_token(new_token(client), SECRET)
    forged = issue_token(visitor_id, "forged-secret-0123456789abcdef", issued_at=now_ts())

    response = client.get(
        f"/v1/assistants/{tenants['showcase']}", headers={"Authorization": f"Bearer {forged}"}
    )

    assert response.status_code == 401


@pytest.mark.parametrize("hours", [0, -1])
def test_a_ttl_that_is_not_positive_is_refused(hours):
    with pytest.raises(ValueError):
        Settings(
            database_url="postgresql://x/y",
            session_secret="s",
            turnstile_secret="t",
            visitor_token_ttl_hours=hours,
        )
