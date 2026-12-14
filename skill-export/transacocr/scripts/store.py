#!/usr/bin/env python3
"""Standalone stdlib-only validator, deduplicator, and SQLite logger for TransacOCR skill.

Reads a JSON object or JSON array of transactions from stdin (or --file), applies
TransacOCR domain rules (normalization, needs_review, deduplication), stores them
in SQLite, and prints a JSON summary to stdout.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from dataclasses import dataclass
from datetime import date as date_cls, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

PROVIDERS = ("GCash", "Maya", "BDO", "BPI", "MariBank", "GoTyme", "Wise")
PROVIDER_MAP = {p.lower(): p for p in PROVIDERS}
OTHER = "other"
TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    id                INTEGER PRIMARY KEY,
    source_file       TEXT,
    received_at       TEXT NOT NULL,
    outcome           TEXT NOT NULL,
    review_reasons    TEXT NOT NULL DEFAULT '',
    duplicate_of      INTEGER,
    provider          TEXT NOT NULL,
    txn_status        TEXT NOT NULL,
    transaction_type  TEXT,
    amount            TEXT,
    fee               TEXT,
    total             TEXT,
    currency          TEXT NOT NULL,
    printed_date      TEXT,
    printed_time      TEXT,
    reference_number  TEXT,
    sender_name       TEXT,
    recipient_name    TEXT,
    recipient_account TEXT
);
CREATE INDEX IF NOT EXISTS idx_transactions_day ON transactions(printed_date);
CREATE INDEX IF NOT EXISTS idx_transactions_outcome ON transactions(outcome);
CREATE UNIQUE INDEX IF NOT EXISTS uq_transaction
    ON transactions(provider, reference_number, printed_date)
    WHERE outcome IN ('clean', 'needs_review')
      AND reference_number IS NOT NULL
      AND printed_date IS NOT NULL;
"""


@dataclass
class Transaction:
    provider: str = OTHER
    txn_status: str = "successful"
    transaction_type: str | None = None
    amount: Decimal | None = None
    fee: Decimal | None = None
    total: Decimal | None = None
    currency: str = "PHP"
    printed_date: str | None = None
    printed_time: str | None = None
    reference_number: str | None = None
    sender_name: str | None = None
    recipient_name: str | None = None
    recipient_account: str | None = None
    source_file: str | None = None


def connect(db_path: str) -> sqlite3.Connection:
    if db_path != ":memory:":
        Path(db_path).expanduser().parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def _clean_text(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return s if s else None


def _clean_decimal(val: Any) -> Decimal | None:
    if val is None or str(val).strip() == "":
        return None
    raw = str(val).strip().replace(",", "").lstrip("₱").strip()
    try:
        d = Decimal(raw)
    except InvalidOperation:
        return None
    if not d.is_finite():
        return None
    return abs(d).quantize(Decimal("0.01"))


def _clean_date(val: Any) -> str | None:
    s = _clean_text(val)
    if not s:
        return None
    try:
        date_cls.fromisoformat(s)
        return s
    except ValueError:
        return None


def _clean_time(val: Any) -> str | None:
    s = _clean_text(val)
    if not s:
        return None
    return s if TIME_RE.match(s) else None


def _clean_provider(val: Any) -> str:
    s = _clean_text(val)
    if not s:
        return OTHER
    return PROVIDER_MAP.get(s.lower(), OTHER)


def _clean_ref(val: Any, provider: str) -> str | None:
    s = _clean_text(val)
    if not s:
        return None
    cleaned = re.sub(r"[^A-Za-z0-9]", "", s).upper()
    if not cleaned:
        return None
    if provider == "GoTyme" and (m := re.fullmatch(r"IT[O0](\d{15})", cleaned)):
        cleaned = "ITO" + m.group(1)
    return cleaned


def normalize_payload(raw: dict[str, Any]) -> Transaction:
    provider = _clean_provider(raw.get("provider"))
    return Transaction(
        provider=provider,
        txn_status=(_clean_text(raw.get("txn_status")) or "successful").lower(),
        transaction_type=_clean_text(raw.get("transaction_type")),
        amount=_clean_decimal(raw.get("amount")),
        fee=_clean_decimal(raw.get("fee")),
        total=_clean_decimal(raw.get("total")),
        currency=(_clean_text(raw.get("currency")) or "PHP").upper(),
        printed_date=_clean_date(raw.get("printed_date")),
        printed_time=_clean_time(raw.get("printed_time")),
        reference_number=_clean_ref(raw.get("reference_number"), provider),
        sender_name=_clean_text(raw.get("sender_name")),
        recipient_name=_clean_text(raw.get("recipient_name")),
        recipient_account=_clean_text(raw.get("recipient_account")),
        source_file=_clean_text(raw.get("source_file")),
    )


def needs_review(t: Transaction) -> list[str]:
    """Return review reason codes. An unrecognised provider alone is not one."""
    reasons: list[str] = []
    if t.amount is None:
        reasons.append("missing_amount")
    if not t.printed_date:
        reasons.append("missing_date")
    if not t.reference_number:
        reasons.append("missing_reference")
    if t.txn_status != "successful":
        reasons.append("not_successful")
    if t.currency != "PHP":
        reasons.append("non_php")
    return reasons


def find_duplicate(conn: sqlite3.Connection, t: Transaction) -> int | None:
    if not t.reference_number or not t.printed_date:
        return None
    row = conn.execute(
        """SELECT id FROM transactions
           WHERE provider = ? AND reference_number = ? AND printed_date = ?
             AND outcome IN ('clean', 'needs_review')""",
        (t.provider, t.reference_number, t.printed_date),
    ).fetchone()
    return int(row["id"]) if row else None


def log_transaction(conn: sqlite3.Connection, raw: dict[str, Any]) -> dict[str, Any]:
    t = normalize_payload(raw)
    dup_id = find_duplicate(conn, t)
    reasons = needs_review(t)
    outcome = "duplicate" if dup_id else ("needs_review" if reasons else "clean")
    received_at = datetime.now(timezone.utc).isoformat()

    cur = conn.execute(
        """INSERT INTO transactions (
               source_file, received_at, outcome, review_reasons, duplicate_of,
               provider, txn_status, transaction_type, amount, fee, total,
               currency, printed_date, printed_time, reference_number,
               sender_name, recipient_name, recipient_account
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            t.source_file,
            received_at,
            outcome,
            ",".join(reasons),
            dup_id,
            t.provider,
            t.txn_status,
            t.transaction_type,
            None if t.amount is None else str(t.amount),
            None if t.fee is None else str(t.fee),
            None if t.total is None else str(t.total),
            t.currency,
            t.printed_date,
            t.printed_time,
            t.reference_number,
            t.sender_name,
            t.recipient_name,
            t.recipient_account,
        ),
    )
    conn.commit()
    return {
        "id": cur.lastrowid,
        "outcome": outcome,
        "review_reasons": reasons,
        "duplicate_of": dup_id,
        "provider": t.provider,
        "amount": None if t.amount is None else str(t.amount),
        "currency": t.currency,
        "printed_date": t.printed_date,
        "printed_time": t.printed_time,
        "reference_number": t.reference_number,
        "sender_name": t.sender_name,
        "recipient_name": t.recipient_name,
        "source_file": t.source_file,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Validate, deduplicate, and log receipt JSON to SQLite.")
    ap.add_argument("--db", default="./transacocr.db", help="Path to SQLite database (default: ./transacocr.db)")
    ap.add_argument("--file", help="Path to JSON input file (defaults to stdin)")
    args = ap.parse_args()

    raw_text = Path(args.file).read_text(encoding="utf-8") if args.file else sys.stdin.read()
    if not raw_text.strip():
        print("Error: empty JSON input.", file=sys.stderr)
        return 1

    payload = json.loads(raw_text)
    records = payload if isinstance(payload, list) else [payload]

    conn = connect(args.db)
    try:
        results = [log_transaction(conn, rec) for rec in records]
    finally:
        conn.close()

    print(json.dumps(results if isinstance(payload, list) else results[0], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
