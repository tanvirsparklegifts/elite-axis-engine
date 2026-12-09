-- 004_identity_tenant_membership.up.sql
-- Identity records and tenant membership. No public self-registration endpoint exists.

CREATE TABLE tenants (
    id UUID PRIMARY KEY,
    display_name TEXT NOT NULL CHECK (length(trim(display_name)) BETWEEN 1 AND 160),
    slug TEXT NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9][a-z0-9-]{1,62}[a-z0-9]$'),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE users (
    id UUID PRIMARY KEY,
    email_normalized TEXT NOT NULL UNIQUE
        CHECK (email_normalized = lower(trim(email_normalized)))
        CHECK (length(email_normalized) BETWEEN 3 AND 254),
    password_hash TEXT NOT NULL CHECK (length(password_hash) >= 50),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE tenant_memberships (
    tenant_id UUID NOT NULL REFERENCES tenants(id) ON DELETE RESTRICT,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    role TEXT NOT NULL CHECK (role IN ('tenant_admin', 'payment_operator', 'payment_viewer')),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id, user_id)
);

CREATE INDEX tenant_memberships_user_active_idx
    ON tenant_memberships (user_id, tenant_id)
    WHERE is_active = TRUE;

CREATE INDEX users_active_email_idx
    ON users (email_normalized)
    WHERE is_active = TRUE;
