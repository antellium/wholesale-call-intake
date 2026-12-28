from fastapi.testclient import TestClient

from app import app


client = TestClient(app)


def test_health_returns_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_works_without_secrets(monkeypatch):
    for name in (
        "CALLRAIL_API_KEY",
        "OPENAI_API_KEY",
        "GOOGLE_SA_JSON_B64",
        "WHOLESALE_DOC_ID",
    ):
        monkeypatch.delenv(name, raising=False)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
