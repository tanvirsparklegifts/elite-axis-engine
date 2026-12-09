from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.security import create_tenant_access_token
from app.main import app
from app.payments import postgres_statement_repository as statement_repository


@dataclass
class FakeMismatch:
    id: object
    provider: str
    provider_account_ref: str
    environment: str
    mismatch_type: str
    resolution_status: str
    local_snapshot: dict
    provider_snapshot: dict
    detected_at: datetime
    resolution_note: str | None


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "SECRET_KEY", "test-only-signing-secret-32-bytes-min")
    monkeypatch.setattr(settings, "VAULT_ENCRYPTION_KEY", "test-only-vault-secret-32-bytes-long")
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql://test-only")
    with TestClient(app) as test_client:
        yield test_client


def token(tenant_id, user_id, roles):
    return create_tenant_access_token(
        subject=str(user_id), tenant_id=tenant_id, roles=set(roles)
    )


def test_list_mismatches_uses_tenant_from_verified_token(client, monkeypatch):
    tenant_id, user_id, mismatch_id = uuid4(), uuid4(), uuid4()
    captured = {}

    async def list_mismatches(self, *, tenant_id, resolution_status, limit):
        captured.update(tenant_id=tenant_id, resolution_status=resolution_status, limit=limit)
        return [
            FakeMismatch(
                id=mismatch_id,
                provider="sample_psp",
                provider_account_ref="merchant-01",
                environment="sandbox",
                mismatch_type="amount_mismatch",
                resolution_status="open",
                local_snapshot={"amount_minor": 100},
                provider_snapshot={"amount_minor": 120},
                detected_at=datetime.now(timezone.utc),
                resolution_note=None,
            )
        ]

    monkeypatch.setattr(statement_repository.PostgresStatementRepository, "list_mismatches", list_mismatches)
    response = client.get(
        "/api/v1/reconciliation/mismatches?resolution_status=open&limit=10",
        headers={"Authorization": f"Bearer {token(tenant_id, user_id, {'payment_viewer'})}"},
    )

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert captured == {"tenant_id": tenant_id, "resolution_status": "open", "limit": 10}


def test_list_mismatches_requires_authentication(client):
    response = client.get("/api/v1/reconciliation/mismatches")
    assert response.status_code == 401


def test_resolution_requires_operator_or_admin_role(client):
    tenant_id, user_id, mismatch_id = uuid4(), uuid4(), uuid4()
    response = client.patch(
        f"/api/v1/reconciliation/mismatches/{mismatch_id}/resolution",
        json={"to_status": "resolved", "note": "Reviewed against provider statement"},
        headers={"Authorization": f"Bearer {token(tenant_id, user_id, {'payment_viewer'})}"},
    )
    assert response.status_code == 403


def test_operator_resolution_uses_tenant_and_actor_from_token(client, monkeypatch):
    tenant_id, user_id, mismatch_id = uuid4(), uuid4(), uuid4()
    captured = {}

    async def resolve_mismatch(self, **kwargs):
        captured.update(kwargs)

    monkeypatch.setattr(statement_repository.PostgresStatementRepository, "resolve_mismatch", resolve_mismatch)
    response = client.patch(
        f"/api/v1/reconciliation/mismatches/{mismatch_id}/resolution",
        json={"to_status": "resolved", "note": "Verified with complete provider statement"},
        headers={"Authorization": f"Bearer {token(tenant_id, user_id, {'payment_operator'})}"},
    )

    assert response.status_code == 200
    assert response.json() == {"id": str(mismatch_id), "status": "resolved"}
    assert captured == {
        "tenant_id": tenant_id,
        "mismatch_id": mismatch_id,
        "actor_id": user_id,
        "to_status": "resolved",
        "note": "Verified with complete provider statement",
    }


def test_resolution_rejects_client_supplied_tenant_or_extra_fields(client):
    tenant_id, user_id, mismatch_id = uuid4(), uuid4(), uuid4()
    response = client.patch(
        f"/api/v1/reconciliation/mismatches/{mismatch_id}/resolution",
        json={
            "tenant_id": str(uuid4()),
            "to_status": "resolved",
            "note": "Should not accept client tenant override",
        },
        headers={"Authorization": f"Bearer {token(tenant_id, user_id, {'tenant_admin'})}"},
    )
    assert response.status_code == 422


def test_resolution_maps_missing_and_invalid_transition(client, monkeypatch):
    tenant_id, user_id, mismatch_id = uuid4(), uuid4(), uuid4()

    async def missing(self, **kwargs):
        raise LookupError("not found")

    monkeypatch.setattr(statement_repository.PostgresStatementRepository, "resolve_mismatch", missing)
    headers = {"Authorization": f"Bearer {token(tenant_id, user_id, {'tenant_admin'})}"}
    url = f"/api/v1/reconciliation/mismatches/{mismatch_id}/resolution"
    payload = {"to_status": "resolved", "note": "Reviewed"}

    assert client.patch(url, json=payload, headers=headers).status_code == 404

    async def invalid(self, **kwargs):
        raise statement_repository.InvalidReconciliationTransition("not allowed")

    monkeypatch.setattr(statement_repository.PostgresStatementRepository, "resolve_mismatch", invalid)
    assert client.patch(url, json=payload, headers=headers).status_code == 409
