"""FastAPI dependencies for tenant-scoped bearer authentication."""
from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.security import TENANT_ROLES, TenantPrincipal, decode_tenant_access_token

_bearer = HTTPBearer(auto_error=False)


def get_current_tenant_principal(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> TenantPrincipal:
    """Resolve a verified tenant principal from a signed bearer token."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer authentication is required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return decode_tenant_access_token(credentials.credentials)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


def require_tenant_roles(*required_roles: str) -> Callable[..., TenantPrincipal]:
    """Build a dependency that requires at least one allowed tenant role."""
    if not required_roles or not set(required_roles).issubset(TENANT_ROLES):
        raise ValueError("at least one supported tenant role is required")

    def dependency(
        principal: TenantPrincipal = Depends(get_current_tenant_principal),
    ) -> TenantPrincipal:
        if not principal.roles.intersection(required_roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient tenant permissions",
            )
        return principal

    return dependency
