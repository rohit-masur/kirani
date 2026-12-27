import json
from collections.abc import Callable
from datetime import date
from decimal import Decimal

import pytest

from kirani_server.parsing import BadReplyError, CouldNotParseError
from kirani_server.receipts import ReceiptLine, check_receipt, read_receipt

SENT = date(2026, 12, 3)  # the day the photos were sent


def line(raw_text: str = "KS ORG EGGS 24CT", price: float = 7.99, **extra: object) -> dict:
    return {
        "raw_text": raw_text,
        "quantity": 1,
        "pack_size": None,
        "pack_unit": None,
        "line_price": price,
        "discount": 0,
    } | extra


def receipt(**extra: object) -> dict:
    # 7.99 + 6.59 = 14.58, plus 0.50 tax = 15.08
    return {
        "store": "Costco",
        "date": "2026-11-29",
        "subtotal": 14.58,
        "tax": 0.50,
        "total": 15.08,
        "lines": [line(pack_size=24, pack_unit="each"), line("AMUL MILK", 6.59)],
    } | extra


def check(data: dict) -> object:
    return check_receipt(json.dumps(data), SENT)


def test_good_receipt_passes() -> None:
    got = check(receipt())

    assert (got.store, got.date, got.date_unclear) == ("Costco", date(2026, 11, 29), False)
    assert (got.tax, got.total, got.adds_up) == (Decimal("0.50"), Decimal("15.08"), True)
    assert got.lines[0] == ReceiptLine(
        "KS ORG EGGS 24CT", Decimal(1), Decimal(24), "each", Decimal("7.99"), Decimal(0)
    )


def test_discounts_count_when_adding_up() -> None:
    # Safeway: a $5.00 line with $1.25 Member Savings, no tax, total $3.75
    got = check(receipt(tax=None, subtotal=None, total=3.75, lines=[line("SW CHEDDAR", 5.00, discount=1.25)]))

    assert got.adds_up is True
    assert got.tax is None


def test_total_that_doesnt_add_up_is_a_warning_not_an_error() -> None:
    assert check(receipt(total=20.00)).adds_up is False


@pytest.mark.parametrize(
    "data",
    [
        receipt(lines=[line(price=-1)]),  # negative price
        receipt(lines=[line(discount=-0.5)]),  # negative discount
        receipt(lines=[line(quantity=0)]),  # nothing bought
        receipt(lines=[line(quantity=0.0004)]),  # rounds to 0 in the database
        receipt(lines=[line(pack_size=0.0004, pack_unit="lb")]),  # same for a pack size
        receipt(lines=[line(pack_size=10_000_000, pack_unit="g")]),  # too big for the column
        receipt(lines=[line(quantity=10_000_000)]),  # too big for the column
        receipt(lines=[line(price=True)]),  # true is not a price
        receipt(lines=[line(raw_text=" ")]),  # no name
        receipt(lines=[]),  # no lines
        receipt(total=None),  # no total
        receipt(tax=-1),  # negative tax
        receipt(store=""),  # no store
        receipt(date="29/11/2026"),  # not YYYY-MM-DD
        receipt(date="2026-13-01"),  # no such month
    ],
)
def test_bad_receipts_are_rejected(data: dict) -> None:
    with pytest.raises(BadReplyError):
        check(data)


def test_not_json_is_rejected() -> None:
    with pytest.raises(BadReplyError):
        check_receipt("not json", SENT)


@pytest.mark.parametrize(
    ("printed", "unit"),
    [
        ("CT", "each"),
        ("ea", "each"),
        ("PK", "each"),
        ("Z", "oz"),
        ("OZ", "oz"),
        ("lbs", "lb"),
        ("l", "L"),
        ("ML", "ml"),
        ("FL OZ", "fl oz"),
        ("Kg", "kg"),
        ("gm", "g"),
    ],
)
def test_unit_spellings_are_normalized(printed: str, unit: str) -> None:
    got = check(receipt(lines=[line(pack_size=2, pack_unit=printed)], total=7.99, tax=None))

    assert got.lines[0].pack_unit == unit


def test_unknown_unit_drops_the_pack_size_not_the_receipt() -> None:
    # A 2-minute retry over a unit we can't compare anyway isn't worth it (Whole Foods "12PK" failed twice).
    got = check(receipt(lines=[line(pack_size=9.9, pack_unit="gal")], total=7.99, tax=None))

    assert (got.lines[0].pack_size, got.lines[0].pack_unit) == (None, None)


def test_pack_size_without_unit_is_dropped() -> None:
    # Saving is never blocked by a missing pack size (design §9); the line just isn't compared.
    got = check(receipt(lines=[line(pack_size=24)], total=7.99, tax=None))

    assert (got.lines[0].pack_size, got.lines[0].pack_unit) == (None, None)


def test_date_in_the_future_becomes_the_day_it_was_sent() -> None:
    got = check(receipt(date="2026-12-04"))

    assert (got.date, got.date_unclear) == (SENT, True)


def test_date_more_than_60_days_old_is_unclear() -> None:
    assert check(receipt(date="2026-10-04")).date_unclear is False  # 60 days old: fine
    got = check(receipt(date="2026-10-03"))  # 61 days old
    assert (got.date, got.date_unclear) == (SENT, True)


def fake_vision(*replies: str) -> tuple[Callable[[str, dict, list[str]], str], list[tuple[str, list[str]]]]:
    """Stands in for the vision model: hands out saved replies and records each prompt and photos."""
    calls: list[tuple[str, list[str]]] = []
    queue = list(replies)

    def ask(prompt: str, schema: dict, images: list[str]) -> str:
        calls.append((prompt, images))
        return queue.pop(0)

    return ask, calls


def test_read_sends_every_photo_and_says_how_many_pages() -> None:
    ask, calls = fake_vision(json.dumps(receipt()))

    got = read_receipt(["page1", "page2"], SENT, ask)

    assert got.store == "Costco"
    assert calls[0][1] == ["page1", "page2"]
    assert "2 images" in calls[0][0]


def test_read_retries_once_with_the_reason() -> None:
    ask, calls = fake_vision(json.dumps(receipt(store="")), json.dumps(receipt()))

    assert read_receipt(["page1"], SENT, ask).store == "Costco"
    assert "Your previous reply was rejected" in calls[1][0] and calls[1][1] == ["page1"]


def test_read_gives_up_after_two_bad_replies() -> None:
    ask, _ = fake_vision("garbage", "garbage")

    with pytest.raises(CouldNotParseError):
        read_receipt(["page1"], SENT, ask)
