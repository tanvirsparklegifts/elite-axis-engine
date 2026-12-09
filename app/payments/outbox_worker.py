"""At-least-once Outbox dispatcher with bounded exponential retry."""
from __future__ import annotations

import logging
import random
from typing import Protocol

from app.payments.contracts import OutboxMessage, PaymentWebhookRepository

logger = logging.getLogger(__name__)


class OutboxPublisher(Protocol):
    async def publish(
        self, *, topic: str, payload: dict, idempotency_key: str
    ) -> None:
        """Publish downstream; consumers must deduplicate by idempotency_key."""


class OutboxWorker:
    def __init__(
        self,
        repository: PaymentWebhookRepository,
        publisher: OutboxPublisher,
        *,
        worker_id: str,
        batch_size: int = 20,
        lease_seconds: int = 60,
        base_retry_seconds: int = 2,
        max_retry_seconds: int = 900,
    ) -> None:
        if not worker_id or not worker_id.strip():
            raise ValueError("worker_id must be non-empty")
        if base_retry_seconds < 1 or max_retry_seconds < base_retry_seconds:
            raise ValueError("retry bounds are invalid")
        self.repository = repository
        self.publisher = publisher
        self.worker_id = worker_id
        self.batch_size = batch_size
        self.lease_seconds = lease_seconds
        self.base_retry_seconds = base_retry_seconds
        self.max_retry_seconds = max_retry_seconds

    async def run_once(self) -> int:
        messages = await self.repository.claim_outbox(
            worker_id=self.worker_id,
            limit=self.batch_size,
            lease_seconds=self.lease_seconds,
        )
        published = 0
        for message in messages:
            try:
                await self.publisher.publish(
                    topic=message.topic,
                    payload=dict(message.payload),
                    idempotency_key=str(message.id),
                )
            except Exception as exc:
                delay = self._retry_delay(message)
                await self.repository.schedule_retry(
                    message_id=message.id,
                    worker_id=self.worker_id,
                    delay_seconds=delay,
                    error_code=type(exc).__name__,
                )
                logger.warning(
                    "outbox delivery scheduled for retry",
                    extra={"message_id": str(message.id), "attempt": message.attempts},
                )
                continue

            # Do not swallow lease loss: a stale worker must not acknowledge a new owner's work.
            await self.repository.mark_published(
                message_id=message.id,
                worker_id=self.worker_id,
            )
            published += 1
        return published

    def _retry_delay(self, message: OutboxMessage) -> int:
        exponent = max(0, message.attempts - 1)
        capped = min(self.max_retry_seconds, self.base_retry_seconds * (2 ** min(exponent, 20)))
        return max(1, round(capped * random.uniform(0.8, 1.2)))
