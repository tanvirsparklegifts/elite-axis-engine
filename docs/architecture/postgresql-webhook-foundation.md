# PostgreSQL payment persistence foundation

## Scope

This is a provider-neutral schema and repository contract. It does not connect to a database, accept live webhooks, verify a real PSP signature, or process funds. The existing SQLite mock webhook remains isolated under `examples/payment-webhook-demo/`.

## Files

- `migrations/postgresql/001_payment_webhook_foundation.up.sql`: initial PostgreSQL schema.
- `migrations/postgresql/001_payment_webhook_foundation.down.sql`: reverse-order rollback.
- `app/payments/contracts.py`: validated provider-neutral envelope and async repository protocols.
- `app/payments/postgres_repository.py`: concrete async psycopg repository for atomic inbox/outbox acceptance, leased claims, lease-checked completion, retry, and dead-letter transitions.
- `app/payments/outbox_worker.py`: at-least-once dispatcher with stable message idempotency keys and capped exponential backoff with jitter.\n- `app/payments/postgres_reconciliation.py`: async mismatch persistence with a strict allowlist of reconciliation fields; unknown fields are dropped and non-scalar values are rejected.\n- `tests/postgresql/test_reconciliation_repository.py`: PostgreSQL integration coverage for mismatch persistence, safe-field filtering, and invalid snapshot rejection.
- `tests/postgresql/test_payment_repository.py`: PostgreSQL integration coverage for concurrent acceptance, tenant/payload conflict rejection, lease recovery, stale-worker rejection, publishing, and dead-letter handling.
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

GitHub Actions provisions a disposable PostgreSQL 16 service for the integration suite. The suite applies and rolls back the migration, exercises concurrent duplicate-event insertion, verifies inbox/outbox transaction rollback, checks `FOR UPDATE SKIP LOCKED` exclusivity and lease-owner enforcement, and verifies retry/dead-letter state constraints. This is CI validation only; no persistent database has been provisioned. Never run the down migration against retained financial/audit data without an approved retention decision.

## Reconciliation persistence contract\n\n- `PostgresReconciliationRepository` stores a local-vs-provider mismatch in `payment_reconciliation_mismatches` and returns its UUID.\n- Snapshot persistence is allowlist-based (`provider_*_ref`, `status`, `amount_minor`, `currency`, `reason_code`, `observed_at`); unrecognized fields are discarded and non-scalar values are rejected. This is a data-minimization guard, not a substitute for provider-specific review or a complete privacy filter.\n- The repository does not call a PSP, fetch settlement files, infer payment success, or resolve mismatches. A scheduled reconciliation orchestrator and provider adapter remain future work.\n\n## Runtime contract

- Construct the repository only from trusted server configuration; never accept a DSN from a request or client.
- `accept_webhook` commits the inbox row and one outbox intent together. Repeated event IDs return the original inbox ID only when tenant ownership and payload digest match; cross-tenant or changed-payload collisions are rejected.
- `claim_outbox` uses row locks with `SKIP LOCKED`, reclaims expired leases, increments attempts, and dead-letters exhausted rows.
- Completion/retry/dead-letter updates require the current worker ID and an unexpired lease. The worker passes the outbox UUID as the downstream idempotency key. Delivery remains at-least-once; external consumers must honor that key.
- The worker records only the exception class as an error code, not raw exception messages that could contain secrets or personal data.

## Remaining implementation gates

- Select a PSP and review its official API/webhook documentation and sandbox.
- Confirm merchant/tenant identity model and event ID uniqueness scope.
- Add a connection-pool lifecycle, concrete repository, and versioned migration runner.
- Extend PostgreSQL integration tests against the concrete worker implementation, including lease expiry and retry backoff/jitter.
- Add provider-specific settlement/report import and scheduled reconciliation job implementation; the current repository only records redacted mismatches and does not fetch or compare provider statements.
- Complete security, retention, observability, and merchant sandbox UAT before any production release.
