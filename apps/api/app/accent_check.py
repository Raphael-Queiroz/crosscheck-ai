"""Read-only diagnostic comparing retrieval with and without accents (R-RET-01, R-RET-03)."""

import argparse
import json
import logging
import math
import os
import sys
import time
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

import psycopg
from pydantic import ValidationError

from app.config import Settings
from app.db import CONNECT_TIMEOUT_SECONDS
from app.eval import (
    EvalError,
    _format_validation_error,
    _load_golden,
    _load_tenant_config,
    _one_line,
)
from app.logs import configure_logging, tenant_scope
from app.providers import (
    EmbedResult,
    LimitReached,
    PgUsageStore,
    ProviderError,
    ProviderLayer,
    ProviderSettings,
)
from app.redact import redact_text
from app.search import lacks_evidence, search
from app.seed import SeedError, _write_bytes_atomic
from app.tenancy import set_tenant
from app.text import is_valid_slug

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[3]


class AccentCheckError(Exception):
    """Raised when accent-check inputs, tenant lookup, or paid cap stop the run."""


class PaidCapReached(AccentCheckError):
    """Raised before an embedding call when cumulative paid embedding cost reaches the cap."""


class EmbedProviders(Protocol):
    settings: ProviderSettings

    def embed_query(self, text: str) -> EmbedResult: ...


# --- Pure helpers ---------------------------------------------------------------------------


def strip_accents(text: str) -> str:
    """Strip combining marks via NFD -> drop combining != 0 -> NFC."""
    decomposed = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in decomposed if unicodedata.combining(ch) == 0)
    return unicodedata.normalize("NFC", stripped)


def reference_rank(
    hits: Sequence[Any],
    sources: Sequence[Mapping[str, Any]],
    titles: Mapping[str, str],
) -> int | None:
    """Return 1-based position of the first hit matching any golden source, or None."""
    accepted: set[tuple[str, int]] = set()
    for src in sources:
        slug = src["document_slug"]
        if slug not in titles:
            raise ValueError(f"Unknown source document_slug: {slug!r}")
        accepted.add((titles[slug], src["page"]))
    if not accepted:
        return None
    for position, hit in enumerate(hits, start=1):
        if (hit.title, hit.page) in accepted:
            return position
    return None


def _item_changed(item: Mapping[str, Any]) -> bool:
    with_v = item["with_accents"]
    without_v = item["without_accents"]
    rank_changed = bool(item["answerable"]) and with_v["rank"] != without_v["rank"]
    threshold_flipped = with_v["below_threshold"] != without_v["below_threshold"]
    return rank_changed or threshold_flipped


def summarize_accent_check(
    items: Sequence[Mapping[str, Any]],
    *,
    threshold: float | None,
) -> dict[str, Any]:
    """Aggregate per-item accent-check results into summary counts."""
    answerable = [item for item in items if item["answerable"]]
    unanswerable = [item for item in items if not item["answerable"]]

    in_top_k_with = sum(1 for item in answerable if item["with_accents"]["rank"] is not None)
    in_top_k_without = sum(1 for item in answerable if item["without_accents"]["rank"] is not None)

    rank_worse = 0
    rank_better = 0
    page_lost = 0
    page_found = 0
    for item in answerable:
        r_with = item["with_accents"]["rank"]
        r_without = item["without_accents"]["rank"]
        if r_with is not None and r_without is None:
            page_lost += 1
        elif r_with is None and r_without is not None:
            page_found += 1
        elif r_with is not None and r_without is not None:
            if r_without > r_with:
                rank_worse += 1
            elif r_without < r_with:
                rank_better += 1

    def below_counts(group: Sequence[Mapping[str, Any]]) -> dict[str, int | None]:
        n = len(group)
        if threshold is None:
            return {"with_accents": None, "without_accents": None, "n": n}
        return {
            "with_accents": sum(1 for item in group if item["with_accents"]["below_threshold"]),
            "without_accents": sum(
                1 for item in group if item["without_accents"]["below_threshold"]
            ),
            "n": n,
        }

    return {
        "items": len(items),
        "answerable": len(answerable),
        "unanswerable": len(unanswerable),
        "questions_without_accents": sum(1 for item in items if not item["had_accents"]),
        "in_top_k": {
            "with_accents": in_top_k_with,
            "without_accents": in_top_k_without,
            "n": len(answerable),
        },
        "rank_changes": {
            "worse": rank_worse,
            "better": rank_better,
            "lost": page_lost,
            "found": page_found,
        },
        "below_threshold": {
            "answerable": below_counts(answerable),
            "unanswerable": below_counts(unanswerable),
        },
        "changed_items": sum(1 for item in items if _item_changed(item)),
    }


def _fmt_ratio(count: int | None, n: int) -> str:
    return "—" if count is None else f"{count}/{n}"


def _fmt_rank(rank: int | None) -> str:
    return "—" if rank is None else str(rank)


def _fmt_similarity(value: float | None) -> str:
    return "—" if value is None else f"{value:.4f}"


def _fmt_below(value: bool | None) -> str:
    if value is None:
        return "—"
    return "yes" if value else "no"


def render_markdown(
    meta: Mapping[str, Any],
    summary: Mapping[str, Any],
    items: Sequence[Mapping[str, Any]],
) -> str:
    """Render the accent-check summary table and changed-items diff table as Markdown."""
    top_k = meta["top_k"]
    threshold = meta["threshold"]
    threshold_text = "unset" if threshold is None else f"{threshold:g}"
    calls = meta["embedding_calls"]

    in_top_k = summary["in_top_k"]
    changes = summary["rank_changes"]
    below_ans = summary["below_threshold"]["answerable"]
    below_unans = summary["below_threshold"]["unanswerable"]

    lines = [
        f"# Accent check — {meta['tenant']} ({meta['date']})",
        "",
        f"- **Date:** {meta['date']}",
        f"- **Embedding model:** {meta['embedding_model']}",
        f"- **Golden-set version:** `{meta['golden_version']}`",
        f"- **Top K:** {top_k}",
        f"- **Threshold:** {threshold_text}",
        f"- **Items:** {meta['items']}",
        f"- **Embedding calls:** {calls['total']} (free: {calls['free']}, paid: {calls['paid']})",
        f"- **Paid cost:** US$ {meta['paid_cost_usd']:.6f}",
        "",
        "## Summary",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Reference page in top {top_k} (answerable) — with accents "
        f"| {in_top_k['with_accents']}/{in_top_k['n']} |",
        f"| Reference page in top {top_k} (answerable) — without accents "
        f"| {in_top_k['without_accents']}/{in_top_k['n']} |",
        f"| Rank worse (within top {top_k}) | {changes['worse']} |",
        f"| Rank better (within top {top_k}) | {changes['better']} |",
        f"| Reference page lost (left top {top_k}) | {changes['lost']} |",
        f"| Reference page found (entered top {top_k}) | {changes['found']} |",
        f"| Below threshold (answerable) — with accents "
        f"| {_fmt_ratio(below_ans['with_accents'], below_ans['n'])} |",
        f"| Below threshold (answerable) — without accents "
        f"| {_fmt_ratio(below_ans['without_accents'], below_ans['n'])} |",
        f"| Below threshold (unanswerable) — with accents "
        f"| {_fmt_ratio(below_unans['with_accents'], below_unans['n'])} |",
        f"| Below threshold (unanswerable) — without accents "
        f"| {_fmt_ratio(below_unans['without_accents'], below_unans['n'])} |",
        f"| Questions without accents "
        f"| {summary['questions_without_accents']}/{summary['items']} |",
        "",
        "## Changed items",
        "",
    ]

    changed = [item for item in items if _item_changed(item)]
    if not changed:
        lines.append("No items changed rank or crossed the threshold.")
    else:
        lines.extend(
            [
                "| ID | Rank (with) | Rank (without) | Best similarity (with) "
                "| Best similarity (without) | Below threshold (with) "
                "| Below threshold (without) |",
                "|---|---:|---:|---:|---:|---|---|",
            ]
        )
        for item in changed:
            w = item["with_accents"]
            wo = item["without_accents"]
            lines.append(
                f"| {item['id']} | {_fmt_rank(w['rank'])} | {_fmt_rank(wo['rank'])} "
                f"| {_fmt_similarity(w['best_similarity'])} "
                f"| {_fmt_similarity(wo['best_similarity'])} "
                f"| {_fmt_below(w['below_threshold'])} | {_fmt_below(wo['below_threshold'])} |"
            )

    lines.append("")
    return "\n".join(lines)


# --- Runner ---------------------------------------------------------------------------------


def _validate_flag_values(max_paid_usd: float, interval_seconds: float) -> None:
    if (
        isinstance(max_paid_usd, bool)
        or not isinstance(max_paid_usd, (int, float))
        or not math.isfinite(max_paid_usd)
        or max_paid_usd <= 0
    ):
        raise ValueError("Invalid --max-paid-usd: must be a finite number greater than 0")
    if (
        isinstance(interval_seconds, bool)
        or not isinstance(interval_seconds, (int, float))
        or not math.isfinite(interval_seconds)
        or interval_seconds < 0
    ):
        raise ValueError("Invalid --interval-seconds: must be a finite number >= 0")


def run_accent_check(
    golden_path: Path | str,
    *,
    tenant: str,
    public_key: str,
    titles: Mapping[str, str],
    settings: Settings,
    providers: EmbedProviders,
    out_dir: Path | str,
    today: date,
    max_paid_usd: float,
    interval_seconds: float,
    sleep: Callable[[float], Any] = time.sleep,
) -> tuple[Path, Path]:
    """Compare retrieval with and without accents for every item in a golden set."""
    if not is_valid_slug(tenant):
        raise AccentCheckError(f"Invalid tenant slug: {tenant!r}")
    _validate_flag_values(max_paid_usd, interval_seconds)

    golden_version, golden_items = _load_golden(Path(golden_path))

    # Check source slugs before touching the database or calling any embedding provider.
    for golden_item in golden_items:
        if golden_item["answerable"]:
            for src in golden_item["sources"]:
                if not isinstance(src, Mapping) or "document_slug" not in src or "page" not in src:
                    raise AccentCheckError(
                        f"Invalid source entry in golden item {golden_item['id']!r}"
                    )
                slug = src["document_slug"]
                if slug not in titles:
                    raise ValueError(f"Unknown source document_slug: {slug!r}")

    cap_usd = Decimal(str(max_paid_usd))
    paid_cost_usd = Decimal("0")
    calls_by_key = {"free": 0, "paid": 0}
    embed_calls = 0
    report_items: list[dict[str, Any]] = []

    with psycopg.connect(
        settings.database_url, connect_timeout=CONNECT_TIMEOUT_SECONDS
    ) as connection:
        resolved = connection.execute("SELECT resolve_tenant(%s)", (public_key,)).fetchone()
        tenant_id = resolved[0] if resolved else None
        if tenant_id is None:
            raise AccentCheckError(f"Tenant not found in database for public_key '{public_key}'")
        set_tenant(connection, tenant_id)

        def run_version(query_text: str, golden_item: Mapping[str, Any]) -> dict[str, Any]:
            nonlocal embed_calls, paid_cost_usd

            if paid_cost_usd >= cap_usd:
                raise PaidCapReached(
                    f"Paid embedding cap reached (US$ {paid_cost_usd:.6f} >= US$ {cap_usd:.6f})"
                )
            if embed_calls > 0:
                sleep(interval_seconds)

            embed_result = providers.embed_query(query_text)
            if embed_result.key not in calls_by_key:
                raise AccentCheckError(f"Unexpected embedding key: {embed_result.key!r}")

            calls_by_key[embed_result.key] += 1
            embed_calls += 1
            if embed_result.key == "paid":
                paid_cost_usd += Decimal(str(embed_result.cost_usd))

            search_result = search(
                connection,
                tenant_id,
                query=query_text,
                query_vector=embed_result.vector,
                embedding_model=providers.settings.embed_model,
                top_k=settings.retrieval_top_k,
                candidates=settings.retrieval_candidates,
                rrf_k=settings.retrieval_rrf_k,
            )
            rank = (
                reference_rank(search_result.hits, golden_item["sources"], titles)
                if golden_item["answerable"]
                else None
            )
            below_threshold = (
                lacks_evidence(search_result, settings.retrieval_min_similarity)
                if settings.retrieval_min_similarity is not None
                else None
            )
            return {
                "best_similarity": search_result.best_similarity,
                "rank": rank,
                "below_threshold": below_threshold,
                "embedding_key": embed_result.key,
            }

        with tenant_scope(tenant_id):
            for golden_item in golden_items:
                original = golden_item["question"]
                stripped = strip_accents(original)
                had_accents = stripped != original

                with_accents = run_version(original, golden_item)
                if had_accents:
                    without_accents = run_version(stripped, golden_item)
                else:
                    without_accents = dict(with_accents)

                report_items.append(
                    {
                        "id": golden_item["id"],
                        "type": golden_item["type"],
                        "language": golden_item["language"],
                        "answerable": bool(golden_item["answerable"]),
                        "question": original,
                        "question_without_accents": stripped,
                        "had_accents": had_accents,
                        "with_accents": with_accents,
                        "without_accents": without_accents,
                    }
                )
                logger.info(
                    "accent_check item=%s had_accents=%s rank=%s->%s",
                    golden_item["id"],
                    had_accents,
                    with_accents["rank"],
                    without_accents["rank"],
                )

    meta: dict[str, Any] = {
        "tenant": tenant,
        "date": today.isoformat(),
        "golden_version": golden_version,
        "embedding_model": providers.settings.embed_model,
        "top_k": settings.retrieval_top_k,
        "threshold": settings.retrieval_min_similarity,
        "items": len(golden_items),
        "max_paid_usd": float(cap_usd),
        "interval_seconds": float(interval_seconds),
        "embedding_calls": {
            "free": calls_by_key["free"],
            "paid": calls_by_key["paid"],
            "total": embed_calls,
        },
        "paid_cost_usd": float(paid_cost_usd),
    }
    summary = summarize_accent_check(report_items, threshold=settings.retrieval_min_similarity)
    report = {"meta": meta, "summary": summary, "items": report_items}

    target_dir = Path(out_dir)
    stem = f"{today.isoformat()}-{tenant}-accents"
    json_path = target_dir / f"{stem}.json"
    md_path = target_dir / f"{stem}.md"
    _write_bytes_atomic(
        json_path, (json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    )
    _write_bytes_atomic(md_path, render_markdown(meta, summary, report_items).encode("utf-8"))
    return json_path, md_path


# --- CLI (`python -m app.accent_check <tenant> --max-paid-usd <USD> --interval-seconds <S>`) -


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.accent_check",
        description=(
            "Compare retrieval rank and similarity with and without accents "
            "on a showcase golden set."
        ),
    )
    parser.add_argument("tenant", help="Showcase tenant slug (for example: clinic, aviation).")
    parser.add_argument(
        "--max-paid-usd",
        type=float,
        required=True,
        help="Stop before the next embedding call once paid cost reaches this USD cap (> 0).",
    )
    parser.add_argument(
        "--interval-seconds",
        type=float,
        required=True,
        help="Pause in seconds between embedding calls (>= 0).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        _validate_flag_values(args.max_paid_usd, args.interval_seconds)
    except ValueError as exc:
        print(_one_line(str(exc)), file=sys.stderr)
        return 1

    seed_dir = REPO_ROOT / "seed"
    golden_dir = REPO_ROOT / "eval" / "golden"
    results_dir = REPO_ROOT / "eval" / "results"

    try:
        public_key, titles = _load_tenant_config(seed_dir, args.tenant)
    except (EvalError, SeedError) as exc:
        print(_one_line(str(exc)), file=sys.stderr)
        return 1

    golden_path = golden_dir / f"{args.tenant}.jsonl"
    if not golden_path.is_file():
        print(_one_line(f"Golden file not found: {golden_path}"), file=sys.stderr)
        return 1

    secrets_to_redact: list[str] = [
        os.environ.get("DATABASE_URL", ""),
        os.environ.get("SESSION_SECRET", ""),
        os.environ.get("TURNSTILE_SECRET", ""),
        os.environ.get("EMBED_API_KEY", ""),
        os.environ.get("EMBED_PAID_API_KEY", ""),
    ]

    try:
        settings = Settings()
        provider_settings = ProviderSettings()
    except ValidationError as exc:
        detail = redact_text(_format_validation_error(exc), *secrets_to_redact)
        print(f"Invalid configuration: {detail}", file=sys.stderr)
        return 1

    secrets_to_redact.extend(
        [
            settings.database_url,
            settings.session_secret,
            settings.turnstile_secret,
            *(os.environ.get(slot.api_key_env, "") for slot in provider_settings.llm_slots),
        ]
    )

    configure_logging()
    store = PgUsageStore(
        lambda: psycopg.connect(settings.database_url, connect_timeout=CONNECT_TIMEOUT_SECONDS)
    )
    providers = ProviderLayer(provider_settings, store)

    try:
        json_path, md_path = run_accent_check(
            golden_path,
            tenant=args.tenant,
            public_key=public_key,
            titles=titles,
            settings=settings,
            providers=providers,
            out_dir=results_dir,
            today=datetime.now(UTC).date(),
            max_paid_usd=args.max_paid_usd,
            interval_seconds=args.interval_seconds,
        )
    except (AccentCheckError, EvalError, SeedError, LimitReached, ProviderError) as exc:
        detail = redact_text(_one_line(str(exc) or type(exc).__name__), *secrets_to_redact)
        print(f"Accent check failed: {detail}", file=sys.stderr)
        return 1
    except Exception as exc:
        detail = redact_text(_one_line(f"{type(exc).__name__}: {exc}"), *secrets_to_redact)
        print(f"Accent check failed: {detail}", file=sys.stderr)
        return 1

    print(json_path)
    print(md_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
