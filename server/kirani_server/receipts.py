"""Read a receipt from its photos and check every value (design §8, §9; ADR 0014, 0020).

The model only proposes; Python checks the reply before anything becomes a draft.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from kirani_server.model import ask_vision
from kirani_server.parsing import UNITS, BadReplyError, ask_twice

# The spike's format (ADR 0014): design §8's receipt plus subtotal, tax and a discount per line.
RECEIPT_SCHEMA: dict = {
    "type": "object",
    "required": ["store", "date", "subtotal", "tax", "total", "lines"],
    "properties": {
        "store": {"type": "string"},
        "date": {"type": "string", "description": "YYYY-MM-DD"},
        "subtotal": {"type": ["number", "null"]},
        "tax": {"type": ["number", "null"]},
        "total": {"type": "number"},
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["raw_text", "quantity", "pack_size", "pack_unit", "line_price", "discount"],
                "properties": {
                    "raw_text": {"type": "string"},
                    "quantity": {"type": "number"},
                    "pack_size": {"type": ["number", "null"]},
                    "pack_unit": {"type": ["string", "null"]},
                    "line_price": {"type": "number"},
                    "discount": {"type": "number"},
                },
            },
        },
    },
}

# The spike's rules (ADR 0014), plus the weight-line rule after a Safeway receipt turned
# "2.54 lb @ $0.59 /lb" lines into items (2026-12-07). Change them only with the eval.
RECEIPT_RULES = """You read grocery receipts. Return JSON only.
- store: the chain name, e.g. "Costco", "Safeway".
- date: the purchase date as YYYY-MM-DD. US receipts write month/day/year, often with a two-digit
  year: "3/7/25" is 2025-03-07, "11/04/2027" is 2027-11-04.
- subtotal, tax, total: as printed (null if not printed).
- lines: one entry per purchased item, in printed order.
  - raw_text: the item name exactly as printed, without the item number.
  - line_price: the amount charged for the whole line (the right-hand amount), before any discount.
    Never the per-unit or per-pound price:
    "2 x $2.50 ... $5.00" -> quantity 2, line_price 5.00.
    "NET 1.20 lb @ $2.99/lb ... $3.59" -> quantity 1, pack_size 1.2, pack_unit "lb", line_price 3.59.
  - Lines with no price of their own (options such as "Regular", "No onion", "Large") are not items.
  - A weight line printed under an item ("WT 1.75 lb @ $1.29 /lb") is not an item: it is the
    pack_size and pack_unit of the item above (1.75, "lb"), and that item keeps its own price.
  - discount lines ("Member Savings", "Instant Savings", amounts like -0.13 under an item) are NOT
    items: put the amount, as a positive number, in "discount" of the item above. Otherwise 0.
  - quantity: 1 unless the receipt shows a quantity.
  - pack_size and pack_unit when a size is printed anywhere in the name ("48Z" = 48 oz,
    "24CT" = 24 each, "1.5kg" = 1.5 kg, "12oz" = 12 oz), or a weight is printed under it. Otherwise null.
    Keep the number and unit exactly as printed; never convert units ("250g" stays 250 g, not lb).
- Do not list subtotal, tax, total, payment, savings summary or points lines as items."""

MAX_AGE = timedelta(days=60)  # an older date is more likely misread than real (ADR 0014)
ADDS_UP_WITHIN = Decimal("0.02")  # rounding on the receipt itself


@dataclass(frozen=True)
class ReceiptLine:
    raw_text: str
    quantity: Decimal
    pack_size: Decimal | None
    pack_unit: str | None
    line_price: Decimal
    discount: Decimal


@dataclass(frozen=True)
class Receipt:
    store: str
    date: date
    date_unclear: bool  # the printed date looked wrong, so it's the day the photos were sent
    subtotal: Decimal | None
    tax: Decimal | None
    total: Decimal
    lines: list[ReceiptLine]
    adds_up: bool  # lines − discounts + tax = total; if not, the draft warns


def check_receipt(raw: str, sent_on: date) -> Receipt:
    """Check the model's JSON; raise BadReplyError if anything is off."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise BadReplyError(f"not JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise BadReplyError("not a JSON object")
    store = str(data.get("store") or "").strip()
    if not store:
        raise BadReplyError("no store name")
    lines = data.get("lines")
    if not isinstance(lines, list) or not lines:
        raise BadReplyError("no lines")
    checked = [_check_line(line) for line in lines]
    tax, total = _optional_money(data.get("tax"), "tax"), _money(data.get("total"), "total")
    printed, unclear = _check_date(data.get("date"), sent_on)
    net = sum((line.line_price - line.discount for line in checked), Decimal(0)) + (tax or 0)
    return Receipt(
        store,
        printed,
        unclear,
        _optional_money(data.get("subtotal"), "subtotal"),
        tax,
        total,
        checked,
        abs(net - total) <= ADDS_UP_WITHIN,
    )


# The columns are numeric(10,3): a smaller amount rounds to 0 there (and breaks unit prices),
# a bigger one doesn't fit (ADR 0035).
MIN_AMOUNT = Decimal("0.001")
MAX_AMOUNT = Decimal("9999999.999")


def _check_line(line: object) -> ReceiptLine:
    if not isinstance(line, dict):
        raise BadReplyError("line is not an object")
    raw_text = str(line.get("raw_text") or "").strip()
    if not raw_text:
        raise BadReplyError("line without a name")
    quantity = _number(line.get("quantity"), "quantity")
    if not MIN_AMOUNT <= quantity <= MAX_AMOUNT:
        raise BadReplyError(f"quantity must be between {MIN_AMOUNT} and {MAX_AMOUNT} for {raw_text!r}")
    size, unit = line.get("pack_size"), line.get("pack_unit")
    pack_size, pack_unit = None, None
    # A size with no unit, or a unit not on our list ("gal"), can't be compared, so only the size is
    # dropped: the line and its price stay. Rejecting it cost a whole receipt once (Whole Foods "12PK").
    unit_name = UNITS.get(" ".join(str(unit).lower().split())) if unit else None
    if size is not None and unit_name is not None:
        pack_size, pack_unit = _number(size, "pack_size"), unit_name
        if not MIN_AMOUNT <= pack_size <= MAX_AMOUNT:
            raise BadReplyError(f"pack size must be between {MIN_AMOUNT} and {MAX_AMOUNT} for {raw_text!r}")
    return ReceiptLine(
        raw_text,
        quantity,
        pack_size,
        pack_unit,
        _money(line.get("line_price"), "line_price"),
        _money(line.get("discount"), "discount"),
    )


def _number(value: object, name: str) -> Decimal:
    # bool is a kind of int in Python, so True would otherwise pass as 1.
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BadReplyError(f"{name} is not a number: {value!r}")
    return Decimal(str(value))  # via str, so 7.99 stays 7.99 and not 7.9900000000000002131...


def _optional_money(value: object, name: str) -> Decimal | None:
    return None if value is None else _money(value, name)  # e.g. no tax printed


def _money(value: object, name: str) -> Decimal:
    amount = _number(value, name)
    if amount < 0:
        raise BadReplyError(f"{name} can't be negative: {value!r}")
    return amount.quantize(Decimal("0.01"))


def _check_date(value: object, sent_on: date) -> tuple[date, bool]:
    try:
        printed = date.fromisoformat(str(value))
    except ValueError as exc:
        raise BadReplyError(f"date is not YYYY-MM-DD: {value!r}") from exc
    if printed > sent_on or sent_on - printed > MAX_AGE:
        return sent_on, True  # both misread dates in the spike would have been caught this way
    return printed, False


def read_receipt(
    photos: list[str],
    sent_on: date,
    ask: Callable[[str, dict, list[str]], str] = ask_vision,
) -> Receipt:
    """Read 1–4 photos (base64) of one receipt; retry once on a bad reply (design §8)."""
    prompt = RECEIPT_RULES + f"\nThe {len(photos)} images are the pages of one receipt, in order."
    if len(photos) == 1:
        prompt = RECEIPT_RULES + "\nThe image is one receipt."
    return ask_twice(
        prompt,
        RECEIPT_SCHEMA,
        lambda raw: check_receipt(raw, sent_on),
        lambda p, schema: ask(p, schema, photos),
    )
