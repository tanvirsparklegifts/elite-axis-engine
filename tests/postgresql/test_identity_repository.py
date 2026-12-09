"""PostgreSQL integration tests for database-backed tenant login."""
from __future__ import annotations

import asyncio
import os
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from app.core.security import get_password_hash
from app.identity.repository import PostgresIdentityRepository

DATABASE_URL = os.getenv("DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="DATABASE_URL is not configured")
ROOT = Path(__file__).resolve().parents[2]
UP = (ROOT / "migrations/postgresql/004_identity_tenant_membership.up.sql").read_text()
DOWN = (ROOT / "migrations/postgresql/004_identity_tenant_membership.down.sql").read_text()


@pytest.fixture
def identity_db():
    schema = f"identity_{uuid.uuid4().hex}"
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


def seed_identity(dsn, *, role="payment_operator", active=True):
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    password_hash = get_password_hash("correct-horse-battery-staple")
    with psycopg.connect(dsn) as conn:
        conn.execute(
            "INSERT INTO tenants (id, display_name, slug, is_active) VALUES (%s, 'Test Tenant', %s, TRUE)",
            (tenant_id, f"tenant-{tenant_id.hex}"),
        )
        conn.execute(
            "INSERT INTO users (id, email_normalized, password_hash) VALUES (%s, %s, %s)",
            (user_id, "admin@example.com", password_hash),
        )
        conn.execute(
            """INSERT INTO tenant_memberships (tenant_id, user_id, role, is_active)
               VALUES (%s, %s, %s, %s)""",
            (tenant_id, user_id, role, active),
        )
    return tenant_id, user_id


def test_identity_repository_authenticates_active_tenant_membership(identity_db):
    tenant_id, user_id = seed_identity(identity_db)
    repository = PostgresIdentityRepository(identity_db)

    result = asyncio.run(
        repository.authenticate(
            tenant_id=tenant_id,
            email=" ADMIN@EXAMPLE.COM ",
            password="correct-horse-battery-staple",
        )
    )

    assert result == (user_id, frozenset({"payment_operator"}))


def test_identity_repository_rejects_wrong_password_and_wrong_tenant(identity_db):
    tenant_id, _ = seed_identity(identity_db)
    repository = PostgresIdentityRepository(identity_db)

    wrong_password = asyncio.run(
        repository.authenticate(
            tenant_id=tenant_id,
            email="admin@example.com",
            password="incorrect-password",
        )
    )
    wrong_tenant = asyncio.run(
        repository.authenticate(
            tenant_id=uuid.uuid4(),
            email="admin@example.com",
            password="correct-horse-battery-staple",
        )
    )

    assert wrong_password is None
    assert wrong_tenant is None


def test_identity_repository_rejects_inactive_membership(identity_db):
    tenant_id, _ = seed_identity(identity_db, active=False)
    repository = PostgresIdentityRepository(identity_db)

    result = asyncio.run(
        repository.authenticate(
            tenant_id=tenant_id,
            email="admin@example.com",
            password="correct-horse-battery-staple",
        )
    )
    assert result is None


def test_identity_migration_rolls_back_cleanly(identity_db):
    with psycopg.connect(identity_db) as conn:
        conn.execute(DOWN)
        remaining = conn.execute(
            """SELECT count(*) FROM information_schema.tables
               WHERE table_schema = current_schema()
                 AND table_name IN ('tenants', 'users', 'tenant_memberships')"""
        ).fetchone()[0]
    assert remaining == 0
