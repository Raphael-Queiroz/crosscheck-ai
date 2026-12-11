"""AI provider layer: answer slots and embeddings (arch 7, D-016, D-017, D-021, D-034, D-037)."""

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
from urllib.parse import quote, quote_plus, unquote, urlsplit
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
# Maximum value of Postgres `int` (int4), the column type of `usage_counter.count`.
POSTGRES_INT_MAX = 2_147_483_647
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
    provider_error_max_chars: int = Field(200, gt=0)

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
            try:
                raw = response.read()
            except (OSError, http.client.HTTPException):
                if response.status == 200:
                    return HttpResponse(200, lowered, b"")
                raise
            return HttpResponse(response.status, lowered, raw)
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
                "VALUES (%s, 'day', %s, LEAST(GREATEST(%s::bigint, 0), %s)::int) "
                "ON CONFLICT (scope, key, window_start) DO UPDATE "
                "SET count = LEAST(GREATEST(usage_counter.count::bigint + %s::bigint, 0), %s)::int",
                (
                    PAID_SCOPE,
                    _day_start(now),
                    delta_micro_usd,
                    POSTGRES_INT_MAX,
                    delta_micro_usd,
                    POSTGRES_INT_MAX,
                ),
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


class PaidEmbedResting(LimitReached):
    """The paid embedding key is resting after a call with no answer (D-037)."""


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
    """HTTP 429/5xx (releases a paid reservation) or no answer (keeps it, D-034)."""

    def __init__(self, detail: str, *, no_answer: bool = False):
        super().__init__(detail)
        self.no_answer = no_answer


class _EmbedFailure(Exception):
    """Embedding response failed with a formatted, scrubbed detail string."""

    def __init__(self, detail: str, *, status_200: bool = False, tokens: int | None = None):
        super().__init__(detail)
        self.detail = detail
        self.status_200 = status_200
        self.tokens = tokens


def _micro(tokens_times_price: float) -> int:
    # Price is USD per million tokens, so tokens x price is already micro-dollars; round up.
    return max(0, math.ceil(tokens_times_price - 1e-9))


def _checked_micro(terms: tuple[tuple[int, float], ...]) -> int | None:
    """Micro-USD cost for (tokens, price) pairs, or None if non-finite or past int4 range."""
    try:
        total = sum(tokens * price for tokens, price in terms)
    except OverflowError:
        return None
    if not math.isfinite(total) or total < 0 or total > POSTGRES_INT_MAX:
        return None
    cost = _micro(total)
    return cost if 0 <= cost <= POSTGRES_INT_MAX else None


def _estimate_tokens(texts: list[str]) -> int:
    return math.ceil(sum(len(text) for text in texts) / CHARS_PER_TOKEN)


def _token_counts(
    usage: object, *names: str, non_empty_input: bool = False
) -> tuple[int, ...] | None:
    """Reported token counts, or None when missing, out of int4 range, or zero for input."""
    if not isinstance(usage, dict):
        return None
    values = tuple(usage.get(name) for name in names)
    if not all(
        isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= POSTGRES_INT_MAX
        for v in values
    ):
        return None
    if non_empty_input and values and values[0] == 0:
        return None
    return values


_URL_USERINFO_RE = re.compile(r"([a-zA-Z][a-zA-Z0-9+.-]*://)[^/\s]+@")
_PCT_HEX_RE = re.compile(r"%[0-9A-F]{2}")


def _extract_error_message(payload: object) -> str | None:
    """Read `error.message` from `{error: {message}}` or `[{error: {message}}]`."""
    candidates = payload if isinstance(payload, list) else [payload]
    for item in candidates:
        if not isinstance(item, dict):
            continue
        err = item.get("error")
        if isinstance(err, dict):
            message = err.get("message")
            if isinstance(message, str) and message.strip():
                return message
    return None


def _collapse_line(text: str) -> str:
    cleaned = "".join(ch if ch.isprintable() or ch.isspace() else " " for ch in text)
    return " ".join(cleaned.split())


def _percent_variants(value: str) -> list[str]:
    encoded = quote(value, safe="")
    lower_pct = _PCT_HEX_RE.sub(lambda match: match.group(0).lower(), encoded)
    return [value, encoded, lower_pct, quote_plus(value), unquote(value)]


def _secret_tokens(key: str, base_url: str) -> list[str]:
    tokens: list[str] = []
    if key:
        tokens.extend(_percent_variants(key))
    try:
        parsed = urlsplit(base_url)
    except ValueError:
        parsed = None
    if parsed and parsed.password:
        raw_pw = parsed.password
        tokens.extend(_percent_variants(raw_pw))
        unquoted_pw = unquote(raw_pw)
        if unquoted_pw != raw_pw:
            tokens.extend(_percent_variants(unquoted_pw))
    return sorted({token for token in tokens if token}, key=len, reverse=True)


def _scrub_provider_text(
    text: str, *, key: str, base_url: str, inputs: list[str], max_chars: int
) -> str:
    cleaned = _collapse_line(text)
    cleaned = _URL_USERINFO_RE.sub(r"\1", cleaned)
    for secret in _secret_tokens(key, base_url):
        cleaned = cleaned.replace(secret, "***")
    collapsed_inputs = sorted(
        {collapsed for item in inputs if (collapsed := _collapse_line(item))},
        key=len,
        reverse=True,
    )
    for item in collapsed_inputs:
        cleaned = cleaned.replace(item, "[input]")
    return cleaned[:max_chars].rstrip()


def _parse_embedding_data(
    raw_items: object, expected_count: int, embed_dim: int
) -> tuple[list[list[float]] | None, str | None]:
    if not isinstance(raw_items, list):
        return None, "invalid data"
    if any(not isinstance(item, dict) for item in raw_items):
        return None, "invalid data item"

    seen: set[int] = set()
    indexed: list[tuple[int, dict[str, Any]]] = []
    for item in raw_items:
        idx = item["index"] if "index" in item else 0
        if isinstance(idx, bool) or not isinstance(idx, int):
            return None, "invalid index"
        if idx < 0 or idx >= expected_count:
            return None, "index out of range"
        if idx in seen:
            return None, "duplicate index"
        seen.add(idx)
        indexed.append((idx, item))

    if len(indexed) != expected_count:
        return None, "wrong vector count"

    indexed.sort(key=lambda pair: pair[0])
    items = [item for _, item in indexed]

    vectors: list[list[float]] = []
    for item in items:
        raw_vec = item.get("embedding")
        if not isinstance(raw_vec, list):
            return None, "missing or invalid embedding"
        if len(raw_vec) != embed_dim:
            return None, "wrong embedding size"
        vector: list[float] = []
        for value in raw_vec:
            if isinstance(value, bool) or not isinstance(value, int | float):
                return None, "invalid embedding value"
            try:
                number = float(value)
            except OverflowError:
                return None, "non-finite embedding value"
            if not math.isfinite(number):
                return None, "non-finite embedding value"
            vector.append(number)
        vectors.append(vector)

    return vectors, None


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
        self._paid_embed_resting_until: datetime | None = None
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

    def _is_paid_embed_resting(self, now: datetime) -> bool:
        with self._lock:
            until = self._paid_embed_resting_until
        return until is not None and now < until

    def _rest_paid_embed(self, until: datetime) -> None:
        with self._lock:
            current = self._paid_embed_resting_until
            self._paid_embed_resting_until = max(until, current) if current else until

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

        has_input = bool(schema) or any(str(message.get("content", "")) for message in messages)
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
            # No HTTP answer: keep any paid reservation so spend cannot pass the cap (D-034).
            logger.warning("slot %s: no answer (%s)", slot.name, error)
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
        if response.status != 200:
            logger.warning("slot %s: unusable answer, HTTP %s", slot.name, response.status)
            release()
            return None, FAILURE

        content, usage = None, None
        try:
            data = json.loads(response.body)
        except ValueError:
            data = None
        if isinstance(data, dict):
            usage = data.get("usage")
            try:
                content = data["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError):
                content = None

        counts = _token_counts(
            usage, "prompt_tokens", "completion_tokens", non_empty_input=has_input
        )
        tokens_in, tokens_out = counts if counts else (None, None)

        # HTTP 200: the provider answered, so a paid call stays charged even if content is unusable.
        cost = 0
        if slot.paid:
            cost = reserved
            if tokens_in is not None and tokens_out is not None:
                measured = _checked_micro(
                    ((tokens_in, slot.price_in), (tokens_out, slot.price_out))
                )
                if measured is None:
                    tokens_in, tokens_out = None, None
                else:
                    cost = measured
                    if cost != reserved:
                        self.store.adjust_paid(cost - reserved, now)

        if not isinstance(content, str):
            logger.warning("slot %s: unusable answer, HTTP %s", slot.name, response.status)
            return None, FAILURE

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

    def _scrub_embed_reason(self, text: str, *, key: str, inputs: list[str]) -> str:
        return _scrub_provider_text(
            text,
            key=key,
            base_url=self.settings.embed_base_url,
            inputs=inputs,
            max_chars=self.settings.provider_error_max_chars,
        )

    def _format_embed_http_error(
        self, response: HttpResponse, *, key: str, inputs: list[str]
    ) -> str:
        try:
            payload = json.loads(response.body)
        except ValueError:
            payload = None
        raw_reason = _extract_error_message(payload)
        reason = self._scrub_embed_reason(raw_reason, key=key, inputs=inputs) if raw_reason else ""
        return f"HTTP {response.status} ({reason})" if reason else f"HTTP {response.status}"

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
            except _Unavailable as error:
                logger.warning("free embedding key unavailable: %s; using the paid key", error)
            except _EmbedFailure as error:
                message = f"embedding request failed: {error.detail}"
                logger.warning("%s", message)
                raise ProviderError(message) from None
        vectors, cost = self._paid_embed([text], self.now())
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
            message = "EMBED_PAID_API_KEY is not set"
            logger.warning("%s", message)
            raise ProviderError(message)
        if self._is_paid_embed_resting(now):
            raise PaidEmbedResting("paid embedding key resting")
        reserved = _micro(_estimate_tokens(texts) * self.settings.embed_paid_price_in)
        if not self._reserve(reserved, now):
            raise LimitReached("paid spending cap")

        def settle(tokens: int | None) -> int:
            if tokens is not None:
                measured = _checked_micro(((tokens, self.settings.embed_paid_price_in),))
                if measured is not None:
                    if measured != reserved:
                        self.store.adjust_paid(measured - reserved, now)
                    return measured
            return reserved

        try:
            vectors, tokens = self._embed_call(key, texts)
        except _Unavailable as error:
            if error.no_answer:
                self._rest_paid_embed(self._cooldown_end(self.now()))
            elif reserved:
                self.store.adjust_paid(-reserved, now)
            message = f"embedding request failed: {error}"
            logger.warning("%s", message)
            raise ProviderError(message) from None
        except _EmbedFailure as error:
            if error.status_200:
                settle(error.tokens)
            elif reserved:
                self.store.adjust_paid(-reserved, now)
            message = f"embedding request failed: {error.detail}"
            logger.warning("%s", message)
            raise ProviderError(message) from None
        return vectors, settle(tokens)

    def _embed_call(self, key: str, texts: list[str]) -> tuple[list[list[float]], int | None]:
        settings = self.settings
        try:
            response = self.transport(
                f"{settings.embed_base_url.rstrip('/')}/embeddings",
                {"Authorization": f"Bearer {key}"},
                {"model": settings.embed_model, "input": texts, "dimensions": settings.embed_dim},
                settings.llm_request_timeout_seconds,
            )
        except TransportError as error:
            detail = (
                self._scrub_embed_reason(str(error) or type(error).__name__, key=key, inputs=texts)
                or type(error).__name__
            )
            raise _Unavailable(detail, no_answer=True) from error
        if response.status != 200:
            detail = self._format_embed_http_error(response, key=key, inputs=texts)
            if response.status == 429 or response.status >= 500:
                raise _Unavailable(detail)
            raise _EmbedFailure(detail, status_200=False)

        try:
            payload = json.loads(response.body)
        except ValueError:
            raise _EmbedFailure("HTTP 200 (invalid JSON)", status_200=True) from None

        tokens: int | None = None
        if isinstance(payload, dict):
            counts = _token_counts(
                payload.get("usage"), "prompt_tokens", non_empty_input=any(texts)
            )
            tokens = counts[0] if counts else None

        if not isinstance(payload, dict):
            raw_reason = _extract_error_message(payload)
            reason = (
                self._scrub_embed_reason(raw_reason, key=key, inputs=texts) if raw_reason else ""
            ) or "invalid response"
            raise _EmbedFailure(f"HTTP 200 ({reason})", status_200=True)

        if "data" not in payload or payload["data"] is None:
            raw_reason = _extract_error_message(payload)
            reason = (
                self._scrub_embed_reason(raw_reason, key=key, inputs=texts) if raw_reason else ""
            ) or "no data"
            raise _EmbedFailure(f"HTTP 200 ({reason})", status_200=True, tokens=tokens)

        vectors, reason = _parse_embedding_data(payload["data"], len(texts), settings.embed_dim)
        if reason is not None:
            raise _EmbedFailure(f"HTTP 200 ({reason})", status_200=True, tokens=tokens)
        assert vectors is not None
        return vectors, tokens
