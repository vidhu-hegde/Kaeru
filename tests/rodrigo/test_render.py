"""render.yaml (the Render Blueprint) and its start script: no secrets in the file, and the
screens reach the API inside the service."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
BLUEPRINT = yaml.safe_load((ROOT / "render.yaml").read_text())
SECRETS = {
    "ANTHROPIC_API_KEY",
    "RIDB_API_KEY",
    "NPS_API_KEY",
    "ORS_API_KEY",
    "TWILIO_ACCOUNT_SID",
    "TWILIO_AUTH_TOKEN",
    "TWILIO_FROM_NUMBER",
    "SMTP_PASSWORD",
}


def env_vars() -> dict[str, dict]:
    (service,) = BLUEPRINT["services"]
    return {v["key"]: v for v in service["envVars"]}


def test_secrets_are_asked_for_never_written_in_the_file():
    env = env_vars()
    for key in SECRETS:
        assert env[key] == {"key": key, "sync": False}, key


def test_the_database_comes_from_render_and_is_closed_to_the_internet():
    (db,) = BLUEPRINT["databases"]
    assert env_vars()["DATABASE_URL"]["fromDatabase"]["name"] == db["name"]
    assert db["ipAllowList"] == []


def test_the_screens_talk_to_the_api_inside_the_service():
    script = (ROOT / "scripts" / "render_start.sh").read_text()
    assert "--host 127.0.0.1 --port 8000" in script
    assert env_vars()["API_URL"]["value"] == "http://127.0.0.1:8000"
    assert BLUEPRINT["services"][0]["dockerCommand"] == "bash scripts/render_start.sh"
    assert env_vars()["COOKIE_SECURE"]["value"] == "true"
