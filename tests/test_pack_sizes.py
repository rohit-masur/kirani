"""Setting a pack size by text, step 6b-1: "Costco eggs are 24" (design §9; ADR 0027)."""

import json
from decimal import Decimal

import psycopg
import pytest
from test_receipt_save import draft, line, proposed

from kirani_server import messages
from kirani_server.pack_sizes import set_pack_size
from kirani_server.parsing import BadReplyError, PackSize, ParsedMessage, check_reply
from kirani_server.prices import answer_cheapest
from kirani_server.receipt_save import save_receipt
from kirani_server.users import add_user


def pack_reply(pack: dict | None) -> str:
    return json.dumps({"intent": "pack", "changes": [], "question": None, "pack": pack})


# --- the model's reply, checked


def test_a_pack_size_message_is_read() -> None:
    parsed = check_reply(pack_reply({"store": " Costco ", "item": "Eggs", "size": 24, "unit": "ct"}))

    assert parsed == ParsedMessage("pack", [], None, PackSize("Costco", "eggs", Decimal(24), "each"))


def test_no_store_named() -> None:
    parsed = check_reply(pack_reply({"store": None, "item": "atta", "size": 20, "unit": "lb"}))

    assert parsed.pack == PackSize(None, "atta", Decimal(20), "lb")


@pytest.mark.parametrize(
    "pack",
    [
        None,
        {"store": "Costco", "item": "eggs", "size": 0, "unit": "each"},
        {"store": "Costco", "item": "eggs", "size": -2, "unit": "each"},
        {"store": "Costco", "item": "eggs", "size": "lots", "unit": "each"},
        {"store": "Costco", "item": "eggs", "size": 24, "unit": "gallon"},
        {"store": "Costco", "item": "low", "size": 24, "unit": "each"},
    ],
)
def test_a_bad_pack_is_rejected(pack: dict | None) -> None:
    with pytest.raises(BadReplyError):
        check_reply(pack_reply(pack))


# --- saving it


@pytest.fixture
def me(db: psycopg.Connection) -> int:
    return add_user(db, telegram_id=111, name="User 1")


def bought(db: psycopg.Connection, me: int, store: str, *lines: dict) -> None:
    save_receipt(db, draft(db, me, proposed(*lines, store=store)), me)


EGGS = line("EGGS", "eggs", "7.99")
EGGS_18 = line("KS EGGS 18CT", "eggs", "5.99", pack_size="18", pack_unit="each")


def sizes(db: psycopg.Connection, table: str) -> list[tuple]:
    """(store, printed text, size, unit) for every saved line, or every alias, in order."""
    if table == "receipt_lines":
        query = (
            "SELECT s.name, l.raw_text, l.pack_size, l.pack_unit FROM receipt_lines l"
            " JOIN receipts r ON r.id = l.receipt_id JOIN stores s ON s.id = r.store_id"
        )
    else:
        query = (
            "SELECT s.name, a.raw_key, a.pack_size, a.pack_unit FROM store_aliases a"
            " JOIN stores s ON s.id = a.store_id"
        )
    return db.execute(query + " ORDER BY 1, 2").fetchall()


def eggs(store: str | None, size: str = "24") -> PackSize:
    return PackSize(store, "eggs", Decimal(size), "each")


def test_fills_only_that_stores_lines_without_a_size(db: psycopg.Connection, me: int) -> None:
    bought(db, me, "Costco", EGGS, EGGS_18)
    bought(db, me, "Costco", EGGS)
    bought(db, me, "Safeway", EGGS)

    draft_id, text = set_pack_size(db, me, "costco eggs are 24", eggs("costco"))

    assert text == "Costco eggs: 24 each.\nFilled in 2 past lines, and remembered for the next receipt."
    assert draft_id is not None
    assert sizes(db, "receipt_lines") == [
        ("Costco", "EGGS", Decimal(24), "each"),
        ("Costco", "EGGS", Decimal(24), "each"),
        ("Costco", "KS EGGS 18CT", Decimal(18), "each"),  # printed: never overwritten
        ("Safeway", "EGGS", None, None),
    ]  # another store: untouched
    assert sizes(db, "store_aliases") == [
        ("Costco", "EGGS", Decimal(24), "each"),
        ("Costco", "KS EGGS 18CT", Decimal(18), "each"),
        ("Safeway", "EGGS", None, None),
    ]


def test_it_is_logged_as_a_saved_change(db: psycopg.Connection, me: int) -> None:
    bought(db, me, "Costco", EGGS)

    draft_id, _ = set_pack_size(db, me, "costco eggs are 24", eggs("Costco"))

    assert db.execute("SELECT kind, status FROM drafts WHERE id = %s", (draft_id,)).fetchone() == (
        "text",
        "confirmed",
    )
    logged = db.execute(
        "SELECT action, table_name, before, after FROM change_log WHERE draft_id = %s ORDER BY id",
        (draft_id,),
    ).fetchall()
    assert [(a, t) for a, t, _, _ in logged] == [("update", "store_aliases"), ("update", "receipt_lines")]
    assert logged[1][2:] == ({"pack_size": None, "pack_unit": None}, {"pack_size": "24", "pack_unit": "each"})


def test_no_store_named_and_only_one_has_lines_without_a_size(db: psycopg.Connection, me: int) -> None:
    bought(db, me, "Costco", EGGS)
    bought(db, me, "Safeway", EGGS_18)

    _, text = set_pack_size(db, me, "eggs are 24", eggs(None))

    assert text.startswith("Costco eggs: 24 each.")


def test_no_store_named_and_two_have_lines_without_a_size(db: psycopg.Connection, me: int) -> None:
    bought(db, me, "Costco", EGGS)
    bought(db, me, "Safeway", EGGS)

    assert set_pack_size(db, me, "eggs are 24", eggs(None)) == (
        None,
        'Which store? e.g. "Costco eggs are 24".',
    )
    assert db.execute("SELECT count(*) FROM receipt_lines WHERE pack_size IS NOT NULL").fetchone() == (0,)


def test_nothing_to_fill_in(db: psycopg.Connection, me: int) -> None:
    bought(db, me, "Costco", EGGS_18)

    assert set_pack_size(db, me, "costco eggs are 24", eggs("Costco")) == (
        None,
        "Nothing to fill in: every eggs line from Costco already has a size.",
    )
    assert set_pack_size(db, me, "eggs are 24", eggs(None)) == (
        None,
        "Nothing to fill in: every eggs line already has a size.",
    )


def test_an_item_or_store_we_dont_know(db: psycopg.Connection, me: int) -> None:
    bought(db, me, "Costco", EGGS)

    assert set_pack_size(db, me, "x", PackSize("Costco", "saffron", Decimal(1), "g")) == (
        None,
        "I don't know about saffron yet.",
    )
    assert set_pack_size(db, me, "x", eggs("Trader Joe's")) == (
        None,
        "I don't know a store called Trader Joe's yet: stores are added when you save one of their receipts.",
    )


def test_the_message_gets_the_reply_with_undo(
    db: psycopg.Connection, me: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    bought(db, me, "Costco", EGGS)
    monkeypatch.setattr(
        messages, "parse_message", lambda text, items: ParsedMessage("pack", [], None, eggs("Costco"))
    )

    got = messages.handle_message(db, me, "costco eggs are 24")

    draft_id = db.execute("SELECT max(id) FROM drafts").fetchone()[0]
    assert got == messages.reply(
        "Costco eggs: 24 each.\nFilled in 1 past line, and remembered for the next receipt.",
        [{"label": "Undo", "action": f"/drafts/{draft_id}/undo"}],
    )


def test_the_price_answer_says_how_to_add_a_size(db: psycopg.Connection, me: int) -> None:
    bought(db, me, "Costco", EGGS)

    assert answer_cheapest(db, "eggs").endswith('1 line has no pack size. Tell me e.g. "Costco eggs are 24".')


# --- 6b-2: Undo puts the sizes back (ADR 0027)


def filled(db: psycopg.Connection) -> list[tuple]:
    return [
        (raw, size, unit)
        for store, raw, size, unit in sizes(db, "receipt_lines") + sizes(db, "store_aliases")
        if store == "Costco"
    ]


def test_undo_takes_the_sizes_out_again(db: psycopg.Connection, me: int) -> None:
    bought(db, me, "Costco", EGGS, EGGS_18)
    draft_id, _ = set_pack_size(db, me, "costco eggs are 24", eggs("Costco"))

    got = messages.undo_button(db, draft_id, me)

    assert got == messages.reply("Undone:\n• Eggs at Costco: pack size removed")  # one line, not one per row
    assert filled(db) == [
        ("EGGS", None, None),
        ("KS EGGS 18CT", Decimal(18), "each"),
        ("EGGS", None, None),
        ("KS EGGS 18CT", Decimal(18), "each"),
    ]


def test_undo_again_puts_them_back(db: psycopg.Connection, me: int) -> None:
    bought(db, me, "Costco", EGGS)
    set_pack_size(db, me, "costco eggs are 24", eggs("Costco"))
    messages.undo_command(db, me)

    got = messages.undo_command(db, me)

    assert got == messages.reply("Undone:\n• Eggs at Costco: pack size back to 24 each")
    assert filled(db) == [("EGGS", Decimal(24), "each"), ("EGGS", Decimal(24), "each")]


def test_a_size_changed_since_is_left(db: psycopg.Connection, me: int) -> None:
    bought(db, me, "Costco", EGGS)
    set_pack_size(db, me, "costco eggs are 24", eggs("Costco"))
    db.execute("UPDATE receipt_lines SET pack_size = 12")  # someone changed it since

    got = messages.undo_command(db, me)

    assert got["text"] == (
        "Undone:\n• Eggs at Costco: pack size removed\n\n• Eggs at Costco: left as is (changed since)"
    )
    assert filled(db) == [("EGGS", Decimal(12), "each"), ("EGGS", None, None)]


def test_a_line_whose_receipt_is_gone(db: psycopg.Connection, me: int) -> None:
    bought(db, me, "Costco", EGGS)
    set_pack_size(db, me, "costco eggs are 24", eggs("Costco"))
    db.execute("DELETE FROM receipts")  # the line went with its receipt

    got = messages.undo_command(db, me)

    assert got["text"] == (
        "Undone:\n• Eggs at Costco: pack size removed\n\n• Eggs at Costco: left as is (removed since)"
    )
