"""PostgreSQL statement import, coverage reconciliation, and mismatch operations."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

from app.payments.statement_import import ParsedStatement


@dataclass(frozen=True, slots=True)
class StatementImportResult:
    import_id: UUID
    duplicate: bool
    imported_rows: int
    mismatch_count: int


@dataclass(frozen=True, slots=True)
class ReconciliationMismatch:
    id: UUID
    provider: str
    provider_account_ref: str
    environment: str
    mismatch_type: str
    resolution_status: str
    local_snapshot: dict
    provider_snapshot: dict
    detected_at: datetime
    resolution_note: str | None


class InvalidReconciliationTransition(ValueError):
    """Raised when a mismatch status transition is not allowed."""


class PostgresStatementRepository:
    """Import normalized statement rows and manage tenant-scoped mismatch evidence."""

    def __init__(self, dsn: str) -> None:
        if not isinstance(dsn, str) or not dsn.strip():
            raise ValueError("PostgreSQL DSN must be configured")
        self._dsn = dsn

    @staticmethod
    def _validate_period(
        period_start: datetime | None,
        period_end: datetime | None,
        period_complete: bool,
    ) -> tuple[datetime | None, datetime | None]:
        if not isinstance(period_complete, bool):
            raise ValueError("period_complete must be a boolean")
        if (period_start is None) != (period_end is None):
            raise ValueError("period_start and period_end must be supplied together")
        if period_start is None:
            if period_complete:
                raise ValueError("complete-period reconciliation requires explicit period bounds")
            return None, None
        if not isinstance(period_start, datetime) or not isinstance(period_end, datetime):
            raise ValueError("period bounds must be datetime values")
        if period_start.tzinfo is None or period_end.tzinfo is None or period_start.utcoffset() is None or period_end.utcoffset() is None:
            raise ValueError("period bounds must include timezones")
        start = period_start.astimezone(timezone.utc)
        end = period_end.astimezone(timezone.utc)
        if start >= end:
            raise ValueError("period_start must be earlier than period_end")
        return start, end

    async def import_and_reconcile(
        self,
        *,
        tenant_id: UUID,
        provider: str,
        provider_account_ref: str,
        environment: str,
        source_filename: str,
        statement: ParsedStatement,
        period_start: datetime | None = None,
        period_end: datetime | None = None,
        period_complete: bool = False,
    ) -> StatementImportResult:
        if not isinstance(tenant_id, UUID):
            raise ValueError("tenant_id must be a UUID")
        if not isinstance(provider, str) or not provider.strip() or len(provider) > 64:
            raise ValueError("provider must be 1-64 characters")
        if not isinstance(provider_account_ref, str) or not provider_account_ref.strip() or len(provider_account_ref) > 200:
            raise ValueError("provider_account_ref must be 1-200 characters")
        if environment not in {"sandbox", "live"}:
            raise ValueError("environment must be sandbox or live")
        if not isinstance(statement, ParsedStatement):
            raise ValueError("statement must be a ParsedStatement")
        provider = provider.strip()\n        provider_account_ref = provider_account_ref.strip()\n        filename = Path(source_filename).name\n        if not filename or len(filename) > 255:
            raise ValueError("source_filename must be 1-255 characters")
        start, end = self._validate_period(period_start, period_end, period_complete)

        candidate_id = uuid4()
        async with await psycopg.AsyncConnection.connect(self._dsn) as conn:
            async with conn.transaction():
                cursor = await conn.execute(
                    """
                    INSERT INTO payment_statement_imports
                      (id, tenant_id, provider, provider_account_ref, environment,
                       statement_sha256, source_filename, row_count, period_start, period_end, period_complete)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (tenant_id, provider, provider_account_ref, environment, statement_sha256)
                    DO NOTHING
                    RETURNING id
                    """,
                    (candidate_id, tenant_id, provider, provider_account_ref,
                     environment, statement.sha256, filename, len(statement.rows),
                     start, end, period_complete),
                )
                inserted = await cursor.fetchone()
                if inserted is None:
                    existing = await (await conn.execute(
                        """
                        SELECT id, row_count, mismatch_count, period_start, period_end, period_complete
                        FROM payment_statement_imports
                        WHERE tenant_id = %s AND provider = %s AND provider_account_ref = %s
                          AND environment = %s AND statement_sha256 = %s
                        """,
                        (tenant_id, provider, provider_account_ref, environment, statement.sha256),
                    )).fetchone()
                    if existing is None:
                        raise RuntimeError("duplicate statement import disappeared during lookup")
                    if (existing[3], existing[4], existing[5]) != (start, end, period_complete):
                        raise ValueError("same statement bytes were previously imported with different coverage metadata")
                    return StatementImportResult(existing[0], True, existing[1], existing[2])

                import_id = inserted[0]
                mismatches = 0
                for row in statement.rows:
                    await conn.execute(
                        """
                        INSERT INTO payment_statement_rows
                          (id, tenant_id, import_id, provider_transaction_id, provider_order_ref,
                           transaction_type, transaction_status, amount_minor, currency,
                           occurred_at, reason_code)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (uuid4(), tenant_id, import_id, row.provider_transaction_id,
                         row.provider_order_ref, row.transaction_type, row.transaction_status,
                         row.amount_minor, row.currency, row.occurred_at, row.reason_code),
                    )

                    local = await (await conn.execute(
                        """
                        SELECT id, order_id, transaction_type, transaction_status,
                               amount_minor, currency
                        FROM payment_transactions
                        WHERE tenant_id = %s AND provider = %s AND provider_account_ref = %s
                          AND environment = %s AND provider_transaction_id = %s
                        """,
                        (tenant_id, provider, provider_account_ref, environment,
                         row.provider_transaction_id),
                    )).fetchone()

                    mismatch_type = None
                    local_snapshot: dict = {}
                    transaction_id = None
                    order_id = None
                    if local is None:
                        mismatch_type = "missing_local_transaction"
                    else:
                        transaction_id, order_id, local_type, local_status, local_amount, local_currency = local
                        local_snapshot = {
                            "provider_transaction_ref": row.provider_transaction_id,
                            "status": local_status,
                            "amount_minor": local_amount,
                            "currency": local_currency.strip(),
                        }
                        if local_amount != row.amount_minor:
                            mismatch_type = "amount_mismatch"
                        elif local_currency.strip() != row.currency:
                            mismatch_type = "currency_mismatch"
                        elif local_status != row.transaction_status:
                            mismatch_type = "status_mismatch"
                        elif local_type != row.transaction_type:
                            mismatch_type = "transaction_type_mismatch"

                    if mismatch_type:
                        await conn.execute(
                            """
                            INSERT INTO payment_reconciliation_mismatches
                              (id, tenant_id, provider, provider_account_ref, environment,
                               order_id, transaction_id, mismatch_type, local_snapshot, provider_snapshot)
                            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            (uuid4(), tenant_id, provider, provider_account_ref, environment,
                             order_id, transaction_id, mismatch_type, Jsonb(local_snapshot),
                             Jsonb({
                                 "provider_transaction_ref": row.provider_transaction_id,
                                 "provider_order_ref": row.provider_order_ref,
                                 "status": row.transaction_status,
                                 "amount_minor": row.amount_minor,
                                 "currency": row.currency,
                                 "reason_code": row.reason_code,
                                 "observed_at": row.occurred_at.isoformat(),
                             })),
                        )
                        mismatches += 1

                # Only a provider-certified, complete period can support a
                # missing-from-statement conclusion. Never substitute local
                # ingestion time for provider_occurred_at.
                if period_complete and start is not None and end is not None:
                    missing_rows = await (await conn.execute(
                        """
                        SELECT pt.id, pt.order_id, pt.provider_transaction_id,
                               pt.transaction_type, pt.transaction_status, pt.amount_minor,
                               pt.currency, pt.provider_occurred_at
                        FROM payment_transactions AS pt
                        WHERE pt.tenant_id = %s AND pt.provider = %s
                          AND pt.provider_account_ref = %s AND pt.environment = %s
                          AND pt.provider_transaction_id IS NOT NULL
                          AND pt.provider_occurred_at >= %s AND pt.provider_occurred_at < %s
                          AND NOT EXISTS (
                              SELECT 1 FROM payment_statement_rows AS sr
                              WHERE sr.tenant_id = pt.tenant_id
                                AND sr.import_id = %s
                                AND sr.provider_transaction_id = pt.provider_transaction_id
                          )
                        ORDER BY pt.provider_occurred_at, pt.id
                        """,
                        (tenant_id, provider, provider_account_ref, environment, start, end, import_id),
                    )).fetchall()
                    for local in missing_rows:
                        tx_id, order_id, provider_tx_ref, tx_type, status, amount, currency, occurred = local
                        await conn.execute(
                            """
                            INSERT INTO payment_reconciliation_mismatches
                              (id, tenant_id, provider, provider_account_ref, environment,
                               order_id, transaction_id, mismatch_type, local_snapshot, provider_snapshot)
                            VALUES (%s, %s, %s, %s, %s, %s, %s,
                                    'missing_provider_statement_transaction', %s, %s)
                            """,
                            (uuid4(), tenant_id, provider, provider_account_ref, environment,
                             order_id, tx_id,
                             Jsonb({
                                 "provider_transaction_ref": provider_tx_ref,
                                 "status": status,
                                 "amount_minor": amount,
                                 "currency": currency.strip(),
                                 "observed_at": occurred.isoformat(),
                             }),
                             Jsonb({
                                 "coverage_complete": True,
                                 "period_start": start.isoformat(),
                                 "period_end": end.isoformat(),
                             })),
                        )
                        mismatches += 1

                await conn.execute(
                    "UPDATE payment_statement_imports SET mismatch_count = %s WHERE id = %s",
                    (mismatches, import_id),
                )
                return StatementImportResult(import_id, False, len(statement.rows), mismatches)

    async def list_mismatches(
        self,
        *,
        tenant_id: UUID,
        resolution_status: str | None = None,
        limit: int = 50,
    ) -> list[ReconciliationMismatch]:
        if not isinstance(tenant_id, UUID):
            raise ValueError("tenant_id must be a UUID")
        if resolution_status not in {None, "open", "investigating", "resolved", "accepted"}:
            raise ValueError("unsupported resolution_status")
        if not 1 <= limit <= 200:
            raise ValueError("limit must be between 1 and 200")
        async with await psycopg.AsyncConnection.connect(self._dsn) as conn:
            rows = await (await conn.execute(
                """
                SELECT id, provider, provider_account_ref, environment, mismatch_type,
                       resolution_status, local_snapshot, provider_snapshot, detected_at, resolution_note
                FROM payment_reconciliation_mismatches
                WHERE tenant_id = %s AND (%s::text IS NULL OR resolution_status = %s)
                ORDER BY detected_at DESC, id
                LIMIT %s
                """,
                (tenant_id, resolution_status, resolution_status, limit),
            )).fetchall()
        return [ReconciliationMismatch(*row) for row in rows]

    async def resolve_mismatch(
        self,
        *,
        tenant_id: UUID,
        mismatch_id: UUID,
        actor_id: UUID,
        to_status: str,
        note: str,
    ) -> None:
        if not isinstance(tenant_id, UUID) or not isinstance(mismatch_id, UUID) or not isinstance(actor_id, UUID):
            raise ValueError("tenant_id, mismatch_id, and actor_id must be UUIDs")
        if to_status not in {"open", "investigating", "resolved", "accepted"}:
            raise ValueError("unsupported target resolution status")
        if not isinstance(note, str) or not note.strip() or len(note.strip()) > 1000:
            raise ValueError("resolution note must be 1-1000 characters")
        async with await psycopg.AsyncConnection.connect(self._dsn) as conn:
            async with conn.transaction():
                current = await (await conn.execute(
                    """
                    SELECT resolution_status FROM payment_reconciliation_mismatches
                    WHERE tenant_id = %s AND id = %s FOR UPDATE
                    """,
                    (tenant_id, mismatch_id),
                )).fetchone()
                if current is None:
                    raise LookupError("reconciliation mismatch was not found for this tenant")
                from_status = current[0]
                allowed = {
                    "open": {"investigating", "resolved", "accepted"},
                    "investigating": {"open", "resolved", "accepted"},
                    "resolved": {"investigating"},
                    "accepted": set(),
                }
                if to_status not in allowed[from_status]:
                    raise InvalidReconciliationTransition(
                        f"transition from {from_status} to {to_status} is not allowed"
                    )
                await conn.execute(
                    """
                    UPDATE payment_reconciliation_mismatches
                    SET resolution_status = %s,
                        resolved_at = CASE WHEN %s IN ('resolved', 'accepted') THEN now() ELSE NULL END,
                        resolution_note = %s
                    WHERE tenant_id = %s AND id = %s
                    """,
                    (to_status, to_status, note.strip(), tenant_id, mismatch_id),
                )
                await conn.execute(
                    """
                    INSERT INTO payment_reconciliation_resolution_events
                      (id, tenant_id, mismatch_id, from_status, to_status, actor_id, note)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (uuid4(), tenant_id, mismatch_id, from_status, to_status, actor_id, note.strip()),
                )
