# PostgreSQL migration runner

## Commands

The runner reads DATABASE_URL from the process environment. It is dry-run by default:

    python -m app.db.migrate --environment development

Apply development or staging migrations explicitly:

    python -m app.db.migrate --environment staging --apply

Production requires a second acknowledgement:

    python -m app.db.migrate --environment production --apply --confirm-production

Do not pass production credentials in shell history or commit them. Use a managed secret store or protected runtime environment.

## Guarantees

- Applies numbered .up.sql files in ascending version order.
- Creates eliteaxis_schema_migrations in the active database schema.
- Uses a PostgreSQL session advisory lock to prevent concurrent migration runners.
- Applies each migration and its metadata row in one transaction.
- Stores SHA-256 checksums and rejects edits to an already-applied migration; make a new forward migration instead.
- Reports migration versions unknown to the checked-out source rather than silently ignoring them.
- Does not run down migrations automatically. Rollbacks require a separately reviewed recovery plan and explicit SQL execution.

## Operational requirements

- Run with a dedicated migration role; runtime application roles should not have schema-alteration privileges.
- Back up production data and rehearse migrations against a recent staging snapshot before production.
- Review lock duration, table rewrite impact, indexes, foreign keys, and retention requirements for each migration.
- Migration metadata is scoped to current_schema(); configure the connection search_path intentionally.
- This runner is not yet wired into application startup or deployment automation. It must be invoked as a controlled release step.
