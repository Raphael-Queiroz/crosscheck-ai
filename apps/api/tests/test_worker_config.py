"""Acceptance tests for T-033a: worker settings, `.env.example` and the development compose file
(D-037 points 1 and 2, R-TEN-05). No Postgres."""

import math
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from app.config import Settings, WorkerSettings

REPO = Path(__file__).resolve().parents[3]
MAINTENANCE_URL = "postgresql://maintenance:pw@localhost:5432/crosscheck"


def compose() -> dict:
    return yaml.safe_load((REPO / "docker-compose.yml").read_text(encoding="utf-8"))


def env_example_keys() -> set[str]:
    keys = set()
    for line in (REPO / ".env.example").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            keys.add(line.split("=", 1)[0].strip())
    return keys


# --- Settings ---------------------------------------------------------------------------------


def test_the_settings_routes_receive_hold_no_maintenance_url():
    assert "database_url_maintenance" not in Settings.model_fields


def test_worker_settings_defaults(monkeypatch):
    monkeypatch.delenv("WORKER_POLL_SECONDS", raising=False)

    settings = WorkerSettings(database_url_maintenance=MAINTENANCE_URL)

    assert settings.database_url_maintenance == MAINTENANCE_URL
    assert settings.worker_poll_seconds == 2


def test_worker_settings_read_the_environment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL_MAINTENANCE", MAINTENANCE_URL)
    monkeypatch.setenv("WORKER_POLL_SECONDS", "0.5")

    settings = WorkerSettings()

    assert settings.database_url_maintenance == MAINTENANCE_URL
    assert settings.worker_poll_seconds == 0.5


@pytest.mark.parametrize("value", ["", "   "], ids=["empty", "blank"])
def test_blank_maintenance_url_is_rejected(value):
    with pytest.raises(ValidationError):
        WorkerSettings(database_url_maintenance=value)


@pytest.mark.parametrize("value", [0, -1, math.inf, math.nan, True])
def test_worker_poll_seconds_must_be_a_positive_finite_number(value):
    with pytest.raises(ValidationError):
        WorkerSettings(database_url_maintenance=MAINTENANCE_URL, worker_poll_seconds=value)


def test_every_worker_setting_is_listed_in_env_example():
    expected = {name.upper() for name in WorkerSettings.model_fields}

    assert expected <= env_example_keys(), sorted(expected - env_example_keys())


# --- Development compose file -----------------------------------------------------------------


def test_api_container_gets_the_maintenance_url_and_the_poll_interval():
    environment = compose()["services"]["api"]["environment"]

    assert str(environment["DATABASE_URL_MAINTENANCE"]).startswith("postgresql://maintenance:")
    assert "WORKER_POLL_SECONDS" in environment


def test_no_other_published_service_gets_the_maintenance_url():
    services = compose()["services"]
    holders = {
        name
        for name, service in services.items()
        if "DATABASE_URL_MAINTENANCE" in (service.get("environment") or {})
    }

    assert holders == {"api"}


def test_api_mounts_the_repository_data_folder_with_write_access():
    data = compose()
    volumes = data["services"]["api"].get("volumes") or []

    assert "./data:/data" in volumes
    # Only /data must be writable; read-only mounts such as eval results (T-035a) are fine.
    assert not any(str(volume).startswith("./data:/data:") for volume in volumes)
    assert "files-data" not in (data.get("volumes") or {})
    assert not any(
        "files-data" in str(volume)
        for service in data["services"].values()
        for volume in service.get("volumes") or []
    )
