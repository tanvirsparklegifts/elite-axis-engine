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
