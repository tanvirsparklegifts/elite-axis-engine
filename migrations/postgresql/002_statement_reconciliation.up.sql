-- 002_statement_reconciliation.up.sql
-- Stores normalized, minimized settlement statement rows and import idempotency metadata.

CREATE TABLE payment_statement_imports (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL,
    provider TEXT NOT NULL CHECK (length(trim(provider)) BETWEEN 1 AND 64),
    provider_account_ref TEXT NOT NULL CHECK (length(trim(provider_account_ref)) BETWEEN 1 AND 200),
    environment TEXT NOT NULL CHECK (environment IN ('sandbox', 'live')),
    statement_sha256 CHAR(64) NOT NULL CHECK (statement_sha256 ~ '^[0-9a-f]{64}$'),
    source_filename TEXT NOT NULL CHECK (length(source_filename) BETWEEN 1 AND 255),
    row_count INTEGER NOT NULL CHECK (row_count >= 0),
    mismatch_count INTEGER NOT NULL DEFAULT 0 CHECK (mismatch_count >= 0),
    imported_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, provider, provider_account_ref, environment, statement_sha256),
    UNIQUE (tenant_id, id)
);

CREATE TABLE payment_statement_rows (
    id UUID PRIMARY KEY,
    tenant_id UUID NOT NULL,
    import_id UUID NOT NULL,
    provider_transaction_id TEXT NOT NULL CHECK (length(trim(provider_transaction_id)) BETWEEN 1 AND 200),
    provider_order_ref TEXT,
    transaction_type TEXT NOT NULL CHECK (
        transaction_type IN ('payment', 'authorization', 'capture', 'refund',
                             'reversal', 'dispute', 'chargeback')
    ),
    transaction_status TEXT NOT NULL CHECK (
        transaction_status IN ('pending', 'succeeded', 'failed', 'cancelled',
                               'under_review', 'partially_reversed', 'reversed')
    ),
    amount_minor BIGINT NOT NULL CHECK (amount_minor >= 0),
    currency CHAR(3) NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
    occurred_at TIMESTAMPTZ NOT NULL,
    reason_code TEXT,
    FOREIGN KEY (tenant_id, import_id)
        REFERENCES payment_statement_imports(tenant_id, id) ON DELETE RESTRICT,
    UNIQUE (import_id, provider_transaction_id)
);

CREATE INDEX payment_statement_rows_transaction_idx
    ON payment_statement_rows (tenant_id, provider_transaction_id);

CREATE INDEX payment_statement_imports_recent_idx
    ON payment_statement_imports (tenant_id, imported_at DESC);
