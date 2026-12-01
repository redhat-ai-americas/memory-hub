"""The sample endpoint is transport-only and does not touch persistence."""

from fastapi.testclient import TestClient

from src.authorization import Access, Principal, get_access
from src.config import Settings, get_settings
from src.main import app


def test_preview_uses_core_and_does_not_require_a_database():
    app.dependency_overrides[get_access] = lambda: Access(principal=Principal("alice", "user", "tenant-a"))
    app.dependency_overrides[get_settings] = lambda: Settings(embedding_url="")
    try:
        with TestClient(app) as client:
            response = client.post("/api/rules/test", json={
                "tier": "regex", "sample": "Contact alice@example.com",
                "pattern_set": "pii", "action": "block",
            })
            assert response.status_code == 200
            assert response.json()["matched"] is True
            assert response.json()["action"] == "block"
            assert client.post("/api/rules/test", json={
                "tier": "embedding", "sample": "hello", "action": "flag",
            }).status_code == 503
            assert client.post("/api/rules/test", json={
                "tier": "embedding", "sample": "hello", "action": "flag", "reference": "other",
            }).status_code == 422
    finally:
        app.dependency_overrides.clear()
