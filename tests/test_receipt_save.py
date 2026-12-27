from decimal import Decimal

import psycopg
import pytest

from kirani_server import messages, pantry
from kirani_server.receipt_save import save_receipt
from kirani_server.users import add_user


def line(
    raw_text: str,
    item: str | None,
    price: str = "5.00",
    *,
    skipped: bool = False,
    discount: str = "0",
    pack_size: str | None = None,
    pack_unit: str | None = None,
) -> dict:
    """One line as build_draft writes it: money and amounts as text."""
    return {
        "raw_text": raw_text,
        "quantity": "1",
        "pack_size": pack_size,
        "pack_unit": pack_unit,
        "line_price": price,
        "discount": discount,
        "item": item,
        "skipped": skipped,
        "new_item": False,
    }


def proposed(*lines: dict, store: str = "Costco", total: str = "21.73") -> dict:
    return {
        "store": store,
        "new_store": True,
        "date": "2026-11-29",
        "date_unclear": False,
        "subtotal": None,
        "tax": "0.50",
        "total": total,
        "adds_up": True,
        "duplicate": False,
        "lines": list(lines),
    }


EGGS = line("KS ORG EGGS 24CT", "eggs", "7.99", pack_size="24", pack_unit="each")
ROSES = line("FRESH ROSES", None, "9.99", skipped=True)
CHEDDAR = line("SW CHEDDAR", "cheddar", "5.00", discount="1.25")
UNKNOWN = line("KS ORG A2 PR", None, "6.49")


@pytest.fixture
def me(db: psycopg.Connection) -> int:
    return add_user(db, telegram_id=111, name="User 1")


def draft(db: psycopg.Connection, user_id: int, body: dict) -> int:
    draft_id, _ = pantry.insert_draft(db, user_id, "receipt", {"photo_paths": ["/r/1-5-1.jpg"]}, body)
    return draft_id


def test_save_records_the_receipt_and_its_lines(db: psycopg.Connection, me: int) -> None:
    draft_id = draft(db, me, proposed(EGGS, ROSES, CHEDDAR))

    save_receipt(db, draft_id, me)

    store, day, tax, total, paths, from_draft = db.execute(
        "SELECT s.name, r.purchased_on::text, r.tax, r.total, r.photo_paths, r.draft_id"
        " FROM receipts r JOIN stores s ON s.id = r.store_id"
    ).fetchone()
    assert (store, day, tax, total, paths, from_draft) == (
        "Costco",
        "2026-11-29",
        Decimal("0.50"),
        Decimal("21.73"),
        ["/r/1-5-1.jpg"],
        draft_id,
    )
    lines = db.execute(
        "SELECT l.line_no, l.raw_text, i.name, l.line_price, l.discount, l.pack_size, l.pack_unit, l.skipped"
        " FROM receipt_lines l LEFT JOIN items i ON i.id = l.item_id ORDER BY l.line_no"
    ).fetchall()
    assert lines == [
        (1, "KS ORG EGGS 24CT", "eggs", Decimal("7.99"), Decimal(0), Decimal(24), "each", False),
        (2, "FRESH ROSES", None, Decimal("9.99"), Decimal(0), None, None, True),
        (3, "SW CHEDDAR", "cheddar", Decimal("5.00"), Decimal("1.25"), None, None, False),
    ]
    assert db.execute("SELECT status FROM drafts WHERE id = %s", (draft_id,)).fetchone()[0] == "confirmed"


def test_save_sets_items_to_have_and_creates_new_ones(db: psycopg.Connection, me: int) -> None:
    db.execute("INSERT INTO items (name, state) VALUES ('eggs', 'out')")

    save_receipt(db, draft(db, me, proposed(EGGS, ROSES, CHEDDAR)), me)

    assert db.execute("SELECT name, state FROM items ORDER BY name").fetchall() == [
        ("cheddar", "have"),
        ("eggs", "have"),
    ]  # roses: skipped, so no item


def test_unknown_line_keeps_its_price_without_an_item(db: psycopg.Connection, me: int) -> None:
    save_receipt(db, draft(db, me, proposed(UNKNOWN)), me)

    assert db.execute("SELECT item_id, skipped, line_price FROM receipt_lines").fetchone() == (
        None,
        False,
        Decimal("6.49"),
    )
    assert db.execute("SELECT count(*) FROM store_aliases").fetchone()[0] == 0  # ADR 0023: teaches nothing


def test_same_item_on_two_lines_is_one_change(db: psycopg.Connection, me: int) -> None:
    save_receipt(db, draft(db, me, proposed(EGGS, line("KS EGGS 18CT", "eggs"))), me)

    logged = db.execute("SELECT count(*) FROM change_log WHERE table_name = 'items'").fetchone()[0]
    assert logged == 1
    assert db.execute("SELECT count(DISTINCT item_id) FROM receipt_lines").fetchone()[0] == 1


def test_known_store_is_reused_ignoring_capitals(db: psycopg.Connection, me: int) -> None:
    db.execute("INSERT INTO stores (name) VALUES ('COSTCO')")

    save_receipt(db, draft(db, me, proposed(EGGS)), me)

    assert db.execute("SELECT name FROM stores").fetchall() == [("COSTCO",)]


def test_saved_lines_teach_the_store_aliases(db: psycopg.Connection, me: int) -> None:
    save_receipt(db, draft(db, me, proposed(EGGS, ROSES, UNKNOWN)), me)

    aliases = db.execute(
        "SELECT a.raw_key, i.name, a.skipped, a.pack_size, a.times_confirmed"
        " FROM store_aliases a LEFT JOIN items i ON i.id = a.item_id ORDER BY a.raw_key"
    ).fetchall()
    assert aliases == [
        ("FRESH ROSES", None, True, None, 1),
        ("KS ORG EGGS 24CT", "eggs", False, Decimal(24), 1),
    ]


def test_saving_the_same_line_again_counts_a_confirmation(db: psycopg.Connection, me: int) -> None:
    save_receipt(db, draft(db, me, proposed(EGGS)), me)
    no_size = line("ks org  eggs 24ct", "eggs", "7.99")  # printed slightly differently, no size this time

    save_receipt(db, draft(db, me, proposed(no_size, total="7.99")), me)

    assert db.execute("SELECT raw_key, times_confirmed, pack_size FROM store_aliases").fetchall() == [
        ("KS ORG EGGS 24CT", 2, Decimal(24))
    ]  # the remembered size is kept


def test_a_different_answer_replaces_the_alias(db: psycopg.Connection, me: int) -> None:
    save_receipt(db, draft(db, me, proposed(line("GRK YGRT", "dahi"))), me)

    save_receipt(db, draft(db, me, proposed(line("GRK YGRT", "greek yogurt"))), me)

    assert db.execute(
        "SELECT i.name, a.times_confirmed FROM store_aliases a JOIN items i ON i.id = a.item_id"
    ).fetchall() == [("greek yogurt", 1)]


def test_the_save_is_logged_for_undo(db: psycopg.Connection, me: int) -> None:
    draft_id = draft(db, me, proposed(EGGS))

    save_receipt(db, draft_id, me)

    receipt_id = db.execute("SELECT id FROM receipts").fetchone()[0]
    assert db.execute(
        "SELECT action, row_id FROM change_log WHERE table_name = 'receipts' AND draft_id = %s", (draft_id,)
    ).fetchall() == [("create", receipt_id)]


def test_the_reply_lists_what_changed(db: psycopg.Connection, me: int) -> None:
    db.execute("INSERT INTO items (name, state) VALUES ('eggs', 'out')")

    got = save_receipt(db, draft(db, me, proposed(EGGS, ROSES, CHEDDAR, UNKNOWN)), me)

    assert got == (
        "Saved: Costco, 29 Nov 2026.\n"
        "In stock: eggs, cheddar (new item).\n"
        "Skipped: 1 line. Not recognized: 1 line (price kept)."
    )


def test_a_failed_save_saves_nothing(db: psycopg.Connection, me: int) -> None:
    bad = line("MILK", "milk", pack_size="1", pack_unit="gallon")  # the table refuses this unit
    draft_id = draft(db, me, proposed(EGGS, bad))

    with pytest.raises(psycopg.errors.CheckViolation):
        save_receipt(db, draft_id, me)

    for table in ("receipts", "receipt_lines", "stores", "items", "store_aliases", "change_log"):
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0, table
    assert db.execute("SELECT status FROM drafts WHERE id = %s", (draft_id,)).fetchone()[0] == "pending"


def test_saving_twice_is_refused(db: psycopg.Connection, me: int) -> None:
    draft_id = draft(db, me, proposed(EGGS))
    save_receipt(db, draft_id, me)

    with pytest.raises(pantry.DraftClosedError):
        save_receipt(db, draft_id, me)
    assert db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 1


def test_someone_elses_draft_is_not_found(db: psycopg.Connection, me: int) -> None:
    other = add_user(db, telegram_id=222, name="User 2")

    with pytest.raises(pantry.DraftNotFoundError):
        save_receipt(db, draft(db, me, proposed(EGGS)), other)


def test_save_button_routes_a_receipt_draft(db: psycopg.Connection, me: int) -> None:
    got = messages.save(db, draft(db, me, proposed(EGGS)), me)

    assert got["text"] == "Saved: Costco, 29 Nov 2026.\nIn stock: eggs (new item)."
    assert db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 1


def test_an_expired_receipt_draft_is_not_saved(db: psycopg.Connection, me: int) -> None:
    draft_id = draft(db, me, proposed(EGGS))
    db.execute("UPDATE drafts SET created_at = now() - interval '25 hours'")

    assert messages.save(db, draft_id, me) == messages.reply(messages.EXPIRED)
    assert db.execute("SELECT count(*) FROM receipts").fetchone()[0] == 0
