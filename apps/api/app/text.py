def normalize(text: str) -> str:
    """Collapse whitespace runs, strip ends, and casefold for quote matching (R-ANS-02)."""
    return " ".join(text.split()).casefold()


def is_valid_slug(value: object) -> bool:
    # Keep file lookup inside the data folder.
    return (
        isinstance(value, str)
        and bool(value.strip())
        and value == value.strip()
        and "/" not in value
        and "\\" not in value
        and ":" not in value
        and "\x00" not in value
        and value not in {".", ".."}
    )
