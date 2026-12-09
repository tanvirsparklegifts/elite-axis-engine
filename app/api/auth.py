"""Tenant login endpoint. User and tenant membership are verified from PostgreSQL."""
from __future__ import annotations

import re
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import settings
from app.core.login_rate_limit import login_rate_limiter
from app.core.security import create_tenant_access_token
from app.identity.repository import PostgresIdentityRepository

router = APIRouter(prefix="/auth", tags=["authentication"])
_EMAIL_RE = re.compile(r"^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$")


class TenantLoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: UUID
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class TenantLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


@router.post("/token", response_model=TenantLoginResponse)
async def issue_tenant_token(
    request: Request, payload: TenantLoginRequest
) -> TenantLoginResponse:
    email = payload.email.strip().lower()
    if not _EMAIL_RE.fullmatch(email):
        raise HTTPException(status_code=422, detail="A valid email address is required")

    # Do not trust X-Forwarded-For or other client-controlled forwarding headers.
    source_ip = request.client.host if request.client else "unknown"
    if not login_rate_limiter.allow(source_ip, email):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
        )

    if not settings.DATABASE_URL:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity service is not configured",
        )
    try:
        identity = await PostgresIdentityRepository(settings.DATABASE_URL).authenticate(
            tenant_id=payload.tenant_id,
            email=email,
            password=payload.password,
        )
    except Exception as exc:
        # Do not expose database or driver details to the caller.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity service is temporarily unavailable",
        ) from exc

    if identity is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials or inactive tenant membership",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id, roles = identity
    token = create_tenant_access_token(
        subject=str(user_id),
        tenant_id=payload.tenant_id,
        roles=roles,
    )
    return TenantLoginResponse(access_token=token, expires_in=900)
