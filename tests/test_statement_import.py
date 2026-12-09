from __future__ import annotations

import pytest

from app.payments.statement_import import InvalidStatement, parse_statement_csv


CSV = b"""provider_transaction_id,transaction_type,transaction_status,amount_minor,currency,occurred_at,provider_order_ref,reason_code,customer_email
txn-1,payment,succeeded,1250,BDT,2026-12-09T10:00:00Z,order-1,approved,private@example.test
"""


def test_parser_normalizes_rows_and_ignores_unapproved_columns():
    parsed = parse_statement_csv(CSV)
    assert len(parsed.sha256) == 64
    assert len(parsed.rows) == 1
    row = parsed.rows[0]
    assert row.provider_transaction_id == "txn-1"
    assert row.amount_minor == 1250
    assert row.currency == "BDT"
    assert row.occurred_at.isoformat() == "2026-12-09T10:00:00+00:00"
    assert not hasattr(row, "customer_email")


@pytest.mark.parametrize("bad", [
    b"",
    b"provider_transaction_id,transaction_type\ntxn-1,payment\n",
    b"provider_transaction_id,provider_transaction_id,transaction_type,transaction_status,amount_minor,currency,occurred_at\ntxn-1,txn-1,payment,succeeded,1,BDT,2026-12-09T10:00:00Z\n",
    b"provider_transaction_id,provider_transaction_id ,transaction_type,transaction_status,amount_minor,currency,occurred_at\ntxn-1,txn-1,payment,succeeded,1,BDT,2026-12-09T10:00:00Z\n",
    b"provider_transaction_id,,transaction_type,transaction_status,amount_minor,currency,occurred_at\ntxn-1,,payment,succeeded,1,BDT,2026-12-09T10:00:00Z\n",
    b"provider_transaction_id,transaction_type,transaction_status,amount_minor,currency,occurred_at\ntxn-1,payment,succeeded,-1,BDT,2026-12-09T10:00:00Z\n",
    b"provider_transaction_id,transaction_type,transaction_status,amount_minor,currency,occurred_at\ntxn-1,payment,succeeded,1,BDT,2026-12-09T10:00:00\n",
])
def test_parser_rejects_malformed_or_unsafe_rows(bad):
    with pytest.raises(InvalidStatement):
        parse_statement_csv(bad)


def test_parser_rejects_duplicate_transaction_ids():
    data = CSV + b"txn-1,payment,succeeded,1250,BDT,2026-12-09T10:00:00Z,order-1,approved,other@example.test\n"
    with pytest.raises(InvalidStatement, match="duplicate provider_transaction_id"):
        parse_statement_csv(data)
