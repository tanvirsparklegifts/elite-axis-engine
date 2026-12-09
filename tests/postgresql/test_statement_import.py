"""PostgreSQL integration tests for statement import and reconciliation."""
from __future__ import annotations

import asyncio
import os
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from app.payments.postgres_statement_repository import (
    InvalidReconciliationTransition,
    PostgresStatementRepository,
)
from app.payments.statement_import import parse_statement_csv

DATABASE_URL = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL is not configured")
ROOT = Path(__file__).resolve().parents[2]
UP_001 = (ROOT / "migrations/postgresql/001_payment_webhook_foundation.up.sql").read_text()
UP_002 = (ROOT / "migrations/postgresql/002_statement_reconciliation.up.sql").read_text()
UP_003 = (ROOT / "migrations/postgresql/003_reconciliation_coverage_and_resolution.up.sql").read_text()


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
            conn.execute(UP_003)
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



def test_complete_period_flags_local_transactions_absent_from_statement(statement_db):
    dsn = statement_db
    tenant_id = uuid.uuid4()
    order_in, order_out = uuid.uuid4(), uuid.uuid4()
    tx_in, tx_out = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(dsn) as conn:
        for order_id, ref in ((order_in, "inside-period"), (order_out, "outside-period")):
            conn.execute(
                """INSERT INTO payment_orders
                   (id, tenant_id, merchant_order_ref, currency, amount_minor, payment_status)
                   VALUES (%s, %s, %s, 'BDT', 700, 'paid')""",
                (order_id, tenant_id, ref),
            )
        conn.execute(
            """INSERT INTO payment_transactions
               (id, tenant_id, order_id, provider, provider_account_ref, environment,
                provider_transaction_id, transaction_type, transaction_status, amount_minor,
                currency, provider_occurred_at)
               VALUES (%s, %s, %s, 'sample_psp', 'merchant-01', 'sandbox',
                       'local-only-in-period', 'payment', 'succeeded', 700, 'BDT',
                       '2026-12-09T10:00:00Z')""",
            (tx_in, tenant_id, order_in),
        )
        conn.execute(
            """INSERT INTO payment_transactions
               (id, tenant_id, order_id, provider, provider_account_ref, environment,
                provider_transaction_id, transaction_type, transaction_status, amount_minor,
                currency, provider_occurred_at)
               VALUES (%s, %s, %s, 'sample_psp', 'merchant-01', 'sandbox',
                       'local-only-outside', 'payment', 'succeeded', 700, 'BDT',
                       '2026-12-11T10:00:00Z')""",
            (tx_out, tenant_id, order_out),
        )

    csv = b"""provider_transaction_id,transaction_type,transaction_status,amount_minor,currency,occurred_at
provider-row,payment,succeeded,100,BDT,2026-12-09T11:00:00Z
"""
    result = asyncio.run(PostgresStatementRepository(dsn).import_and_reconcile(
        tenant_id=tenant_id, provider="sample_psp", provider_account_ref="merchant-01",
        environment="sandbox", source_filename="complete.csv", statement=parse_statement_csv(csv),
        period_start=__import__("datetime").datetime.fromisoformat("2026-12-09T00:00:00+00:00"),
        period_end=__import__("datetime").datetime.fromisoformat("2026-12-10T00:00:00+00:00"),
        period_complete=True,
    ))
    assert result.mismatch_count == 2  # one statement row absent locally, one local row absent from the statement
    with psycopg.connect(dsn) as conn:
        kinds = conn.execute(
            "SELECT mismatch_type FROM payment_reconciliation_mismatches ORDER BY mismatch_type"
        ).fetchall()
    assert [row[0] for row in kinds] == [
        "missing_local_transaction",
        "missing_provider_statement_transaction",
    ]


def test_mismatch_resolution_is_tenant_scoped_and_audited(statement_db):
    dsn = statement_db
    tenant_id, other_tenant, order_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(dsn) as conn:
        conn.execute(
            """INSERT INTO payment_orders
               (id, tenant_id, merchant_order_ref, currency, amount_minor, payment_status)
               VALUES (%s, %s, 'resolution-order', 'BDT', 100, 'paid')""",
            (order_id, tenant_id),
        )
    csv = b"""provider_transaction_id,transaction_type,transaction_status,amount_minor,currency,occurred_at
unmatched,payment,succeeded,100,BDT,2026-12-09T10:00:00Z
"""
    result = asyncio.run(PostgresStatementRepository(dsn).import_and_reconcile(
        tenant_id=tenant_id, provider="sample_psp", provider_account_ref="merchant-01",
        environment="sandbox", source_filename="unmatched.csv", statement=parse_statement_csv(csv),
    ))
    repo = PostgresStatementRepository(dsn)
    actor_id = uuid.uuid4()
    items = asyncio.run(repo.list_mismatches(tenant_id=tenant_id, resolution_status="open"))
    assert len(items) == 1
    mismatch_id = items[0].id

    with pytest.raises(LookupError):
        asyncio.run(repo.resolve_mismatch(
            tenant_id=other_tenant, mismatch_id=mismatch_id, actor_id=actor_id,
            to_status="resolved", note="Wrong tenant must not resolve this record",
        ))

    asyncio.run(repo.resolve_mismatch(
        tenant_id=tenant_id, mismatch_id=mismatch_id, actor_id=actor_id,
        to_status="investigating", note="Operator review started",
    ))
    asyncio.run(repo.resolve_mismatch(
        tenant_id=tenant_id, mismatch_id=mismatch_id, actor_id=actor_id,
        to_status="resolved", note="Compared against the provider's verified support reference",
    ))
    with pytest.raises(InvalidReconciliationTransition):
        asyncio.run(repo.resolve_mismatch(
            tenant_id=tenant_id, mismatch_id=mismatch_id, actor_id=actor_id,
            to_status="accepted", note="Terminal accepted state cannot be changed",
        ))

    resolved = asyncio.run(repo.list_mismatches(tenant_id=tenant_id, resolution_status="resolved"))
    assert resolved[0].resolution_status == "resolved"
    assert resolved[0].resolution_note.startswith("Compared against")
    with psycopg.connect(dsn) as conn:
        history = conn.execute(
            """SELECT from_status, to_status, actor_id, note
               FROM payment_reconciliation_resolution_events
               WHERE tenant_id = %s AND mismatch_id = %s ORDER BY created_at""",
            (tenant_id, mismatch_id),
        ).fetchall()
    assert [(row[0], row[1]) for row in history] == [
        ("open", "investigating"), ("investigating", "resolved")
    ]
    assert all(row[2] == actor_id for row in history)
    with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
        with psycopg.connect(dsn) as conn:
            conn.execute(
                "UPDATE payment_reconciliation_resolution_events SET note = 'tampered' WHERE mismatch_id = %s",
                (mismatch_id,),
            )



def test_same_statement_cannot_be_reimported_with_different_coverage_metadata(statement_db):
    dsn = statement_db
    tenant_id = uuid.uuid4()
    csv = b"""provider_transaction_id,transaction_type,transaction_status,amount_minor,currency,occurred_at
coverage-tx,payment,succeeded,100,BDT,2026-12-09T10:00:00Z
"""
    repo = PostgresStatementRepository(dsn)
    common = dict(
        tenant_id=tenant_id, provider="sample_psp", provider_account_ref="merchant-01",
        environment="sandbox", source_filename="same.csv", statement=parse_statement_csv(csv),
    )
    first = asyncio.run(repo.import_and_reconcile(**common))
    assert first.duplicate is False
    with pytest.raises(ValueError, match="different coverage metadata"):
        asyncio.run(repo.import_and_reconcile(
            **common,
            period_start=__import__("datetime").datetime.fromisoformat("2026-12-09T00:00:00+00:00"),
            period_end=__import__("datetime").datetime.fromisoformat("2026-12-10T00:00:00+00:00"),
            period_complete=True,
        ))


def test_provider_transaction_reference_is_unique_per_tenant(statement_db):
    dsn = statement_db
    tenant_a, tenant_b = uuid.uuid4(), uuid.uuid4()
    order_a, order_b = uuid.uuid4(), uuid.uuid4()
    with psycopg.connect(dsn) as conn:
        for tenant, order, ref in (
            (tenant_a, order_a, "tenant-a-order"),
            (tenant_b, order_b, "tenant-b-order"),
        ):
            conn.execute(
                """INSERT INTO payment_orders
                   (id, tenant_id, merchant_order_ref, currency, amount_minor, payment_status)
                   VALUES (%s, %s, %s, 'BDT', 50, 'paid')""",
                (order, tenant, ref),
            )
        for tenant, order in ((tenant_a, order_a), (tenant_b, order_b)):
            conn.execute(
                """INSERT INTO payment_transactions
                   (id, tenant_id, order_id, provider, provider_account_ref, environment,
                    provider_transaction_id, transaction_type, transaction_status, amount_minor, currency)
                   VALUES (%s, %s, %s, 'sample_psp', 'merchant-01', 'sandbox',
                           'same-provider-ref', 'payment', 'succeeded', 50, 'BDT')""",
                (uuid.uuid4(), tenant, order),
            )
        count = conn.execute(
            "SELECT count(*) FROM payment_transactions WHERE provider_transaction_id = 'same-provider-ref'"
        ).fetchone()[0]
    assert count == 2
