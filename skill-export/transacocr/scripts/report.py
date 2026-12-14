#!/usr/bin/env python3
"""Standalone stdlib-only End-of-day report and CSV exporter for the TransacOCR skill."""
from __future__ import annotations

import argparse
import csv
import io
import json
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import date as date_cls, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

DASH = "—"
MAX_REVIEW_LINES = 15

CSV_COLUMNS = [
    "reference_number",
    "provider",
    "amount",
    "date",
    "time",
    "sender",
    "recipient",
    "status",
    "source_file",
    "received_at",
    "review_reasons",
]

REASON_TEXT = {
    "missing_amount": "amount unreadable",
    "missing_date": "date unreadable",
    "missing_reference": "reference unreadable",
    "not_successful": "transfer not successful",
    "non_php": "non-PHP currency",
    "ocr_error": "OCR failed",
}


@dataclass
class Report:
    day: str
    total: Decimal
    count: int
    per_provider: Counter
    transactions: list[sqlite3.Row]
    review: list[sqlite3.Row]


def _received_day(received_at: str, tz: ZoneInfo) -> str:
    return datetime.fromisoformat(received_at).astimezone(tz).date().isoformat()


def build_report(conn: sqlite3.Connection, day: str, tz: ZoneInfo) -> Report:
    date_cls.fromisoformat(day)
    txns = conn.execute(
        "SELECT * FROM transactions WHERE outcome = 'clean' AND printed_date = ? ORDER BY printed_time, id",
        (day,),
    ).fetchall()
    raw_review = conn.execute(
        "SELECT * FROM transactions WHERE outcome = 'needs_review' AND (printed_date = ? OR printed_date IS NULL) ORDER BY id",
        (day,),
    ).fetchall()
    review = [
        r for r in raw_review
        if r["printed_date"] == day or _received_day(r["received_at"], tz) == day
    ]
    total = sum((Decimal(r["amount"]) for r in txns if r["amount"]), Decimal("0"))
    return Report(
        day=day,
        total=total,
        count=len(txns),
        per_provider=Counter(r["provider"] or "other" for r in txns),
        transactions=txns,
        review=review,
    )


def render_message(rep: Report, is_today: bool = False) -> str:
    lines = [f"End-of-day report · {rep.day}"]
    if rep.count:
        lines += [f"Total: {rep.total:,.2f} PHP", f"Total transactions: {rep.count}"]
        lines += [
            f"- {n} {prov}"
            for prov, n in sorted(rep.per_provider.items(), key=lambda kv: (-kv[1], kv[0]))
        ]
    else:
        lines.append("No transactions today." if is_today else f"No transactions on {rep.day}.")

    if rep.review:
        lines.append(f"Needs review ({len(rep.review)}):")
        for r in rep.review[:MAX_REVIEW_LINES]:
            why = ", ".join(
                REASON_TEXT.get(x, x) for x in (r["review_reasons"] or "").split(",") if x
            )
            amt = f"₱{Decimal(r['amount']):,.2f}" if r["amount"] else DASH
            lines.append(
                f"- {r['provider'] or 'unread'} · ref {r['reference_number'] or DASH} · {amt} · {why}"
            )
        if len(rep.review) > MAX_REVIEW_LINES:
            lines.append(f"…and {len(rep.review) - MAX_REVIEW_LINES} more (see the CSV).")
    return "\n".join(lines)


def render_csv(rep: Report) -> bytes:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(CSV_COLUMNS)
    for status, rows in (("clean", rep.transactions), ("needs_review", rep.review)):
        for r in rows:
            recipient = " ".join(x for x in (r["recipient_name"], r["recipient_account"]) if x)
            w.writerow([
                r["reference_number"],
                r["provider"],
                r["amount"],
                r["printed_date"],
                r["printed_time"],
                r["sender_name"],
                recipient,
                status,
                r["source_file"],
                r["received_at"],
                r["review_reasons"],
            ])
    return out.getvalue().encode("utf-8-sig")


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate an End-of-day report and optional CSV from SQLite.")
    ap.add_argument("--db", default="./transacocr.db", help="Path to SQLite database")
    ap.add_argument("--date", help="Report date YYYY-MM-DD (default: today in --tz)")
    ap.add_argument("--tz", default="Asia/Manila", help="IANA timezone (default: Asia/Manila)")
    ap.add_argument("--csv", dest="csv_path", help="Write UTF-8-BOM CSV to this file path")
    ap.add_argument("--json", action="store_true", help="Print structured JSON summary instead of plain text")
    args = ap.parse_args()

    tz = ZoneInfo(args.tz)
    today = datetime.now(tz).date().isoformat()
    day = args.date or today

    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row
    try:
        rep = build_report(conn, day, tz)
    finally:
        conn.close()

    if args.csv_path:
        out_path = Path(args.csv_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(render_csv(rep))

    if args.json:
        print(json.dumps({
            "day": rep.day,
            "total": f"{rep.total:.2f}",
            "count": rep.count,
            "per_provider": dict(rep.per_provider),
            "review_count": len(rep.review),
            "csv_path": args.csv_path,
            "message": render_message(rep, is_today=(day == today)),
        }, indent=2))
    else:
        print(render_message(rep, is_today=(day == today)))
        if args.csv_path:
            print(f"\nCSV exported to {args.csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
