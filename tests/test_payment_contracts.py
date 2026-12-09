from uuid import uuid4

import pytest

from app.payments.contracts import WebhookEnvelope


def valid_envelope(**overrides):
    values = {
        "tenant_id": uuid4(),
        "provider": "mock-provider",
        "provider_account_ref": "sandbox-account-1",
        "environment": "sandbox",
        "provider_event_id": "evt_123",
        "event_type": "payment.succeeded",
        "payload": {"event": "payment.succeeded"},
        "payload_sha256": "a" * 64,
    }
    values.update(overrides)
    return WebhookEnvelope(**values)


def test_webhook_envelope_accepts_provider_neutral_event():
    event = valid_envelope()
    assert event.provider_event_id == "evt_123"
    assert event.environment == "sandbox"


@pytest.mark.parametrize("field", ["provider", "provider_account_ref", "provider_event_id", "event_type"])
def test_webhook_envelope_rejects_blank_identity_fields(field):
    with pytest.raises(ValueError, match=field):
        valid_envelope(**{field: "  "})


def test_webhook_envelope_rejects_unknown_environment():
    with pytest.raises(ValueError, match="environment"):
        valid_envelope(environment="staging")


def test_webhook_envelope_rejects_invalid_payload_digest():
    with pytest.raises(ValueError, match="payload_sha256"):
        valid_envelope(payload_sha256="not-a-digest")


def test_webhook_envelope_rejects_non_mapping_payload():
    with pytest.raises(ValueError, match="payload"):
        valid_envelope(payload=["not", "an", "object"])
