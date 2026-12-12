"""Read and validate latest complete eval results for GET /v1/quality (R-EVL-05..07, D-040)."""

from __future__ import annotations

import json
import logging
import math
import re
from datetime import date
from pathlib import Path
from typing import Any, TypeGuard

from app.eval import METRIC_NAMES
from app.text import is_valid_slug

logger = logging.getLogger(__name__)

# English quality.statement string of docs/spec/ui-brief.md section 7 (R-EVL-07).
QUALITY_STATEMENT = (
    "The golden sets and the judging were produced by AI agents. No person reviewed them."
)

_CANDIDATE_NAME_RE = re.compile(r"\A([0-9]{4}-[0-9]{2}-[0-9]{2})-(.+)\.json\Z")
_ISO_DATE_RE = re.compile(r"\A[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")
_IGNORED_SUFFIXES = ("-partial.json", "-accents.json")
_METRIC_NAME_SET = frozenset(METRIC_NAMES)


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"invalid JSON constant: {token}")


def _is_int(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_unit_number(value: object) -> TypeGuard[int | float]:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
        and 0 <= value <= 1
    )


def _validate_metric_row(row: object) -> dict[str, int | float | None]:
    if not isinstance(row, dict):
        raise ValueError("metric row must be an object")
    for key in ("count", "n", "rate", "low", "high"):
        if key not in row:
            raise ValueError("missing metric key")
    count = row["count"]
    n = row["n"]
    if not (_is_int(count) and _is_int(n) and 0 <= count <= n):
        raise ValueError("invalid metric count or n")
    rate = row["rate"]
    low = row["low"]
    high = row["high"]
    if n == 0:
        if rate is not None or low is not None or high is not None:
            raise ValueError("rate, low and high must be null when n is 0")
    elif not (_is_unit_number(rate) and _is_unit_number(low) and _is_unit_number(high)):
        raise ValueError("rate, low and high must be numbers in [0, 1]")
    return {"count": count, "n": n, "rate": rate, "low": low, "high": high}


def _validate_cross_language_row(row: object) -> dict[str, int]:
    if not isinstance(row, dict):
        raise ValueError("cross_language row must be an object")
    if "count" not in row or "n" not in row:
        raise ValueError("missing cross_language key")
    count = row["count"]
    n = row["n"]
    if not (_is_int(count) and _is_int(n) and 0 <= count <= n):
        raise ValueError("invalid cross_language count or n")
    return {"count": count, "n": n}


def _parse_candidate(
    path: Path, name_date: str, name_tenant: str
) -> tuple[date, dict[str, Any]] | None:
    raw = path.read_bytes().decode("utf-8")
    data = json.loads(raw, parse_constant=_reject_json_constant)
    if not isinstance(data, dict):
        raise ValueError("result must be a JSON object")

    meta = data.get("meta")
    summary = data.get("summary")
    if not isinstance(meta, dict) or not isinstance(summary, dict):
        raise ValueError("meta and summary must be objects")

    tenant = meta.get("tenant")
    if not is_valid_slug(tenant):
        raise ValueError("invalid meta.tenant")

    raw_date = meta.get("date")
    if not isinstance(raw_date, str) or not _ISO_DATE_RE.fullmatch(raw_date):
        raise ValueError("invalid meta.date")
    parsed_date = date.fromisoformat(raw_date)

    if raw_date != name_date or tenant != name_tenant:
        raise ValueError("filename does not match meta.date or meta.tenant")

    answer_models = meta.get("answer_models")
    if not isinstance(answer_models, list) or not all(
        isinstance(model, str) for model in answer_models
    ):
        raise ValueError("invalid meta.answer_models")

    embedding_model = meta.get("embedding_model")
    golden_version = meta.get("golden_version")
    if not isinstance(embedding_model, str) or not isinstance(golden_version, str):
        raise ValueError("invalid meta.embedding_model or meta.golden_version")

    items = meta.get("items")
    if not (_is_int(items) and items >= 0):
        raise ValueError("invalid meta.items")

    # Absent meta.complete (results written before T-028b) is valid and means not complete.
    if "complete" in meta:
        complete = meta["complete"]
        if not isinstance(complete, bool):
            raise ValueError("invalid meta.complete")
    else:
        complete = False

    if "limit" not in meta:
        raise ValueError("missing meta.limit")
    limit = meta["limit"]
    if limit is not None and not _is_int(limit):
        raise ValueError("invalid meta.limit")

    raw_metrics = summary.get("metrics")
    if not isinstance(raw_metrics, dict) or set(raw_metrics) != _METRIC_NAME_SET:
        raise ValueError("invalid summary.metrics")
    metrics = {name: _validate_metric_row(raw_metrics[name]) for name in METRIC_NAMES}

    raw_cross = summary.get("cross_language")
    if not isinstance(raw_cross, dict) or set(raw_cross) != _METRIC_NAME_SET:
        raise ValueError("invalid summary.cross_language")
    cross_language = {name: _validate_cross_language_row(raw_cross[name]) for name in METRIC_NAMES}

    disagreements = summary.get("disagreements")
    if not (_is_int(disagreements) and disagreements >= 0):
        raise ValueError("invalid summary.disagreements")

    if not complete or limit is not None:
        return None

    return parsed_date, {
        "tenant": tenant,
        "date": raw_date,
        "answer_models": list(answer_models),
        "embedding_model": embedding_model,
        "golden_version": golden_version,
        "items": items,
        "metrics": metrics,
        "disagreements": disagreements,
        "cross_language": cross_language,
    }


def load_latest_results(results_dir: Path) -> list[dict[str, Any]]:
    """Return the latest complete full-run summary per tenant, sorted by tenant."""
    try:
        entries = sorted(results_dir.iterdir(), key=lambda entry: entry.name)
    except OSError as exc:
        logger.warning(
            "Could not read evaluation results directory %s: %s",
            results_dir,
            type(exc).__name__,
        )
        return []

    latest: dict[str, tuple[date, dict[str, Any]]] = {}
    for entry in entries:
        name = entry.name
        if name.endswith(_IGNORED_SUFFIXES):
            continue
        match = _CANDIDATE_NAME_RE.fullmatch(name)
        if match is None:
            continue
        try:
            if not entry.is_file():
                continue
            parsed = _parse_candidate(entry, match.group(1), match.group(2))
        except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
            # Name the file and exception type only, never file content (D-040).
            logger.warning("Skipping invalid evaluation result %s: %s", name, type(exc).__name__)
            continue
        if parsed is None:
            continue
        parsed_date, result = parsed
        tenant = result["tenant"]
        current = latest.get(tenant)
        if current is None or parsed_date > current[0]:
            latest[tenant] = (parsed_date, result)

    return [latest[tenant][1] for tenant in sorted(latest)]
