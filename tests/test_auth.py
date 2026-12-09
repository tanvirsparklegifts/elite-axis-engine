from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from jose import jwt

from app.core import security
from app.core.auth import get_current_tenant_principal, require_tenant_roles


@pytest.fixture
def auth_settings(monkeypatch):
    monkeypatch.setattr(security.settings, "SECRET_KEY", "test-tenant-jwt-signing-secret-at-least-32")
    monkeypatch.setattr(security.settings, "JWT_ISSUER", "test-auth-issuer")
    monkeypatch.setattr(security.settings, "JWT_AUDIENCE", "test-api-audience")


def test_tenant_token_round_trip_contains_verified_scope(auth_settings):
    tenant_id = uuid4()
    token = security.create_tenant_access_token(
        subject="user-123",
        tenant_id=tenant_id,
        roles={"payment_operator", "payment_viewer"},
    )

    principal = security.decode_tenant_access_token(token)

    assert principal.subject == "user-123"
    assert principal.tenant_id == tenant_id
    assert principal.roles == frozenset({"payment_operator", "payment_viewer"})


def test_tenant_token_requires_valid_tenant_and_roles(auth_settings):
    with pytest.raises(ValueError, match="tenant_id"):
        security.create_tenant_access_token(
            subject="user-123", tenant_id="not-a-uuid", roles={"payment_operator"}
        )
    with pytest.raises(ValueError, match="unsupported"):
        security.create_tenant_access_token(
            subject="user-123", tenant_id=uuid4(), roles={"superuser"}
        )
    with pytest.raises(ValueError, match="at least one"):
        security.create_tenant_access_token(
            subject="user-123", tenant_id=uuid4(), roles=set()
        )


def test_tenant_token_rejects_expired_or_tampered_tokens(auth_settings):
    expired = security.create_tenant_access_token(
        subject="user-123",
        tenant_id=uuid4(),
        roles={"payment_operator"},
        expires_delta=timedelta(seconds=-1),
    )
    with pytest.raises(ValueError, match="invalid"):
        security.decode_tenant_access_token(expired)

    valid = security.create_tenant_access_token(
        subject="user-123", tenant_id=uuid4(), roles={"payment_operator"}
    )
    with pytest.raises(ValueError, match="invalid"):
        security.decode_tenant_access_token(valid + "tampered")


@pytest.mark.parametrize(
    ("issuer", "audience"),
    [("other-issuer", "test-api-audience"), ("test-auth-issuer", "other-api")],
)
def test_tenant_token_rejects_wrong_issuer_or_audience(auth_settings, issuer, audience):
    token = jwt.encode(
        {
            "iss": issuer,
            "aud": audience,
            "sub": "user-123",
            "tenant_id": str(uuid4()),
            "roles": ["payment_operator"],
            "iat": int(datetime.now(timezone.utc).timestamp()),
            "exp": int(datetime.now(timezone.utc).timestamp()) + 900,
        },
        security.settings.SECRET_KEY,
        algorithm=security.ALGORITHM,
    )
    with pytest.raises(ValueError, match="invalid"):
        security.decode_tenant_access_token(token)


def test_bearer_dependency_requires_and_verifies_credentials(auth_settings):
    with pytest.raises(HTTPException) as missing:
        get_current_tenant_principal(None)
    assert missing.value.status_code == 401

    token = security.create_tenant_access_token(
        subject="user-456", tenant_id=uuid4(), roles={"payment_viewer"}
    )
    principal = get_current_tenant_principal(
        HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    )
    assert principal.subject == "user-456"


def test_role_dependency_enforces_tenant_permissions(auth_settings):
    operator = security.TenantPrincipal(
        subject="operator", tenant_id=uuid4(), roles=frozenset({"payment_operator"})
    )
    viewer = security.TenantPrincipal(
        subject="viewer", tenant_id=uuid4(), roles=frozenset({"payment_viewer"})
    )

    assert require_tenant_roles("payment_operator")(operator) == operator
    with pytest.raises(HTTPException) as denied:
        require_tenant_roles("payment_operator")(viewer)
    assert denied.value.status_code == 403
