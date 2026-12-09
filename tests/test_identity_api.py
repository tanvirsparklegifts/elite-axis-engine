from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.security import decode_tenant_access_token
from app.identity import repository as identity_repository
from app.main import app


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "SECRET_KEY", "test-only-signing-secret-32-bytes-min")
    monkeypatch.setattr(settings, "VAULT_ENCRYPTION_KEY", "test-only-vault-secret-32-bytes-long")
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql://test-only")
    with TestClient(app) as test_client:
        yield test_client


def test_login_issues_tenant_scoped_access_token(client, monkeypatch):
    tenant_id = uuid4()
    user_id = uuid4()

    async def authenticate(self, *, tenant_id: object, email: str, password: str):
        assert email == "admin@example.com"
        assert password == " correct-password "
        return user_id, frozenset({"tenant_admin"})

    monkeypatch.setattr(identity_repository.PostgresIdentityRepository, "authenticate", authenticate)
    response = client.post(
        "/api/v1/auth/token",
        json={
            "tenant_id": str(tenant_id),
            "email": "Admin@Example.com",
            "password": " correct-password ",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 900
    principal = decode_tenant_access_token(body["access_token"])
    assert principal.subject == str(user_id)
    assert principal.tenant_id == tenant_id
    assert principal.roles == frozenset({"tenant_admin"})


def test_login_rejects_invalid_credentials(client, monkeypatch):
    async def authenticate(self, **kwargs):
        return None

    monkeypatch.setattr(identity_repository.PostgresIdentityRepository, "authenticate", authenticate)
    response = client.post(
        "/api/v1/auth/token",
        json={
            "tenant_id": str(uuid4()),
            "email": "unknown@example.com",
            "password": "wrong-password",
        },
    )
    assert response.status_code == 401
    assert "WWW-Authenticate" in response.headers


def test_login_rejects_malformed_email(client):
    response = client.post(
        "/api/v1/auth/token",
        json={
            "tenant_id": str(uuid4()),
            "email": "not-an-email",
            "password": "password",
        },
    )
    assert response.status_code == 422


def test_login_fails_closed_when_database_is_not_configured(client, monkeypatch):
    monkeypatch.setattr(settings, "DATABASE_URL", "")
    response = client.post(
        "/api/v1/auth/token",
        json={
            "tenant_id": str(uuid4()),
            "email": "admin@example.com",
            "password": "password",
        },
    )
    assert response.status_code == 503
