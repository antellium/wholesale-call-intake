from unittest.mock import patch

from fastapi.testclient import TestClient

import app as intake
from app import app


client = TestClient(app)

TRACKED_PAYLOAD = {
    "tracking_phone_number": "7133963788",
    "duration": 90,
    "recording": "https://example.test/recording.mp3",
    "customer_name": "Pat Seller",
    "customer_phone_number": "7135550100",
    "start_time": "2026-12-28T16:00:00",
    "direction": "inbound",
}


def test_callrail_json_returns_ok_and_invokes_process_call(monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("PROCESS_INLINE", raising=False)
    with patch.object(intake, "process_call") as mocked:
        response = client.post("/callrail", json=TRACKED_PAYLOAD)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    mocked.assert_called_once()
    assert mocked.call_args.args[0]["customer_name"] == "Pat Seller"


def test_callrail_form_payload_returns_ok(monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("PROCESS_INLINE", raising=False)
    with patch.object(intake, "process_call") as mocked:
        response = client.post("/callrail", data=TRACKED_PAYLOAD)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    mocked.assert_called_once()
    assert mocked.call_args.args[0]["duration"] == "90"


def test_callrail_inline_on_vercel_awaits_process_call(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("PROCESS_INLINE", raising=False)
    seen = {}

    def fake_process(payload):
        seen["payload"] = payload
        seen["done"] = True

    with patch.object(intake, "process_call", side_effect=fake_process):
        response = client.post("/callrail", json=TRACKED_PAYLOAD)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert seen.get("done") is True
    assert seen["payload"]["tracking_phone_number"] == "7133963788"


def test_callrail_inline_still_returns_ok_when_process_call_raises(monkeypatch):
    monkeypatch.setenv("PROCESS_INLINE", "1")
    monkeypatch.delenv("VERCEL", raising=False)
    with patch.object(intake, "process_call", side_effect=RuntimeError("boom")):
        response = client.post("/callrail", json=TRACKED_PAYLOAD)
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_process_inline_flag(monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("PROCESS_INLINE", raising=False)
    assert intake.process_inline() is False

    monkeypatch.setenv("PROCESS_INLINE", "true")
    assert intake.process_inline() is True

    monkeypatch.delenv("PROCESS_INLINE", raising=False)
    monkeypatch.setenv("VERCEL", "1")
    assert intake.process_inline() is True
