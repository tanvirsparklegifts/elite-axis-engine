from datetime import datetime, timedelta, timezone
from typing import Any

from jose import jwt
from passlib.context import CryptContext

from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
ALGORITHM = "HS256"


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


def create_access_token(
    subject: str | Any,
    expires_delta: timedelta | None = None,
) -> str:
    if not settings.SECRET_KEY or len(settings.SECRET_KEY) < 32:
        raise ValueError("Cannot create token: SECRET_KEY must be configured with at least 32 characters.")

    expires_at = datetime.now(timezone.utc) + (
        expires_delta if expires_delta is not None else timedelta(minutes=15)
    )
    payload = {"exp": expires_at, "sub": str(subject)}
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=ALGORITHM)


from dataclasses import dataclass
from uuid import UUID

from jose import JWTError


TENANT_ROLES = frozenset({"tenant_admin", "payment_operator", "payment_viewer"})


@dataclass(frozen=True, slots=True)
class TenantPrincipal:
    """Verified identity and tenant scope carried by a trusted signed token."""

    subject: str
    tenant_id: UUID
    roles: frozenset[str]


def create_tenant_access_token(
    *,
    subject: str,
    tenant_id: UUID,
    roles: set[str] | frozenset[str],
    expires_delta: timedelta | None = None,
) -> str:
    """Issue a tenant-scoped token after the caller has authenticated membership.

    This function is an issuer primitive, not a login flow. Callers must first
    authenticate the user and verify the requested tenant membership/roles.
    """
    if not isinstance(subject, str) or not subject.strip() or len(subject) > 255:
        raise ValueError("subject must be a non-empty identifier of at most 255 characters")
    if not isinstance(tenant_id, UUID):
        raise ValueError("tenant_id must be a UUID")
    if not isinstance(roles, (set, frozenset)) or not roles:
        raise ValueError("at least one tenant role is required")
    if not roles.issubset(TENANT_ROLES):
        raise ValueError("roles contain an unsupported tenant role")
    if not settings.JWT_ISSUER.strip() or not settings.JWT_AUDIENCE.strip():
        raise ValueError("JWT issuer and audience must be configured")
    if not settings.SECRET_KEY or len(settings.SECRET_KEY) < 32:
        raise ValueError("Cannot create token: SECRET_KEY must be configured with at least 32 characters.")

    now = datetime.now(timezone.utc)
    expires_at = now + (expires_delta if expires_delta is not None else timedelta(minutes=15))
    payload = {
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "iat": now,
        "exp": expires_at,
        "sub": subject.strip(),
        "tenant_id": str(tenant_id),
        "roles": sorted(roles),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=ALGORITHM)


def decode_tenant_access_token(token: str) -> TenantPrincipal:
    """Verify issuer, audience, expiry, signature, tenant scope, and role claims."""
    if not isinstance(token, str) or not token.strip():
        raise ValueError("bearer token is missing")
    if not settings.SECRET_KEY or len(settings.SECRET_KEY) < 32:
        raise ValueError("SECRET_KEY is not configured securely")
    try:
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[ALGORITHM],
            issuer=settings.JWT_ISSUER,
            audience=settings.JWT_AUDIENCE,
            options={"require_exp": True, "require_iat": True, "require_sub": True},
        )
    except JWTError as exc:
        raise ValueError("token signature, issuer, audience, or expiry is invalid") from exc

    subject = payload.get("sub")
    tenant_value = payload.get("tenant_id")
    roles_value = payload.get("roles")
    if not isinstance(subject, str) or not subject.strip():
        raise ValueError("token subject is invalid")
    try:
        tenant_id = UUID(tenant_value)
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError("token tenant_id is invalid") from exc
    if not isinstance(roles_value, list) or not roles_value:
        raise ValueError("token roles are invalid")
    if any(not isinstance(role, str) for role in roles_value):
        raise ValueError("token roles are invalid")
    roles = frozenset(roles_value)
    if not roles.issubset(TENANT_ROLES):
        raise ValueError("token contains an unsupported role")
    return TenantPrincipal(subject=subject, tenant_id=tenant_id, roles=roles)
