"""Versioned, checksum-verified PostgreSQL migration runner.

Dry-run is the default. Use --apply to execute migrations. Production requires
an additional explicit --confirm-production acknowledgement.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import psycopg

MIGRATION_NAME_RE = re.compile(r"^(\d{3})_([a-z0-9_]+)\.up\.sql$")
ADVISORY_LOCK_KEY = 77194721004
DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations" / "postgresql"


@dataclass(frozen=True, slots=True)
class Migration:
    version: str
    name: str
    path: Path
    content: str
    checksum: str


def discover_migrations(migrations_dir: Path = DEFAULT_MIGRATIONS_DIR) -> list[Migration]:
    if not migrations_dir.is_dir():
        raise FileNotFoundError(f"migration directory does not exist: {migrations_dir}")
    migrations: list[Migration] = []
    seen: set[str] = set()
    for path in sorted(migrations_dir.glob("*.up.sql")):
        match = MIGRATION_NAME_RE.fullmatch(path.name)
        if not match:
            raise ValueError(f"invalid migration filename: {path.name}")
        version, name = match.groups()
        if version in seen:
            raise ValueError(f"duplicate migration version: {version}")
        seen.add(version)
        raw = path.read_bytes()
        migrations.append(Migration(
            version=version,
            name=name,
            path=path,
            content=raw.decode("utf-8"),
            checksum=hashlib.sha256(raw).hexdigest(),
        ))
    if not migrations:
        raise ValueError("no .up.sql migrations were found")
    return migrations


def _ensure_metadata_table(conn: psycopg.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS eliteaxis_schema_migrations (
            version TEXT PRIMARY KEY CHECK (version ~ '^[0-9]{3}$'),
            name TEXT NOT NULL,
            checksum CHAR(64) NOT NULL CHECK (checksum ~ '^[0-9a-f]{64}$'),
            applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )


def _applied_migrations(conn: psycopg.Connection) -> dict[str, tuple[str, str]]:
    exists = conn.execute(
        "SELECT to_regclass(current_schema() || '.eliteaxis_schema_migrations')"
    ).fetchone()[0]
    if exists is None:
        return {}
    rows = conn.execute(
        "SELECT version, name, checksum FROM eliteaxis_schema_migrations ORDER BY version"
    ).fetchall()
    return {row[0]: (row[1], row[2].strip()) for row in rows}


def plan_migrations(
    conn: psycopg.Connection,
    migrations_dir: Path = DEFAULT_MIGRATIONS_DIR,
) -> tuple[list[Migration], list[str]]:
    migrations = discover_migrations(migrations_dir)
    applied = _applied_migrations(conn)
    for migration in migrations:
        prior = applied.get(migration.version)
        if prior and (prior[0] != migration.name or prior[1] != migration.checksum):
            raise RuntimeError(
                f"applied migration {migration.version} has changed; create a new migration instead"
            )
    pending = [m for m in migrations if m.version not in applied]
    unknown_applied = sorted(set(applied) - {m.version for m in migrations})
    return pending, unknown_applied


def apply_pending_migrations(
    conn: psycopg.Connection,
    migrations_dir: Path = DEFAULT_MIGRATIONS_DIR,
) -> list[str]:
    """Apply pending migrations atomically under a session advisory lock."""
    applied_versions: list[str] = []
    with conn.transaction():
        conn.execute("SELECT pg_advisory_lock(%s)", (ADVISORY_LOCK_KEY,))
    try:
        with conn.transaction():
            _ensure_metadata_table(conn)
        pending, unknown_applied = plan_migrations(conn, migrations_dir)
        if unknown_applied:
            raise RuntimeError(
                "database contains migration versions missing from this checkout: "
                + ", ".join(unknown_applied)
            )
        for migration in pending:
            with conn.transaction():
                conn.execute(migration.content)
                conn.execute(
                    """
                    INSERT INTO eliteaxis_schema_migrations (version, name, checksum)
                    VALUES (%s, %s, %s)
                    """,
                    (migration.version, migration.name, migration.checksum),
                )
            applied_versions.append(migration.version)
        return applied_versions
    finally:
        with conn.transaction():
            conn.execute("SELECT pg_advisory_unlock(%s)", (ADVISORY_LOCK_KEY,))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Plan or apply EliteAxis PostgreSQL migrations")
    parser.add_argument("--database-url", default=None, help="Defaults to DATABASE_URL")
    parser.add_argument("--migrations-dir", type=Path, default=DEFAULT_MIGRATIONS_DIR)
    parser.add_argument("--environment", choices=("development", "staging", "production"), default="development")
    parser.add_argument("--apply", action="store_true", help="Apply pending migrations (default: dry-run)")
    parser.add_argument("--confirm-production", action="store_true", help="Required when environment is production")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    dsn = args.database_url or __import__("os").environ.get("DATABASE_URL")
    if not dsn:
        print("DATABASE_URL must be configured", file=sys.stderr)
        return 2
    if args.environment == "production" and not args.confirm_production:
        print("production migrations require --confirm-production", file=sys.stderr)
        return 2

    try:
        migrations = discover_migrations(args.migrations_dir)
        with psycopg.connect(dsn) as conn:
            pending, unknown = plan_migrations(conn, args.migrations_dir)
            if unknown:
                raise RuntimeError("database has migration versions absent from this checkout: " + ", ".join(unknown))
            if not args.apply:
                print("DRY RUN — no schema changes made")
                print("Applied versions: " + (", ".join(m.version for m in migrations if m not in pending) or "none"))
                print("Pending versions: " + (", ".join(m.version for m in pending) or "none"))
                return 0
            applied = apply_pending_migrations(conn, args.migrations_dir)
            print("Applied versions: " + (", ".join(applied) or "none; database already current"))
            return 0
    except (OSError, UnicodeError, ValueError, RuntimeError, psycopg.Error) as exc:
        print(f"migration failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
