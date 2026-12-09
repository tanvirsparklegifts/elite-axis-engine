-- 003_reconciliation_coverage_and_resolution.down.sql
-- Review retained audit/history data before applying this rollback.
DROP TABLE IF EXISTS payment_reconciliation_resolution_events;
ALTER TABLE payment_reconciliation_mismatches DROP CONSTRAINT IF EXISTS payment_reconciliation_mismatches_tenant_id_id_uq;
DROP FUNCTION IF EXISTS prevent_payment_reconciliation_resolution_event_mutation();
DROP INDEX IF EXISTS payment_transactions_provider_occurred_idx;
ALTER TABLE payment_statement_imports
    DROP CONSTRAINT IF EXISTS payment_statement_complete_period_ck,
    DROP CONSTRAINT IF EXISTS payment_statement_period_bounds_ck,
    DROP COLUMN IF EXISTS period_complete,
    DROP COLUMN IF EXISTS period_end,
    DROP COLUMN IF EXISTS period_start;
ALTER TABLE payment_transactions DROP COLUMN IF EXISTS provider_occurred_at;

-- Version 001 used a global uniqueness scope. Version 003 permits the same
-- provider reference in separate tenants, so refuse rollback rather than fail
-- with an opaque unique-index error or discard/merge transaction records.
DO $guard$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM payment_transactions
        WHERE provider_transaction_id IS NOT NULL
          AND provider_transaction_id <> ''
        GROUP BY provider, provider_account_ref, environment, provider_transaction_id
        HAVING COUNT(*) > 1
    ) THEN
        RAISE EXCEPTION
            'cannot roll back migration 003: provider transaction references collide across tenants';
    END IF;
END;
$guard$;

DROP INDEX IF EXISTS payment_transactions_provider_ref_uq;
CREATE UNIQUE INDEX payment_transactions_provider_ref_uq
    ON payment_transactions (provider, provider_account_ref, environment, provider_transaction_id)
    WHERE provider_transaction_id IS NOT NULL AND provider_transaction_id <> '';
