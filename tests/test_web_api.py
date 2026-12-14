"""Tests for the Flask web API and daily report export."""
from __future__ import annotations

from decimal import Decimal
import pytest

from bot import storage
from bot.domain import Parsed
from web.app import create_app


@pytest.fixture
def client(tmp_path):
    db_file = str(tmp_path / "test.db")
    conn = storage.connect(db_file)

    def add_receipt(update_id: int, parsed: Parsed | None = None, *, chat_id: int = -100, received_at: str | None = None):
        rid = storage.insert_receipt(
            conn,
            update_id=update_id,
            chat_id=chat_id,
            user_id=42,
            message_id=update_id,
            img={"file_unique_id": f"u{update_id}", "file_id": f"f{update_id}", "source": "photo"},
            submitter_name="Alice",
        )
        if received_at:
            conn.execute("UPDATE receipts SET received_at = ? WHERE id = ?", (received_at, rid))
            conn.commit()
        if parsed is not None:
            storage.record_result(conn, rid, chat_id, parsed)
        return rid

    # 1: Clean GCash, 1000.00, 2026-12-07 09:00
    add_receipt(
        1,
        Parsed(
            provider="GCash",
            amount=Decimal("1000.00"),
            printed_date="2026-12-07",
            printed_time="09:00",
            reference_number="REF-1000",
            sender_name="Juan",
            recipient_name="Maria",
        ),
    )
    # 2: Clean BPI, 50.00, 2026-12-07 09:00 (same time as #1 to test multi-column sort!)
    add_receipt(
        2,
        Parsed(
            provider="BPI",
            amount=Decimal("50.00"),
            printed_date="2026-12-07",
            printed_time="09:00",
            reference_number="REF-0050",
            sender_name="Pedro",
            recipient_name="Ana",
        ),
    )
    # 3: Clean GCash, 250.00, 2026-12-07 15:30
    add_receipt(
        3,
        Parsed(
            provider="GCash",
            amount=Decimal("250.00"),
            printed_date="2026-12-07",
            printed_time="15:30",
            reference_number="REF-0250",
            sender_name="Liza",
            recipient_name="Maria",
        ),
    )
    # 4: Needs review (missing date), received on 2026-12-07 Asia/Manila
    add_receipt(
        4,
        Parsed(
            provider="Maya",
            amount=Decimal("150.00"),
            printed_date=None,
            printed_time=None,
            reference_number="REF-NODATE",
            sender_name="Nika",
            recipient_name="Store",
        ),
        received_at="2026-12-07T04:00:00+00:00",
    )
    # 5: Clean BDO on another date
    add_receipt(
        5,
        Parsed(
            provider="BDO",
            amount=Decimal("500.00"),
            printed_date="2026-12-06",
            printed_time="18:00",
            reference_number="REF-0500",
            sender_name="Carlo",
            recipient_name="Shop",
        ),
    )
    # 6: Pending / unprocessed row
    add_receipt(6, None)

    conn.close()

    app = create_app(db_path=db_file, tz_name="Asia/Manila")
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def test_index_renders(client):
    res = client.get("/")
    assert res.status_code == 200
    assert b"TransacOCR" in res.data
    assert b"cds--data-table" in res.data

    css = client.get("/static/carbon.css")
    assert css.status_code == 200
    assert b"[hidden]" in css.data
    assert b"display: none !important;" in css.data


def test_filters_by_date_provider_and_review(client):
    # Filter by date
    res = client.get("/api/transactions?date=2026-12-07")
    assert res.status_code == 200
    data = res.get_json()
    assert data["total"] == 3
    assert all(r["printed_date"] == "2026-12-07" for r in data["items"])

    # Filter by provider
    res = client.get("/api/transactions?provider=GCash")
    data = res.get_json()
    assert data["total"] == 2
    assert all(r["provider"] == "GCash" for r in data["items"])

    # Filter by needs_review
    res = client.get("/api/transactions?review=needs_review")
    data = res.get_json()
    assert data["total"] == 1
    assert data["items"][0]["reference_number"] == "REF-NODATE"

    # Filter by clean
    res = client.get("/api/transactions?review=clean")
    data = res.get_json()
    assert data["total"] == 4
    assert all(r["outcome"] == "clean" for r in data["items"])

    # Combined filters
    res = client.get("/api/transactions?date=2026-12-07&provider=GCash&review=clean")
    data = res.get_json()
    assert data["total"] == 2


def test_sorting_price_time_combined_and_none(client):
    # Price low to high (numeric: 50 < 150 < 250 < 500 < 1000, NULL last)
    res = client.get("/api/transactions?sort=price:asc")
    amounts = [r["amount"] for r in res.get_json()["items"]]
    assert amounts == ["50.00", "150.00", "250.00", "500.00", "1000.00", None]

    # Price high to low (NULL still last)
    res = client.get("/api/transactions?sort=price:desc")
    amounts = [r["amount"] for r in res.get_json()["items"]]
    assert amounts == ["1000.00", "500.00", "250.00", "150.00", "50.00", None]

    # Combined: Time earliest->latest, then Price low->high (tie-breaks 2026-12-07 09:00: 50 before 1000)
    res = client.get("/api/transactions?date=2026-12-07&sort=time:asc,price:asc")
    refs = [r["reference_number"] for r in res.get_json()["items"]]
    assert refs == ["REF-0050", "REF-1000", "REF-0250"]

    # Combined: Time earliest->latest, then Price high->low (tie-breaks 2026-12-07 09:00: 1000 before 50)
    res = client.get("/api/transactions?date=2026-12-07&sort=time:asc,price:desc")
    refs = [r["reference_number"] for r in res.get_json()["items"]]
    assert refs == ["REF-1000", "REF-0050", "REF-0250"]

    # Invalid sort returns 400
    assert client.get("/api/transactions?sort=invalid:asc").status_code == 400


def test_update_transaction_and_conflict(client):
    # Find the needs_review row (#4)
    rows = client.get("/api/transactions?review=needs_review").get_json()["items"]
    rid = rows[0]["id"]

    # Fix missing date -> auto-recomputes to clean
    res = client.put(
        f"/api/transactions/{rid}",
        json={
            "printed_date": "2026-12-07",
            "printed_time": "11:15",
            "amount": "150.50",
            "provider": "Maya",
            "reference_number": "REF-FIXED",
            "sender_name": "Nika H.",
            "recipient_name": "Main Store",
            "outcome": "auto",
        },
    )
    assert res.status_code == 200
    updated = res.get_json()
    assert updated["outcome"] == "clean"
    assert updated["printed_date"] == "2026-12-07"
    assert updated["amount"] == "150.50"
    assert updated["sender_name"] == "Nika H."

    # Attempting to collide with existing GCash REF-1000 on 2026-12-07 returns 409
    res = client.put(
        f"/api/transactions/{rid}",
        json={
            "printed_date": "2026-12-07",
            "provider": "GCash",
            "reference_number": "REF-1000",
            "outcome": "clean",
        },
    )
    assert res.status_code == 409

    # Invalid time returns 400
    res = client.put(f"/api/transactions/{rid}", json={"printed_time": "99:99"})
    assert res.status_code == 400


def test_daily_report_json_and_csv(client):
    res = client.get("/api/report?date=2026-12-07")
    assert res.status_code == 200
    rep = res.get_json()
    assert rep["day"] == "2026-12-07"
    assert rep["count"] == 3
    assert rep["total"] == "1300.00"
    assert rep["review_count"] == 1
    assert "End-of-day report" in rep["message"]
    assert "1,300.00 pesos" in rep["message"]

    csv_res = client.get("/api/report/csv?date=2026-12-07")
    assert csv_res.status_code == 200
    assert 'transactions-2026-12-07.csv' in csv_res.headers["Content-Disposition"]
    assert csv_res.data.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM
    text = csv_res.data.decode("utf-8-sig")
    assert "reference_number,provider,amount,date,time,recipient,status" in text
    assert "REF-1000,GCash,1000.00" in text
    assert "REF-NODATE,Maya,150.00" in text
