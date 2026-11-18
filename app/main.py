"""TrailMate web API. Run locally: uvicorn app.main:app --reload

The endpoints are in `app/api.py`, the accounts in `app/auth.py` and the wiring (stores, agents,
the scheduler) in `app/wiring.py`. Environment variables: see `.env.example`.
"""

from __future__ import annotations

import os

import psycopg

from .wiring import create_app_from_env


def database_ok() -> bool:
    """True when Postgres answers. Never raises, so /health always responds."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        return False
    try:
        with psycopg.connect(url, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
    except psycopg.Error:
        return False
    return True


app = create_app_from_env(health=lambda: {"database": database_ok()})
