"""Strict, provider-neutral CSV settlement statement parser.

Only normalized transaction fields are returned. Raw statement rows are never
persisted by this module; unknown columns are ignored and never copied forward.
"""
from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass
from datetime import datetime, timezone

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_ROWS = 100_000
REQUIRED_COLUMNS = frozenset({
    "provider_transaction_id",
    "transaction_type",
    "transaction_status",
    "amount_minor",
    "currency",
    "occurred_at",
})
OPTIONAL_COLUMNS = frozenset({"provider_order_ref", "reason_code"})
TRANSACTION_TYPES = frozenset({
    "payment", "authorization", "capture", "refund", "reversal", "dispute", "chargeback"
})
TRANSACTION_STATUSES = frozenset({
    "pending", "succeeded", "failed", "cancelled",
    "under_review", "partially_reversed", "reversed"
})


class InvalidStatement(ValueError):
    """Raised when a statement is malformed or outside the import contract."""


@dataclass(frozen=True, slots=True)
class StatementRow:
    provider_transaction_id: str
    provider_order_ref: str | None
    transaction_type: str
    transaction_status: str
    amount_minor: int
    currency: str
    occurred_at: datetime
    reason_code: str | None


@dataclass(frozen=True, slots=True)
class ParsedStatement:
    sha256: str
    rows: tuple[StatementRow, ...]


def _optional_text(value: str | None, field: str, max_length: int = 200) -> str | None:
    if value is None or not value.strip():
        return None
    value = value.strip()
    if len(value) > max_length:
        raise InvalidStatement(f"{field} exceeds {max_length} characters")
    return value


def parse_statement_csv(content: bytes) -> ParsedStatement:
    if not isinstance(content, bytes) or not content:
        raise InvalidStatement("statement must be a non-empty byte string")
    if len(content) > MAX_FILE_BYTES:
        raise InvalidStatement("statement exceeds the 10 MiB size limit")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InvalidStatement("statement must be UTF-8 CSV") from exc

    try:
        reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
        headers = reader.fieldnames
        if not headers or any(not h or not h.strip() for h in headers):
            raise InvalidStatement("CSV headers are missing or blank")
        stripped_headers = [h.strip() for h in headers]
        if len(stripped_headers) != len(set(stripped_headers)):
            raise InvalidStatement("CSV headers are duplicated after whitespace normalization")
        normalized_headers = set(stripped_headers)
        if not REQUIRED_COLUMNS.issubset(normalized_headers):
            missing = sorted(REQUIRED_COLUMNS - normalized_headers)
            raise InvalidStatement(f"missing required columns: {', '.join(missing)}")

        rows: list[StatementRow] = []
        seen_ids: set[str] = set()
        for line_number, raw in enumerate(reader, start=2):
            if line_number > MAX_ROWS + 1:
                raise InvalidStatement(f"statement exceeds {MAX_ROWS} rows")
            if None in raw:
                raise InvalidStatement(f"row {line_number} has more values than headers")
            values = {str(k).strip(): (v or "").strip() for k, v in raw.items() if k}
            transaction_id = _optional_text(
                values.get("provider_transaction_id"), "provider_transaction_id"
            )
            if not transaction_id:
                raise InvalidStatement(f"row {line_number} has no provider_transaction_id")
            if transaction_id in seen_ids:
                raise InvalidStatement(f"duplicate provider_transaction_id on row {line_number}")
            seen_ids.add(transaction_id)

            tx_type = values.get("transaction_type", "")
            status = values.get("transaction_status", "")
            currency = values.get("currency", "").upper()
            if tx_type not in TRANSACTION_TYPES:
                raise InvalidStatement(f"row {line_number} has an unsupported transaction_type")
            if status not in TRANSACTION_STATUSES:
                raise InvalidStatement(f"row {line_number} has an unsupported transaction_status")
            if len(currency) != 3 or not currency.isalpha() or not currency.isascii():
                raise InvalidStatement(f"row {line_number} has an invalid currency")
            try:
                amount = int(values.get("amount_minor", ""))
            except (TypeError, ValueError) as exc:
                raise InvalidStatement(f"row {line_number} has an invalid amount_minor") from exc
            if amount < 0 or str(amount) != values.get("amount_minor", ""):
                raise InvalidStatement(f"row {line_number} amount_minor must be a non-negative integer")
            try:
                occurred = datetime.fromisoformat(
                    values.get("occurred_at", "").replace("Z", "+00:00")
                )
            except ValueError as exc:
                raise InvalidStatement(f"row {line_number} has an invalid occurred_at") from exc
            if occurred.tzinfo is None:
                raise InvalidStatement(f"row {line_number} occurred_at must include a timezone")

            rows.append(StatementRow(
                provider_transaction_id=transaction_id,
                provider_order_ref=_optional_text(values.get("provider_order_ref"), "provider_order_ref"),
                transaction_type=tx_type,
                transaction_status=status,
                amount_minor=amount,
                currency=currency,
                occurred_at=occurred.astimezone(timezone.utc),
                reason_code=_optional_text(values.get("reason_code"), "reason_code", 64),
            ))
    except csv.Error as exc:
        raise InvalidStatement("malformed CSV statement") from exc

    if not rows:
        raise InvalidStatement("statement contains no transaction rows")
    return ParsedStatement(
        sha256=hashlib.sha256(content).hexdigest(),
        rows=tuple(rows),
    )
