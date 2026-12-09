from pathlib import Path

from pypdf import PdfReader


def extract_pages(path: Path) -> list[str]:
    """Extract text page by page in file order (index 0 is page 1)."""
    with PdfReader(path) as reader:
        return [page.extract_text() or "" for page in reader.pages]
