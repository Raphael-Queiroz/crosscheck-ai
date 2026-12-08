# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "pypdf==7.3.1",
#     "pdfplumber==0.11.11",
# ]
# ///
"""Throwaway spike (T-003): measure pypdf on FAA PDFs and compare samples with pdfplumber."""

from __future__ import annotations

import statistics
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import pdfplumber
import pypdf

SPIKES_DIR = Path(__file__).resolve().parent
DATA_DIR = SPIKES_DIR / "data"
SAMPLES_DIR = DATA_DIR / "samples"
LOW_CHAR_THRESHOLD = 50


@dataclass(frozen=True)
class CandidateDocument:
    filename: str
    title: str
    url: str


CANDIDATE_DOCUMENTS: tuple[CandidateDocument, ...] = (
    CandidateDocument(
        filename="faa-h-8083-30-amt-general.pdf",
        title="Aviation Maintenance Technician Handbook - General (FAA-H-8083-30)",
        url=(
            "https://www.faa.gov/sites/faa.gov/files/regulations_policies/"
            "handbooks_manuals/aviation/amt_general_handbook.pdf"
        ),
    ),
    CandidateDocument(
        filename="ac-43.13-1b-chg1.pdf",
        title="AC 43.13-1B with Change 1, Acceptable Methods, Techniques, and Practices",
        url=(
            "https://www.faa.gov/documentLibrary/media/Advisory_Circular/"
            "AC_43.13-1B_w-chg1.pdf"
        ),
    ),
    CandidateDocument(
        filename="ac-43-9d.pdf",
        title="AC 43-9D, Maintenance Records",
        url="https://www.faa.gov/documentLibrary/media/Advisory_Circular/AC_43-9D.pdf",
    ),
)

# 1-based file page positions (D-005). None means the document has no page of that layout.
SAMPLE_PAGES: dict[str, dict[str, int | None]] = {
    "faa-h-8083-30-amt-general.pdf": {
        "table": 58,
        "two_columns": 406,
        "plain_prose": 5,
    },
    "ac-43.13-1b-chg1.pdf": {
        "table": 577,
        "two_columns": 350,
        "plain_prose": 1,
    },
    "ac-43-9d.pdf": {
        "table": 20,
        "two_columns": None,
        "plain_prose": 3,
    },
}


def ensure_downloaded(doc: CandidateDocument) -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    dest = DATA_DIR / doc.filename
    if dest.exists():
        return dest

    tmp = dest.with_suffix(".pdf.tmp")
    request = urllib.request.Request(
        doc.url,
        headers={"User-Agent": "crosscheck-pdf-spike/0.1"},
    )
    with urllib.request.urlopen(request, timeout=120) as response, tmp.open("wb") as out:
        while chunk := response.read(65_536):
            out.write(chunk)
    tmp.replace(dest)
    return dest


def measure_pypdf(path: Path) -> tuple[list[str], float]:
    start = time.perf_counter()
    reader = pypdf.PdfReader(path)
    texts = [page.extract_text() or "" for page in reader.pages]
    elapsed = time.perf_counter() - start
    return texts, elapsed


def save_samples(doc: CandidateDocument, path: Path, pypdf_texts: list[str]) -> list[str]:
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    stem = path.stem
    summary_lines: list[str] = []

    with pdfplumber.open(path) as pdf:
        for kind, page_num in SAMPLE_PAGES[doc.filename].items():
            if page_num is None:
                summary_lines.append(
                    f"  {doc.filename} [{kind}]: none (document has no {kind.replace('_', ' ')} page)"
                )
                continue

            pypdf_text = pypdf_texts[page_num - 1]
            t0 = time.perf_counter()
            plumber_text = pdf.pages[page_num - 1].extract_text() or ""
            plumber_ms = (time.perf_counter() - t0) * 1000

            pypdf_out = SAMPLES_DIR / f"{stem}-p{page_num}-{kind}-pypdf.txt"
            plumber_out = SAMPLES_DIR / f"{stem}-p{page_num}-{kind}-pdfplumber.txt"
            pypdf_out.write_text(pypdf_text, encoding="utf-8")
            plumber_out.write_text(plumber_text, encoding="utf-8")

            summary_lines.append(
                f"  {doc.filename} [{kind}] p.{page_num}: "
                f"pypdf={len(pypdf_text.strip())} chars, "
                f"pdfplumber={len(plumber_text.strip())} chars ({plumber_ms:.0f} ms) -> "
                f"{pypdf_out.name}, {plumber_out.name}"
            )

    return summary_lines


def main() -> None:
    rows: list[tuple[str, int, float, float, int, int, list[int]]] = []
    sample_lines: list[str] = []

    for doc in CANDIDATE_DOCUMENTS:
        path = ensure_downloaded(doc)
        texts, elapsed = measure_pypdf(path)
        char_counts = [len(text.strip()) for text in texts]
        low_pages = [
            idx + 1 for idx, count in enumerate(char_counts) if count < LOW_CHAR_THRESHOLD
        ]
        rows.append(
            (
                doc.filename,
                len(texts),
                elapsed,
                statistics.median(char_counts),
                max(char_counts),
                len(low_pages),
                low_pages,
            )
        )
        sample_lines.extend(save_samples(doc, path, texts))

    header = (
        f"{'Document':<32} | {'Pages':>5} | {'pypdf (s)':>9} | "
        f"{'Median ch':>9} | {'Max ch':>7} | {'<50 ch':>6}"
    )
    print(header)
    print("-" * len(header))
    for filename, pages, elapsed, median_ch, max_ch, low_count, _low_pages in rows:
        print(
            f"{filename:<32} | {pages:>5} | {elapsed:>9.2f} | "
            f"{median_ch:>9.1f} | {max_ch:>7} | {low_count:>6}"
        )

    print("\nPages with fewer than 50 characters (1-based file positions):")
    for filename, *_rest, low_pages in rows:
        print(f"  {filename}: {low_pages}")

    print("\nSampled pages saved to spikes/data/samples/:")
    for line in sample_lines:
        print(line)


if __name__ == "__main__":
    main()
