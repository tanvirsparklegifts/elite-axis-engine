-- 001_payment_webhook_foundation.down.sql
-- Reverse dependency order. Review retained financial/audit data before rollback.
DROP TABLE IF EXISTS payment_reconciliation_mismatches;
DROP TABLE IF EXISTS webhook_outbox;
DROP TABLE IF EXISTS webhook_inbox;
DROP TABLE IF EXISTS payment_transactions;
DROP TABLE IF EXISTS payment_orders;
