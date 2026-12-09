"""Sandbox-only payment webhook receiver example.

This example demonstrates raw-body HMAC verification and in-process
idempotency. It is NOT production-ready: replace the in-memory store
with durable storage and a transactional inbox/outbox before deployment.
"""
import hashlib
import hmac
import os
from typing import Any

from fastapi import FastAPI, HTTPException, Request

app = FastAPI(title="EliteAxis Payment Webhook Demo", version="0.1.0")

# No source-controlled fallback: configure a unique secret through the environment.
WEBHOOK_SECRET = os.getenv("DEMO_WEBHOOK_SECRET")

# Demo-only process memory. Data is lost on restart and is not shared across workers.
processed_event_ids: set[str] = set()
order_payment_states: dict[str, str] = {}
ALLOWED_PAYMENT_STATUSES = {"pending", "processing", "paid", "failed", "cancelled"}


def verify_signature(raw_body: bytes, supplied_signature: str, secret: str) -> bool:
    """Verify a provider-style 'sha256=<hex digest>' HMAC header."""
    if not supplied_signature.startswith("sha256="):
        return False
    supplied_digest = supplied_signature.removeprefix("sha256=")
    expected_digest = hmac.new(
        secret.encode("utf-8"), raw_body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected_digest, supplied_digest)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "mode": "sandbox-demo"}


@app.post("/webhooks/mock-provider")
async def receive_mock_webhook(request: Request) -> dict[str, Any]:
    if not WEBHOOK_SECRET:
        raise HTTPException(status_code=503, detail="Webhook secret is not configured")

    raw_body = await request.body()
    signature = request.headers.get("X-Demo-Signature", "")

    if not verify_signature(raw_body, signature, WEBHOOK_SECRET):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")

    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc

    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="JSON payload must be an object")

    event_id = payload.get("event_id")
    order_id = payload.get("order_id")
    payment_status = payload.get("payment_status")

    if not all(isinstance(value, str) and value.strip() for value in (event_id, order_id, payment_status)):
        raise HTTPException(
            status_code=400,
            detail="event_id, order_id and payment_status are required non-empty strings",
        )

    if payment_status not in ALLOWED_PAYMENT_STATUSES:
        raise HTTPException(status_code=400, detail="Unsupported payment_status")

    if event_id in processed_event_ids:
        return {"received": True, "duplicate": True, "event_id": event_id}

    # In production, persist the event ID and order update atomically.
    processed_event_ids.add(event_id)
    order_payment_states[order_id] = payment_status

    return {"received": True, "duplicate": False, "event_id": event_id}


@app.get("/demo/orders/{order_id}")
async def get_demo_order(order_id: str) -> dict[str, str]:
    status = order_payment_states.get(order_id)
    if status is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return {"order_id": order_id, "payment_status": status}
