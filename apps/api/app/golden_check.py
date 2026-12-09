import argparse
import json
import sys
from pathlib import Path

from pypdf.errors import PyPdfError

from app.pdf import extract_pages
from app.text import normalize

VALID_LANGUAGES = frozenset({"en", "pt"})
VALID_TYPES = frozenset({"direct", "hard", "unanswerable", "cross_language"})


def _is_non_empty_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_valid_slug(value: object) -> bool:
    # Keep document lookup strictly inside --pdf-dir as <dir>/<slug>.pdf.
    return (
        isinstance(value, str)
        and bool(value.strip())
        and "/" not in value
        and "\\" not in value
        and ":" not in value
        and "\x00" not in value
        and value not in {".", ".."}
    )


def _single_line(text: str) -> str:
    return " ".join(text.split())


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.golden_check",
        description="Check a golden-set JSONL file against the PDFs it cites (R-EVL-02).",
    )
    parser.add_argument("golden_file", type=Path, help="Path to the golden-set JSONL file.")
    parser.add_argument(
        "--pdf-dir",
        type=Path,
        required=True,
        help="Directory containing <document_slug>.pdf files.",
    )
    return parser


def check_golden_file(golden_path: Path, pdf_dir: Path) -> tuple[int, int, list[str]]:
    """Validate every item and verify every answerable source quote against its PDF."""
    with golden_path.open(encoding="utf-8") as fh:
        raw_lines = list(fh)

    pdf_cache: dict[str, list[str] | str] = {}

    def load_pages(slug: str) -> list[str] | str:
        if slug not in pdf_cache:
            pdf_path = pdf_dir / f"{slug}.pdf"
            if not pdf_path.is_file():
                pdf_cache[slug] = f"PDF not found: {slug}.pdf"
            else:
                try:
                    pdf_cache[slug] = [normalize(text) for text in extract_pages(pdf_path)]
                except (PyPdfError, OSError) as exc:
                    detail = _single_line(f"{type(exc).__name__}: {exc}")
                    pdf_cache[slug] = f"could not read {slug}.pdf ({detail})"
        return pdf_cache[slug]

    seen_ids: dict[str, int] = {}
    problems: list[str] = []
    items_count = 0
    sources_checked = 0

    for line_no, raw_line in enumerate(raw_lines, start=1):
        if not raw_line.strip():
            continue
        items_count += 1

        try:
            obj = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            problems.append(f"line {line_no}: invalid JSON ({_single_line(exc.msg)})")
            continue

        if not isinstance(obj, dict):
            problems.append(f"line {line_no}: expected a JSON object")
            continue

        raw_id = obj.get("id")
        if isinstance(raw_id, str) and raw_id.strip():
            label = _single_line(raw_id)
            if raw_id in seen_ids:
                problems.append(f"{label}: duplicate id (first seen on line {seen_ids[raw_id]})")
            else:
                seen_ids[raw_id] = line_no
        else:
            label = f"line {line_no}"
            problems.append(f"{label}: 'id' must be a non-empty string")

        for field in ("question", "reference_answer"):
            if not _is_non_empty_str(obj.get(field)):
                problems.append(f"{label}: '{field}' must be a non-empty string")

        language = obj.get("language")
        if not isinstance(language, str) or language not in VALID_LANGUAGES:
            problems.append(f"{label}: 'language' must be 'en' or 'pt'")

        item_type = obj.get("type")
        type_valid = isinstance(item_type, str) and item_type in VALID_TYPES
        if not type_valid:
            problems.append(
                f"{label}: 'type' must be one of direct, hard, unanswerable, cross_language"
            )

        answerable = obj.get("answerable")
        answerable_valid = isinstance(answerable, bool)
        if not answerable_valid:
            problems.append(f"{label}: 'answerable' must be a boolean")
        elif type_valid:
            expected_answerable = item_type != "unanswerable"
            if answerable is not expected_answerable:
                expected_str = "true" if expected_answerable else "false"
                problems.append(
                    f"{label}: 'answerable' must be {expected_str} when 'type' is '{item_type}'"
                )

        sources = obj.get("sources")
        if not isinstance(sources, list):
            problems.append(f"{label}: 'sources' must be a list")
            continue

        if answerable is False and sources:
            problems.append(f"{label}: 'sources' must be empty when 'answerable' is false")
        elif answerable is True and not sources:
            problems.append(f"{label}: 'sources' must be non-empty when 'answerable' is true")

        for idx, src in enumerate(sources, start=1):
            if not isinstance(src, dict):
                problems.append(f"{label}: source #{idx} must be a JSON object")
                continue

            slug = src.get("document_slug")
            slug_valid = _is_valid_slug(slug)
            if not slug_valid:
                problems.append(
                    f"{label}: source #{idx} 'document_slug' must be a valid non-empty string"
                )

            page = src.get("page")
            page_valid = isinstance(page, int) and not isinstance(page, bool) and page >= 1
            if not page_valid:
                problems.append(f"{label}: source #{idx} 'page' must be an integer >= 1")

            quote = src.get("supporting_quote")
            quote_valid = _is_non_empty_str(quote)
            if not quote_valid:
                problems.append(
                    f"{label}: source #{idx} 'supporting_quote' must be a non-empty string"
                )

            if answerable is not True or not (slug_valid and page_valid and quote_valid):
                continue

            sources_checked += 1
            pages = load_pages(slug)
            if isinstance(pages, str):
                problems.append(f"{label}: source #{idx}: {pages}")
            elif page > len(pages):
                problems.append(
                    f"{label}: source #{idx}: {slug} page {page} is past the last page "
                    f"({len(pages)})"
                )
            elif normalize(quote) not in pages[page - 1]:
                problems.append(f"{label}: source #{idx}: quote not found on {slug} page {page}")

    return items_count, sources_checked, problems


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    golden_path: Path = args.golden_file
    pdf_dir: Path = args.pdf_dir

    if not golden_path.exists():
        print(f"Golden file does not exist: {golden_path}", file=sys.stderr)
        return 2
    if not golden_path.is_file():
        print(f"Golden path is not a file: {golden_path}", file=sys.stderr)
        return 2
    if not pdf_dir.exists():
        print(f"PDF directory does not exist: {pdf_dir}", file=sys.stderr)
        return 2
    if not pdf_dir.is_dir():
        print(f"PDF path is not a directory: {pdf_dir}", file=sys.stderr)
        return 2

    try:
        items_count, sources_checked, problems = check_golden_file(golden_path, pdf_dir)
    except (UnicodeDecodeError, OSError) as exc:
        print(
            f"Could not read golden file {golden_path}: {_single_line(str(exc))}",
            file=sys.stderr,
        )
        return 2

    for problem in problems:
        print(problem)
    print(
        f"Summary: {items_count} items, {sources_checked} sources checked, {len(problems)} problems"
    )
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
