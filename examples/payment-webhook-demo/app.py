"""Sandbox-only payment webhook receiver with durable local demo storage.

SQLite demonstrates durable event deduplication and atomic order updates for
a single-node demo. It is not a substitute for managed PostgreSQL in a
multi-instance production payment integration.
"""
import hashlib
import hmac
import os
import sqlite3
from typing import Any

from fastapi import FastAPI, HTTPException, Request

app = FastAPI(title="EliteAxis Payment Webhook Demo", version="0.2.0")

WEBHOOK_SECRET = os.getenv("DEMO_WEBHOOK_SECRET")
ALLOWED_PAYMENT_STATUSES = {"pending", "processing", "paid", "failed", "cancelled"}
ALLOWED_STATUS_TRANSITIONS = {
    "pending": {"pending", "processing", "paid", "failed", "cancelled"},
    "processing": {"processing", "paid", "failed", "cancelled"},
    "paid": {"paid"},
    "failed": {"failed"},
    "cancelled": {"cancelled"},
}
PROVIDER_NAME = "mock-provider"


class InvalidStateTransition(ValueError):
    """Raised when an event attempts a disallowed payment-state transition."""


def database_path() -> str:
    path = os.getenv("DEMO_DB_PATH", "payment_demo.sqlite3")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return path


def initialize_database() -> None:
    with sqlite3.connect(database_path(), timeout=10) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS processed_webhook_events (
                provider TEXT NOT NULL,
                event_id TEXT NOT NULL,
                received_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (provider, event_id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS demo_orders (
                order_id TEXT PRIMARY KEY,
                payment_status TEXT NOT NULL,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )


def verify_signature(raw_body: bytes, supplied_signature: str, secret: str) -> bool:
    """Verify a provider-style 'sha256=<hex digest>' HMAC header."""
    if not supplied_signature.startswith("sha256="):
        return False
    supplied_digest = supplied_signature.removeprefix("sha256=")
    expected_digest = hmac.new(
        secret.encode("utf-8"), raw_body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected_digest, supplied_digest)


def persist_event_and_order(event_id: str, order_id: str, payment_status: str) -> bool:
    """Atomically persist an event and order update; return True for duplicates."""
    initialize_database()
    connection = sqlite3.connect(database_path(), timeout=10)
    try:
        connection.execute("BEGIN IMMEDIATE")
        try:
            connection.execute(
                "INSERT INTO processed_webhook_events (provider, event_id) VALUES (?, ?)",
                (PROVIDER_NAME, event_id),
            )
        except sqlite3.IntegrityError:
            connection.rollback()
            return True

        current = connection.execute(
            "SELECT payment_status FROM demo_orders WHERE order_id = ?",
            (order_id,),
        ).fetchone()

        if current is not None:
            current_status = current[0]
            if payment_status not in ALLOWED_STATUS_TRANSITIONS[current_status]:
                raise InvalidStateTransition(
                    f"Cannot transition payment status from {current_status} to {payment_status}"
                )
            connection.execute(
                """
                UPDATE demo_orders
                SET payment_status = ?, updated_at = CURRENT_TIMESTAMP
                WHERE order_id = ?
                """,
                (payment_status, order_id),
            )
        else:
            connection.execute(
                "INSERT INTO demo_orders (order_id, payment_status) VALUES (?, ?)",
                (order_id, payment_status),
            )

        connection.commit()
        return False
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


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

    try:
        duplicate = persist_event_and_order(event_id, order_id, payment_status)
    except InvalidStateTransition as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return {"received": True, "duplicate": duplicate, "event_id": event_id}


@app.get("/demo/orders/{order_id}")
async def get_demo_order(order_id: str) -> dict[str, str]:
    initialize_database()
    with sqlite3.connect(database_path(), timeout=10) as connection:
        row = connection.execute(
            "SELECT payment_status FROM demo_orders WHERE order_id = ?",
            (order_id,),
        ).fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Order not found")
    return {"order_id": order_id, "payment_status": row[0]}
