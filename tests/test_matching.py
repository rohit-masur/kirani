import json
from collections.abc import Callable
from decimal import Decimal

import psycopg
import pytest

from kirani_server.matching import Match, match_lines, model_matches, raw_key
from kirani_server.parsing import CouldNotParseError
from kirani_server.receipts import ReceiptLine


def matches(*pairs: tuple[int, str, bool]) -> str:
    return json.dumps(
        {"lines": [{"line": n, "item": item, "pantry_item": pantry} for n, item, pantry in pairs]}
    )


def fake_model(*replies: str) -> tuple[Callable[[str, dict], str], list[str]]:
    prompts: list[str] = []
    queue = list(replies)

    def ask(prompt: str, schema: dict) -> str:
        prompts.append(prompt)
        return queue.pop(0)

    return ask, prompts


def no_model(prompt: str, schema: dict) -> str:
    raise AssertionError("the model should not be asked")


def line(raw_text: str, pack_size: str | None = None, pack_unit: str | None = None) -> ReceiptLine:
    size = Decimal(pack_size) if pack_size else None
    return ReceiptLine(raw_text, Decimal(1), size, pack_unit, Decimal("4.99"), Decimal(0))


def add_store(db: psycopg.Connection, name: str) -> int:
    return db.execute("INSERT INTO stores (name) VALUES (%s) RETURNING id", (name,)).fetchone()[0]


def add_item(db: psycopg.Connection, name: str) -> int:
    return db.execute("INSERT INTO items (name, state) VALUES (%s, 'have') RETURNING id", (name,)).fetchone()[
        0
    ]


def add_alias(
    db: psycopg.Connection,
    store_id: int,
    raw: str,
    item_id: int | None,
    pack_size: str | None = None,
    pack_unit: str | None = None,
) -> None:
    db.execute(
        "INSERT INTO store_aliases (store_id, raw_key, item_id, skipped, pack_size, pack_unit)"
        " VALUES (%s, %s, %s, %s, %s, %s)",
        (store_id, raw_key(raw), item_id, item_id is None, pack_size, pack_unit),
    )


def test_raw_key_ignores_case_and_spaces() -> None:
    assert raw_key("  ks org  Eggs 24ct ") == "KS ORG EGGS 24CT"


def test_model_names_each_line_and_marks_skips() -> None:
    ask, prompts = fake_model(matches((1, "Eggs", True), (2, "roses", False)))

    assert model_matches(["KS ORG EGGS 24CT", "FRESH ROSES"], ["milk"], ask) == ["eggs", None]
    assert "1. KS ORG EGGS 24CT\n2. FRESH ROSES" in prompts[0] and "milk" in prompts[0]


@pytest.mark.parametrize(
    "bad",
    [
        matches((1, "eggs", True)),  # line 2 missing
        matches((1, "eggs", True), (3, "milk", True)),  # no line 3 was asked about
        matches((1, "eggs", True), (2, "low", True)),  # a state word is not an item
        matches((1, "eggs", True), (2, " ", True)),  # no name for a pantry item
        "not json",
    ],
)
def test_bad_match_replies_are_retried_with_the_reason(bad: str) -> None:
    ask, prompts = fake_model(bad, matches((1, "eggs", True), (2, "roses", False)))

    assert model_matches(["EGGS", "ROSES"], [], ask) == ["eggs", None]
    assert "Your previous reply was rejected" in prompts[1]


def test_two_bad_match_replies_give_up() -> None:
    ask, _ = fake_model("x", "y")

    with pytest.raises(CouldNotParseError):
        model_matches(["EGGS"], [], ask)


def test_alias_hit_skips_the_model(db: psycopg.Connection) -> None:
    costco = add_store(db, "Costco")
    add_alias(db, costco, "KS ORG EGGS 24CT", add_item(db, "eggs"))
    add_alias(db, costco, "FRESH ROSES", None)

    got = match_lines(db, costco, [line("ks org eggs  24ct"), line("FRESH ROSES")], no_model)

    assert got == [
        Match("eggs", skipped=False, new_item=False, from_alias=True),
        Match(None, skipped=True, new_item=False, from_alias=True),
    ]


def test_aliases_belong_to_one_store(db: psycopg.Connection) -> None:
    add_alias(db, add_store(db, "Safeway"), "MILK", add_item(db, "milk"))
    costco = add_store(db, "Costco")
    ask, _ = fake_model(matches((1, "milk", True)))

    assert match_lines(db, costco, [line("MILK")], ask)[0].from_alias is False


def test_unmatched_lines_go_to_the_model_and_new_items_are_marked(db: psycopg.Connection) -> None:
    add_item(db, "milk")
    ask, prompts = fake_model(matches((1, "milk", True), (2, "greek yogurt", True)))

    got = match_lines(db, None, [line("AMUL MILK"), line("FAGE GRK 48Z")], ask)  # a new store: no aliases

    assert got == [
        Match("milk", skipped=False, new_item=False, from_alias=False),
        Match("greek yogurt", skipped=False, new_item=True, from_alias=False),
    ]
    assert "milk" in prompts[0]


def test_only_unmatched_lines_are_sent_to_the_model(db: psycopg.Connection) -> None:
    costco = add_store(db, "Costco")
    add_alias(db, costco, "AMUL MILK", add_item(db, "milk"))
    ask, prompts = fake_model(matches((1, "blueberries", True)))

    got = match_lines(db, costco, [line("AMUL MILK"), line("BLUEBERRIES")], ask)

    assert [m.item for m in got] == ["milk", "blueberries"]
    assert "1. BLUEBERRIES" in prompts[0] and "AMUL MILK" not in prompts[0]


def test_alias_fills_in_a_missing_pack_size(db: psycopg.Connection) -> None:
    costco = add_store(db, "Costco")
    add_alias(db, costco, "EGGS", add_item(db, "eggs"), "24", "each")

    got = match_lines(db, costco, [line("EGGS"), line("EGGS", "12", "each")], no_model)

    assert (got[0].pack_size, got[0].pack_unit) == (Decimal(24), "each")
    assert (got[1].pack_size, got[1].pack_unit) == (None, None)  # printed on the receipt: keep that
