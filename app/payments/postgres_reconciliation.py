"""Async PostgreSQL persistence for redacted reconciliation mismatches."""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

_ALLOWED_SNAPSHOT_FIELDS = frozenset({
    "provider_order_ref",
    "provider_transaction_ref",
    "provider_event_ref",
    "status",
    "amount_minor",
    "currency",
    "reason_code",
    "observed_at",
})
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_PROVIDER_RE = re.compile(r"^[a-zA-Z0-9_.-]{1,64}$")


class InvalidReconciliationData(ValueError):
    """Raised when a mismatch or snapshot is outside the safe storage contract."""


def _validate_label(value: str, field: str, *, max_length: int = 128) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise InvalidReconciliationData(f"{field} must be a non-empty string of at most {max_length} characters")
    return value.strip()


def _safe_snapshot(snapshot: Mapping[str, Any]) -> dict[str, str | int | bool | None]:
    """Keep only documented reconciliation identifiers and scalar status fields."""
    if not isinstance(snapshot, Mapping):
        raise InvalidReconciliationData("snapshot must be a mapping")
    safe: dict[str, str | int | bool | None] = {}
    for key, value in snapshot.items():
        if not isinstance(key, str) or not _KEY_RE.fullmatch(key):
            raise InvalidReconciliationData("snapshot contains an invalid field name")
        if key not in _ALLOWED_SNAPSHOT_FIELDS:
            continue
        if isinstance(value, str):
            if len(value) > 256:
                raise InvalidReconciliationData("snapshot string values must not exceed 256 characters")
            safe[key] = value
        elif value is None or isinstance(value, bool) or (
            isinstance(value, int) and not isinstance(value, bool)
        ):
            safe[key] = value
        else:
            raise InvalidReconciliationData("snapshot values must be scalar strings, integers, booleans, or null")
    return safe


class PostgresReconciliationRepository:
    """Store minimal, redacted provider-vs-local mismatch evidence.

    The DSN must come from trusted server configuration. This repository does
    not fetch provider data or decide whether a payment is settled.
    """

    def __init__(self, dsn: str) -> None:
        if not isinstance(dsn, str) or not dsn.strip():
            raise ValueError("PostgreSQL DSN must be configured")
        self._dsn = dsn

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
        if not isinstance(tenant_id, UUID):
            raise InvalidReconciliationData("tenant_id must be a UUID")
        if not isinstance(provider, str) or not _PROVIDER_RE.fullmatch(provider):
            raise InvalidReconciliationData("provider contains unsupported characters")
        provider_account_ref = _validate_label(
            provider_account_ref, "provider_account_ref", max_length=200
        )
        if environment not in {"sandbox", "live"}:
            raise InvalidReconciliationData("environment must be 'sandbox' or 'live'")
        mismatch_type = _validate_label(mismatch_type, "mismatch_type", max_length=64)
        if not _KEY_RE.fullmatch(mismatch_type):
            raise InvalidReconciliationData("mismatch_type must use lowercase snake_case")

        local = _safe_snapshot(local_snapshot)
        remote = _safe_snapshot(provider_snapshot)
        mismatch_id = uuid4()

        async with await psycopg.AsyncConnection.connect(self._dsn) as conn:
            async with conn.transaction():
                await conn.execute(
                    """
                    INSERT INTO payment_reconciliation_mismatches
                      (id, tenant_id, provider, provider_account_ref, environment,
                       mismatch_type, local_snapshot, provider_snapshot)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        mismatch_id,
                        tenant_id,
                        provider,
                        provider_account_ref,
                        environment,
                        mismatch_type,
                        Jsonb(local),
                        Jsonb(remote),
                    ),
                )
        return mismatch_id
