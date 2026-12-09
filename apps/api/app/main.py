import logging
import time
import uuid
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from functools import lru_cache
from typing import Annotated, Literal

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from app.answer import generate_answer
from app.config import Settings, get_settings
from app.db import CONNECT_TIMEOUT_SECONDS, ping
from app.files import RedactFileTokens, read_file_token, signed_url, tenant_file
from app.logs import configure_logging, tenant_scope
from app.providers import (
    Generation,
    LimitReached,
    PgUsageStore,
    ProviderError,
    ProviderLayer,
    ProviderSettings,
    slots_for_profile,
)
from app.search import Hit, lacks_evidence, search
from app.tenancy import set_tenant
from app.turnstile import verify_turnstile
from app.verify import Outcome, Verified, refuse_no_evidence, verify
from app.visitors import hash_ip, issue_token, verify_token

configure_logging()
# D-026 point 5: a signed file link is a credential; keep it out of the access log.
if not any(isinstance(f, RedactFileTokens) for f in logging.getLogger("uvicorn.access").filters):
    logging.getLogger("uvicorn.access").addFilter(RedactFileTokens())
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


@lru_cache
def get_providers() -> ProviderLayer:
    """Process-wide provider layer built from ProviderSettings and the app DB role."""
    database_url = get_settings().database_url
    store = PgUsageStore(
        lambda: psycopg.connect(database_url, connect_timeout=CONNECT_TIMEOUT_SECONDS)
    )
    return ProviderLayer(ProviderSettings(), store)


ProvidersDep = Annotated[ProviderLayer, Depends(get_providers)]


class VisitorRequest(BaseModel):
    turnstile_token: str = Field(min_length=1)


class VisitorResponse(BaseModel):
    visitor_token: str


class AssistantConfig(BaseModel):
    name: str
    locale: str
    suggested_questions: list[str]
    notices: list[str]


class MessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str
    conversation_id: uuid.UUID | None = None


class MessageStatement(BaseModel):
    text: str
    sources: list[int]


class MessageSource(BaseModel):
    n: int
    document_id: str
    title: str
    page: int
    quote: str
    revision: str | None
    url: str


class RelatedSource(BaseModel):
    title: str
    page: int
    url: str


class MessageUsage(BaseModel):
    latency_ms: int
    tokens_in: int | None
    tokens_out: int | None
    cost_usd: float
    provider_slot: str | None


class MessageResponse(BaseModel):
    conversation_id: uuid.UUID
    outcome: Outcome
    language: str
    statements: list[MessageStatement]
    sources: list[MessageSource]
    related: list[RelatedSource]
    usage: MessageUsage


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


VisitorDep = Annotated[uuid.UUID, Depends(require_visitor)]


def tenant_connection(
    key: str,
    settings: SettingsDep,
    _visitor: VisitorDep,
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


def _validate_question(question: str, max_chars: int) -> None:
    """Reject blank, oversized or NUL-containing questions before any provider call (D-025)."""
    if not question.strip():
        raise HTTPException(status_code=422, detail="question must not be blank")
    if len(question) > max_chars:
        raise HTTPException(status_code=422, detail="question exceeds maximum length")
    if "\x00" in question:
        raise HTTPException(status_code=422, detail="question must not contain NUL characters")


def _summarize_usage(
    embed_cost: float, generations: Sequence[Generation]
) -> tuple[int | None, int | None, Decimal, str | None, str | None]:
    """Aggregate tokens, cost, last provider slot and model across calls (D-025 point 4)."""
    reported_in = [g.tokens_in for g in generations if g.tokens_in is not None]
    reported_out = [g.tokens_out for g in generations if g.tokens_out is not None]
    tokens_in = sum(reported_in) if reported_in else None
    tokens_out = sum(reported_out) if reported_out else None
    cost_usd = sum((Decimal(str(g.cost_usd)) for g in generations), Decimal(str(embed_cost)))
    provider_slot = next((g.slot for g in reversed(generations) if g.slot is not None), None)
    model = next((g.model for g in reversed(generations) if g.model is not None), None)
    return tokens_in, tokens_out, cost_usd, provider_slot, model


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


@app.post("/v1/assistants/{key}/messages")
def create_message(
    body: MessageRequest,
    visitor_id: VisitorDep,
    connection: TenantConnection,
    settings: SettingsDep,
    providers: ProvidersDep,
) -> MessageResponse:
    started = time.monotonic()
    # Row-level security leaves exactly the resolved tenant visible.
    row = connection.execute("SELECT id, default_locale, llm_profile FROM tenant").fetchone()
    if row is None:  # deleted between resolve_tenant and this read
        raise HTTPException(status_code=404)
    tenant_id, default_locale, llm_profile = row

    with tenant_scope(tenant_id):
        _validate_question(body.question, settings.question_max_chars)

        conversation_id = body.conversation_id
        if conversation_id is not None:
            exists = connection.execute(
                "SELECT 1 FROM conversation WHERE id = %s AND tenant_id = %s AND visitor_id = %s",
                (conversation_id, tenant_id, visitor_id),
            ).fetchone()
            if exists is None:
                raise HTTPException(status_code=404)

        hits: list[Hit] = []
        generations: tuple[Generation, ...] = ()
        embed_cost = 0.0

        try:
            embed_result = providers.embed_query(body.question)
        except LimitReached:
            verified = Verified(outcome="limit_reached")
        except ProviderError:
            verified = Verified(outcome="error")
        else:
            embed_cost = embed_result.cost_usd
            search_result = search(
                connection,
                tenant_id,
                query=body.question,
                query_vector=embed_result.vector,
                embedding_model=providers.settings.embed_model,
                top_k=settings.retrieval_top_k,
                candidates=settings.retrieval_candidates,
                rrf_k=settings.retrieval_rrf_k,
            )
            hits = search_result.hits
            if not hits:
                verified = refuse_no_evidence([])
            elif settings.retrieval_min_similarity is not None and lacks_evidence(
                search_result, settings.retrieval_min_similarity
            ):
                verified = refuse_no_evidence(hits)
            else:
                # Pass slots=None when the tenant has no profile so LLM_PIN_SLOT still applies.
                slots = (
                    slots_for_profile(llm_profile, providers.settings)
                    if llm_profile is not None
                    else None
                )
                answer_result = generate_answer(providers, body.question, hits, slots)
                generations = answer_result.generations
                verified = verify(answer_result, hits)

        language = verified.language or default_locale
        latency_ms = round((time.monotonic() - started) * 1000)
        tokens_in, tokens_out, cost_usd, provider_slot, model = _summarize_usage(
            embed_cost, generations
        )
        assistant_text = "\n".join(statement["text"] for statement in verified.statements)
        retrieved = [
            {
                "chunk_id": str(hit.chunk_id),
                "document_id": str(hit.document_id),
                "page": hit.page,
                "similarity": hit.similarity,
                "score": hit.score,
            }
            for hit in hits
        ]

        if conversation_id is None:
            conversation_id = connection.execute(
                "INSERT INTO conversation (tenant_id, visitor_id, channel) "
                "VALUES (%s, %s, 'web_widget') RETURNING id",
                (tenant_id, visitor_id),
            ).fetchone()[0]

        connection.execute(
            "INSERT INTO message (tenant_id, conversation_id, role, text) "
            "VALUES (%s, %s, 'user', %s)",
            (tenant_id, conversation_id, body.question),
        )
        connection.execute(
            """
            INSERT INTO message (
                tenant_id, conversation_id, role, text, outcome, language,
                statements, sources, retrieved, provider_slot, model,
                tokens_in, tokens_out, cost_usd, latency_ms
            )
            VALUES (%s, %s, 'assistant', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                tenant_id,
                conversation_id,
                assistant_text,
                verified.outcome,
                language,
                Jsonb(verified.statements),
                Jsonb(verified.sources),
                Jsonb(retrieved),
                provider_slot,
                model,
                tokens_in,
                tokens_out,
                cost_usd,
                latency_ms,
            ),
        )
        # Commit before returning: FastAPI runs yield-dependency exits after sending the response.
        connection.commit()

        logger.info(
            "question handled outcome=%s latency_ms=%d slot=%s tokens_in=%s "
            "tokens_out=%s cost_usd=%.6f",
            verified.outcome,
            latency_ms,
            provider_slot,
            tokens_in,
            tokens_out,
            float(cost_usd),
        )

        # D-026 point 4: signed in the response only; the stored message keeps unsigned urls.
        expires_at = int(time.time()) + settings.visitor_token_ttl_hours * 3600

        def sign(entries: list[dict]) -> list[dict]:
            return [
                {**entry, "url": signed_url(entry["url"], tenant_id, secret, expires_at)}
                for entry in entries
            ]

        secret = settings.session_secret
        return MessageResponse(
            conversation_id=conversation_id,
            outcome=verified.outcome,
            language=language,
            statements=verified.statements,
            sources=sign(verified.sources),
            related=sign(verified.related),
            usage=MessageUsage(
                latency_ms=latency_ms,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=float(cost_usd),
                provider_slot=provider_slot,
            ),
        )


FILE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "private, no-store",
}


@app.get("/v1/documents/{document_id}/file")
def document_file(document_id: uuid.UUID, settings: SettingsDep, t: str = "") -> FileResponse:
    """The PDF behind a signed link (D-026); every refusal is the same 404."""
    tenant_id = read_file_token(t, document_id, settings.session_secret, int(time.time()))
    if tenant_id is None:
        raise HTTPException(status_code=404)
    with tenant_scope(tenant_id):
        with psycopg.connect(
            settings.database_url, connect_timeout=CONNECT_TIMEOUT_SECONDS
        ) as connection:
            set_tenant(connection, tenant_id)
            # Row-level security limits both tables to the signed tenant.
            row = connection.execute(
                """
                SELECT document.file_path
                FROM document JOIN tenant ON tenant.id = document.tenant_id
                WHERE document.id = %s AND document.status = 'ready'
                  AND (tenant.expires_at IS NULL OR tenant.expires_at > now())
                """,
                (document_id,),
            ).fetchone()
        if row is None or not row[0]:
            raise HTTPException(status_code=404)
        try:
            path = tenant_file(settings.data_dir, tenant_id, row[0])
        except ValueError:
            logger.warning("document file_path outside its tenant folder: %s", document_id)
            raise HTTPException(status_code=404) from None
        if not path.is_file():
            logger.warning("document file missing on disk: %s", document_id)
            raise HTTPException(status_code=404)
    return FileResponse(
        path,
        media_type="application/pdf",
        content_disposition_type="inline",
        filename=f"{document_id}.pdf",
        headers=FILE_HEADERS,
    )
