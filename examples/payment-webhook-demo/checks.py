import hashlib
import hmac
import json
import os

import pytest

SECRET = "local-demo-secret-change-me"
os.environ["DEMO_WEBHOOK_SECRET"] = SECRET

from fastapi.testclient import TestClient

import app as app_module
from app import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def isolate_database(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_DB_PATH", str(tmp_path / "payment-demo.sqlite3"))


def signed_headers(payload: dict) -> tuple[bytes, dict[str, str]]:
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    digest = hmac.new(SECRET.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return body, {"Content-Type": "application/json", "X-Demo-Signature": f"sha256={digest}"}


def test_rejects_invalid_signature():
    response = client.post(
        "/webhooks/mock-provider",
        content=b'{"event_id":"evt_1","order_id":"ord_1","payment_status":"paid"}',
        headers={"X-Demo-Signature": "sha256=invalid"},
    )
    assert response.status_code == 401


def test_accepts_signed_event_and_updates_order():
    payload = {"event_id": "evt_1", "order_id": "ord_1", "payment_status": "paid"}
    body, headers = signed_headers(payload)
    response = client.post("/webhooks/mock-provider", content=body, headers=headers)
    assert response.status_code == 200
    assert response.json()["duplicate"] is False
    assert client.get("/demo/orders/ord_1").json()["payment_status"] == "paid"


def test_duplicate_event_is_idempotent_across_client_instances():
    payload = {"event_id": "evt_1", "order_id": "ord_1", "payment_status": "paid"}
    body, headers = signed_headers(payload)
    first = client.post("/webhooks/mock-provider", content=body, headers=headers)
    second = TestClient(app).post("/webhooks/mock-provider", content=body, headers=headers)
    assert first.status_code == second.status_code == 200
    assert second.json()["duplicate"] is True


def test_rejects_unsupported_payment_status():
    payload = {"event_id": "evt_2", "order_id": "ord_2", "payment_status": "refunded-ish"}
    body, headers = signed_headers(payload)
    response = client.post("/webhooks/mock-provider", content=body, headers=headers)
    assert response.status_code == 400


def test_returns_service_unavailable_when_secret_missing(monkeypatch):
    monkeypatch.setattr(app_module, "WEBHOOK_SECRET", None)
    response = client.post("/webhooks/mock-provider", content=b"{}")
    assert response.status_code == 503


def test_rejects_non_object_json_payload():
    body = b'["not", "an", "object"]'
    digest = hmac.new(SECRET.encode("utf-8"), body, hashlib.sha256).hexdigest()
    response = client.post(
        "/webhooks/mock-provider",
        content=body,
        headers={"Content-Type": "application/json", "X-Demo-Signature": f"sha256={digest}"},
    )
    assert response.status_code == 400
