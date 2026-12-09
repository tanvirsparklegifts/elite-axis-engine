import hashlib
import hmac
import json
import os
import sqlite3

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



def test_allows_forward_payment_state_transitions():
    for index, status in enumerate(("pending", "processing", "paid"), start=1):
        payload = {
            "event_id": f"evt_forward_{index}",
            "order_id": "ord_forward",
            "payment_status": status,
        }
        body, headers = signed_headers(payload)
        response = client.post("/webhooks/mock-provider", content=body, headers=headers)
        assert response.status_code == 200
        assert client.get("/demo/orders/ord_forward").json()["payment_status"] == status


def test_rejects_regressive_transition_and_rolls_back_event():
    initial = {"event_id": "evt_paid", "order_id": "ord_terminal", "payment_status": "paid"}
    body, headers = signed_headers(initial)
    assert client.post("/webhooks/mock-provider", content=body, headers=headers).status_code == 200

    stale = {"event_id": "evt_stale", "order_id": "ord_terminal", "payment_status": "processing"}
    stale_body, stale_headers = signed_headers(stale)
    ignored = client.post("/webhooks/mock-provider", content=stale_body, headers=stale_headers)
    assert ignored.status_code == 200
    assert ignored.json()["ignored"] is True
    assert client.get("/demo/orders/ord_terminal").json()["payment_status"] == "paid"

    # The signed stale event is durably recorded to prevent provider retry loops.
    with sqlite3.connect(os.environ["DEMO_DB_PATH"]) as connection:
        count = connection.execute(
            "SELECT COUNT(*) FROM processed_webhook_events WHERE event_id = ?",
            ("evt_stale",),
        ).fetchone()[0]
    assert count == 1


def test_rejects_blank_event_identifier():
    payload = {"event_id": " ", "order_id": "ord_blank", "payment_status": "pending"}
    body, headers = signed_headers(payload)
    response = client.post("/webhooks/mock-provider", content=body, headers=headers)
    assert response.status_code == 400
