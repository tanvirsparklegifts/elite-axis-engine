"""Async PostgreSQL implementation of the provider-neutral payment repository."""
from __future__ import annotations

import re
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

from app.payments.contracts import (
    InboxAcceptResult,
    OutboxMessage,
    WebhookEnvelope,
)

_ERROR_CODE_RE = re.compile(r"[^A-Za-z0-9_.:-]+")


class LeaseLostError(RuntimeError):
    """Raised when a worker attempts to mutate a message without its active lease."""


class TenantBoundaryViolation(RuntimeError):
    """Raised when an idempotency key is presented for a different tenant."""


class WebhookConflictError(RuntimeError):
    """Raised when a repeated provider event ID has a different payload digest."""


class PostgresPaymentWebhookRepository:
    """Connection-per-operation repository; inject a DSN, never a request-supplied DSN."""

    def __init__(self, dsn: str) -> None:
        if not isinstance(dsn, str) or not dsn.strip():
            raise ValueError("PostgreSQL DSN must be configured")
        self._dsn = dsn

    async def accept_webhook(self, envelope: WebhookEnvelope) -> InboxAcceptResult:
        """Atomically persist one inbox event and its outbox publication intent."""
        candidate_id = uuid4()
        async with await psycopg.AsyncConnection.connect(self._dsn) as conn:
            async with conn.transaction():
                cursor = await conn.execute(
                    """
                    INSERT INTO webhook_inbox
                      (id, tenant_id, provider, provider_account_ref, environment,
                       provider_event_id, event_type, payload, payload_sha256)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (provider, provider_account_ref, environment, provider_event_id)
                    DO NOTHING
                    RETURNING id
                    """,
                    (
                        candidate_id,
                        envelope.tenant_id,
                        envelope.provider,
                        envelope.provider_account_ref,
                        envelope.environment,
                        envelope.provider_event_id,
                        envelope.event_type,
                        Jsonb(dict(envelope.payload)),
                        envelope.payload_sha256,
                    ),
                )
                inserted = await cursor.fetchone()
                if inserted is None:
                    existing = await (
                        await conn.execute(
                            """
                            SELECT id, tenant_id, payload_sha256 FROM webhook_inbox
                            WHERE provider = %s AND provider_account_ref = %s
                              AND environment = %s AND provider_event_id = %s
                            """,
                            (
                                envelope.provider,
                                envelope.provider_account_ref,
                                envelope.environment,
                                envelope.provider_event_id,
                            ),
                        )
                    ).fetchone()
                    if existing is None:
                        raise RuntimeError("duplicate webhook row disappeared during lookup")
                    if existing[1] != envelope.tenant_id:
                        raise TenantBoundaryViolation("provider event is already bound to another tenant")
                    if existing[2].strip() != envelope.payload_sha256:
                        raise WebhookConflictError("provider event ID was repeated with a different payload digest")
                    return InboxAcceptResult(inbox_id=existing[0], duplicate=True)

                await conn.execute(
                    """
                    INSERT INTO webhook_outbox (id, inbox_id, tenant_id, topic, payload)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        uuid4(),
                        inserted[0],
                        envelope.tenant_id,
                        "payment.webhook.received",
                        Jsonb({"inbox_id": str(inserted[0])}),
                    ),
                )
                return InboxAcceptResult(inbox_id=inserted[0], duplicate=False)

    async def claim_outbox(
        self, *, worker_id: str, limit: int, lease_seconds: int
    ) -> list[OutboxMessage]:
        if not worker_id or not worker_id.strip():
            raise ValueError("worker_id must be non-empty")
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        if not 5 <= lease_seconds <= 3600:
            raise ValueError("lease_seconds must be between 5 and 3600")

        async with await psycopg.AsyncConnection.connect(self._dsn) as conn:
            async with conn.transaction():
                # Exhausted messages are terminal even if their last worker crashed.
                await conn.execute(
                    """
                    UPDATE webhook_outbox
                    SET delivery_status = 'dead_letter',
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        last_error = COALESCE(last_error, 'max_attempts_exceeded')
                    WHERE attempts >= max_attempts
                      AND (
                        delivery_status = 'pending'
                        OR (delivery_status = 'processing' AND lease_expires_at <= now())
                      )
                    """
                )
                selected = await (
                    await conn.execute(
                        """
                        SELECT id
                        FROM webhook_outbox
                        WHERE attempts < max_attempts
                          AND (
                            (delivery_status = 'pending' AND available_at <= now())
                            OR
                            (delivery_status = 'processing' AND lease_expires_at <= now())
                          )
                        ORDER BY available_at, created_at, id
                        LIMIT %s
                        FOR UPDATE SKIP LOCKED
                        """,
                        (limit,),
                    )
                ).fetchall()
                if not selected:
                    return []

                message_ids = [row[0] for row in selected]
                rows = await (
                    await conn.execute(
                        """
                        UPDATE webhook_outbox
                        SET delivery_status = 'processing',
                            lease_owner = %s,
                            lease_expires_at = now() + (%s * interval '1 second'),
                            attempts = attempts + 1
                        WHERE id = ANY(%s)
                        RETURNING id, tenant_id, topic, payload, attempts, max_attempts
                        """,
                        (worker_id, lease_seconds, message_ids),
                    )
                ).fetchall()
                return [
                    OutboxMessage(
                        id=row[0],
                        tenant_id=row[1],
                        topic=row[2],
                        payload=row[3],
                        attempts=row[4],
                        max_attempts=row[5],
                    )
                    for row in rows
                ]

    async def mark_published(self, *, message_id: UUID, worker_id: str) -> None:
        async with await psycopg.AsyncConnection.connect(self._dsn) as conn:
            async with conn.transaction():
                cursor = await conn.execute(
                    """
                    UPDATE webhook_outbox
                    SET delivery_status = 'published',
                        published_at = now(),
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        last_error = NULL
                    WHERE id = %s AND delivery_status = 'processing'
                      AND lease_owner = %s AND lease_expires_at > now()
                    """,
                    (message_id, worker_id),
                )
                if cursor.rowcount != 1:
                    raise LeaseLostError("outbox lease is missing, expired, or owned by another worker")

    async def schedule_retry(
        self, *, message_id: UUID, worker_id: str, delay_seconds: int, error_code: str
    ) -> None:
        delay_seconds = max(1, min(int(delay_seconds), 86_400))
        safe_error = _ERROR_CODE_RE.sub("_", str(error_code))[:120] or "delivery_failed"
        async with await psycopg.AsyncConnection.connect(self._dsn) as conn:
            async with conn.transaction():
                cursor = await conn.execute(
                    """
                    UPDATE webhook_outbox
                    SET delivery_status = CASE
                            WHEN attempts >= max_attempts THEN 'dead_letter'
                            ELSE 'pending'
                        END,
                        available_at = now() + (%s * interval '1 second'),
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        last_error = %s
                    WHERE id = %s AND delivery_status = 'processing'
                      AND lease_owner = %s AND lease_expires_at > now()
                    """,
                    (delay_seconds, safe_error, message_id, worker_id),
                )
                if cursor.rowcount != 1:
                    raise LeaseLostError("outbox lease is missing, expired, or owned by another worker")

    async def mark_dead_letter(
        self, *, message_id: UUID, worker_id: str, error_code: str
    ) -> None:
        safe_error = _ERROR_CODE_RE.sub("_", str(error_code))[:120] or "delivery_failed"
        async with await psycopg.AsyncConnection.connect(self._dsn) as conn:
            async with conn.transaction():
                cursor = await conn.execute(
                    """
                    UPDATE webhook_outbox
                    SET delivery_status = 'dead_letter',
                        lease_owner = NULL,
                        lease_expires_at = NULL,
                        last_error = %s
                    WHERE id = %s AND delivery_status = 'processing'
                      AND lease_owner = %s AND lease_expires_at > now()
                    """,
                    (safe_error, message_id, worker_id),
                )
                if cursor.rowcount != 1:
                    raise LeaseLostError("outbox lease is missing, expired, or owned by another worker")
