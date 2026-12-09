-- 002_statement_reconciliation.down.sql
-- Review audit/retention requirements before dropping imported statement evidence.
DROP TABLE IF EXISTS payment_statement_rows;
DROP TABLE IF EXISTS payment_statement_imports;
