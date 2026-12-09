import logging
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated, Literal

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.db import CONNECT_TIMEOUT_SECONDS, ping
from app.tenancy import set_tenant
from app.turnstile import verify_turnstile
from app.visitors import hash_ip, issue_token, verify_token

logger = logging.getLogger(__name__)

app = FastAPI(title="API")


class HealthResponse(BaseModel):
    status: Literal["ok", "error"]
    database: Literal["ok", "unavailable"]


@app.get("/health", responses={503: {"model": HealthResponse}})
def health(settings: Annotated[Settings, Depends(get_settings)]) -> HealthResponse:
    try:
        ping(settings.database_url)
    except psycopg.Error:
        # The details go to the logs only, never to the response.
        logger.exception("Database health check failed")
        body = HealthResponse(status="error", database="unavailable")
        return JSONResponse(status_code=503, content=body.model_dump())
    return HealthResponse(status="ok", database="ok")


SettingsDep = Annotated[Settings, Depends(get_settings)]


class VisitorRequest(BaseModel):
    turnstile_token: str = Field(min_length=1)


class VisitorResponse(BaseModel):
    visitor_token: str


class AssistantConfig(BaseModel):
    name: str
    locale: str
    suggested_questions: list[str]
    notices: list[str]


@app.post("/v1/visitors", status_code=201)
def create_visitor(
    body: VisitorRequest, request: Request, settings: SettingsDep
) -> VisitorResponse:
    # shortcut: behind the proxy chain this is the proxy's address; T-040 picks the trusted header.
    client_ip = request.client.host if request.client else ""
    if not verify_turnstile(settings.turnstile_secret, body.turnstile_token, client_ip or None):
        raise HTTPException(status_code=403, detail="challenge_failed")
    now = datetime.now(UTC)
    with psycopg.connect(
        settings.database_url, connect_timeout=CONNECT_TIMEOUT_SECONDS
    ) as connection:
        visitor_id = connection.execute(
            "INSERT INTO visitor (ip_hash) VALUES (%s) RETURNING id",
            (hash_ip(client_ip, settings.session_secret, now.date()),),
        ).fetchone()[0]
    token = issue_token(visitor_id, settings.session_secret, int(now.timestamp()))
    return VisitorResponse(visitor_token=token)


def _unauthorized() -> HTTPException:
    return HTTPException(status_code=401, headers={"WWW-Authenticate": "Bearer"})


def require_visitor(
    settings: SettingsDep, authorization: Annotated[str | None, Header()] = None
) -> uuid.UUID:
    """The visitor of a valid `Authorization: Bearer` token (R-ABU-01), or 401."""
    scheme, _, token = (authorization or "").partition(" ")
    visitor_id = (
        verify_token(
            token,
            settings.session_secret,
            max_age_seconds=settings.visitor_token_ttl_hours * 3600,
        )
        if scheme.lower() == "bearer"
        else None
    )
    if visitor_id is None:
        raise _unauthorized()
    with psycopg.connect(
        settings.database_url, connect_timeout=CONNECT_TIMEOUT_SECONDS
    ) as connection:
        exists = connection.execute("SELECT 1 FROM visitor WHERE id = %s", (visitor_id,)).fetchone()
    if exists is None:
        raise _unauthorized()
    return visitor_id


def tenant_connection(
    key: str,
    settings: SettingsDep,
    _visitor: Annotated[uuid.UUID, Depends(require_visitor)],
) -> Iterator[psycopg.Connection]:
    """A connection scoped to the tenant of `key`; the token is checked first, then the key."""
    with psycopg.connect(
        settings.database_url, connect_timeout=CONNECT_TIMEOUT_SECONDS
    ) as connection:
        tenant_id = connection.execute("SELECT resolve_tenant(%s)", (key,)).fetchone()[0]
        if tenant_id is None:
            raise HTTPException(status_code=404)
        set_tenant(connection, tenant_id)
        yield connection


TenantConnection = Annotated[psycopg.Connection, Depends(tenant_connection)]


@app.get("/v1/assistants/{key}")
def assistant_config(connection: TenantConnection) -> AssistantConfig:
    # Row-level security leaves exactly the resolved tenant visible.
    row = connection.execute("SELECT name, default_locale, modules FROM tenant").fetchone()
    if row is None:  # deleted between resolve_tenant and this read
        raise HTTPException(status_code=404)
    name, locale, modules = row
    return AssistantConfig(
        name=name,
        locale=locale,
        suggested_questions=modules.get("suggested_questions") or [],
        notices=modules.get("notices") or [],
    )
