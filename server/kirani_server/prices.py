"""Price comparison: "where is X cheapest?" from saved receipt lines (design §6, §9; ADR 0026).

No model here: the question was already recognized (parsing.py); the answer is SQL and arithmetic.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import psycopg

from kirani_server import pantry

# How many of the shown unit one pack unit is (ADR 0026: per lb, per fl oz, per each).
WEIGHT_IN_LB = {
    "lb": Decimal(1),
    "oz": Decimal(1) / 16,
    "kg": Decimal("2.20462262"),
    "g": Decimal("0.00220462262"),
}
VOLUME_IN_FL_OZ = {"fl oz": Decimal(1), "L": Decimal("33.8140227"), "ml": Decimal("0.0338140227")}
PACK_HINT = 'Tell me e.g. "Costco eggs are 24".'  # what fills in a missing size (ADR 0027)
KINDS = {  # kind: (units, shown per, heading when an item has more than one kind)
    "weight": (WEIGHT_IN_LB, "/lb", "By weight:"),
    "volume": (VOLUME_IN_FL_OZ, "/fl oz", "By volume:"),
    "count": ({"each": Decimal(1)}, " each", "By count:"),
}


def unit_price(
    price: Decimal, discount: Decimal, quantity: Decimal, pack_size: Decimal, unit: str
) -> tuple[str, Decimal]:
    """(kind, price per lb / fl oz / each). Design §6: (price − discount) ÷ (quantity × pack size)."""
    for kind, (units, _, _) in KINDS.items():
        if unit in units:
            return kind, (price - discount) / (quantity * pack_size * units[unit])
    raise ValueError(f"unknown unit {unit!r}")  # the table only allows the units above


@dataclass(frozen=True)
class Offer:
    store: str
    per: Decimal  # price per lb / fl oz / each
    pack: str  # "20 lb", "2 × 20 lb", "6 count"
    bought_on: date


def answer_cheapest(conn: psycopg.Connection, name: str, today: date | None = None) -> str:
    today = today or date.today()
    shown = pantry.normalize_name(name)
    item = pantry.find_item(conn, name)
    if item is None:
        return f"I don't know about {shown} yet."  # as answer_have (ADR 0015)
    rows = _lines(conn, item.id)
    if not rows:
        return f"No prices for {shown} yet: they come from saved receipts."
    latest: dict[str, dict[str, Offer]] = {}  # kind → store → that store's latest offer
    unsized = 0
    for store, bought_on, price, discount, quantity, size, unit in rows:  # newest first
        if size is None or unit is None:
            unsized += 1
            continue
        kind, per = unit_price(price, discount, quantity, size, unit)
        latest.setdefault(kind, {}).setdefault(
            store, Offer(store, per, _pack(quantity, size, unit), bought_on)
        )
    if not latest:
        return f"No prices to compare for {shown} yet: {_lines_text(unsized)} no pack size. {PACK_HINT}"
    text = [f"{shown.capitalize()}, cheapest first:"]
    for kind, (_, per_text, heading) in KINDS.items():
        if kind not in latest:
            continue
        if len(latest) > 1:
            text.append(heading)
        for offer in sorted(latest[kind].values(), key=lambda o: o.per):
            text.append(
                f"• {offer.store}: {_money(offer.per)}{per_text} ({offer.pack}, {_day(offer.bought_on, today)})"
            )
    if unsized:
        text.append(
            f"Not compared: {unsized} line{'s' if unsized > 1 else ''} without a pack size. {PACK_HINT}"
        )
    return "\n".join(text)


def _lines(conn: psycopg.Connection, item_id: int) -> list[tuple]:
    """Every receipt line for the item, newest receipt first."""
    return conn.execute(
        "SELECT s.name, r.purchased_on, l.line_price, l.discount, l.quantity, l.pack_size, l.pack_unit"
        " FROM receipt_lines l JOIN receipts r ON r.id = l.receipt_id JOIN stores s ON s.id = r.store_id"
        " WHERE l.item_id = %s ORDER BY r.purchased_on DESC, r.id DESC, l.line_no DESC",
        (item_id,),
    ).fetchall()


def _lines_text(count: int) -> str:
    return "1 line has" if count == 1 else f"{count} lines have"


def _number(amount: Decimal) -> str:
    """20.000 → "20", 2.540 → "2.54"."""
    return format(amount.normalize(), "f")


def _pack(quantity: Decimal, size: Decimal, unit: str) -> str:
    pack = f"{_number(size)} count" if unit == "each" else f"{_number(size)} {unit}"
    return pack if quantity == 1 else f"{_number(quantity)} × {pack}"


def _money(per: Decimal) -> str:
    """Under 10 cents in cents with one decimal, as US shelf tags show it ("3.1¢"); else "$0.59"."""
    if per < Decimal("0.10"):
        return f"{per * 100:.1f}¢"
    return f"${per:.2f}"


def _day(day: date, today: date) -> str:
    return f"{day.day} {day:%b}" + ("" if day.year == today.year else f" {day.year}")
