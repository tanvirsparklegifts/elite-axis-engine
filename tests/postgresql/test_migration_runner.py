"""PostgreSQL integration tests for migration planning, locking, and checksums."""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from app.db.migrate import apply_pending_migrations, plan_migrations

DATABASE_URL = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL is not configured")
ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "migrations" / "postgresql"


@pytest.fixture
def migration_connection():
    schema = f"migrate_{uuid.uuid4().hex}"
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        dsn = psycopg.conninfo.make_conninfo(DATABASE_URL, options=f"-c search_path={schema}")
        with psycopg.connect(dsn) as conn:
            yield conn, schema
    finally:
        with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))


def test_runner_applies_all_migrations_and_is_idempotent(migration_connection):
    conn, _ = migration_connection
    pending, unknown = plan_migrations(conn, MIGRATIONS)
    assert [m.version for m in pending] == ["001", "002", "003"]
    assert unknown == []

    applied = apply_pending_migrations(conn, MIGRATIONS)
    assert applied == ["001", "002", "003"]
    assert apply_pending_migrations(conn, MIGRATIONS) == []

    rows = conn.execute(
        "SELECT version FROM eliteaxis_schema_migrations ORDER BY version"
    ).fetchall()
    assert [row[0] for row in rows] == ["001", "002", "003"]
    assert conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = 'payment_transactions' "
        "AND column_name = 'provider_occurred_at'"
    ).fetchone() == ("provider_occurred_at",)


def test_runner_rejects_changed_applied_migration(migration_connection, tmp_path):
    conn, _ = migration_connection
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()
    migration = migrations_dir / "001_test_table.up.sql"
    migration.write_text("CREATE TABLE migration_runner_test (id INTEGER PRIMARY KEY);", encoding="utf-8")

    assert apply_pending_migrations(conn, migrations_dir) == ["001"]
    migration.write_text("CREATE TABLE migration_runner_test (id BIGINT PRIMARY KEY);", encoding="utf-8")
    with pytest.raises(RuntimeError, match="has changed"):
        plan_migrations(conn, migrations_dir)
