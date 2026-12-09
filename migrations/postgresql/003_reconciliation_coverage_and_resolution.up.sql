-- 003_reconciliation_coverage_and_resolution.up.sql
-- Add explicit statement-period coverage and auditable mismatch resolution.

-- Provider transaction IDs must be unique within the tenant boundary, not globally
-- across unrelated tenants using the same PSP/account reference.
DROP INDEX IF EXISTS payment_transactions_provider_ref_uq;
CREATE UNIQUE INDEX payment_transactions_provider_ref_uq
    ON payment_transactions (tenant_id, provider, provider_account_ref, environment, provider_transaction_id)
    WHERE provider_transaction_id IS NOT NULL AND provider_transaction_id <> '';

-- This timestamp must be populated from a provider-verified event/transaction time.
-- created_at is ingestion time and is deliberately not used as a substitute.
ALTER TABLE payment_transactions
    ADD COLUMN provider_occurred_at TIMESTAMPTZ;

ALTER TABLE payment_statement_imports
    ADD COLUMN period_start TIMESTAMPTZ,
    ADD COLUMN period_end TIMESTAMPTZ,
    ADD COLUMN period_complete BOOLEAN NOT NULL DEFAULT FALSE,
    ADD CONSTRAINT payment_statement_period_bounds_ck
        CHECK (
            (period_start IS NULL AND period_end IS NULL)
            OR
            (period_start IS NOT NULL AND period_end IS NOT NULL AND period_start < period_end)
        ),
    ADD CONSTRAINT payment_statement_complete_period_ck
        CHECK (period_complete = FALSE OR (period_start IS NOT NULL AND period_end IS NOT NULL));

CREATE INDEX payment_transactions_provider_occurred_idx
    ON payment_transactions (tenant_id, provider, provider_account_ref, environment, provider_occurred_at)
    WHERE provider_occurred_at IS NOT NULL;

ALTER TABLE payment_reconciliation_mismatches
    ADD CONSTRAINT payment_reconciliation_mismatches_tenant_id_id_uq UNIQUE (tenant_id, id);

CREATE TABLE payment_reconciliation_resolution_events (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL,
    mismatch_id UUID NOT NULL,
    from_status TEXT NOT NULL CHECK (from_status IN ('open', 'investigating', 'resolved', 'accepted')),
    to_status TEXT NOT NULL CHECK (to_status IN ('open', 'investigating', 'resolved', 'accepted')),
    actor_id UUID NOT NULL,
    note TEXT NOT NULL CHECK (length(trim(note)) BETWEEN 1 AND 1000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, mismatch_id)
        REFERENCES payment_reconciliation_mismatches(tenant_id, id) ON DELETE RESTRICT,
    CHECK (from_status <> to_status)
);

CREATE INDEX payment_reconciliation_resolution_history_idx
    ON payment_reconciliation_resolution_events (tenant_id, mismatch_id, created_at DESC);

CREATE FUNCTION prevent_payment_reconciliation_resolution_event_mutation()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    RAISE EXCEPTION 'payment reconciliation resolution history is append-only';
END;
$$;

CREATE TRIGGER payment_reconciliation_resolution_events_immutable
BEFORE UPDATE OR DELETE ON payment_reconciliation_resolution_events
FOR EACH ROW EXECUTE FUNCTION prevent_payment_reconciliation_resolution_event_mutation();
