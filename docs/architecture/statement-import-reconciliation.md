# Provider statement import and reconciliation

## Scope and operating model

This phase implements a provider-neutral CSV import contract. A provider must supply a settlement/transaction export that can be mapped to the required normalized columns. No PSP API, credential, file download, automatic settlement confirmation, or funds movement is implemented.

The scheduled entry point is app.payments.reconciliation_job. Run it from an approved host scheduler (for example, cron) after a provider statement has been delivered into a restricted directory. The job is intentionally one-shot and exits after one file. It does not run an embedded scheduler or poll a provider. Migration 003 adds explicit coverage bounds, a provider-occurrence timestamp on local transactions, and a resolution audit log.

## CSV contract

Required headers: provider_transaction_id, transaction_type, transaction_status, amount_minor (integer in the currency's minor unit), currency (three-letter code), and occurred_at (timezone-aware ISO-8601 timestamp).

Optional headers: provider_order_ref and reason_code. Other columns are ignored and never persisted. The parser rejects non-UTF-8, empty files, malformed CSV, duplicate transaction IDs, unsupported transaction types/statuses, negative/non-integer amounts, naive timestamps, files above 10 MiB, and more than 100,000 rows.

## Persistence and idempotency

Migrations 002_statement_reconciliation and 003_reconciliation_coverage_and_resolution create import metadata, normalized statement rows, period coverage metadata, provider occurrence timestamps, and mismatch resolution audit history. Import identity is tenant + provider + provider account + environment + SHA-256 of the exact source bytes. Re-importing the same file with identical coverage metadata returns the existing import result and does not create duplicate rows or mismatches; attempting to reuse identical bytes with different period/completeness metadata is rejected.

Each imported row is compared with a local payment_transactions record scoped by tenant, provider, provider account, environment, and provider transaction ID. The first detected difference is recorded as one mismatch: missing local transaction, amount, currency, status, or transaction type. Amounts are compared as integer minor units. A statement row is not treated as authority to mutate local payment state.

Missing-from-statement detection is enabled only when the operator supplies both timezone-aware period bounds and explicitly attests that the provider report is complete for the entire half-open interval [start, end). It compares only local records with a populated provider_occurred_at timestamp; local created_at (ingestion time) is never substituted. Provider adapters must populate provider_occurred_at from a verified provider timestamp. Partial exports must not be marked complete.

Only normalized identifiers and reconciliation fields are stored. Unknown CSV columns (including possible personal data) are not retained. The source filename is reduced to its basename. Raw statement content is not written to the database.

## Run

Set DATABASE_URL in the process environment, then invoke:

    python -m app.payments.reconciliation_job --file /secure/inbox/provider.csv --tenant-id <tenant-uuid> --provider sample_psp --provider-account-ref merchant-01 --environment sandbox --period-start 2026-12-01T00:00:00Z --period-end 2026-12-02T00:00:00Z --provider-confirms-complete-period

A production scheduler must enforce file permissions, trusted file delivery, tenant/provider mapping, retention, alerting, and non-overlapping execution. Resolution notes must not contain cardholder data, credentials, or unnecessary personal data. Do not place credentials or DSNs in command-line arguments or committed workflow files.

## Limitations / release gates

- No provider-specific CSV mapping or official PSP statement contract has been certified.
- Absence checks are only as reliable as the provider's documented report coverage and provider_occurred_at mapping. Do not attest completeness for paginated, partial, or unknown-coverage reports.
- Mismatch list/status operations are available in the repository, and each transition is audit logged with tenant, actor UUID, status change, and operator note. The history table rejects UPDATE and DELETE operations. No authenticated HTTP API or operator UI is included; a future API must verify tenant membership and operator permissions before calling the repository.
- No scheduled GitHub Actions job is enabled because there is no approved secure statement source or production database secret. Use an external scheduler only after secure delivery and runtime configuration are established.
- A successful import is not proof of settlement, payout, or regulatory compliance. Live use requires PSP documentation review, sandbox/UAT, retention policy, access controls, and independent security review.
