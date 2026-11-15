from fastapi.testclient import TestClient

from app.main import app


def test_health_answers_without_a_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    body = TestClient(app).get("/health").json()
    assert body == {"ok": True, "database": False}
