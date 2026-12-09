"""Tenant-scoped mismatch review API; all scope comes from verified JWT claims."""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.auth import get_current_tenant_principal, require_tenant_roles
from app.core.config import settings
from app.core.security import TenantPrincipal
from app.payments.postgres_statement_repository import (
    InvalidReconciliationTransition,
    PostgresStatementRepository,
)

router = APIRouter(prefix="/reconciliation", tags=["reconciliation"])


class ReconciliationMismatchResponse(BaseModel):
    id: UUID
    provider: str
    provider_account_ref: str
    environment: str
    mismatch_type: str
    resolution_status: str
    local_snapshot: dict
    provider_snapshot: dict
    detected_at: datetime
    resolution_note: str | None


class ResolveMismatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    to_status: Literal["open", "investigating", "resolved", "accepted"]
    note: str = Field(min_length=1, max_length=1000)


class ResolveMismatchResponse(BaseModel):
    id: UUID
    status: str


def _repository() -> PostgresStatementRepository:
    if not settings.DATABASE_URL:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Reconciliation service is not configured",
        )
    return PostgresStatementRepository(settings.DATABASE_URL)


@router.get("/mismatches", response_model=list[ReconciliationMismatchResponse])
async def list_reconciliation_mismatches(
    resolution_status: Literal["open", "investigating", "resolved", "accepted"] | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    principal: TenantPrincipal = Depends(get_current_tenant_principal),
) -> list[ReconciliationMismatchResponse]:
    try:
        rows = await _repository().list_mismatches(
            tenant_id=principal.tenant_id,
            resolution_status=resolution_status,
            limit=limit,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Reconciliation service is temporarily unavailable",
        ) from exc
    return [ReconciliationMismatchResponse(**asdict(row)) for row in rows]


@router.patch(
    "/mismatches/{mismatch_id}/resolution",
    response_model=ResolveMismatchResponse,
)
async def resolve_reconciliation_mismatch(
    mismatch_id: UUID,
    request: ResolveMismatchRequest,
    principal: TenantPrincipal = Depends(
        require_tenant_roles("tenant_admin", "payment_operator")
    ),
) -> ResolveMismatchResponse:
    try:
        actor_id = UUID(principal.subject)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated subject is not a valid user identifier",
        ) from exc

    try:
        await _repository().resolve_mismatch(
            tenant_id=principal.tenant_id,
            mismatch_id=mismatch_id,
            actor_id=actor_id,
            to_status=request.to_status,
            note=request.note,
        )
    except HTTPException:
        raise
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mismatch not found") from exc
    except InvalidReconciliationTransition as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Invalid mismatch status transition") from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Invalid resolution request") from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Reconciliation service is temporarily unavailable",
        ) from exc
    return ResolveMismatchResponse(id=mismatch_id, status=request.to_status)
