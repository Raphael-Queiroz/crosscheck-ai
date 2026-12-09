"""Test doubles for the provider layer (T-021): a scripted HTTP transport, a clock and counters."""

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from app.providers import HttpResponse, TransportError


class Clock:
    def __init__(self, start: datetime | None = None):
        self.current = start or datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.current

    def advance(self, seconds: float) -> None:
        self.current += timedelta(seconds=seconds)


class StubTransport:
    """Answers each request with `handler(url, headers, body)` and records every call."""

    def __init__(self, handler: Callable[[str, dict, dict], HttpResponse]):
        self.handler = handler
        self.calls: list[dict] = []

    def __call__(self, url: str, headers: dict, body: dict, timeout: float) -> HttpResponse:
        self.calls.append({"url": url, "headers": headers, "body": body, "timeout": timeout})
        return self.handler(url, headers, body)

    def hosts(self) -> list[str]:
        """The host of each call in order, e.g. ['a.example', 'b.example']."""
        return [call["url"].split("/")[2] for call in self.calls]


def respond(status: int, body: object = None, headers: dict | None = None) -> HttpResponse:
    raw = body if isinstance(body, bytes) else json.dumps(body if body is not None else {}).encode()
    return HttpResponse(status=status, headers=headers or {}, body=raw)


def chat_ok(content: str = '{"ok": true}', prompt_tokens=100, completion_tokens=50) -> HttpResponse:
    return respond(
        200,
        {
            "choices": [
                {"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}
            ],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        },
    )


def embed_ok(body: dict, dim: int, reverse: bool = False, prompt_tokens: int | None = None):
    texts = body["input"]
    data = [
        {"object": "embedding", "index": i, "embedding": [float(i)] + [0.5] * (dim - 1)}
        for i in range(len(texts))
    ]
    payload: dict = {"object": "list", "data": list(reversed(data)) if reverse else data}
    if prompt_tokens is not None:
        payload["usage"] = {"prompt_tokens": prompt_tokens, "total_tokens": prompt_tokens}
    return respond(200, payload)


def network_error(*_):
    raise TransportError("connection reset")


GROQ_DAILY = {
    "error": {
        "message": (
            "Rate limit reached for model `openai/gpt-oss-120b` in organization `org_x` service "
            "tier `on_demand` on tokens per day (TPD): Limit 200000, Used 199800, Requested 900. "
            "Please try again in 1h2m3.5s. Need more tokens? Upgrade to Dev Tier today."
        ),
        "type": "tokens",
        "code": "rate_limit_exceeded",
    }
}

GROQ_DAILY_NO_RESET = {
    "error": {
        "message": (
            "Rate limit reached for model `openai/gpt-oss-120b` in organization `org_x` service "
            "tier `on_demand` on requests per day (RPD): Limit 1000, Used 1000, Requested 1."
        ),
        "type": "requests",
        "code": "rate_limit_exceeded",
    }
}

GROQ_MINUTE = {
    "error": {
        "message": (
            "Rate limit reached for model `openai/gpt-oss-120b` in organization `org_x` service "
            "tier `on_demand` on tokens per minute (TPM): Limit 8000, Used 7900, Requested 900. "
            "Please try again in 6.75s."
        ),
        "type": "tokens",
        "code": "rate_limit_exceeded",
    }
}


def google_quota(quota_id: str, retry_delay: str) -> list:
    return [
        {
            "error": {
                "code": 429,
                "message": "You exceeded your current quota, please check your plan and billing.",
                "status": "RESOURCE_EXHAUSTED",
                "details": [
                    {
                        "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                        "violations": [
                            {
                                "quotaMetric": "generativelanguage.googleapis.com/"
                                "generate_content_free_tier_requests",
                                "quotaId": quota_id,
                                "quotaValue": "500",
                            }
                        ],
                    },
                    {
                        "@type": "type.googleapis.com/google.rpc.RetryInfo",
                        "retryDelay": retry_delay,
                    },
                ],
            }
        }
    ]


class MemoryUsageStore:
    """In-memory stand-in for PgUsageStore with the same contract (single-threaded tests only)."""

    def __init__(self):
        self.paid: dict = {}
        self.free_events: list[tuple[datetime, int]] = []

    def _day(self, now: datetime):
        return now.astimezone(UTC).date()

    def paid_spent_micro_usd(self, now: datetime) -> int:
        return self.paid.get(self._day(now), 0)

    def reserve_paid(self, micro_usd: int, cap_micro_usd: int, now: datetime) -> bool:
        if self.paid_spent_micro_usd(now) + micro_usd > cap_micro_usd:
            return False
        self.paid[self._day(now)] = self.paid.get(self._day(now), 0) + micro_usd
        return True

    def adjust_paid(self, delta_micro_usd: int, now: datetime) -> None:
        self.paid[self._day(now)] = self.paid.get(self._day(now), 0) + delta_micro_usd

    def reserve_free_embed(self, texts: int, per_day: int, per_minute: int, now: datetime) -> bool:
        day = sum(n for t, n in self.free_events if self._day(t) == self._day(now))
        minute = sum(n for t, n in self.free_events if now - t < timedelta(seconds=60))
        if day + texts > per_day or minute + texts > per_minute:
            return False
        self.free_events.append((now, texts))
        return True
