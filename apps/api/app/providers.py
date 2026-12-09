"""AI provider layer: answer slots and embeddings (architecture section 7, D-016, D-017, D-021)."""

import http.client
import json
import logging
import math
import os
import re
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pydantic import BaseModel, Field, TypeAdapter, field_validator, model_validator
from pydantic_settings import BaseSettings

logger = logging.getLogger(__name__)

# Keys a slot's reasoning_params may not set, so configuration cannot rewrite the request itself.
RESERVED_REQUEST_KEYS = frozenset(
    {"model", "messages", "max_tokens", "max_completion_tokens", "response_format", "stream", "n"}
)
# The T-002 rule for pre-call cost estimates (provider-limits.md); it errs high.
CHARS_PER_TOKEN = 4
MICRO_USD = 1_000_000
SCHEMA_NAME = "crosscheck_answer"
# Groq's Cloudflare refuses urllib's default "Python-urllib/x" with 403 (T-021a).
USER_AGENT = "crosscheck/0.1.0"
FREE_EMBED_WINDOW = timedelta(seconds=60)  # "the last 60 seconds", architecture section 7
PAID_SCOPE = "paid_usd_micro"
FREE_EMBED_SCOPE = "embed_free_texts"

OK, LIMIT, FAILURE = "ok", "limit", "failure"


# --- Configuration --------------------------------------------------------------------------


class Slot(BaseModel):
    name: str = Field(min_length=1)
    base_url: str = Field(min_length=1)
    model: str = Field(min_length=1)
    api_key_env: str = Field(min_length=1)
    paid: bool
    price_in: float = Field(ge=0, allow_inf_nan=False)
    price_out: float = Field(ge=0, allow_inf_nan=False)
    reasoning_params: dict[str, Any] = Field(default_factory=dict)
    max_output_tokens: int | None = Field(default=None, gt=0)

    @field_validator("reasoning_params")
    @classmethod
    def no_reserved_keys(cls, value: dict[str, Any]) -> dict[str, Any]:
        clash = RESERVED_REQUEST_KEYS & value.keys()
        if clash:
            raise ValueError(f"may not set {sorted(clash)}")
        return value


def _check_slot_list(slots: list[Slot]) -> list[Slot]:
    if not slots:
        raise ValueError("at least one slot is required")
    names = [slot.name for slot in slots]
    if len(set(names)) != len(names):
        raise ValueError("slot names must be unique")
    return slots


class ProviderSettings(BaseSettings):
    """Provider configuration, kept apart from the API's Settings (D-021)."""

    llm_slots: list[Slot]
    llm_pin_slot: str | None = None
    llm_slot_cooldown_seconds: float = Field(gt=0, allow_inf_nan=False)
    llm_request_timeout_seconds: float = Field(gt=0, allow_inf_nan=False)
    answer_max_output_tokens: int = Field(600, gt=0)
    paid_daily_cap_usd: float = Field(0.50, ge=0, allow_inf_nan=False)
    paid_max_request_usd: float = Field(0.01, ge=0, allow_inf_nan=False)
    embed_base_url: str = Field(min_length=1)
    embed_model: str = Field(min_length=1)
    embed_dim: int = Field(768, gt=0)
    embed_batch_size: int = Field(50, ge=1, le=100)
    embed_paid_price_in: float = Field(ge=0, allow_inf_nan=False)
    embed_free_texts_per_minute: int = Field(90, ge=0)
    global_embed_calls_per_day: int = Field(700, ge=0)

    @field_validator("llm_pin_slot", mode="before")
    @classmethod
    def blank_pin_is_none(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def check_slots(self) -> "ProviderSettings":
        _check_slot_list(self.llm_slots)
        if self.llm_pin_slot and self.llm_pin_slot not in {slot.name for slot in self.llm_slots}:
            raise ValueError("llm_pin_slot must name a slot of llm_slots")
        return self


def slots_for_profile(llm_profile: object, settings: ProviderSettings) -> list[Slot]:
    """A tenant's own slots when it has a profile, else the global ones (R-LLM-06)."""
    if llm_profile is None:
        return settings.llm_slots
    return _check_slot_list(TypeAdapter(list[Slot]).validate_python(llm_profile))


# --- HTTP -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes


class TransportError(Exception):
    """The request got no HTTP answer (network failure or timeout)."""


Transport = Callable[[str, dict[str, str], dict, float], HttpResponse]


def urllib_transport(url: str, headers: dict[str, str], body: dict, timeout: float) -> HttpResponse:
    request = Request(
        url,
        data=json.dumps(body).encode(),
        method="POST",
        headers={**headers, "Content-Type": "application/json", "User-Agent": USER_AGENT},
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            lowered = {name.lower(): value for name, value in response.headers.items()}
            return HttpResponse(response.status, lowered, response.read())
    except HTTPError as error:
        lowered = {name.lower(): value for name, value in (error.headers or {}).items()}
        try:
            raw = error.read() or b""
        except (OSError, http.client.HTTPException):
            raw = b""
        finally:
            error.close()
        return HttpResponse(error.code, lowered, raw)
    except (OSError, http.client.HTTPException) as error:
        # Only the error type: the message may echo request details, never the key.
        raise TransportError(type(error).__name__) from None


# --- Usage counters -------------------------------------------------------------------------


class UsageStore(Protocol):
    def paid_spent_micro_usd(self, now: datetime) -> int: ...
    def reserve_paid(self, micro_usd: int, cap_micro_usd: int, now: datetime) -> bool: ...
    def adjust_paid(self, delta_micro_usd: int, now: datetime) -> None: ...
    def reserve_free_embed(
        self, texts: int, per_day: int, per_minute: int, now: datetime
    ) -> bool: ...


def _day_start(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


class PgUsageStore:
    """Paid spend per UTC day and free-key embedding counts, in `usage_counter` (D-021)."""

    def __init__(self, connect: Callable[[], Any]):
        self._connect = connect

    def paid_spent_micro_usd(self, now: datetime) -> int:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT count FROM usage_counter WHERE scope = %s AND key = 'day' "
                "AND window_start = %s",
                (PAID_SCOPE, _day_start(now)),
            ).fetchone()
        return row[0] if row else 0

    def reserve_paid(self, micro_usd: int, cap_micro_usd: int, now: datetime) -> bool:
        if micro_usd > cap_micro_usd:
            return False
        # One statement: the row lock of ON CONFLICT keeps concurrent reservations under the cap.
        with self._connect() as connection:
            row = connection.execute(
                "INSERT INTO usage_counter (scope, key, window_start, count) "
                "VALUES (%s, 'day', %s, %s) "
                "ON CONFLICT (scope, key, window_start) DO UPDATE "
                "SET count = usage_counter.count + EXCLUDED.count "
                "WHERE usage_counter.count + EXCLUDED.count <= %s "
                "RETURNING count",
                (PAID_SCOPE, _day_start(now), micro_usd, cap_micro_usd),
            ).fetchone()
        return row is not None

    def adjust_paid(self, delta_micro_usd: int, now: datetime) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO usage_counter (scope, key, window_start, count) "
                "VALUES (%s, 'day', %s, GREATEST(%s, 0)) "
                "ON CONFLICT (scope, key, window_start) DO UPDATE "
                "SET count = GREATEST(usage_counter.count + %s, 0)",
                (PAID_SCOPE, _day_start(now), delta_micro_usd, delta_micro_usd),
            )

    def reserve_free_embed(self, texts: int, per_day: int, per_minute: int, now: datetime) -> bool:
        day = _day_start(now)
        second = now.astimezone(UTC).replace(microsecond=0)
        # Per-second buckets; counting buckets newer than 61 s ago never lets more than
        # per_minute texts through in any real 60 seconds.
        window_floor = second - FREE_EMBED_WINDOW - timedelta(seconds=1)
        with self._connect() as connection:
            connection.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (FREE_EMBED_SCOPE,))
            day_count = connection.execute(
                "SELECT COALESCE(SUM(count), 0) FROM usage_counter "
                "WHERE scope = %s AND key = 'day' AND window_start = %s",
                (FREE_EMBED_SCOPE, day),
            ).fetchone()[0]
            minute_count = connection.execute(
                "SELECT COALESCE(SUM(count), 0) FROM usage_counter "
                "WHERE scope = %s AND key = 'second' AND window_start > %s",
                (FREE_EMBED_SCOPE, window_floor),
            ).fetchone()[0]
            if day_count + texts > per_day or minute_count + texts > per_minute:
                return False
            for key, window_start in (("day", day), ("second", second)):
                connection.execute(
                    "INSERT INTO usage_counter (scope, key, window_start, count) "
                    "VALUES (%s, %s, %s, %s) "
                    "ON CONFLICT (scope, key, window_start) DO UPDATE "
                    "SET count = usage_counter.count + EXCLUDED.count",
                    (FREE_EMBED_SCOPE, key, window_start, texts),
                )
        return True


# --- Results and errors ---------------------------------------------------------------------


class LimitReached(Exception):
    """A spending cap blocks the call (R-LLM-03)."""


class ProviderError(Exception):
    """The provider did not give a usable answer."""


@dataclass(frozen=True)
class Generation:
    outcome: Literal["ok", "limit_reached", "error"]
    slot: str | None = None
    model: str | None = None
    content: str | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float = 0.0
    latency_ms: int | None = None


@dataclass(frozen=True)
class EmbedResult:
    vector: list[float]
    key: Literal["free", "paid"]
    cost_usd: float


class _Unavailable(Exception):
    """HTTP 429, 5xx or no answer: worth trying elsewhere."""


def _micro(tokens_times_price: float) -> int:
    # Price is USD per million tokens, so tokens x price is already micro-dollars; round up.
    return max(0, math.ceil(tokens_times_price - 1e-9))


def _estimate_tokens(texts: list[str]) -> int:
    return math.ceil(sum(len(text) for text in texts) / CHARS_PER_TOKEN)


def _token_counts(usage: object, *names: str) -> tuple[int, ...] | None:
    """Reported token counts, or None when usage is missing or not plain non-negative ints."""
    if not isinstance(usage, dict):
        return None
    values = tuple(usage.get(name) for name in names)
    if all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in values):
        return values
    return None


def _utcnow() -> datetime:
    return datetime.now(UTC)


_DAILY_MARKERS = ("per day", "perday", "daily")
_GROQ_WAIT = re.compile(r"try again in ((?:\d+(?:\.\d+)?(?:ms|h|m|s))+)")
_GROQ_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")
_GOOGLE_DELAY = re.compile(r'"retrydelay"\s*:\s*"(\d+(?:\.\d+)?)s"')
_UNIT_SECONDS = {"h": 3600, "m": 60, "s": 1, "ms": 0.001}


def _reported_wait_seconds(response: HttpResponse, text: str) -> list[float]:
    waits = []
    retry_after = response.headers.get("retry-after", "").strip()
    try:
        waits.append(float(retry_after))
    except ValueError:
        pass
    for match in _GROQ_WAIT.finditer(text):
        waits.append(
            sum(float(n) * _UNIT_SECONDS[unit] for n, unit in _GROQ_PART.findall(match.group(1)))
        )
    waits.extend(float(seconds) for seconds in _GOOGLE_DELAY.findall(text))
    return [wait for wait in waits if math.isfinite(wait) and wait > 0]


# --- The layer ------------------------------------------------------------------------------


class ProviderLayer:
    """generate() over the answer slots and embed_query()/embed_documents() (architecture 7)."""

    def __init__(
        self,
        settings: ProviderSettings,
        store: UsageStore,
        transport: Transport = urllib_transport,
        now: Callable[[], datetime] = _utcnow,
        environ: Mapping[str, str] = os.environ,
    ):
        self.settings = settings
        self.store = store
        self.transport = transport
        self.now = now
        self.environ = environ
        self._resting_until: dict[str, datetime] = {}
        self._turn = 0
        self._lock = threading.Lock()

    # Rest state lives in this process (one API process, architecture section 8).

    def _is_resting(self, slot: Slot, now: datetime) -> bool:
        until = self._resting_until.get(slot.name)
        return until is not None and now < until

    def _rest(self, slot: Slot, until: datetime) -> None:
        with self._lock:
            current = self._resting_until.get(slot.name)
            self._resting_until[slot.name] = max(until, current) if current else until

    def _cooldown_end(self, now: datetime) -> datetime:
        return now + timedelta(seconds=self.settings.llm_slot_cooldown_seconds)

    def _rate_limit_end(self, response: HttpResponse, now: datetime) -> datetime:
        cooldown_end = self._cooldown_end(now)
        text = response.body.decode("utf-8", "replace").lower()
        if not any(marker in text for marker in _DAILY_MARKERS):
            return cooldown_end
        reset = _day_start(now) + timedelta(days=1)
        waits = _reported_wait_seconds(response, text)
        if waits:
            try:
                reset = now + timedelta(seconds=max(waits))
            except OverflowError:
                pass  # an absurd reported wait: fall back to 00:00 UTC
        return max(reset, cooldown_end)

    def _caps(self) -> tuple[int, int]:
        return (
            round(self.settings.paid_max_request_usd * MICRO_USD),
            round(self.settings.paid_daily_cap_usd * MICRO_USD),
        )

    def _reserve(self, micro_usd: int, now: datetime) -> bool:
        per_request, per_day = self._caps()
        return micro_usd <= per_request and self.store.reserve_paid(micro_usd, per_day, now)

    # Answers

    def generate(
        self, messages: list[dict], schema: dict, slots: list[Slot] | None = None
    ) -> Generation:
        active = self.settings.llm_slots if slots is None else slots
        pin = self.settings.llm_pin_slot if slots is None else None
        kinds: list[str] = []

        def run(candidates: list[Slot]) -> Generation | None:
            for slot in candidates:
                result, kind = self._attempt(slot, messages, schema)
                if result is not None:
                    return result
                kinds.append(kind)
            return None

        if pin:
            result = run([slot for slot in active if slot.name == pin])
        else:
            free = [slot for slot in active if not slot.paid]
            with self._lock:
                start = self._turn % len(free) if free else 0
                self._turn += 1
            result = run(free[start:] + free[:start])
            if result is None and all(self._is_resting(slot, self.now()) for slot in free):
                result = run([slot for slot in active if slot.paid])

        if result is not None:
            return result
        return Generation(outcome="error" if FAILURE in kinds else "limit_reached")

    def _attempt(self, slot: Slot, messages: list[dict], schema: dict):
        now = self.now()
        if self._is_resting(slot, now):
            return None, LIMIT
        key = self.environ.get(slot.api_key_env)
        if not key:
            logger.warning("slot %s skipped: %s is not set", slot.name, slot.api_key_env)
            return None, FAILURE

        max_tokens = slot.max_output_tokens or self.settings.answer_max_output_tokens
        body = {
            "model": slot.model,
            "messages": messages,
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": SCHEMA_NAME, "strict": True, "schema": schema},
            },
            "max_tokens": max_tokens,
            **slot.reasoning_params,
        }

        reserved = 0
        if slot.paid:
            texts = [str(message.get("content", "")) for message in messages] + [json.dumps(schema)]
            reserved = _micro(_estimate_tokens(texts) * slot.price_in + max_tokens * slot.price_out)
            if not self._reserve(reserved, now):
                return None, LIMIT

        def release() -> None:
            if reserved:
                self.store.adjust_paid(-reserved, now)

        started = time.monotonic()
        try:
            response = self.transport(
                f"{slot.base_url.rstrip('/')}/chat/completions",
                {"Authorization": f"Bearer {key}"},
                body,
                self.settings.llm_request_timeout_seconds,
            )
        except TransportError as error:
            logger.warning("slot %s: no answer (%s)", slot.name, error)
            release()
            self._rest(slot, self._cooldown_end(self.now()))
            return None, FAILURE
        latency_ms = round((time.monotonic() - started) * 1000)
        # Rests start when the call ended; spend stays on the day of its reservation (now).
        ended = self.now()

        if response.status == 429:
            logger.warning("slot %s: rate limited", slot.name)
            release()
            self._rest(slot, self._rate_limit_end(response, ended))
            return None, LIMIT
        if response.status >= 500:
            logger.warning("slot %s: HTTP %s", slot.name, response.status)
            release()
            self._rest(slot, self._cooldown_end(ended))
            return None, FAILURE
        content, usage = None, None
        if response.status == 200:
            try:
                data = json.loads(response.body)
                content = data["choices"][0]["message"]["content"]
                usage = data.get("usage")
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                content = None
        if not isinstance(content, str):
            logger.warning("slot %s: unusable answer, HTTP %s", slot.name, response.status)
            release()
            return None, FAILURE

        counts = _token_counts(usage, "prompt_tokens", "completion_tokens")
        tokens_in, tokens_out = counts if counts else (None, None)
        cost = 0
        if slot.paid:
            cost = reserved
            if tokens_in is not None:
                cost = _micro(tokens_in * slot.price_in + tokens_out * slot.price_out)
                self.store.adjust_paid(cost - reserved, now)
        generation = Generation(
            outcome="ok",
            slot=slot.name,
            model=slot.model,
            content=content,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost / MICRO_USD,
            latency_ms=latency_ms,
        )
        return generation, OK

    # Embeddings

    def embed_query(self, text: str) -> EmbedResult:
        """Free key first, paid key at once when the free one is limited or fails (D-017)."""
        now = self.now()
        settings = self.settings
        free_key = self.environ.get("EMBED_API_KEY")
        if free_key and self.store.reserve_free_embed(
            1, settings.global_embed_calls_per_day, settings.embed_free_texts_per_minute, now
        ):
            try:
                vectors, _ = self._embed_call(free_key, [text])
                return EmbedResult(vectors[0], "free", 0.0)
            except (_Unavailable, TransportError):
                logger.warning("free embedding key unavailable, using the paid key")
        vectors, cost = self._paid_embed([text], now)
        return EmbedResult(vectors[0], "paid", cost / MICRO_USD)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Indexing: paid key only, in batches of embed_batch_size (D-017)."""
        size = self.settings.embed_batch_size
        vectors: list[list[float]] = []
        for start in range(0, len(texts), size):
            batch, _ = self._paid_embed(texts[start : start + size], self.now())
            vectors.extend(batch)
        return vectors

    def _paid_embed(self, texts: list[str], now: datetime) -> tuple[list[list[float]], int]:
        key = self.environ.get("EMBED_PAID_API_KEY")
        if not key:
            raise ProviderError("EMBED_PAID_API_KEY is not set")
        reserved = _micro(_estimate_tokens(texts) * self.settings.embed_paid_price_in)
        if not self._reserve(reserved, now):
            raise LimitReached("paid spending cap")
        try:
            vectors, tokens = self._embed_call(key, texts)
        except (_Unavailable, TransportError) as error:
            self.store.adjust_paid(-reserved, now)
            raise ProviderError("paid embedding request failed") from error
        except ProviderError:
            self.store.adjust_paid(-reserved, now)
            raise
        cost = reserved
        if tokens is not None:
            cost = _micro(tokens * self.settings.embed_paid_price_in)
            self.store.adjust_paid(cost - reserved, now)
        return vectors, cost

    def _embed_call(self, key: str, texts: list[str]) -> tuple[list[list[float]], int | None]:
        settings = self.settings
        response = self.transport(
            f"{settings.embed_base_url.rstrip('/')}/embeddings",
            {"Authorization": f"Bearer {key}"},
            {"model": settings.embed_model, "input": texts, "dimensions": settings.embed_dim},
            settings.llm_request_timeout_seconds,
        )
        if response.status == 429 or response.status >= 500:
            raise _Unavailable(response.status)
        if response.status != 200:
            raise ProviderError(f"embedding request failed with HTTP {response.status}")
        try:
            data = json.loads(response.body)
            items = sorted(data["data"], key=lambda item: item["index"])
            vectors = [[float(value) for value in item["embedding"]] for item in items]
            usage = data.get("usage")
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise ProviderError("unreadable embedding response") from error
        if len(vectors) != len(texts) or any(len(v) != settings.embed_dim for v in vectors):
            raise ProviderError("embedding response has the wrong count or size")
        counts = _token_counts(usage, "prompt_tokens")
        return vectors, counts[0] if counts else None
