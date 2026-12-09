# PostgreSQL payment persistence foundation

## Scope

This is a provider-neutral schema and repository contract. It does not connect to a database, accept live webhooks, verify a real PSP signature, or process funds. The existing SQLite mock webhook remains isolated under `examples/payment-webhook-demo/`.

## Files

- `migrations/postgresql/001_payment_webhook_foundation.up.sql`: initial PostgreSQL schema.
- `migrations/postgresql/001_payment_webhook_foundation.down.sql`: reverse-order rollback.
- `app/payments/contracts.py`: validated provider-neutral envelope and async repository protocols.
- `tests/test_payment_contracts.py`: local validation tests.

## Important persistence invariants

1. Inbox identity is unique on provider + provider account + environment + provider event ID. Confirm this key against the selected PSP's official event-ID scope before implementing its adapter.
2. The first inbox insert and initial outbox intent must commit in one database transaction.
3. Workers must claim messages atomically, use expiring leases, and verify lease ownership before completing a message. PostgreSQL implementations should use `FOR UPDATE SKIP LOCKED`.
4. Delivery is at-least-once. Downstream consumers must deduplicate using a stable message ID/idempotency key.
5. Retry delay should use capped exponential backoff with jitter. Exhausted events move to dead-letter/review; never silently discard them.
6. Refunds, reversals, disputes, and chargebacks are separate transaction types, not a backwards transition of a paid order.
7. Every row is tenant-scoped. A future implementation must enforce tenant authorization in repository queries, not rely on caller-supplied IDs alone.
8. Payloads must be minimized and redacted. Do not persist PAN, CVV, secrets, authorization headers, or unnecessary personal data.

## Migration execution

No PostgreSQL service or credentials are configured in this repository, so these migrations have not been applied to a database. Before applying them, use an isolated disposable PostgreSQL database and a migration runner that records applied versions. Verify both apply and rollback, constraints, partial indexes, and concurrent worker claims. Never run the down migration against retained financial/audit data without an approved retention decision.

## Remaining implementation gates

- Select a PSP and review its official API/webhook documentation and sandbox.
- Confirm merchant/tenant identity model and event ID uniqueness scope.
- Add a PostgreSQL driver, connection-pool lifecycle, concrete repository, and migration runner.
- Add real PostgreSQL integration tests for atomic inbox/outbox writes, duplicate delivery races, worker leases, lease expiry, retry, and dead-letter.
- Add consumer idempotency and reconciliation job implementation.
- Complete security, retention, observability, and merchant sandbox UAT before any production release.
