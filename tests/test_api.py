from fastapi.testclient import TestClient
from app import main
from app.store import ContextStore


def test_context_endpoint_version_conflict(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "store", ContextStore(str(tmp_path / "api.sqlite3")))
    client = TestClient(main.app)
    payload = {"scope": "merchant", "context_id": "m_test", "version": 1,
               "payload": {"merchant_id": "m_test"}}
    first = client.post("/v1/context", json=payload)
    second = client.post("/v1/context", json=payload)
    assert first.status_code == 200
    assert first.json()["accepted"] is True
    assert second.status_code == 409
    assert second.json()["detail"]["reason"] == "stale_version"


def test_health_and_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "store", ContextStore(str(tmp_path / "api.sqlite3")))
    client = TestClient(main.app)
    health = client.get("/v1/healthz")
    metadata = client.get("/v1/metadata")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert set(health.json()["contexts_loaded"]) == {"category", "merchant", "customer", "trigger"}
    assert metadata.status_code == 200
    assert "approach" in metadata.json()
