"""Undo of a saved receipt (slice 5c-3; ADR 0020, 0021, 0024)."""

import psycopg
import pytest
from test_receipt_save import CHEDDAR, EGGS, ROSES, draft, line, proposed

from kirani_server import messages
from kirani_server.pantry import Change, save_now
from kirani_server.receipt_save import save_receipt
from kirani_server.users import add_user

BLUEBERRIES = line("ORG BLUEBERRIES", "blueberries", "4.99")


@pytest.fixture
def me(db: psycopg.Connection) -> int:
    return add_user(db, telegram_id=111, name="User 1")


@pytest.fixture
def other(db: psycopg.Connection) -> int:
    return add_user(db, telegram_id=222, name="User 2")


def save(db: psycopg.Connection, user_id: int, *lines: dict) -> int:
    draft_id = draft(db, user_id, proposed(*lines))
    save_receipt(db, draft_id, user_id)
    return draft_id


def count(db: psycopg.Connection, table: str) -> int:
    return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def items(db: psycopg.Connection) -> list[tuple[str, str]]:
    return db.execute("SELECT name, state FROM items ORDER BY name").fetchall()


def snapshot(db: psycopg.Connection) -> tuple:
    """Every column of every receipt and line, ids included."""
    receipts = db.execute("SELECT to_jsonb(r) FROM receipts r ORDER BY id").fetchall()
    lines = db.execute("SELECT to_jsonb(l) FROM receipt_lines l ORDER BY id").fetchall()
    return receipts, lines


def test_the_saved_reply_has_an_undo_button(db: psycopg.Connection, me: int) -> None:
    draft_id = draft(db, me, proposed(EGGS))

    got = messages.save(db, draft_id, me)

    assert got["buttons"] == [{"label": "Undo", "action": f"/drafts/{draft_id}/undo"}]


def test_undo_removes_the_receipt_and_puts_items_back(db: psycopg.Connection, me: int) -> None:
    db.execute("INSERT INTO items (name, state) VALUES ('eggs', 'out')")
    save(db, me, EGGS, ROSES, CHEDDAR)

    got = messages.undo_command(db, me)

    assert got == messages.reply(
        "Undone:\n"
        "• Costco receipt, 29 Nov 2026: removed from the purchase log\n"
        "• Eggs: back to finished\n"
        "• Cheddar: removed from the pantry"
    )
    assert (count(db, "receipts"), count(db, "receipt_lines")) == (0, 0)
    assert items(db) == [("eggs", "out")]
    assert count(db, "stores") == 1  # the store stays
    # Aliases stay (ADR 0020), except for an item the undo removed.
    assert db.execute("SELECT raw_key FROM store_aliases ORDER BY raw_key").fetchall() == [
        ("FRESH ROSES",),
        ("KS ORG EGGS 24CT",),
    ]


def test_undo_button_on_a_receipt_and_tapping_it_twice(db: psycopg.Connection, me: int) -> None:
    draft_id = save(db, me, EGGS)

    messages.undo_button(db, draft_id, me)

    assert count(db, "receipts") == 0
    assert messages.undo_button(db, draft_id, me) == messages.reply(messages.ALREADY_UNDONE)


def test_a_receipt_that_changed_no_item_is_still_removed(db: psycopg.Connection, me: int) -> None:
    db.execute("INSERT INTO items (name, state) VALUES ('eggs', 'have')")
    save(db, me, EGGS)

    got = messages.undo_command(db, me)

    assert got == messages.reply("Undone:\n• Costco receipt, 29 Nov 2026: removed from the purchase log")
    assert count(db, "receipts") == 0


def test_an_item_changed_since_is_left_and_the_receipt_still_goes(
    db: psycopg.Connection, me: int, other: int
) -> None:
    save(db, me, EGGS, CHEDDAR)
    save_now(db, other, "out of eggs", [Change("eggs", "out")])

    got = messages.undo_command(db, me)

    assert got["text"] == (
        "Undone:\n"
        "• Costco receipt, 29 Nov 2026: removed from the purchase log\n"
        "• Cheddar: removed from the pantry\n\n"
        "• Eggs: left as is (changed since, now finished)"
    )
    assert count(db, "receipts") == 0
    assert items(db) == [("eggs", "out")]


def test_an_item_on_another_receipt_is_left(db: psycopg.Connection, me: int, other: int) -> None:
    """Finding 5 (ADR 0024): removing it would break the other receipt's line."""
    save(db, me, BLUEBERRIES, CHEDDAR)
    save(db, other, BLUEBERRIES)  # already in stock: the other receipt changes no item

    got = messages.undo_command(db, me)

    assert got["text"] == (
        "Undone:\n"
        "• Costco receipt, 29 Nov 2026: removed from the purchase log\n"
        "• Cheddar: removed from the pantry\n\n"
        "• Blueberries: left as is (on another receipt)"
    )
    assert items(db) == [("blueberries", "have")]
    assert count(db, "receipts") == 1  # the other person's receipt is untouched
    assert db.execute("SELECT i.name FROM receipt_lines l JOIN items i ON i.id = l.item_id").fetchall() == [
        ("blueberries",)
    ]


def test_a_text_undo_leaves_an_item_that_is_on_a_receipt(db: psycopg.Connection, me: int, other: int) -> None:
    """Finding 5 for text saves: poha added by text, then bought on someone's receipt."""
    save_now(db, me, "bought poha", [Change("poha", "have")])
    save(db, other, line("POHA 2LB", "poha"))

    got = messages.undo_command(db, me)

    assert got == messages.reply("Your last change can't be undone: everything in it was changed since.")
    assert items(db) == [("poha", "have")]


def test_undo_again_brings_the_receipt_back_exactly(db: psycopg.Connection, me: int) -> None:
    db.execute("INSERT INTO items (name, state) VALUES ('eggs', 'out')")
    save(db, me, EGGS, ROSES, CHEDDAR)
    saved, saved_items = snapshot(db), db.execute("SELECT id, name, state FROM items ORDER BY id").fetchall()
    messages.undo_command(db, me)

    got = messages.undo_command(db, me)

    assert got == messages.reply(
        "Undone:\n"
        "• Costco receipt, 29 Nov 2026: back in the purchase log\n"
        "• Eggs: back to in stock\n"
        "• Cheddar: back in the pantry, in stock"
    )
    assert snapshot(db) == saved
    assert db.execute("SELECT id, name, state FROM items ORDER BY id").fetchall() == saved_items


def test_a_third_undo_removes_it_again(db: psycopg.Connection, me: int) -> None:
    save(db, me, EGGS, CHEDDAR)
    for _ in range(3):
        messages.undo_command(db, me)

    assert (count(db, "receipts"), count(db, "receipt_lines"), count(db, "items")) == (0, 0, 0)


def test_restored_lines_point_to_the_item_that_has_the_name_now(
    db: psycopg.Connection, me: int, other: int
) -> None:
    """My call: cheddar was re-added by someone else in between, so it can't come back with its old id."""
    save(db, me, CHEDDAR)
    messages.undo_command(db, me)
    save_now(db, other, "bought cheddar", [Change("cheddar", "have")])
    cheddar_now = db.execute("SELECT id FROM items WHERE name = 'cheddar'").fetchone()[0]

    got = messages.undo_command(db, me)

    assert got["text"] == (
        "Undone:\n"
        "• Costco receipt, 29 Nov 2026: back in the purchase log\n\n"
        "• Cheddar: left as is (added again since)"
    )
    assert db.execute("SELECT item_id FROM receipt_lines").fetchall() == [(cheddar_now,)]
