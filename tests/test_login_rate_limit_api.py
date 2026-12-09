from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import auth as auth_api
from app.core.config import settings
from app.main import app


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "SECRET_KEY", "test-only-signing-secret-32-bytes-min")
    monkeypatch.setattr(settings, "VAULT_ENCRYPTION_KEY", "test-only-vault-secret-32-bytes-long")
    monkeypatch.setattr(settings, "DATABASE_URL", "postgresql://test-only")
    with TestClient(app) as test_client:
        yield test_client


def test_login_returns_429_when_rate_limit_is_exceeded(client, monkeypatch):
    class DenyAll:
        def allow(self, source_ip, email):
            assert source_ip == "testclient"
            assert email == "admin@example.com"
            return False

    monkeypatch.setattr(auth_api, "login_rate_limiter", DenyAll())
    response = client.post(
        "/api/v1/auth/token",
        json={
            "tenant_id": str(uuid4()),
            "email": "Admin@Example.com",
            "password": "password",
        },
        headers={"X-Forwarded-For": "203.0.113.200"},
    )
    assert response.status_code == 429
    assert response.json()["detail"] == "Too many login attempts. Please try again later."
