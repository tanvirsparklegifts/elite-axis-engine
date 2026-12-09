# Payment Webhook Production Blueprint

## Status and scope

This document defines the next engineering stage for the EliteAxis payment-integration demo. The current FastAPI + SQLite webhook example remains a sandbox demonstration. This blueprint is a design artifact, not a claim that PostgreSQL, queues, provider credentials, or production controls have been deployed.

Operating boundary: EliteAxis provides merchant-side technical integration. The merchant contracts with and receives funds directly from its authorized payment service provider (PSP). EliteAxis does not act as merchant of record, hold funds, store card/CVV data, or promise provider approval.

## Target architecture

```text
PSP
  |
  | signed webhook (provider-specific format)
  v
FastAPI ingress
  |-- verify signature + timestamp/replay window
  |-- validate provider event envelope
  |-- persist inbox row (unique provider + event ID)
  |-- persist processing/outbox record in same DB transaction
  v
PostgreSQL
  |-- webhook_inbox
  |-- payment_orders
  |-- payment_transactions
  |-- webhook_outbox
  v
Worker
  |-- apply provider-specific event mapping
  |-- enforce allowed domain transitions
  |-- update order/transaction atomically
  |-- publish downstream notification from outbox
  v
Merchant application / reconciliation process
```

The ingress endpoint should acknowledge only after the event has been durably accepted. Duplicate deliveries should return a successful acknowledgement without repeating business effects. Invalid signatures should be rejected. A valid but stale or unsupported business transition should be recorded with a clear disposition and routed to reconciliation or review rather than silently rewriting financial state.

## PostgreSQL data model

The following is a starting schema, not a complete migration. Add tenant isolation, retention policy, indexes, and provider-specific metadata only after the merchant and PSP requirements are known.

```sql
CREATE TABLE payment_orders (
    id UUID PRIMARY KEY,
    merchant_id UUID NOT NULL,
    merchant_order_ref TEXT NOT NULL,
    currency CHAR(3) NOT NULL,
    amount_minor BIGINT NOT NULL CHECK (amount_minor >= 0),
    payment_status TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (merchant_id, merchant_order_ref)
);

CREATE TABLE payment_transactions (
    id UUID PRIMARY KEY,
    order_id UUID NOT NULL REFERENCES payment_orders(id),
    provider TEXT NOT NULL,
    provider_transaction_id TEXT,
    transaction_type TEXT NOT NULL,
    transaction_status TEXT NOT NULL,
    amount_minor BIGINT NOT NULL CHECK (amount_minor >= 0),
    currency CHAR(3) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
);

CREATE UNIQUE INDEX payment_transactions_provider_ref_uq
    ON payment_transactions (provider, provider_transaction_id)
    WHERE provider_transaction_id IS NOT NULL AND provider_transaction_id <> '';

CREATE TABLE webhook_inbox (
    id UUID PRIMARY KEY,
    provider TEXT NOT NULL,
    provider_account_ref TEXT NOT NULL,
    provider_event_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload JSONB NOT NULL,
    payload_sha256 CHAR(64) NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    processed_at TIMESTAMPTZ,
    disposition TEXT NOT NULL DEFAULT 'received',
    processing_error TEXT,
    UNIQUE (provider, provider_account_ref, provider_event_id)
);

CREATE TABLE webhook_outbox (
    id UUID PRIMARY KEY,
    inbox_id UUID NOT NULL REFERENCES webhook_inbox(id),
    topic TEXT NOT NULL,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    published_at TIMESTAMPTZ,
    attempts INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    locked_by TEXT,
    lease_expires_at TIMESTAMPTZ,
    last_error TEXT,
    UNIQUE (inbox_id, topic),
    CHECK (attempts >= 0)
);

CREATE INDEX webhook_inbox_pending_idx
    ON webhook_inbox (received_at)
    WHERE processed_at IS NULL;

CREATE INDEX webhook_outbox_pending_idx
    ON webhook_outbox (next_attempt_at)
    WHERE published_at IS NULL;
```

Implementation notes:
- Use integer minor currency units; never use binary floating-point for money.
- Confirm each PSP's currency exponent and amount semantics before mapping.
- The provider transaction reference uses a partial unique index so null or empty provider IDs do not collide; confirm the provider's true transaction identity scope.
- Store only the minimum webhook fields needed for processing and audit. Redact access tokens, secrets, cardholder data, and unnecessary personal data before persistence. If exact raw-body retention is required for dispute/audit evidence, define encryption, access, and retention controls explicitly.
- The unique inbox key must match the PSP's documented event identity scope. Some providers scope event IDs by account, environment, or connected merchant.
- Keep refunds, reversals, disputes, and chargebacks as distinct transaction/event types. Do not model them as a simple regression from a terminal `paid` state.

## Provider adapter contract

Each provider integration should implement an isolated adapter with these responsibilities:

1. `verify_request(raw_body, headers, secret_config, received_at)`: verify the exact provider-defined signature scheme, key rotation, timestamp tolerance, and replay protections.
2. `parse_event(raw_body, headers)`: parse and validate the provider's event envelope without trusting merchant-facing status fields.
3. `map_event(event)`: map provider event types and identifiers into internal normalized event types.
4. `resolve_order_reference(event)`: resolve the merchant's immutable order reference using verified provider metadata.
5. `map_transaction(event)`: normalize provider transaction ID, amount, currency, and transaction type.
6. `classify_disposition(event, current_state)`: determine whether the event is applicable, duplicate, stale, unsupported, or requires reconciliation.

Do not assume all PSPs use HMAC-SHA256 or a header named `X-Demo-Signature`. The existing mock provider scheme is illustrative only.

## Processing and reliability rules

- Verify authenticity before accepting the event into the inbox.
- Insert the inbox row and initial outbox record in one PostgreSQL transaction.
- Use `INSERT ... ON CONFLICT` against the documented idempotency key; a conflict is a duplicate, not a second business operation. Define a stable downstream idempotency key and require consumers to be idempotent because message delivery is normally at-least-once.
- Claim worker jobs with row locking (for example, `FOR UPDATE SKIP LOCKED`) and bounded leases; the outbox's `(inbox_id, topic)` uniqueness prevents duplicate publication intents for the same event/topic.
- Make state changes conditional and transactional. Preserve the original provider event and processing disposition for audit.
- Use exponential backoff with jitter for transient downstream failures; cap attempts and route exhausted work to a dead-letter/review queue.
- Keep webhook acknowledgement independent from slow merchant notifications.
- Run periodic reconciliation against the PSP's authenticated API and flag amount, currency, transaction, and status mismatches.
- Add rate limiting, request size limits, structured logs, metrics, alerting, secret rotation, access controls, and retention/deletion policies.

## Security and compliance gates

Before a real merchant integration:
- Confirm the merchant's legal entity, country, product category, settlement country, and PSP account ownership.
- Confirm that the PSP explicitly supports the merchant's business model and jurisdiction.
- Use provider-issued sandbox credentials first; never put secrets in Git, frontend code, logs, or screenshots.
- Use TLS, secret manager-backed configuration, least-privilege database roles, encrypted backups, and audited operational access.
- Do not collect or store PAN, CVV, or raw card credentials. Prefer PSP-hosted checkout/tokenization and keep PCI scope with the authorized provider and merchant.
- Document data controller/processor roles, privacy notice, retention, incident response, and merchant authorization.
- Require provider-specific integration tests and a merchant-approved end-to-end sandbox test before production activation.

## Delivery roadmap

| Stage | Deliverable | Exit condition |
|---|---|---|
| 1. Current demo | HMAC mock webhook, SQLite idempotency, state guards | Existing CI passes; demo clearly labelled non-production |
| 2. Provider discovery | Select PSP and obtain official docs + sandbox access | Merchant eligibility and exact signature/event contract confirmed |
| 3. PostgreSQL foundation | Versioned migrations, inbox/outbox tables, transactional repository | Migration tests and concurrent duplicate-delivery tests pass |
| 4. Provider adapter | Signature verification, parsing, mapping, provider fixtures | Official sandbox fixtures pass; invalid/replay cases rejected |
| 5. Worker + reconciliation | Durable worker, retry/dead-letter, PSP status reconciliation | Crash/retry/replay and reconciliation tests pass |
| 6. Merchant acceptance | Hosted checkout, return URL, webhook, order sync | Merchant signs off sandbox UAT and operational runbook |
| 7. Production release | Monitoring, secrets, backups, access and incident controls | Security/compliance review and provider approval complete |

## Current blockers

- No specific merchant or production PSP account has been selected for a live integration.
- The 2Checkout Referral Partner account is active, but that is not evidence of API/developer certification, merchant onboarding approval, or access to production payment credentials.
- No provider sandbox credentials or provider-specific webhook documentation have been supplied.
- The current SQLite demo is single-node and must not be represented as production-ready.

## Immediate next engineering task

Once a PSP and its official sandbox documentation are selected, implement the provider adapter and PostgreSQL inbox/outbox migration behind tests. Until then, keep the mock-provider demo isolated and avoid adding speculative provider-specific signature logic.
