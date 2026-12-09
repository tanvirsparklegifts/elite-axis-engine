"""Cron-friendly statement import entry point.

Example:
  DATABASE_URL='postgresql://...' python -m app.payments.reconciliation_job \
    --file /secure/inbox/provider.csv --tenant-id <uuid> --provider sample_psp \
    --provider-account-ref merchant-01 --environment sandbox

Schedule this command with the host's approved scheduler after arranging secure
statement delivery. This module does not download files from a PSP or run a
background scheduler itself.
"""
from __future__ import annotations

import argparse
import asyncio
import os
from pathlib import Path
from uuid import UUID

from app.payments.postgres_statement_repository import PostgresStatementRepository
from app.payments.statement_import import parse_statement_csv


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Import and reconcile a provider settlement CSV")
    parser.add_argument("--file", required=True, help="Path to a securely delivered CSV statement")
    parser.add_argument("--tenant-id", required=True, type=UUID)
    parser.add_argument("--provider", required=True)
    parser.add_argument("--provider-account-ref", required=True)
    parser.add_argument("--environment", required=True, choices=("sandbox", "live"))
    return parser


async def run(args: argparse.Namespace) -> int:
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        raise SystemExit("DATABASE_URL must be configured in the process environment")
    path = Path(args.file)
    if not path.is_file():
        raise SystemExit("statement file does not exist or is not a regular file")
    if path.stat().st_size > 10 * 1024 * 1024:
        raise SystemExit("statement file exceeds the 10 MiB size limit")
    content = path.read_bytes()
    statement = parse_statement_csv(content)
    result = await PostgresStatementRepository(dsn).import_and_reconcile(
        tenant_id=args.tenant_id,
        provider=args.provider,
        provider_account_ref=args.provider_account_ref,
        environment=args.environment,
        source_filename=path.name,
        statement=statement,
    )
    print(
        f"import_id={result.import_id} duplicate={str(result.duplicate).lower()} "
        f"rows={result.imported_rows} mismatches={result.mismatch_count}"
    )
    return 0


def main() -> None:
    args = build_parser().parse_args()
    raise SystemExit(asyncio.run(run(args)))


if __name__ == "__main__":
    main()
