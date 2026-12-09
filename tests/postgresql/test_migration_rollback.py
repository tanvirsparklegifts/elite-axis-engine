"""PostgreSQL integration coverage for forward and reverse migration order."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

DATABASE_URL = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL is not configured")
ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "migrations" / "postgresql"


def _migration(name: str) -> str:
    return (MIGRATIONS / name).read_text()


def test_all_payment_migrations_apply_and_rollback_in_reverse_order():
    schema = f"migration_rollback_{uuid.uuid4().hex}"
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        dsn = psycopg.conninfo.make_conninfo(
            DATABASE_URL, options=f"-c search_path={schema}"
        )
        with psycopg.connect(dsn) as conn:
            conn.execute(_migration("001_payment_webhook_foundation.up.sql"))
            conn.execute(_migration("002_statement_reconciliation.up.sql"))
            conn.execute(_migration("003_reconciliation_coverage_and_resolution.up.sql"))

            assert conn.execute(
                "SELECT to_regclass('payment_reconciliation_resolution_events')"
            ).fetchone()[0] is not None
            assert conn.execute(
                "SELECT to_regclass('payment_statement_imports')"
            ).fetchone()[0] is not None

            # Roll back in strict reverse dependency order.
            conn.execute(_migration("003_reconciliation_coverage_and_resolution.down.sql"))
            conn.execute(_migration("002_statement_reconciliation.down.sql"))
            conn.execute(_migration("001_payment_webhook_foundation.down.sql"))

            for table in (
                "payment_reconciliation_resolution_events",
                "payment_statement_rows",
                "payment_statement_imports",
                "payment_reconciliation_mismatches",
                "webhook_outbox",
                "webhook_inbox",
                "payment_transactions",
                "payment_orders",
            ):
                assert conn.execute(
                    "SELECT to_regclass(%s)", (table,)
                ).fetchone()[0] is None, f"{table} remains after rollback"
    finally:
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            conn.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))
            )


def test_migration_003_rollback_refuses_cross_tenant_provider_reference_collisions():
    schema = f"migration_rollback_guard_{uuid.uuid4().hex}"
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        dsn = psycopg.conninfo.make_conninfo(
            DATABASE_URL, options=f"-c search_path={schema}"
        )
        tenant_a, tenant_b = uuid.uuid4(), uuid.uuid4()
        order_a, order_b = uuid.uuid4(), uuid.uuid4()
        with psycopg.connect(dsn) as conn:
            conn.execute(_migration("001_payment_webhook_foundation.up.sql"))
            conn.execute(_migration("002_statement_reconciliation.up.sql"))
            conn.execute(_migration("003_reconciliation_coverage_and_resolution.up.sql"))
            for tenant_id, order_id, ref in (
                (tenant_a, order_a, "tenant-a-order"),
                (tenant_b, order_b, "tenant-b-order"),
            ):
                conn.execute(
                    """INSERT INTO payment_orders
                       (id, tenant_id, merchant_order_ref, currency, amount_minor, payment_status)
                       VALUES (%s, %s, %s, 'BDT', 100, 'paid')""",
                    (order_id, tenant_id, ref),
                )
                conn.execute(
                    """INSERT INTO payment_transactions
                       (id, tenant_id, order_id, provider, provider_account_ref, environment,
                        provider_transaction_id, transaction_type, transaction_status, amount_minor, currency)
                       VALUES (%s, %s, %s, 'sample_psp', 'merchant-01', 'sandbox',
                               'same-provider-reference', 'payment', 'succeeded', 100, 'BDT')""",
                    (uuid.uuid4(), tenant_id, order_id),
                )

        with pytest.raises(
            psycopg.errors.RaiseException,
            match="cannot roll back migration 003",
        ):
            with psycopg.connect(dsn) as conn:
                conn.execute(_migration("003_reconciliation_coverage_and_resolution.down.sql"))

        # The failed rollback is transactional: migration 003 remains fully applied.
        with psycopg.connect(dsn) as conn:
            assert conn.execute(
                "SELECT to_regclass('payment_reconciliation_resolution_events')"
            ).fetchone()[0] is not None
            assert conn.execute(
                "SELECT count(*) FROM payment_transactions WHERE provider_transaction_id = %s",
                ("same-provider-reference",),
            ).fetchone()[0] == 2
    finally:
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            conn.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))
            )
