"""One-time CLI provisioning for the first tenant administrator.

Required environment:
  DATABASE_URL, BOOTSTRAP_TENANT_ID, BOOTSTRAP_TENANT_NAME,
  BOOTSTRAP_TENANT_SLUG, BOOTSTRAP_ADMIN_EMAIL, BOOTSTRAP_ADMIN_PASSWORD

Run manually in a trusted environment after applying migrations 001-004.
This script is intentionally not exposed as an HTTP endpoint.
"""
from __future__ import annotations

import asyncio
import os
import re
from uuid import UUID, uuid4

import psycopg

from app.core.security import get_password_hash


def required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise SystemExit(f"{name} is required")
    return value


async def main() -> None:
    dsn = required("DATABASE_URL")
    tenant_id = UUID(required("BOOTSTRAP_TENANT_ID"))
    tenant_name = required("BOOTSTRAP_TENANT_NAME")
    slug = required("BOOTSTRAP_TENANT_SLUG").lower()
    email = required("BOOTSTRAP_ADMIN_EMAIL").lower()
    password = required("BOOTSTRAP_ADMIN_PASSWORD")

    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}[a-z0-9]", slug):
        raise SystemExit("BOOTSTRAP_TENANT_SLUG must be a 3-64 character lowercase slug")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise SystemExit("BOOTSTRAP_ADMIN_EMAIL must be a valid email address")
    if len(password) < 12 or len(password) > 128:
        raise SystemExit("BOOTSTRAP_ADMIN_PASSWORD must be 12-128 characters")

    password_hash = get_password_hash(password)
    user_id = uuid4()
    async with await psycopg.AsyncConnection.connect(dsn) as conn:
        async with conn.transaction():
            await conn.execute(
                """INSERT INTO tenants (id, display_name, slug)
                   VALUES (%s, %s, %s)
                   ON CONFLICT (id) DO NOTHING""",
                (tenant_id, tenant_name, slug),
            )
            existing_tenant = await (
                await conn.execute(
                    "SELECT display_name, slug FROM tenants WHERE id = %s",
                    (tenant_id,),
                )
            ).fetchone()
            if existing_tenant != (tenant_name, slug):
                raise SystemExit("Tenant ID already exists with different details")

            await conn.execute(
                """INSERT INTO users (id, email_normalized, password_hash)
                   VALUES (%s, %s, %s)
                   ON CONFLICT (email_normalized) DO NOTHING""",
                (user_id, email, password_hash),
            )
            existing_user = await (
                await conn.execute(
                    "SELECT id, is_active FROM users WHERE email_normalized = %s",
                    (email,),
                )
            ).fetchone()
            if not existing_user or not existing_user[1]:
                raise SystemExit("Existing admin account is inactive or unavailable")

            await conn.execute(
                """INSERT INTO tenant_memberships (tenant_id, user_id, role)
                   VALUES (%s, %s, 'tenant_admin')
                   ON CONFLICT (tenant_id, user_id) DO NOTHING""",
                (tenant_id, existing_user[0]),
            )
            membership = await (
                await conn.execute(
                    """SELECT role, is_active FROM tenant_memberships
                       WHERE tenant_id = %s AND user_id = %s""",
                    (tenant_id, existing_user[0]),
                )
            ).fetchone()
            if membership != ("tenant_admin", True):
                raise SystemExit("Existing membership has a different role or is inactive")

    print(f"Tenant provisioned: {tenant_id}")
    print(f"Admin user ID: {existing_user[0]}")
    print("No password or token was printed.")


if __name__ == "__main__":
    asyncio.run(main())
