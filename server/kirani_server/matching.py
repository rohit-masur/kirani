"""Which pantry item each receipt line is (design §8, ADR 0021).

1. The store's aliases: names saved receipts already taught it. Exact lookup, no model.
2. The rest: one model call proposes an item for each line, or says it isn't a pantry item.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

import psycopg

from kirani_server import pantry
from kirani_server.model import ModelError, ask_model
from kirani_server.parsing import BadReplyError, CouldNotParseError, ask_twice, check_name
from kirani_server.receipts import ReceiptLine

MATCH_SCHEMA = {
    "type": "object",
    "required": ["lines"],
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["line", "item", "pantry_item"],
                "properties": {
                    "line": {"type": "integer"},
                    "item": {"type": "string"},
                    "pantry_item": {"type": "boolean"},
                },
            },
        }
    },
}

# Examples use made-up names, not the eval's receipts, so the eval stays a fair test.
MATCH_RULES = """You match item names printed on a grocery receipt, often abbreviated, to household
pantry items. For each numbered line give:
- item: the plain, generic item, short and lowercase, without brand, size or "organic":
  "KS ORG EGGS 24CT" -> "eggs", "TJ CRNCHY PNT BTR" -> "peanut butter", "HASS AVOCADO 4CT" -> "avocados".
- pantry_item: true for anything you eat, drink or use up at home: fresh fruit and vegetables,
  drinks and soda, snacks and sweets, baked goods, dairy, frozen food, cleaning supplies, paper
  towels and toiletries.
  false only for what is clearly not: dishes from a restaurant menu, medicine, fees, deposits and
  bag charges, gift cards, fuel, flowers, clothes, electronics. When unsure, true.
Tracked names (listed below): use one only for the very same item, spelled differently or in
another language. A similar or related item is a different item; keep its own name:
  tracked "paneer", line "RICOTTA" -> "ricotta"; tracked "besan", line "CHICKPEAS" -> "chickpeas";
  tracked "cheese", line "CHEESE SLICES" -> "cheese" (the same item).
Answer every line, using its number."""


@dataclass(frozen=True)
class Match:
    item: str | None  # None: skipped, or not matched
    skipped: bool  # not a pantry item: in the purchase log, but no item (design §9)
    new_item: bool  # Save would create this item
    from_alias: bool
    pack_size: Decimal | None = None  # from the alias, when the receipt didn't print one
    pack_unit: str | None = None


UNMATCHED = Match(None, skipped=False, new_item=False, from_alias=False)


def raw_key(raw_text: str) -> str:
    """How a printed name is looked up: "ks org  Eggs" and "KS ORG EGGS" are the same line."""
    return " ".join(raw_text.upper().split())


def find_store(conn: psycopg.Connection, name: str) -> tuple[int, str] | None:
    """The store's id and own name: by its name ignoring capitals, or by another name it was
    printed under before ("COSTCO WHOLESALE" → Costco, learned on Save; ADR 0025)."""
    row = conn.execute(
        "SELECT id, name FROM stores WHERE lower(name) = lower(%s)"
        " UNION ALL SELECT s.id, s.name FROM store_names n JOIN stores s ON s.id = n.store_id WHERE n.raw_key = %s"
        " LIMIT 1",
        (name.strip(), raw_key(name)),
    ).fetchone()
    return (row[0], row[1]) if row else None


def match_lines(
    conn: psycopg.Connection,
    store_id: int | None,
    lines: list[ReceiptLine],
    ask: Callable[[str, dict], str] = ask_model,
) -> list[Match]:
    """A Match per line, in order. If the model fails twice, unmatched lines get item None."""
    found: dict[int, Match] = {}
    for n, line in enumerate(lines):
        alias = _alias(conn, store_id, line) if store_id is not None else None
        if alias is not None:
            found[n] = alias
    todo = [n for n in range(len(lines)) if n not in found]
    if todo:
        try:
            names: list[str | None] | None = model_matches(
                [lines[n].raw_text for n in todo], pantry.item_names(conn), ask
            )
        except (CouldNotParseError, ModelError):
            names = None  # the draft still shows every line, unmatched, and Fix can name them
        for i, n in enumerate(todo):
            found[n] = UNMATCHED if names is None else _from_model(conn, names[i])
    return [found[n] for n in range(len(lines))]


def _alias(conn: psycopg.Connection, store_id: int, line: ReceiptLine) -> Match | None:
    row = conn.execute(
        "SELECT i.name, a.skipped, a.pack_size, a.pack_unit FROM store_aliases a"
        " LEFT JOIN items i ON i.id = a.item_id WHERE a.store_id = %s AND a.raw_key = %s",
        (store_id, raw_key(line.raw_text)),
    ).fetchone()
    if row is None:
        return None
    name, skipped, size, unit = row
    if line.pack_size is not None or size is None:  # what the receipt prints wins
        size, unit = None, None
    return Match(name, skipped, new_item=False, from_alias=True, pack_size=size, pack_unit=unit)


def _from_model(conn: psycopg.Connection, name: str | None) -> Match:
    if name is None:
        return Match(None, skipped=True, new_item=False, from_alias=False)
    return Match(name, skipped=False, new_item=pantry.find_item(conn, name) is None, from_alias=False)


def model_matches(
    raw_texts: list[str], known_items: list[str], ask: Callable[[str, dict], str] = ask_model
) -> list[str | None]:
    """The model's item for each printed name, in order; None = not a pantry item."""
    numbered = "\n".join(f"{n}. {text}" for n, text in enumerate(raw_texts, start=1))
    known = ", ".join(known_items) if known_items else "(none yet)"
    prompt = f"{MATCH_RULES}\n\nItems we already track: {known}\n\nLines:\n{numbered}"
    return ask_twice(prompt, MATCH_SCHEMA, lambda raw: _check_matches(raw, len(raw_texts)), ask)


def _check_matches(raw: str, count: int) -> list[str | None]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise BadReplyError(f"not JSON: {exc}") from exc
    answers = data.get("lines") if isinstance(data, dict) else None
    if not isinstance(answers, list):
        raise BadReplyError("lines missing")
    by_line: dict[int, str | None] = {}
    for answer in answers:
        if not isinstance(answer, dict) or answer.get("line") not in range(1, count + 1):
            raise BadReplyError(f"answer for a line that wasn't asked about: {answer!r}")
        pantry_item = answer.get("pantry_item") is not False
        by_line[answer["line"]] = check_name(answer.get("item")) if pantry_item else None
    missing = [n for n in range(1, count + 1) if n not in by_line]
    if missing:
        raise BadReplyError(f"no answer for line(s) {missing}")
    return [by_line[n] for n in range(1, count + 1)]
