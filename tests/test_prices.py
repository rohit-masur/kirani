"""Price comparison, step 6a: "where is X cheapest?" from saved receipts (design §6, §9; ADR 0026)."""

from datetime import date
from decimal import Decimal

import psycopg
import pytest
from test_receipt_save import draft, line, proposed

from kirani_server import messages
from kirani_server.parsing import ParsedMessage, Question
from kirani_server.prices import answer_cheapest, unit_price
from kirani_server.receipt_save import save_receipt
from kirani_server.users import add_user

TODAY = date(2026, 12, 8)


@pytest.fixture
def me(db: psycopg.Connection) -> int:
    return add_user(db, telegram_id=111, name="User 1")


def bought(db: psycopg.Connection, me: int, store: str, day: str, *lines: dict) -> None:
    save_receipt(db, draft(db, me, {**proposed(*lines, store=store), "date": day}), me)


def atta(price: str, size: str | None, unit: str | None = "lb", discount: str = "0") -> dict:
    return line("ATTA", "atta", price, discount=discount, pack_size=size, pack_unit=unit)


def ask(db: psycopg.Connection, item: str) -> str:
    return answer_cheapest(db, item, TODAY)


# --- the maths


@pytest.mark.parametrize(
    ("price", "discount", "quantity", "size", "unit", "expected"),
    [
        ("11.99", "0", "1", "20", "lb", ("weight", "0.5995")),
        ("13.00", "0", "1", "10", "kg", ("weight", "0.5897")),  # 10 kg = 22.05 lb
        ("5.00", "1.00", "1", "32", "oz", ("weight", "2.0000")),  # the discount counts; 32 oz = 2 lb
        ("7.99", "0", "2", "12", "each", ("count", "0.3329")),  # 2 packs of 12
        ("4.00", "0", "1", "3.78", "L", ("volume", "0.0313")),  # 3.78 L = 127.8 fl oz
        ("2.50", "0", "1", "500", "ml", ("volume", "0.1479")),
    ],
)
def test_unit_price(price: str, discount: str, quantity: str, size: str, unit: str, expected: tuple) -> None:
    kind, per = unit_price(Decimal(price), Decimal(discount), Decimal(quantity), Decimal(size), unit)

    assert (kind, per.quantize(Decimal("0.0001"))) == (expected[0], Decimal(expected[1]))


# --- the answer


def test_cheapest_first_with_each_stores_latest_price(db: psycopg.Connection, me: int) -> None:
    bought(db, me, "Costco", "2026-11-01", atta("9.99", "25"))  # older and cheaper: not used
    bought(db, me, "Costco", "2026-12-05", atta("17.49", "25"))
    bought(db, me, "Apni Mandi", "2026-11-29", atta("11.99", "20"))

    assert ask(db, "atta") == (
        "Atta, cheapest first:\n• Apni Mandi: $0.60/lb (20 lb, 29 Nov)\n• Costco: $0.70/lb (25 lb, 5 Dec)"
    )


def test_lines_without_a_pack_size_are_counted(db: psycopg.Connection, me: int) -> None:
    bought(db, me, "Costco", "2026-12-05", atta("17.49", "25"))
    bought(db, me, "Safeway", "2026-12-02", atta("6.99", None, None))

    assert ask(db, "atta") == (
        "Atta, cheapest first:\n"
        "• Costco: $0.70/lb (25 lb, 5 Dec)\n"
        'Not compared: 1 line without a pack size. Tell me e.g. "Costco eggs are 24".'
    )


def test_weight_and_count_are_separate_lists(db: psycopg.Connection, me: int) -> None:
    bought(
        db, me, "Safeway", "2026-12-02", line("BANANAS", "bananas", "1.50", pack_size="2.54", pack_unit="lb")
    )
    bought(
        db, me, "Costco", "2026-12-05", line("BNNA 6CT", "bananas", "1.99", pack_size="6", pack_unit="each")
    )

    assert ask(db, "bananas") == (
        "Bananas, cheapest first:\n"
        "By weight:\n"
        "• Safeway: $0.59/lb (2.54 lb, 2 Dec)\n"
        "By count:\n"
        "• Costco: $0.33 each (6 count, 5 Dec)"
    )


def test_small_prices_are_shown_in_cents(db: psycopg.Connection, me: int) -> None:
    bought(db, me, "Costco", "2026-12-05", line("KS MILK", "milk", "4.00", pack_size="3.78", pack_unit="L"))

    assert ask(db, "milk") == "Milk, cheapest first:\n• Costco: 3.1¢/fl oz (3.78 L, 5 Dec)"


def test_several_packs_and_an_older_year(db: psycopg.Connection, me: int) -> None:
    two = {**atta("23.98", "20"), "quantity": "2"}
    bought(db, me, "Apni Mandi", "2025-12-20", two)

    assert ask(db, "atta") == "Atta, cheapest first:\n• Apni Mandi: $0.60/lb (2 × 20 lb, 20 Dec 2025)"


def test_an_item_we_dont_track(db: psycopg.Connection, me: int) -> None:
    assert ask(db, "saffron") == "I don't know about saffron yet."


def test_an_item_never_on_a_receipt(db: psycopg.Connection, me: int) -> None:
    db.execute("INSERT INTO items (name, state) VALUES ('atta', 'have')")

    assert ask(db, "atta") == "No prices for atta yet: they come from saved receipts."


def test_only_lines_without_a_pack_size(db: psycopg.Connection, me: int) -> None:
    bought(db, me, "Safeway", "2026-12-02", atta("6.99", None, None), atta("7.49", None, None))

    assert ask(db, "atta") == (
        'No prices to compare for atta yet: 2 lines have no pack size. Tell me e.g. "Costco eggs are 24".'
    )


def test_the_question_gets_the_answer(
    db: psycopg.Connection, me: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    bought(db, me, "Costco", "2026-12-05", atta("17.49", "25"))
    monkeypatch.setattr(
        messages,
        "parse_message",
        lambda text, items: ParsedMessage("question", [], Question("cheapest", "atta")),
    )

    got = messages.handle_message(db, me, "where is atta cheapest?")

    assert got["text"].startswith("Atta, cheapest first:\n• Costco: $0.70/lb")
