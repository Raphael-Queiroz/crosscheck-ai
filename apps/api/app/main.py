import logging
import threading
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from typing import Annotated, Literal, TypeVar

import anyio
import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app import sandbox
from app.config import Settings, get_settings, get_worker_settings
from app.db import CONNECT_TIMEOUT_SECONDS, ping
from app.files import RedactFileTokens, read_file_token, signed_url, tenant_file
from app.ingest import Ingestor, run_worker
from app.logs import configure_logging, tenant_scope
from app.pipeline import answer_question
from app.pipeline import summarize_usage as _summarize_usage
from app.providers import PgUsageStore, ProviderLayer, ProviderSettings
from app.quality import QUALITY_STATEMENT, load_latest_results
from app.tenancy import set_tenant
from app.turnstile import verify_turnstile
from app.verify import Outcome
from app.visitors import hash_ip, issue_token, verify_token

configure_logging()
# D-026 point 5: a signed file link is a credential; keep it out of the access log.
if not any(isinstance(f, RedactFileTokens) for f in logging.getLogger("uvicorn.access").filters):
    logging.getLogger("uvicorn.access").addFilter(RedactFileTokens())
logger = logging.getLogger(__name__)

_DepResult = TypeVar("_DepResult")


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Start the background ingestion worker for the life of the API process (D-037)."""

    def resolve(dep: Callable[[], _DepResult]) -> _DepResult:
        return application.dependency_overrides.get(dep, dep)()

    worker_settings = resolve(get_worker_settings)
    settings = resolve(get_settings)
    providers = resolve(get_providers)
    ingestor = Ingestor(
        worker_settings.database_url_maintenance,
        settings.database_url,
        data_dir=settings.data_dir,
        embed=providers.embed_documents,
        embedding_model=providers.settings.embed_model,
        chunk_chars=settings.chunk_chars,
        chunk_overlap=settings.chunk_overlap,
    )
    stop_event = threading.Event()
    worker = threading.Thread(
        target=run_worker,
        args=(ingestor, stop_event, worker_settings.worker_poll_seconds),
        name="ingest-worker",
        daemon=True,
    )
    worker.start()
    try:
        yield
    finally:
        stop_event.set()
        worker.join()


app = FastAPI(title="API", lifespan=lifespan)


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


class AllowedOriginsResponse(BaseModel):
    allowed_origins: list[str]


class QualityMetricResponse(BaseModel):
    count: int
    n: int
    rate: int | float | None
    low: int | float | None
    high: int | float | None


class QualityCrossLanguageMetricResponse(BaseModel):
    count: int
    n: int


class QualityResultResponse(BaseModel):
    tenant: str
    date: str
    answer_models: list[str]
    embedding_model: str
    golden_version: str
    items: int
    metrics: dict[str, QualityMetricResponse]
    disagreements: int
    cross_language: dict[str, QualityCrossLanguageMetricResponse]


class QualityResponse(BaseModel):
    statement: str
    results: list[QualityResultResponse]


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


class CreateSandboxRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    accept_notice: Literal[True]
    locale: Literal["en", "pt"] = "en"

    @field_validator("accept_notice", mode="before")
    @classmethod
    def require_literal_true(cls, value: object) -> object:
        # In Python `1 == True`; accept only the JSON boolean `true` (R-SBX-01).
        if value is not True:
            raise ValueError("accept_notice must be true")
        return value


class CreateSandboxResponse(BaseModel):
    key: str
    expires_at: str


class SandboxFileResponse(BaseModel):
    id: str
    title: str
    status: Literal["pending", "processing", "ready", "failed"]
    failure_reason: str | None
    page_count: int | None
    char_count: int | None
    created_at: str


class SandboxBudgetBucket(BaseModel):
    used: int
    max: int


class SandboxBudgetResponse(BaseModel):
    files: SandboxBudgetBucket
    pages: SandboxBudgetBucket
    chars: SandboxBudgetBucket


class SandboxStatusResponse(BaseModel):
    key: str
    expires_at: str
    files: list[SandboxFileResponse]
    budget: SandboxBudgetResponse


class SandboxDocumentResponse(BaseModel):
    id: str
    title: str
    status: Literal["pending"]
    page_count: int
    char_count: int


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


@dataclass(frozen=True)
class TenantContext:
    connection: psycopg.Connection
    tenant_id: uuid.UUID


def tenant_connection(
    key: str,
    settings: SettingsDep,
    _visitor: VisitorDep,
) -> Iterator[TenantContext]:
    """A connection scoped to the tenant of `key`; the token is checked first, then the key."""
    with psycopg.connect(
        settings.database_url, connect_timeout=CONNECT_TIMEOUT_SECONDS
    ) as connection:
        tenant_id = connection.execute("SELECT resolve_tenant(%s)", (key,)).fetchone()[0]
        if tenant_id is None:
            raise HTTPException(status_code=404)
        set_tenant(connection, tenant_id)
        yield TenantContext(connection=connection, tenant_id=tenant_id)


TenantConnection = Annotated[TenantContext, Depends(tenant_connection)]


def _validate_question(question: str, max_chars: int) -> None:
    """Reject blank, oversized or NUL-containing questions before any provider call (D-025)."""
    if not question.strip():
        raise HTTPException(status_code=422, detail="question must not be blank")
    if len(question) > max_chars:
        raise HTTPException(status_code=422, detail="question exceeds maximum length")
    if "\x00" in question:
        raise HTTPException(status_code=422, detail="question must not contain NUL characters")


@app.get("/v1/assistants/{key}")
def assistant_config(tenant: TenantConnection) -> AssistantConfig:
    with tenant_scope(tenant.tenant_id):
        row = tenant.connection.execute(
            "SELECT name, default_locale, modules FROM tenant WHERE id = %s",
            (tenant.tenant_id,),
        ).fetchone()
        if row is None:  # deleted between resolve_tenant and this read
            raise HTTPException(status_code=404)
        name, locale, modules = row
        return AssistantConfig(
            name=name,
            locale=locale,
            suggested_questions=modules.get("suggested_questions") or [],
            notices=modules.get("notices") or [],
        )


@app.get("/v1/assistants/{key}/allowed-origins")
def assistant_allowed_origins(key: str, settings: SettingsDep) -> AllowedOriginsResponse:
    """Public allowed_origins list for the embed page's frame-ancestors header (D-035)."""
    with psycopg.connect(
        settings.database_url, connect_timeout=CONNECT_TIMEOUT_SECONDS
    ) as connection:
        tenant_id = connection.execute("SELECT resolve_tenant(%s)", (key,)).fetchone()[0]
        if tenant_id is None:
            raise HTTPException(status_code=404)
        with tenant_scope(tenant_id):
            set_tenant(connection, tenant_id)
            row = connection.execute(
                "SELECT allowed_origins FROM tenant WHERE id = %s",
                (tenant_id,),
            ).fetchone()
            if row is None:  # deleted between resolve_tenant and this read
                raise HTTPException(status_code=404)
            return AllowedOriginsResponse(allowed_origins=list(row[0]))


@app.post("/v1/assistants/{key}/messages")
def create_message(
    body: MessageRequest,
    visitor_id: VisitorDep,
    tenant: TenantConnection,
    settings: SettingsDep,
    providers: ProvidersDep,
) -> MessageResponse:
    started = time.monotonic()
    connection = tenant.connection
    tenant_id = tenant.tenant_id

    with tenant_scope(tenant_id):
        row = connection.execute(
            "SELECT default_locale, llm_profile FROM tenant WHERE id = %s",
            (tenant_id,),
        ).fetchone()
        if row is None:  # deleted between resolve_tenant and this read
            raise HTTPException(status_code=404)
        default_locale, llm_profile = row

        _validate_question(body.question, settings.question_max_chars)

        conversation_id = body.conversation_id
        if conversation_id is not None:
            exists = connection.execute(
                "SELECT 1 FROM conversation WHERE id = %s AND tenant_id = %s AND visitor_id = %s",
                (conversation_id, tenant_id, visitor_id),
            ).fetchone()
            if exists is None:
                raise HTTPException(status_code=404)

        pipeline_result = answer_question(
            connection, tenant_id, llm_profile, body.question, settings, providers
        )
        verified = pipeline_result.verified
        hits = pipeline_result.hits
        generations = pipeline_result.generations
        embed_cost = pipeline_result.embed_cost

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
            row = connection.execute(
                """
                SELECT document.file_path
                FROM document JOIN tenant ON tenant.id = document.tenant_id
                WHERE document.id = %s AND document.tenant_id = %s AND document.status = 'ready'
                  AND (tenant.expires_at IS NULL OR tenant.expires_at > now())
                """,
                (document_id, tenant_id),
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


def _log_and_reply_sandbox_refusal(
    tenant_id: uuid.UUID, refusal: sandbox.SandboxRefusal
) -> JSONResponse:
    if refusal.status_code >= 500:
        logger.error(
            "sandbox upload refused reason=%s tenant_id=%s detail=%s",
            refusal.reason,
            tenant_id,
            refusal.log_detail or "os_error",
        )
    else:
        logger.info(
            "sandbox upload refused reason=%s tenant_id=%s",
            refusal.reason,
            tenant_id,
        )
    headers = {"Retry-After": str(refusal.retry_after)} if refusal.retry_after is not None else None
    return JSONResponse(
        status_code=refusal.status_code,
        content={"reason": refusal.reason},
        headers=headers,
    )


@app.post("/v1/sandboxes", status_code=201)
def create_sandbox(
    body: CreateSandboxRequest,
    visitor_id: VisitorDep,
    settings: SettingsDep,
) -> CreateSandboxResponse:
    """Create a temporary sandbox tenant after the visitor accepts the notice (R-SBX-01)."""
    tenant_id = uuid.uuid4()
    with tenant_scope(tenant_id):
        try:
            with psycopg.connect(
                settings.database_url, connect_timeout=CONNECT_TIMEOUT_SECONDS
            ) as connection:
                set_tenant(connection, tenant_id)
                created = sandbox.create_sandbox(
                    connection,
                    tenant_id=tenant_id,
                    visitor_id=visitor_id,
                    locale=body.locale,
                    ttl_hours=settings.sbx_ttl_hours,
                )
        except psycopg.errors.ForeignKeyViolation:
            raise _unauthorized() from None
    return CreateSandboxResponse(key=created.key, expires_at=created.expires_at)


@app.get("/v1/sandboxes/{key}")
def sandbox_status(
    key: str,
    visitor_id: VisitorDep,
    settings: SettingsDep,
) -> SandboxStatusResponse:
    """Return a trial's files and remaining budgets to its owning visitor (D-037 point 8)."""
    if "\x00" in key:
        raise HTTPException(status_code=404)
    with psycopg.connect(
        settings.database_url, connect_timeout=CONNECT_TIMEOUT_SECONDS
    ) as connection:
        tenant_id = connection.execute("SELECT resolve_tenant(%s)", (key,)).fetchone()[0]
        if tenant_id is None:
            raise HTTPException(status_code=404)
        set_tenant(connection, tenant_id)
        try:
            status = sandbox.get_sandbox_status(
                connection,
                tenant_id=tenant_id,
                visitor_id=visitor_id,
                key=key,
                max_files=settings.sbx_max_files,
                max_pages_total=settings.sbx_max_pages_total,
                max_chars_total=settings.sbx_max_chars_total,
            )
        except sandbox.SandboxNotFoundError:
            raise HTTPException(status_code=404) from None
    return SandboxStatusResponse(
        key=status.key,
        expires_at=status.expires_at,
        files=[
            SandboxFileResponse(
                id=item.id,
                title=item.title,
                status=item.status,
                failure_reason=item.failure_reason,
                page_count=item.page_count,
                char_count=item.char_count,
                created_at=item.created_at,
            )
            for item in status.files
        ],
        budget=SandboxBudgetResponse(
            files=SandboxBudgetBucket(**status.budget["files"]),
            pages=SandboxBudgetBucket(**status.budget["pages"]),
            chars=SandboxBudgetBucket(**status.budget["chars"]),
        ),
    )


@app.post("/v1/sandboxes/{key}/documents", status_code=201)
async def upload_sandbox_document(
    key: str,
    request: Request,
    visitor_id: VisitorDep,
    settings: SettingsDep,
) -> SandboxDocumentResponse:
    """Validate and store one trial PDF in R-SBX-03 order without touching disk before step 11."""
    if "\x00" in key:
        raise HTTPException(status_code=404)

    def _resolve_and_snapshot() -> tuple[uuid.UUID, sandbox.TrialBudget]:
        with psycopg.connect(
            settings.database_url, connect_timeout=CONNECT_TIMEOUT_SECONDS
        ) as connection:
            tenant_id = connection.execute("SELECT resolve_tenant(%s)", (key,)).fetchone()[0]
            if tenant_id is None:
                raise sandbox.SandboxNotFoundError
            set_tenant(connection, tenant_id)
            budget = sandbox.load_sandbox_budget(
                connection, tenant_id=tenant_id, visitor_id=visitor_id
            )
            return tenant_id, budget

    try:
        tenant_id, budget = await anyio.to_thread.run_sync(
            _resolve_and_snapshot, abandon_on_cancel=False
        )
    except sandbox.SandboxNotFoundError:
        raise HTTPException(status_code=404) from None

    with tenant_scope(tenant_id):
        try:
            if budget.files_used >= settings.sbx_max_files:
                raise sandbox.SandboxRefusal(422, "too_many_files")

            upload = await sandbox.parse_multipart_upload(
                content_length_headers=request.headers.getlist("content-length"),
                content_type=request.headers.get("content-type"),
                stream=request.stream(),
                max_bytes=settings.sbx_max_file_mb * sandbox.BYTES_PER_MIB,
            )

            if not upload.data.startswith(sandbox.PDF_MAGIC):
                raise sandbox.SandboxRefusal(422, "not_pdf")

            def _validate_pdf() -> sandbox.PdfStats:
                return sandbox.validate_pdf_bytes(
                    upload.data,
                    pages_used=budget.pages_used,
                    chars_used=budget.chars_used,
                    max_pages_per_file=settings.sbx_max_pages_per_file,
                    max_pages_total=settings.sbx_max_pages_total,
                    max_chars_per_page=settings.sbx_max_chars_per_page,
                    max_chars_total=settings.sbx_max_chars_total,
                    parse_timeout_seconds=settings.sbx_parse_timeout_seconds,
                )

            stats = await anyio.to_thread.run_sync(_validate_pdf, abandon_on_cancel=False)
            title = sandbox.sanitize_title(upload.filename)

            def _commit_upload() -> sandbox.StoredDocument:
                with psycopg.connect(
                    settings.database_url, connect_timeout=CONNECT_TIMEOUT_SECONDS
                ) as connection:
                    set_tenant(connection, tenant_id)
                    return sandbox.store_sandbox_document(
                        connection,
                        tenant_id=tenant_id,
                        visitor_id=visitor_id,
                        data_dir=settings.data_dir,
                        data=upload.data,
                        title=title,
                        page_count=stats.page_count,
                        char_count=stats.char_count,
                        max_files=settings.sbx_max_files,
                        max_pages_total=settings.sbx_max_pages_total,
                        max_chars_total=settings.sbx_max_chars_total,
                        global_upload_chars_per_day=settings.global_upload_chars_per_day,
                    )

            stored = await anyio.to_thread.run_sync(_commit_upload, abandon_on_cancel=False)
        except sandbox.SandboxNotFoundError:
            raise HTTPException(status_code=404) from None
        except sandbox.SandboxRefusal as refusal:
            return _log_and_reply_sandbox_refusal(tenant_id, refusal)

    return SandboxDocumentResponse(
        id=stored.id,
        title=stored.title,
        status="pending",
        page_count=stored.page_count,
        char_count=stored.char_count,
    )


@app.get("/v1/quality")
def quality(settings: SettingsDep) -> QualityResponse:
    """Latest complete evaluation summary per showcase tenant (R-UI-05, R-EVL-05..07, D-040)."""
    return QualityResponse(
        statement=QUALITY_STATEMENT,
        results=load_latest_results(settings.eval_results_dir),
    )
