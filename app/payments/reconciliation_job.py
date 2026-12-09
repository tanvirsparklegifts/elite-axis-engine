"""Cron-friendly statement import entry point.

Example:
  DATABASE_URL='postgresql://...' python -m app.payments.reconciliation_job \
    --file /secure/inbox/provider.csv --tenant-id <uuid> --provider sample_psp \
    --provider-account-ref merchant-01 --environment sandbox \
    --period-start 2026-12-01T00:00:00Z --period-end 2026-12-02T00:00:00Z \
    --provider-confirms-complete-period

The complete-period flag is an explicit operator attestation that the provider
file covers the entire half-open interval [period-start, period-end). Do not
set it for partial exports, paginated/incomplete reports, or unknown coverage.
"""
from __future__ import annotations

import argparse
import asyncio
import os
from datetime import datetime
from pathlib import Path
from uuid import UUID

from app.payments.postgres_statement_repository import PostgresStatementRepository
from app.payments.statement_import import parse_statement_csv


def _parse_timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("timestamp must be ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise argparse.ArgumentTypeError("timestamp must include a timezone")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Import and reconcile a provider settlement CSV")
    parser.add_argument("--file", required=True, help="Path to a securely delivered CSV statement")
    parser.add_argument("--tenant-id", required=True, type=UUID)
    parser.add_argument("--provider", required=True)
    parser.add_argument("--provider-account-ref", required=True)
    parser.add_argument("--environment", required=True, choices=("sandbox", "live"))
    parser.add_argument("--period-start", type=_parse_timestamp)
    parser.add_argument("--period-end", type=_parse_timestamp)
    parser.add_argument(
        "--provider-confirms-complete-period",
        action="store_true",
        help="Attest that the source is complete for the supplied [start, end) period",
    )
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
    if (args.period_start is None) != (args.period_end is None):
        raise SystemExit("--period-start and --period-end must be supplied together")
    if args.provider_confirms_complete_period and args.period_start is None:
        raise SystemExit("complete-period attestation requires both period bounds")
    if args.period_start is not None and args.period_start >= args.period_end:
        raise SystemExit("--period-start must be earlier than --period-end")

    result = await PostgresStatementRepository(dsn).import_and_reconcile(
        tenant_id=args.tenant_id,
        provider=args.provider,
        provider_account_ref=args.provider_account_ref,
        environment=args.environment,
        source_filename=path.name,
        statement=statement,
        period_start=args.period_start,
        period_end=args.period_end,
        period_complete=args.provider_confirms_complete_period,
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
