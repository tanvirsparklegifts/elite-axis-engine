"""Tenant login endpoint. User and tenant membership are verified from PostgreSQL."""
from __future__ import annotations

import re
from uuid import UUID

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import settings
from app.core.security import create_tenant_access_token
from app.identity.repository import PostgresIdentityRepository

router = APIRouter(prefix="/auth", tags=["authentication"])
_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class TenantLoginRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    tenant_id: UUID
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class TenantLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


@router.post("/token", response_model=TenantLoginResponse)
async def issue_tenant_token(request: TenantLoginRequest) -> TenantLoginResponse:
    email = request.email.lower()
    if not _EMAIL_RE.fullmatch(email):
        raise HTTPException(status_code=422, detail="A valid email address is required")
    if not settings.DATABASE_URL:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity service is not configured",
        )
    try:
        identity = await PostgresIdentityRepository(settings.DATABASE_URL).authenticate(
            tenant_id=request.tenant_id,
            email=email,
            password=request.password,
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
        tenant_id=request.tenant_id,
        roles=roles,
    )
    return TenantLoginResponse(access_token=token, expires_in=900)
