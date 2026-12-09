# EliteAxis Payment Webhook Demo

A sandbox-only FastAPI example demonstrating:

- HMAC-SHA256 verification against the exact raw request body.
- Constant-time digest comparison.
- Durable event-ID deduplication using a SQLite unique key.
- Atomic persistence of the accepted event and order payment-state update.
- A minimal order payment-state lookup endpoint.
- Explicit payment-state transition guards; stale/regressive signed events are acknowledged and recorded without changing the order, preventing provider retry loops.
- Tests for invalid signatures, successful events, duplicate delivery, and rejected state transitions.

## Run locally

From this directory:

```bash
python -m venv .venv
source .venv/bin/activate
pip install fastapi uvicorn pytest httpx
export DEMO_WEBHOOK_SECRET="$(python -c 'import secrets; print(secrets.token_hex(32))')"
export DEMO_DB_PATH="./payment_demo.sqlite3"
uvicorn app:app --reload
```

Run tests:

```bash
pytest -q checks.py
```

The application intentionally has no hardcoded fallback secret. If `DEMO_WEBHOOK_SECRET` is missing, webhook requests return HTTP 503. The test module sets a test-only secret before importing the app. For a manual request, compute `X-Demo-Signature: sha256=<hex HMAC-SHA256 of the exact raw body>`.

## Important production requirements

This is a teaching/demo implementation, not a production payment integration.

Before production use:

1. Implement the exact signature scheme, timestamp tolerance, and header parsing required by the selected provider's official documentation.
2. Use managed durable storage with a unique constraint on provider + event ID.
3. Atomically persist the event and update the order, or use a transactional inbox/outbox pattern.
4. Acknowledge quickly only after durable acceptance; process non-critical downstream work asynchronously.
5. Add bounded retries, exponential backoff, dead-letter handling, replay protection, and operational alerting.
6. Validate event schemas and allowed state transitions; never trust client-supplied payment status. The demo permits pending → processing/paid/failed/cancelled and processing → paid/failed/cancelled; paid, failed, and cancelled are terminal in this simplified example. A stale/regressive signed event is durably recorded and acknowledged with `ignored: true`, leaving the order unchanged so a provider does not retry it indefinitely. Refunds and reversals require separate provider-specific event/state modelling.
7. Reconcile orders against the provider's authenticated API when appropriate.
8. Add authentication, rate limiting, structured audit logs, secret rotation, monitoring, and provider-specific integration tests.

SQLite storage survives application restarts when the same persistent disk is retained and uses a unique `(provider, event_id)` key plus a transaction for the event/order write. SQLite is a single-node demo store, not a recommended multi-instance production database; use managed PostgreSQL with transactional constraints and a durable queue for production. The demo does not create charges, collect credentials, store card data, or receive/hold funds. All real transactions must remain directly between the merchant and its authorized payment provider.
