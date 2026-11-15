"""TrailMate web API. Run locally: uvicorn app.main:app --reload

For now it only reports health. The endpoints agreed with Orchestration get added here.
"""

from __future__ import annotations

import os

import psycopg
from fastapi import FastAPI

app = FastAPI(title="TrailMate")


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


@app.get("/health")
def health() -> dict[str, bool]:
    return {"ok": True, "database": database_ok()}
