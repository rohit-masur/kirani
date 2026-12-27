"""Save on a receipt draft: the purchase log, the pantry and the store's aliases (design §9;
ADR 0021, 0023)."""

from datetime import date
from decimal import Decimal

import psycopg

from kirani_server import pantry
from kirani_server.matching import raw_key


def save_receipt(conn: psycopg.Connection, draft_id: int, user_id: int) -> str:
    """The reply text. Raises pantry.DraftNotFoundError / DraftClosedError / DraftExpiredError, as for text drafts."""
    pantry.expire_old_drafts(conn)  # outside the transaction, as in pantry.confirm_draft
    # One transaction: the receipt, its lines, the items, the aliases and the log save together or not at all.
    with conn.transaction():
        proposed = pantry.lock_open_draft(conn, draft_id, user_id)
        store_id = _store(conn, proposed["store"])
        _teach_store_name(conn, store_id, proposed)
        lines = proposed["lines"]
        named = list(dict.fromkeys(pantry.normalize_name(line["item"]) for line in lines if line["item"]))
        # One change per item, even if it's on two lines (ADR 0021).
        applied = pantry.apply_changes(
            conn, user_id, draft_id, [pantry.Change(name, "have") for name in named]
        )
        receipt_id = _insert_receipt(conn, user_id, draft_id, store_id, proposed)
        for n, line in enumerate(lines, start=1):
            item_id = pantry.find_item(conn, line["item"]).id if line["item"] else None
            _insert_line(conn, receipt_id, n, line, item_id)
            if line["skipped"] or item_id is not None:  # a "?" line teaches nothing (ADR 0023)
                _teach_alias(conn, store_id, line, item_id)
        pantry.log_change(
            conn,
            user_id,
            draft_id,
            "create",
            receipt_id,
            None,
            {"store": proposed["store"], "date": proposed["date"], "total": proposed["total"]},
            table="receipts",
        )
        conn.execute("UPDATE drafts SET status = 'confirmed' WHERE id = %s", (draft_id,))
    new = {name for name, before, _ in applied if before is None}
    return _saved_text(proposed, named, new)


def _store(conn: psycopg.Connection, name: str) -> int:
    """The store's id, creating it if this is its first saved receipt (matched ignoring capitals)."""
    # ON CONFLICT: if the other person saves the same new store at the same moment, reuse theirs.
    conn.execute(
        "INSERT INTO stores (name) VALUES (%s) ON CONFLICT ((lower(name))) DO NOTHING", (name.strip(),)
    )
    row = conn.execute("SELECT id FROM stores WHERE lower(name) = lower(%s)", (name.strip(),)).fetchone()
    assert row is not None
    return row[0]


def _teach_store_name(conn: psycopg.Connection, store_id: int, proposed: dict) -> None:
    """Remember the printed name if it isn't the store's own ("COSTCO WHOLESALE" for Costco), so
    the next receipt printed that way is matched without a fix (ADR 0025)."""
    printed = raw_key(proposed.get("printed_store") or proposed["store"])  # drafts before 5d-2 lack it
    if printed != raw_key(proposed["store"]):
        conn.execute(
            "INSERT INTO store_names (raw_key, store_id) VALUES (%s, %s)"
            " ON CONFLICT (raw_key) DO UPDATE SET store_id = EXCLUDED.store_id",
            (printed, store_id),
        )


def _insert_receipt(
    conn: psycopg.Connection, user_id: int, draft_id: int, store_id: int, proposed: dict
) -> int:
    source = conn.execute("SELECT source FROM drafts WHERE id = %s", (draft_id,)).fetchone()[0]
    row = conn.execute(
        "INSERT INTO receipts (store_id, purchased_on, subtotal, tax, total, photo_paths, draft_id, created_by)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
        (
            store_id,
            date.fromisoformat(proposed["date"]),
            _amount(proposed["subtotal"]),
            _amount(proposed["tax"]),
            Decimal(proposed["total"]),
            source["photo_paths"],
            draft_id,
            user_id,
        ),
    ).fetchone()
    assert row is not None
    return row[0]


def _insert_line(
    conn: psycopg.Connection, receipt_id: int, line_no: int, line: dict, item_id: int | None
) -> None:
    conn.execute(
        "INSERT INTO receipt_lines (receipt_id, line_no, raw_text, item_id, quantity, pack_size, pack_unit,"
        " line_price, discount, skipped) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            receipt_id,
            line_no,
            line["raw_text"],
            item_id,
            Decimal(line["quantity"]),
            _amount(line["pack_size"]),
            line["pack_unit"],
            Decimal(line["line_price"]),
            Decimal(line["discount"]),
            line["skipped"],
        ),
    )


def _teach_alias(conn: psycopg.Connection, store_id: int, line: dict, item_id: int | None) -> None:
    """Remember what this printed line means at this store (ADR 0023: every saved line teaches).
    The same answer again counts one more confirmation; a different answer replaces it."""
    conn.execute(
        "INSERT INTO store_aliases AS a (store_id, raw_key, item_id, skipped, pack_size, pack_unit)"
        " VALUES (%s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (store_id, raw_key) DO UPDATE SET"
        "  times_confirmed = CASE WHEN a.item_id IS NOT DISTINCT FROM EXCLUDED.item_id"
        "   AND a.skipped = EXCLUDED.skipped THEN a.times_confirmed + 1 ELSE 1 END,"
        "  item_id = EXCLUDED.item_id, skipped = EXCLUDED.skipped,"
        # A receipt that doesn't print the size keeps the size remembered from an earlier one.
        "  pack_size = coalesce(EXCLUDED.pack_size, a.pack_size),"
        "  pack_unit = CASE WHEN EXCLUDED.pack_size IS NULL THEN a.pack_unit ELSE EXCLUDED.pack_unit END,"
        "  updated_at = now()",
        (
            store_id,
            raw_key(line["raw_text"]),
            item_id,
            line["skipped"],
            _amount(line["pack_size"]),
            line["pack_unit"],
        ),
    )


def _amount(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


def _saved_text(proposed: dict, named: list[str], new: set[str]) -> str:
    """'Saved: Costco, 29 Nov 2026.', the items now in stock, then any skipped or unknown lines."""
    when = date.fromisoformat(proposed["date"])
    text = [f"Saved: {proposed['store']}, {when.day} {when:%b %Y}."]
    if named:
        text.append("In stock: " + ", ".join(f"{n} (new item)" if n in new else n for n in named) + ".")
    skipped = sum(1 for line in proposed["lines"] if line["skipped"])
    unknown = sum(1 for line in proposed["lines"] if not line["skipped"] and not line["item"])
    counts = ([f"Skipped: {_lines(skipped)}."] if skipped else []) + (
        [f"Not recognized: {_lines(unknown)} (price kept)."] if unknown else []
    )
    if counts:
        text.append(" ".join(counts))
    return "\n".join(text)


def _lines(count: int) -> str:
    return f"{count} line" if count == 1 else f"{count} lines"
