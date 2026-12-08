from pathlib import Path

from app.config import Settings

ENV_EXAMPLE = Path(__file__).resolve().parents[3] / ".env.example"


def listed_keys() -> set[str]:
    keys = set()
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            keys.add(line.split("=", 1)[0].strip())
    return keys


def test_every_setting_is_listed():
    expected = {name.upper() for name in Settings.model_fields}

    missing = expected - listed_keys()

    assert not missing, f".env.example is missing: {sorted(missing)}"
