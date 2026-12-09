"""Disposable-PostgreSQL integration tests for schema and queue invariants."""
from __future__ import annotations

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

DATABASE_URL = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL is not configured")
ROOT = Path(__file__).resolve().parents[2]
UP = (ROOT / "migrations/postgresql/001_payment_webhook_foundation.up.sql").read_text()
DOWN = (ROOT / "migrations/postgresql/001_payment_webhook_foundation.down.sql").read_text()


@pytest.fixture
def pg_schema():
    schema = f"it_{uuid.uuid4().hex}"
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        with connect(schema) as conn:
            conn.execute(UP)
        yield schema
    finally:
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))


def connect(schema, **kwargs):
    return psycopg.connect(
        DATABASE_URL,
        options=f"-c search_path={schema}",
        **kwargs,
    )


def insert_inbox(conn, *, tenant_id=None, event_id="evt-001"):
    tenant_id = tenant_id or uuid.uuid4()
    inbox_id = uuid.uuid4()
    conn.execute(
        """
        INSERT INTO webhook_inbox
          (id, tenant_id, provider, provider_account_ref, environment,
           provider_event_id, event_type, payload, payload_sha256)
        VALUES (%s, %s, 'mock-provider', 'sandbox-account', 'sandbox',
                %s, 'payment.succeeded', '{"type":"payment.succeeded"}'::jsonb, %s)
        """,
        (inbox_id, tenant_id, event_id, "a" * 64),
    )
    return inbox_id, tenant_id


def insert_outbox(conn, inbox_id, tenant_id):
    message_id = uuid.uuid4()
    conn.execute(
        """
        INSERT INTO webhook_outbox (id, inbox_id, tenant_id, topic, payload)
        VALUES (%s, %s, %s, 'payment.event.accepted', '{"ok":true}'::jsonb)
        """,
        (message_id, inbox_id, tenant_id),
    )
    return message_id


def test_migration_applies_and_rolls_back(pg_schema):
    with connect(pg_schema) as conn:
        tables = conn.execute(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'"
        ).fetchone()[0]
        assert tables == 5
        conn.execute(DOWN)
        remaining = conn.execute(
            "SELECT count(*) FROM information_schema.tables "
            "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'"
        ).fetchone()[0]
        assert remaining == 0


def test_concurrent_duplicate_webhooks_create_one_inbox_row(pg_schema):
    tenant_id = uuid.uuid4()

    def accept(_):
        with connect(pg_schema) as conn:
            return conn.execute(
                """
                INSERT INTO webhook_inbox
                  (id, tenant_id, provider, provider_account_ref, environment,
                   provider_event_id, event_type, payload, payload_sha256)
                VALUES (%s, %s, 'mock-provider', 'sandbox-account', 'sandbox',
                        'same-event', 'payment.succeeded', '{}'::jsonb, %s)
                ON CONFLICT (provider, provider_account_ref, environment, provider_event_id)
                DO NOTHING
                RETURNING id
                """,
                (uuid.uuid4(), tenant_id, "b" * 64),
            ).fetchone()

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(accept, range(16)))
    assert sum(row is not None for row in outcomes) == 1
    with connect(pg_schema) as conn:
        assert conn.execute(
            "SELECT count(*) FROM webhook_inbox WHERE provider_event_id = 'same-event'"
        ).fetchone()[0] == 1


def test_inbox_and_outbox_can_be_rolled_back_atomically(pg_schema):
    with pytest.raises(RuntimeError):
        with connect(pg_schema) as conn:
            inbox_id, tenant_id = insert_inbox(conn)
            insert_outbox(conn, inbox_id, tenant_id)
            raise RuntimeError("simulate failure before transaction commit")
    with connect(pg_schema) as conn:
        assert conn.execute("SELECT count(*) FROM webhook_inbox").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM webhook_outbox").fetchone()[0] == 0


def test_skip_locked_claims_are_exclusive_and_lease_owner_is_enforced(pg_schema):
    with connect(pg_schema) as conn:
        inbox_id, tenant_id = insert_inbox(conn)
        message_id = insert_outbox(conn, inbox_id, tenant_id)

    first = connect(pg_schema)
    second = connect(pg_schema)
    try:
        first.execute("BEGIN")
        claimed = first.execute(
            """
            SELECT id FROM webhook_outbox
            WHERE delivery_status = 'pending' AND available_at <= now()
            ORDER BY created_at, id
            FOR UPDATE SKIP LOCKED LIMIT 1
            """
        ).fetchone()
        assert claimed[0] == message_id

        second_claim = second.execute(
            """
            SELECT id FROM webhook_outbox
            WHERE delivery_status = 'pending' AND available_at <= now()
            ORDER BY created_at, id
            FOR UPDATE SKIP LOCKED LIMIT 1
            """
        ).fetchone()
        assert second_claim is None
        first.execute(
            """
            UPDATE webhook_outbox
            SET delivery_status = 'processing', lease_owner = 'worker-a',
                lease_expires_at = now() + interval '30 seconds', attempts = attempts + 1
            WHERE id = %s
            """,
            (message_id,),
        )
        first.commit()

        wrong_owner = second.execute(
            """
            UPDATE webhook_outbox SET delivery_status = 'published', published_at = now(),
                lease_owner = NULL, lease_expires_at = NULL
            WHERE id = %s AND lease_owner = 'worker-b'
            RETURNING id
            """,
            (message_id,),
        ).fetchone()
        assert wrong_owner is None
        second.rollback()

        with connect(pg_schema) as verify:
            row = verify.execute(
                "SELECT delivery_status, lease_owner, attempts FROM webhook_outbox WHERE id = %s",
                (message_id,),
            ).fetchone()
            assert row == ("processing", "worker-a", 1)
    finally:
        first.close()
        second.close()


def test_retry_releases_lease_and_dead_letter_is_representable(pg_schema):
    with connect(pg_schema) as conn:
        inbox_id, tenant_id = insert_inbox(conn)
        message_id = insert_outbox(conn, inbox_id, tenant_id)
        conn.execute(
            """
            UPDATE webhook_outbox
            SET delivery_status = 'processing', lease_owner = 'worker-a',
                lease_expires_at = now() + interval '30 seconds', attempts = 1
            WHERE id = %s
            """,
            (message_id,),
        )
        conn.execute(
            """
            UPDATE webhook_outbox
            SET delivery_status = 'pending', lease_owner = NULL, lease_expires_at = NULL,
                available_at = now() + interval '5 seconds', last_error = 'temporary_failure'
            WHERE id = %s AND lease_owner = 'worker-a'
            """,
            (message_id,),
        )
        retry = conn.execute(
            "SELECT delivery_status, lease_owner, lease_expires_at IS NULL, last_error "
            "FROM webhook_outbox WHERE id = %s",
            (message_id,),
        ).fetchone()
        assert retry == ("pending", None, True, "temporary_failure")

        conn.execute(
            "UPDATE webhook_outbox SET delivery_status = 'dead_letter' WHERE id = %s",
            (message_id,),
        )
        assert conn.execute(
            "SELECT delivery_status FROM webhook_outbox WHERE id = %s", (message_id,)
        ).fetchone()[0] == "dead_letter"
