"""PostgreSQL persistence and local-vs-statement reconciliation."""
from __future__ import annotations

from dataclasses import dataclass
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


class PostgresStatementRepository:
    """Import normalized statement rows and persist deterministic mismatch evidence."""

    def __init__(self, dsn: str) -> None:
        if not isinstance(dsn, str) or not dsn.strip():
            raise ValueError("PostgreSQL DSN must be configured")
        self._dsn = dsn

    async def import_and_reconcile(
        self,
        *,
        tenant_id: UUID,
        provider: str,
        provider_account_ref: str,
        environment: str,
        source_filename: str,
        statement: ParsedStatement,
    ) -> StatementImportResult:
        if not isinstance(tenant_id, UUID):
            raise ValueError("tenant_id must be a UUID")
        if not provider or len(provider) > 64:
            raise ValueError("provider must be 1-64 characters")
        if not provider_account_ref or len(provider_account_ref) > 200:
            raise ValueError("provider_account_ref must be 1-200 characters")
        if environment not in {"sandbox", "live"}:
            raise ValueError("environment must be sandbox or live")
        filename = Path(source_filename).name
        if not filename or len(filename) > 255:
            raise ValueError("source_filename must be 1-255 characters")

        candidate_id = uuid4()
        async with await psycopg.AsyncConnection.connect(self._dsn) as conn:
            async with conn.transaction():
                cursor = await conn.execute(
                    """
                    INSERT INTO payment_statement_imports
                      (id, tenant_id, provider, provider_account_ref, environment,
                       statement_sha256, source_filename, row_count)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (tenant_id, provider, provider_account_ref, environment, statement_sha256)
                    DO NOTHING
                    RETURNING id
                    """,
                    (candidate_id, tenant_id, provider, provider_account_ref,
                     environment, statement.sha256, filename, len(statement.rows)),
                )
                inserted = await cursor.fetchone()
                if inserted is None:
                    existing = await (await conn.execute(
                        """
                        SELECT id, row_count, mismatch_count FROM payment_statement_imports
                        WHERE tenant_id = %s AND provider = %s AND provider_account_ref = %s
                          AND environment = %s AND statement_sha256 = %s
                        """,
                        (tenant_id, provider, provider_account_ref, environment, statement.sha256),
                    )).fetchone()
                    if existing is None:
                        raise RuntimeError("duplicate statement import disappeared during lookup")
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

                await conn.execute(
                    "UPDATE payment_statement_imports SET mismatch_count = %s WHERE id = %s",
                    (mismatches, import_id),
                )
                return StatementImportResult(import_id, False, len(statement.rows), mismatches)
