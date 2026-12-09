"""PostgreSQL identity repository; all tenant membership is server-verified."""
from __future__ import annotations

from uuid import UUID

import psycopg

from app.core.security import verify_password


class PostgresIdentityRepository:
    def __init__(self, dsn: str) -> None:
        if not isinstance(dsn, str) or not dsn.strip():
            raise ValueError("DATABASE_URL must be configured")
        self._dsn = dsn

    async def authenticate(
        self, *, tenant_id: UUID, email: str, password: str
    ) -> tuple[UUID, frozenset[str]] | None:
        normalized_email = email.strip().lower()
        async with await psycopg.AsyncConnection.connect(self._dsn) as conn:
            row = await (
                await conn.execute(
                    """
                    SELECT u.id, u.password_hash, u.is_active, t.is_active, m.role
                    FROM users AS u
                    JOIN tenant_memberships AS m ON m.user_id = u.id
                    JOIN tenants AS t ON t.id = m.tenant_id
                    WHERE u.email_normalized = %s
                      AND m.tenant_id = %s
                      AND m.is_active = TRUE
                    """,
                    (normalized_email, tenant_id),
                )
            ).fetchall()

        if not row:
            return None
        # A user can have exactly one membership row for a tenant (composite PK).
        user_id, password_hash, user_active, tenant_active, role = row[0]
        if not user_active or not tenant_active:
            return None
        try:
            valid_password = verify_password(password, password_hash)
        except (ValueError, TypeError):
            return None
        if not valid_password:
            return None
        return user_id, frozenset({role})
