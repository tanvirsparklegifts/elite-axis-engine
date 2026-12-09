"""Integration tests for the concrete async PostgreSQL repository and worker."""
from __future__ import annotations

import asyncio
import os
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from app.payments.contracts import WebhookEnvelope
from app.payments.outbox_worker import OutboxWorker
from app.payments.postgres_repository import (
    LeaseLostError,
    PostgresPaymentWebhookRepository,
)

DATABASE_URL = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL is not configured")
ROOT = Path(__file__).resolve().parents[2]
UP = (ROOT / "migrations/postgresql/001_payment_webhook_foundation.up.sql").read_text()


@pytest.fixture
def payment_db():
    schema = f"repo_{uuid.uuid4().hex}"
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        dsn = psycopg.conninfo.make_conninfo(
            DATABASE_URL, options=f"-c search_path={schema}"
        )
        with psycopg.connect(dsn) as conn:
            conn.execute(UP)
        yield dsn, schema
    finally:
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))


def envelope(event_id: str | None = None) -> WebhookEnvelope:
    return WebhookEnvelope(
        tenant_id=uuid.uuid4(),
        provider="mock-provider",
        provider_account_ref="sandbox-account",
        environment="sandbox",
        provider_event_id=event_id or f"evt-{uuid.uuid4()}",
        event_type="payment.succeeded",
        payload={"event": "payment.succeeded", "amount": 1250},
        payload_sha256="a" * 64,
    )


def count_rows(dsn: str, table: str) -> int:
    # table is a test-owned constant, never user input.
    with psycopg.connect(dsn) as conn:
        return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_accept_webhook_is_atomic_and_duplicate_safe(payment_db):
    dsn, _ = payment_db
    repository = PostgresPaymentWebhookRepository(dsn)
    event = envelope("duplicate-event")

    results = asyncio.run(_accept_twice(repository, event))
    assert sorted(result.duplicate for result in results) == [False, True]
    first = next(result for result in results if not result.duplicate)
    second = next(result for result in results if result.duplicate)
    assert first.inbox_id == second.inbox_id
    assert count_rows(dsn, "webhook_inbox") == 1
    assert count_rows(dsn, "webhook_outbox") == 1

    with psycopg.connect(dsn) as conn:
        row = conn.execute(
            "SELECT topic, payload FROM webhook_outbox"
        ).fetchone()
    assert row[0] == "payment.webhook.received"
    assert row[1] == {"inbox_id": str(first.inbox_id)}

    from app.payments.postgres_repository import TenantBoundaryViolation, WebhookConflictError

    other_tenant = WebhookEnvelope(
        tenant_id=uuid.uuid4(),
        provider=event.provider,
        provider_account_ref=event.provider_account_ref,
        environment=event.environment,
        provider_event_id=event.provider_event_id,
        event_type=event.event_type,
        payload=event.payload,
        payload_sha256=event.payload_sha256,
    )
    with pytest.raises(TenantBoundaryViolation):
        asyncio.run(repository.accept_webhook(other_tenant))

    altered_payload = WebhookEnvelope(
        tenant_id=event.tenant_id,
        provider=event.provider,
        provider_account_ref=event.provider_account_ref,
        environment=event.environment,
        provider_event_id=event.provider_event_id,
        event_type=event.event_type,
        payload={"event": "tampered"},
        payload_sha256="b" * 64,
    )
    with pytest.raises(WebhookConflictError):
        asyncio.run(repository.accept_webhook(altered_payload))


async def _accept_twice(repository, event):
    import asyncio
    return await asyncio.gather(
        repository.accept_webhook(event),
        repository.accept_webhook(event),
    )


def test_expired_lease_is_reclaimed_and_stale_worker_cannot_ack(payment_db):
    dsn, _ = payment_db
    repository = PostgresPaymentWebhookRepository(dsn)
    asyncio.run(repository.accept_webhook(envelope()))

    first = asyncio.run(
        repository.claim_outbox(worker_id="worker-a", limit=1, lease_seconds=5)
    )[0]
    with psycopg.connect(dsn) as conn:
        conn.execute(
            "UPDATE webhook_outbox SET lease_expires_at = now() - interval '1 second' WHERE id = %s",
            (first.id,),
        )

    second = asyncio.run(
        repository.claim_outbox(worker_id="worker-b", limit=1, lease_seconds=30)
    )[0]
    assert second.id == first.id
    assert second.attempts == 2

    with pytest.raises(LeaseLostError):
        asyncio.run(repository.mark_published(message_id=first.id, worker_id="worker-a"))
    asyncio.run(repository.mark_published(message_id=second.id, worker_id="worker-b"))

    with psycopg.connect(dsn) as conn:
        status = conn.execute(
            "SELECT delivery_status, lease_owner FROM webhook_outbox WHERE id = %s",
            (second.id,),
        ).fetchone()
    assert status == ("published", None)


class RecordingPublisher:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.calls = []

    async def publish(self, *, topic: str, payload: dict, idempotency_key: str):
        if self.fail:
            raise RuntimeError("do not persist exception message")
        self.calls.append((topic, payload, idempotency_key))


def test_worker_publishes_with_stable_idempotency_key(payment_db):
    dsn, _ = payment_db
    repository = PostgresPaymentWebhookRepository(dsn)
    asyncio.run(repository.accept_webhook(envelope()))
    publisher = RecordingPublisher()
    worker = OutboxWorker(repository, publisher, worker_id="worker-success")

    published = asyncio.run(worker.run_once())
    assert published == 1
    assert len(publisher.calls) == 1
    assert publisher.calls[0][0] == "payment.webhook.received"
    assert publisher.calls[0][2]

    with psycopg.connect(dsn) as conn:
        row = conn.execute(
            "SELECT delivery_status, published_at IS NOT NULL FROM webhook_outbox"
        ).fetchone()
    assert row == ("published", True)


def test_worker_sends_exhausted_delivery_to_dead_letter(payment_db):
    dsn, _ = payment_db
    repository = PostgresPaymentWebhookRepository(dsn)
    asyncio.run(repository.accept_webhook(envelope()))
    with psycopg.connect(dsn) as conn:
        conn.execute("UPDATE webhook_outbox SET max_attempts = 1")

    worker = OutboxWorker(
        repository,
        RecordingPublisher(fail=True),
        worker_id="worker-failing",
        base_retry_seconds=1,
        max_retry_seconds=2,
    )
    assert asyncio.run(worker.run_once()) == 0

    with psycopg.connect(dsn) as conn:
        row = conn.execute(
            "SELECT delivery_status, lease_owner, last_error FROM webhook_outbox"
        ).fetchone()
    assert row == ("dead_letter", None, "RuntimeError")

def test_worker_schedules_retry_without_leaking_exception_text(payment_db):
    dsn, _ = payment_db
    repository = PostgresPaymentWebhookRepository(dsn)
    asyncio.run(repository.accept_webhook(envelope()))
    worker = OutboxWorker(
        repository,
        RecordingPublisher(fail=True),
        worker_id="worker-retry",
        base_retry_seconds=1,
        max_retry_seconds=2,
    )
    assert asyncio.run(worker.run_once()) == 0

    with psycopg.connect(dsn) as conn:
        row = conn.execute(
            """
            SELECT delivery_status, lease_owner, lease_expires_at IS NULL,
                   attempts, last_error, available_at > now()
            FROM webhook_outbox
            """
        ).fetchone()
    assert row == ("pending", None, True, 1, "RuntimeError", True)
