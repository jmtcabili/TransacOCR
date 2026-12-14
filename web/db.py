"""SQLite query and update helpers for the TransacOCR web GUI."""
from __future__ import annotations

import re
import sqlite3
from datetime import date as date_cls
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from bot.domain import OTHER, PROVIDERS, Parsed, needs_review
from bot.storage import connect, find_duplicate

TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")

VALID_OUTCOMES = ("clean", "needs_review", "duplicate")
VALID_SORT_FIELDS = ("price", "time")
VALID_SORT_DIRS = ("asc", "desc")


class ValidationError(ValueError):
    """Raised when incoming edit fields fail validation."""


class ConflictError(Exception):
    """Raised when an edit violates the unique transaction constraint."""


class NotFoundError(LookupError):
    """Raised when a receipt id does not exist."""


def open_db(db_path: str) -> sqlite3.Connection:
    return connect(db_path)


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    stored = d.get("stored_path")
    d["has_image"] = bool(stored and Path(stored).is_file())
    reasons_raw = d.get("review_reasons") or ""
    d["review_reasons_list"] = [r for r in reasons_raw.split(",") if r]
    return d


def parse_sort_spec(sort_param: str | None) -> list[tuple[str, str]]:
    """Parse `?sort=price:asc,time:desc` into an ordered, deduplicated list of (field, dir)."""
    if not sort_param:
        return []
    result: list[tuple[str, str]] = []
    seen: set[str] = set()
    for part in sort_param.split(","):
        part = part.strip().lower()
        if not part:
            continue
        if ":" not in part:
            raise ValidationError(f"Invalid sort token: {part!r}. Expected field:asc or field:desc.")
        field, direction = (x.strip() for x in part.split(":", 1))
        if field not in VALID_SORT_FIELDS:
            raise ValidationError(f"Unsupported sort field: {field!r}.")
        if direction not in VALID_SORT_DIRS:
            raise ValidationError(f"Unsupported sort direction: {direction!r}.")
        if field not in seen:
            seen.add(field)
            result.append((field, direction))
    return result


def _order_by_clause(sorts: list[tuple[str, str]]) -> str:
    if not sorts:
        return "ORDER BY id DESC"
    clauses: list[str] = []
    for field, direction in sorts:
        sql_dir = "ASC" if direction == "asc" else "DESC"
        if field == "price":
            clauses.append(f"(amount IS NULL OR amount = '') ASC, CAST(amount AS REAL) {sql_dir}")
        elif field == "time":
            clauses.append(
                f"(printed_date IS NULL OR printed_date = '') ASC, printed_date {sql_dir}, "
                f"(printed_time IS NULL OR printed_time = '') ASC, printed_time {sql_dir}"
            )
    clauses.append("id DESC")
    return "ORDER BY " + ", ".join(clauses)


def list_transactions(
    conn: sqlite3.Connection,
    *,
    date: str | None = None,
    provider: str | None = None,
    review: str | None = None,
    search: str | None = None,
    sort: list[tuple[str, str]] | None = None,
    chat_id: int | None = None,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    where: list[str] = []
    params: list[Any] = []

    if chat_id is not None:
        where.append("chat_id = ?")
        params.append(chat_id)

    if date:
        try:
            date_cls.fromisoformat(date)
        except ValueError as exc:
            raise ValidationError(f"Invalid date format: {date!r}. Expected YYYY-MM-DD.") from exc
        where.append("printed_date = ?")
        params.append(date)

    if provider:
        if provider == "__none__":
            where.append("(provider IS NULL OR provider = '')")
        else:
            where.append("provider = ?")
            params.append(provider)

    if review:
        if review == "needs_review":
            where.append("outcome = 'needs_review'")
        elif review == "clean":
            where.append("outcome = 'clean'")
        elif review == "not_needs_review":
            where.append("(outcome IS NULL OR outcome != 'needs_review')")
        elif review == "duplicate":
            where.append("outcome = 'duplicate'")
        elif review == "pending":
            where.append("outcome IS NULL")
        elif review != "all":
            raise ValidationError(f"Unsupported review filter: {review!r}.")

    if search:
        term = f"%{search.strip()}%"
        where.append(
            "(reference_number LIKE ? OR sender_name LIKE ? OR recipient_name LIKE ? "
            "OR recipient_account LIKE ? OR provider LIKE ? OR submitter_name LIKE ?)"
        )
        params.extend([term] * 6)

    where_sql = ("WHERE " + " AND ".join(where)) if where else ""
    order_sql = _order_by_clause(sort or [])

    page = max(1, page)
    page_size = max(1, min(200, page_size))
    offset = (page - 1) * page_size

    total = conn.execute(f"SELECT COUNT(*) FROM receipts {where_sql}", params).fetchone()[0]
    rows = conn.execute(
        f"SELECT * FROM receipts {where_sql} {order_sql} LIMIT ? OFFSET ?",
        [*params, page_size, offset],
    ).fetchall()

    # Metadata for filter dropdowns and summary strip
    db_providers = [
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT provider FROM receipts WHERE provider IS NOT NULL AND provider != '' ORDER BY provider"
        ).fetchall()
    ]
    providers = list(PROVIDERS)
    for p in db_providers:
        if p not in providers and p != OTHER:
            providers.append(p)
    providers.append(OTHER)

    chats = [r[0] for r in conn.execute("SELECT DISTINCT chat_id FROM receipts ORDER BY chat_id").fetchall()]

    counts_row = conn.execute(
        """SELECT
               COUNT(*) AS total,
               SUM(CASE WHEN outcome = 'clean' THEN 1 ELSE 0 END) AS clean,
               SUM(CASE WHEN outcome = 'needs_review' THEN 1 ELSE 0 END) AS needs_review,
               SUM(CASE WHEN outcome = 'duplicate' THEN 1 ELSE 0 END) AS duplicate,
               SUM(CASE WHEN outcome IS NULL THEN 1 ELSE 0 END) AS pending
           FROM receipts"""
    ).fetchone()

    return {
        "items": [_row_to_dict(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "providers": providers,
        "chats": chats,
        "counts": {
            "total": counts_row["total"] or 0,
            "clean": counts_row["clean"] or 0,
            "needs_review": counts_row["needs_review"] or 0,
            "duplicate": counts_row["duplicate"] or 0,
            "pending": counts_row["pending"] or 0,
        },
    }


def get_transaction(conn: sqlite3.Connection, receipt_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM receipts WHERE id = ?", (receipt_id,)).fetchone()
    if row is None:
        raise NotFoundError(f"Transaction {receipt_id} not found.")
    return _row_to_dict(row)


def _clean_text(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return s if s else None


def _clean_decimal(val: Any, field_name: str) -> Decimal | None:
    if val is None or str(val).strip() == "":
        return None
    raw = str(val).strip().replace(",", "")
    try:
        d = Decimal(raw)
    except InvalidOperation as exc:
        raise ValidationError(f"Invalid {field_name}: {val!r}.") from exc
    if not d.is_finite() or d < 0:
        raise ValidationError(f"{field_name.capitalize()} must be a non-negative number.")
    return d.quantize(Decimal("0.01"))


def _clean_date(val: Any) -> str | None:
    s = _clean_text(val)
    if s is None:
        return None
    try:
        date_cls.fromisoformat(s)
    except ValueError as exc:
        raise ValidationError(f"Invalid date: {s!r}. Expected YYYY-MM-DD.") from exc
    return s


def _clean_time(val: Any) -> str | None:
    s = _clean_text(val)
    if s is None:
        return None
    if not TIME_RE.match(s):
        raise ValidationError(f"Invalid time: {s!r}. Expected 24-hour HH:MM.")
    return s


def update_transaction(conn: sqlite3.Connection, receipt_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    existing = conn.execute("SELECT * FROM receipts WHERE id = ?", (receipt_id,)).fetchone()
    if existing is None:
        raise NotFoundError(f"Transaction {receipt_id} not found.")

    def pick(key: str, default: Any = None) -> Any:
        return payload[key] if key in payload else existing[key] if existing[key] is not None else default

    printed_date = _clean_date(pick("printed_date"))
    printed_time = _clean_time(pick("printed_time"))
    amount = _clean_decimal(pick("amount"), "amount")
    fee = _clean_decimal(pick("fee"), "fee")
    total = _clean_decimal(pick("total"), "total")
    provider = _clean_text(pick("provider", OTHER)) or OTHER
    currency = (_clean_text(pick("currency", "PHP")) or "PHP").upper()
    txn_status = (_clean_text(pick("txn_status", "successful")) or "successful").lower()
    transaction_type = _clean_text(pick("transaction_type"))
    reference_number = _clean_text(pick("reference_number"))
    sender_name = _clean_text(pick("sender_name"))
    recipient_name = _clean_text(pick("recipient_name"))
    recipient_account = _clean_text(pick("recipient_account"))

    parsed = Parsed(
        provider=provider,
        txn_status=txn_status,
        transaction_type=transaction_type,
        amount=amount,
        fee=fee,
        total=total,
        currency=currency,
        printed_date=printed_date,
        printed_time=printed_time,
        reference_number=reference_number,
        sender_name=sender_name,
        recipient_name=recipient_name,
        recipient_account=recipient_account,
    )

    computed_reasons = needs_review(parsed)
    dup_id = find_duplicate(conn, existing["chat_id"], parsed, exclude_id=receipt_id)

    requested_outcome = payload.get("outcome")
    if requested_outcome in (None, "", "auto"):
        outcome = "duplicate" if dup_id else ("needs_review" if computed_reasons else "clean")
        reasons = computed_reasons
        duplicate_of = dup_id
    elif requested_outcome in VALID_OUTCOMES:
        outcome = requested_outcome
        if outcome == "clean":
            reasons = []
            duplicate_of = None
        elif outcome == "needs_review":
            reasons = computed_reasons or ["manual_review"]
            duplicate_of = None
        else:  # duplicate
            reasons = computed_reasons
            duplicate_of = dup_id or existing["duplicate_of"]
    else:
        raise ValidationError(f"Unsupported outcome: {requested_outcome!r}.")

    try:
        conn.execute(
            """UPDATE receipts
               SET status = 'done',
                   outcome = ?,
                   review_reasons = ?,
                   duplicate_of = ?,
                   provider = ?,
                   txn_status = ?,
                   transaction_type = ?,
                   amount = ?,
                   fee = ?,
                   total = ?,
                   currency = ?,
                   printed_date = ?,
                   printed_time = ?,
                   reference_number = ?,
                   sender_name = ?,
                   recipient_name = ?,
                   recipient_account = ?
               WHERE id = ?""",
            (
                outcome,
                ",".join(reasons),
                duplicate_of,
                provider,
                txn_status,
                transaction_type,
                None if amount is None else str(amount),
                None if fee is None else str(fee),
                None if total is None else str(total),
                currency,
                printed_date,
                printed_time,
                reference_number,
                sender_name,
                recipient_name,
                recipient_account,
                receipt_id,
            ),
        )
        conn.commit()
    except sqlite3.IntegrityError as exc:
        conn.rollback()
        raise ConflictError(
            "A transaction with the same provider, reference number, and date already exists in this group."
        ) from exc

    return get_transaction(conn, receipt_id)
