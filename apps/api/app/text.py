def normalize(text: str) -> str:
    """Collapse whitespace runs, strip ends, and casefold for quote matching (R-ANS-02)."""
    return " ".join(text.split()).casefold()
