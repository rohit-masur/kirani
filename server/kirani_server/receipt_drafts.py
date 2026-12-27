"""The receipt job: photos → reading → matched lines → a draft to review (design §7, §9; ADR 0021).

Nothing is saved here: the draft waits for Save (receipt_save.py), or Fix (receipt_fix.py).
"""

import base64
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from pathlib import Path

import psycopg

from kirani_server import pantry
from kirani_server.matching import Match, find_store, match_lines
from kirani_server.model import ask_model, ask_vision
from kirani_server.parsing import CouldNotParseError
from kirani_server.receipts import Receipt, read_receipt
from kirani_server.replies import reply

UNREADABLE = "I couldn't read that receipt. Try a clearer, straighter photo."
DUPLICATE = "Looks like a receipt you already saved."
DATE_UNCLEAR = "Date unclear: used the day you sent it."
DOESNT_ADD_UP = "The lines don't add up to the total: a line may be missing or misread."


def handle_receipt(
    conn: psycopg.Connection,
    user_id: int,
    photo_paths: list[str],
    sent_on: date,
    ask_photos: Callable[[str, dict, list[str]], str] = ask_vision,
    ask_text: Callable[[str, dict], str] = ask_model,
) -> dict:
    photos = [base64.b64encode(Path(path).read_bytes()).decode() for path in photo_paths]
    try:
        receipt = read_receipt(photos, sent_on, ask_photos)
    except CouldNotParseError:
        return reply(UNREADABLE)
    store = find_store(conn, receipt.store)
    proposed = build_draft(
        conn, receipt, store, match_lines(conn, store[0] if store else None, receipt.lines, ask_text)
    )
    draft_id, replaced = pantry.insert_draft(conn, user_id, "receipt", {"photo_paths": photo_paths}, proposed)
    text = draft_text(proposed)
    if replaced:
        text = "Previous draft cancelled.\n\n" + text
    return reply(text, draft_buttons(draft_id))


def draft_buttons(draft_id: int) -> list[dict[str, str]]:
    return [
        {"label": "Save", "action": f"/drafts/{draft_id}/confirm"},
        {"label": "Fix", "action": f"/drafts/{draft_id}/fix"},
        {"label": "Cancel", "action": f"/drafts/{draft_id}/cancel"},
    ]


def build_draft(
    conn: psycopg.Connection, receipt: Receipt, store: tuple[int, str] | None, matches: list[Match]
) -> dict:
    """The draft's `proposed` JSON. Money and amounts are text, so they stay exact in JSON."""
    lines = []
    for line, match in zip(receipt.lines, matches, strict=True):
        # A pack size remembered by the store's alias fills in one the receipt didn't print (design §9).
        size, unit = (
            (match.pack_size, match.pack_unit)
            if match.pack_size is not None
            else (line.pack_size, line.pack_unit)
        )
        lines.append(
            {
                "raw_text": line.raw_text,
                "quantity": _text(line.quantity),
                "pack_size": _text(size),
                "pack_unit": unit,
                "line_price": _text(line.line_price),
                "discount": _text(line.discount),
                "item": match.item,
                "skipped": match.skipped,
                "new_item": match.new_item,
            }
        )
    return {
        # A known store shows its own name; the printed one is kept, so Save can learn it (ADR 0025).
        "store": store[1] if store else receipt.store,
        "printed_store": receipt.store,
        "new_store": store is None,
        "date": receipt.date.isoformat(),
        "date_unclear": receipt.date_unclear,
        "subtotal": _text(receipt.subtotal),
        "tax": _text(receipt.tax),
        "total": _text(receipt.total),
        "adds_up": receipt.adds_up,
        "duplicate": store is not None and already_saved(conn, store[0], receipt.date, receipt.total),
        "lines": lines,
    }


def _text(amount: Decimal | None) -> str | None:
    return None if amount is None else str(amount)


def already_saved(conn: psycopg.Connection, store_id: int, day: date, total: Decimal) -> bool:
    row = conn.execute(
        "SELECT 1 FROM receipts WHERE store_id = %s AND purchased_on = %s AND total = %s",
        (store_id, day, total),
    ).fetchone()
    return row is not None


def draft_text(proposed: dict) -> str:
    """'Costco, 29 Nov 2026', one numbered line per receipt line, the total, then any warnings."""
    when = date.fromisoformat(proposed["date"])
    header = f"{proposed['store']}, {when.day} {when:%b %Y}" + (
        " (new store)" if proposed["new_store"] else ""
    )
    lines = [header]
    for n, line in enumerate(proposed["lines"], start=1):
        lines.append(f"{n}. {line['raw_text']} → {_target(line)}: {_price(line)}")
    lines.append(f"Total ${proposed['total']}")
    if proposed["duplicate"]:
        lines.append(DUPLICATE)
    if proposed["date_unclear"]:
        lines.append(DATE_UNCLEAR)
    if not proposed["adds_up"]:
        lines.append(DOESNT_ADD_UP)
    return "\n".join(lines)


def _target(line: dict) -> str:
    if line["skipped"]:
        return "skipped"
    if line["item"] is None:
        return "?"  # the model couldn't name it
    return line["item"] + (" (new item)" if line["new_item"] else "")


def _price(line: dict) -> str:
    discount = Decimal(line["discount"])
    return f"${line['line_price']}" + (f" − ${line['discount']}" if discount else "")
