"""Daily report builder and CSV renderer for the web GUI (matches bot/report.py)."""
from __future__ import annotations

import csv
import io
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import date as date_cls, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

DASH = "—"
MAX_REVIEW_LINES = 15

CSV_COLUMNS = [
    "reference_number",
    "provider",
    "amount",
    "date",
    "time",
    "recipient",
    "status",
    "submitter",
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
    "manual_review": "flagged for review",
}


@dataclass
class DailyReport:
    day: str
    total: Decimal
    count: int
    per_provider: Counter
    transactions: list[sqlite3.Row]
    review: list[sqlite3.Row]


def _received_day(received_at: str, tz: ZoneInfo) -> str:
    return datetime.fromisoformat(received_at).astimezone(tz).date().isoformat()


def _format_money(v: Decimal) -> str:
    return f"₱{v:,.2f}"


def build_daily_report(
    conn: sqlite3.Connection,
    day: str,
    tz: ZoneInfo,
    chat_id: int | None = None,
) -> DailyReport:
    # Validate ISO date format
    date_cls.fromisoformat(day)

    if chat_id is not None:
        txns = conn.execute(
            "SELECT * FROM receipts WHERE chat_id = ? AND outcome = 'clean' AND printed_date = ? "
            "ORDER BY printed_time, id",
            (chat_id, day),
        ).fetchall()
        raw_review = conn.execute(
            "SELECT * FROM receipts WHERE chat_id = ? AND outcome = 'needs_review' "
            "AND (printed_date = ? OR printed_date IS NULL) ORDER BY id",
            (chat_id, day),
        ).fetchall()
    else:
        txns = conn.execute(
            "SELECT * FROM receipts WHERE outcome = 'clean' AND printed_date = ? "
            "ORDER BY printed_time, id",
            (day,),
        ).fetchall()
        raw_review = conn.execute(
            "SELECT * FROM receipts WHERE outcome = 'needs_review' "
            "AND (printed_date = ? OR printed_date IS NULL) ORDER BY id",
            (day,),
        ).fetchall()

    review = [
        r for r in raw_review
        if r["printed_date"] == day or _received_day(r["received_at"], tz) == day
    ]
    total = sum((Decimal(r["amount"]) for r in txns if r["amount"]), Decimal("0"))
    return DailyReport(
        day=day,
        total=total,
        count=len(txns),
        per_provider=Counter(r["provider"] or "other" for r in txns),
        transactions=txns,
        review=review,
    )


def render_report_message(rep: DailyReport, is_today: bool = False) -> str:
    lines = [f"📊 End-of-day report · {rep.day}"]
    if rep.count:
        lines += [f"💵 Total: {rep.total:,.2f} pesos", f"🧾 Total transactions: {rep.count}"]
        lines += [
            f"- {n} {prov}"
            for prov, n in sorted(rep.per_provider.items(), key=lambda kv: (-kv[1], kv[0]))
        ]
    else:
        lines.append("No transactions today." if is_today else f"No transactions on {rep.day}.")

    if rep.review:
        lines.append(f"⚠️ Needs review ({len(rep.review)}):")
        for r in rep.review[:MAX_REVIEW_LINES]:
            why = ", ".join(
                REASON_TEXT.get(x, x) for x in (r["review_reasons"] or "").split(",") if x
            )
            amount = _format_money(Decimal(r["amount"])) if r["amount"] else DASH
            lines.append(
                f"- {r['provider'] or 'unread'} · ref {r['reference_number'] or DASH} · {amount} · {why}"
            )
        if len(rep.review) > MAX_REVIEW_LINES:
            lines.append(f"…and {len(rep.review) - MAX_REVIEW_LINES} more (see the CSV).")
    return "\n".join(lines)


def render_report_csv(rep: DailyReport) -> bytes:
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
                recipient,
                status,
                r["submitter_name"] or r["user_id"],
                r["received_at"],
                r["review_reasons"],
            ])
    return out.getvalue().encode("utf-8-sig")


def serialize_report(rep: DailyReport, is_today: bool = False) -> dict[str, Any]:
    return {
        "day": rep.day,
        "total": f"{rep.total:.2f}",
        "count": rep.count,
        "per_provider": [
            {"provider": prov, "count": n}
            for prov, n in sorted(rep.per_provider.items(), key=lambda kv: (-kv[1], kv[0]))
        ],
        "review_count": len(rep.review),
        "review_items": [
            {
                "id": r["id"],
                "provider": r["provider"] or "unread",
                "reference_number": r["reference_number"],
                "amount": r["amount"],
                "printed_date": r["printed_date"],
                "review_reasons": [x for x in (r["review_reasons"] or "").split(",") if x],
                "review_reasons_text": [
                    REASON_TEXT.get(x, x) for x in (r["review_reasons"] or "").split(",") if x
                ],
            }
            for r in rep.review
        ],
        "message": render_report_message(rep, is_today=is_today),
    }
