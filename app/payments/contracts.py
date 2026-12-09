"""Provider-neutral payment persistence contracts.

These are interfaces and validation primitives only. No database driver or live
payment provider is configured by this module.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Protocol
from uuid import UUID

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class WebhookEnvelope:
    tenant_id: UUID
    provider: str
    provider_account_ref: str
    environment: str
    provider_event_id: str
    event_type: str
    payload: Mapping[str, Any]
    payload_sha256: str

    def __post_init__(self) -> None:
        for field_name in (
            "provider", "provider_account_ref", "provider_event_id", "event_type"
        ):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} must be a non-empty string")
        if self.environment not in {"sandbox", "live"}:
            raise ValueError("environment must be 'sandbox' or 'live'")
        if not isinstance(self.payload, Mapping):
            raise ValueError("payload must be a mapping")
        if not isinstance(self.payload_sha256, str) or not _SHA256_RE.fullmatch(self.payload_sha256):
            raise ValueError("payload_sha256 must be a lowercase SHA-256 hex digest")


@dataclass(frozen=True, slots=True)
class InboxAcceptResult:
    inbox_id: UUID
    duplicate: bool


@dataclass(frozen=True, slots=True)
class OutboxMessage:
    id: UUID
    tenant_id: UUID
    topic: str
    payload: Mapping[str, Any]
    attempts: int
    max_attempts: int


class PaymentWebhookRepository(Protocol):
    async def accept_webhook(self, envelope: WebhookEnvelope) -> InboxAcceptResult:
        """Atomically insert inbox + initial outbox intent; return existing ID on duplicate."""

    async def claim_outbox(
        self, *, worker_id: str, limit: int, lease_seconds: int
    ) -> list[OutboxMessage]:
        """Claim eligible rows atomically, normally with FOR UPDATE SKIP LOCKED."""

    async def mark_published(self, *, message_id: UUID, worker_id: str) -> None:
        """Mark published only when the caller owns the active lease."""

    async def schedule_retry(
        self, *, message_id: UUID, worker_id: str, delay_seconds: int, error_code: str
    ) -> None:
        """Release lease and schedule bounded retry with backoff."""

    async def mark_dead_letter(
        self, *, message_id: UUID, worker_id: str, error_code: str
    ) -> None:
        """Move exhausted delivery to review/dead-letter state."""


class ReconciliationRepository(Protocol):
    async def record_mismatch(
        self,
        *,
        tenant_id: UUID,
        provider: str,
        provider_account_ref: str,
        environment: str,
        mismatch_type: str,
        local_snapshot: Mapping[str, Any],
        provider_snapshot: Mapping[str, Any],
    ) -> UUID:
        """Persist a redacted local-vs-provider mismatch for investigation."""
