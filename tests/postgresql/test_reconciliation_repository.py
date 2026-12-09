"""PostgreSQL integration tests for redacted reconciliation mismatch persistence."""
from __future__ import annotations

import asyncio
import os
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from app.payments.postgres_reconciliation import (
    InvalidReconciliationData,
    PostgresReconciliationRepository,
)

DATABASE_URL = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL is not configured")
ROOT = Path(__file__).resolve().parents[2]
UP = (ROOT / "migrations/postgresql/001_payment_webhook_foundation.up.sql").read_text()


@pytest.fixture
def reconciliation_db():
    schema = f"recon_{uuid.uuid4().hex}"
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        dsn = psycopg.conninfo.make_conninfo(
            DATABASE_URL, options=f"-c search_path={schema}"
        )
        with psycopg.connect(dsn) as conn:
            conn.execute(UP)
        yield dsn
    finally:
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))


def test_record_mismatch_persists_only_allowlisted_fields(reconciliation_db):
    dsn = reconciliation_db
    tenant_id = uuid.uuid4()
    repository = PostgresReconciliationRepository(dsn)

    mismatch_id = asyncio.run(repository.record_mismatch(
        tenant_id=tenant_id,
        provider="sample_psp",
        provider_account_ref="merchant-sandbox-01",
        environment="sandbox",
        mismatch_type="amount_mismatch",
        local_snapshot={
            "provider_order_ref": "ord_123",
            "status": "paid",
            "amount_minor": 1000,
            "currency": "BDT",
            "customer_email": "private@example.test",
            "authorization": "secret-token",
        },
        provider_snapshot={
            "provider_transaction_ref": "txn_456",
            "status": "succeeded",
            "amount_minor": 900,
            "currency": "BDT",
            "card_number": "4111111111111111",
        },
    ))

    with psycopg.connect(dsn) as conn:
        row = conn.execute(
            """
            SELECT id, tenant_id, mismatch_type, local_snapshot, provider_snapshot,
                   resolution_status
            FROM payment_reconciliation_mismatches WHERE id = %s
            """,
            (mismatch_id,),
        ).fetchone()

    assert row[0] == mismatch_id
    assert row[1] == tenant_id
    assert row[2] == "amount_mismatch"
    assert row[3] == {
        "provider_order_ref": "ord_123",
        "status": "paid",
        "amount_minor": 1000,
        "currency": "BDT",
    }
    assert row[4] == {
        "provider_transaction_ref": "txn_456",
        "status": "succeeded",
        "amount_minor": 900,
        "currency": "BDT",
    }
    assert row[5] == "open"


def test_rejects_invalid_environment_and_unsafe_snapshot_values(reconciliation_db):
    repository = PostgresReconciliationRepository(reconciliation_db)
    common = {
        "tenant_id": uuid.uuid4(),
        "provider": "sample_psp",
        "provider_account_ref": "sandbox-account",
        "mismatch_type": "status_mismatch",
        "local_snapshot": {"status": "paid"},
        "provider_snapshot": {"status": "pending"},
    }
    with pytest.raises(InvalidReconciliationData):
        asyncio.run(repository.record_mismatch(**common, environment="production"))

    invalid = dict(common)
    invalid["local_snapshot"] = {"status": {"nested": "not-allowed"}}
    with pytest.raises(InvalidReconciliationData):
        asyncio.run(repository.record_mismatch(**invalid, environment="sandbox"))

    invalid = dict(common)
    invalid["local_snapshot"] = {"unexpected field": "invalid-key"}
    with pytest.raises(InvalidReconciliationData):
        asyncio.run(repository.record_mismatch(**invalid, environment="sandbox"))
