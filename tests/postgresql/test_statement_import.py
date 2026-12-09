"""PostgreSQL integration tests for statement import and reconciliation."""
from __future__ import annotations

import asyncio
import os
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from app.payments.postgres_statement_repository import PostgresStatementRepository
from app.payments.statement_import import parse_statement_csv

DATABASE_URL = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL is not configured")
ROOT = Path(__file__).resolve().parents[2]
UP_001 = (ROOT / "migrations/postgresql/001_payment_webhook_foundation.up.sql").read_text()
UP_002 = (ROOT / "migrations/postgresql/002_statement_reconciliation.up.sql").read_text()


@pytest.fixture
def statement_db():
    schema = f"statement_{uuid.uuid4().hex}"
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        dsn = psycopg.conninfo.make_conninfo(DATABASE_URL, options=f"-c search_path={schema}")
        with psycopg.connect(dsn) as conn:
            conn.execute(UP_001)
            conn.execute(UP_002)
        yield dsn
    finally:
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))


def test_import_is_idempotent_and_persists_only_normalized_rows(statement_db):
    dsn = statement_db
    tenant_id = uuid.uuid4()
    order_id = uuid.uuid4()
    transaction_id = uuid.uuid4()
    with psycopg.connect(dsn) as conn:
        conn.execute(
            """INSERT INTO payment_orders
               (id, tenant_id, merchant_order_ref, currency, amount_minor, payment_status)
               VALUES (%s, %s, %s, 'BDT', 1250, 'paid')""",
            (order_id, tenant_id, "merchant-order-1"),
        )
        conn.execute(
            """INSERT INTO payment_transactions
               (id, tenant_id, order_id, provider, provider_account_ref, environment,
                provider_transaction_id, transaction_type, transaction_status, amount_minor, currency)
               VALUES (%s, %s, %s, 'sample_psp', 'merchant-01', 'sandbox',
                       'txn-match', 'payment', 'succeeded', 1250, 'BDT')""",
            (transaction_id, tenant_id, order_id),
        )

    csv = b"""provider_transaction_id,transaction_type,transaction_status,amount_minor,currency,occurred_at,customer_email
txn-match,payment,succeeded,1250,BDT,2026-12-09T10:00:00Z,private@example.test
txn-unknown,payment,succeeded,500,BDT,2026-12-09T10:01:00Z,secret@example.test
"""
    parsed = parse_statement_csv(csv)
    repo = PostgresStatementRepository(dsn)
    args = dict(
        tenant_id=tenant_id, provider="sample_psp", provider_account_ref="merchant-01",
        environment="sandbox", source_filename="../../statement.csv", statement=parsed,
    )
    first = asyncio.run(repo.import_and_reconcile(**args))
    second = asyncio.run(repo.import_and_reconcile(**args))
    assert first.duplicate is False
    assert first.imported_rows == 2
    assert first.mismatch_count == 1
    assert second.duplicate is True
    assert second.import_id == first.import_id

    with psycopg.connect(dsn) as conn:
        counts = conn.execute(
            """SELECT (SELECT count(*) FROM payment_statement_imports),
                      (SELECT count(*) FROM payment_statement_rows),
                      (SELECT count(*) FROM payment_reconciliation_mismatches)"""
        ).fetchone()
        mismatch = conn.execute(
            "SELECT mismatch_type, local_snapshot, provider_snapshot FROM payment_reconciliation_mismatches"
        ).fetchone()
        filename = conn.execute(
            "SELECT source_filename FROM payment_statement_imports"
        ).fetchone()[0]
    assert counts == (1, 2, 1)
    assert mismatch[0] == "missing_local_transaction"
    assert mismatch[1] == {}
    assert mismatch[2]["provider_transaction_ref"] == "txn-unknown"
    assert "customer_email" not in mismatch[2]
    assert filename == "statement.csv"


def test_import_detects_primary_amount_mismatch(statement_db):
    dsn = statement_db
    tenant_id, order_id, transaction_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(dsn) as conn:
        conn.execute(
            """INSERT INTO payment_orders
               (id, tenant_id, merchant_order_ref, currency, amount_minor, payment_status)
               VALUES (%s, %s, 'order-2', 'BDT', 1000, 'paid')""",
            (order_id, tenant_id),
        )
        conn.execute(
            """INSERT INTO payment_transactions
               (id, tenant_id, order_id, provider, provider_account_ref, environment,
                provider_transaction_id, transaction_type, transaction_status, amount_minor, currency)
               VALUES (%s, %s, %s, 'sample_psp', 'merchant-01', 'sandbox',
                       'txn-2', 'payment', 'succeeded', 1000, 'BDT')""",
            (transaction_id, tenant_id, order_id),
        )
    csv = b"""provider_transaction_id,transaction_type,transaction_status,amount_minor,currency,occurred_at
txn-2,payment,failed,900,USD,2026-12-09T10:00:00Z
"""
    result = asyncio.run(PostgresStatementRepository(dsn).import_and_reconcile(
        tenant_id=tenant_id, provider="sample_psp", provider_account_ref="merchant-01",
        environment="sandbox", source_filename="mismatch.csv", statement=parse_statement_csv(csv),
    ))
    assert result.mismatch_count == 1
    with psycopg.connect(dsn) as conn:
        mismatch = conn.execute("SELECT mismatch_type FROM payment_reconciliation_mismatches").fetchone()[0]
    assert mismatch == "amount_mismatch"
