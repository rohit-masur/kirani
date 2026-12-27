"""Setting a pack size by text: "Costco eggs are 24" (design §9; ADR 0027).

Fills in that store's lines and aliases for the item that have no size yet, so past receipts can
be price-compared and future ones know the size. A printed size is never overwritten. Saves at
once, logged like any other change, so Undo takes it back.
"""

from decimal import Decimal

import psycopg

from kirani_server import pantry
from kirani_server.matching import find_store
from kirani_server.parsing import PackSize


class _NothingToFill(Exception):
    """Raised inside the transaction so the draft row written for the save is rolled back too."""


def set_pack_size(
    conn: psycopg.Connection, user_id: int, text: str, pack: PackSize
) -> tuple[int | None, str]:
    """(the saved change's draft id, or None if nothing was saved; the reply text)."""
    item = pantry.find_item(conn, pack.item)
    if item is None:
        return None, f"I don't know about {pack.item} yet."
    if pack.store is not None:
        store = find_store(conn, pack.store)
        if store is None:
            return None, (
                f"I don't know a store called {pack.store} yet: stores are added when you save one of"
                " their receipts."
            )
    else:
        candidates = _stores_without_size(conn, item.id)
        if not candidates:
            return None, f"Nothing to fill in: every {item.name} line already has a size."
        if len(candidates) > 1:
            return None, 'Which store? e.g. "Costco eggs are 24".'
        store = candidates[0]  # only one store has such lines: no need to ask (ADR 0027)
    store_id, store_name = store
    size = {"pack_size": _number(pack.size), "pack_unit": pack.unit}
    try:
        with conn.transaction():
            draft_id = pantry.record_draft(
                conn,
                user_id,
                "text",
                {"text": text},
                {"changes": [], "pack": {"store_id": store_id, "item": item.name, **size}},
            )
            aliases = _fill_aliases(conn, user_id, draft_id, store_id, item.id, size)
            lines = _fill_lines(conn, user_id, draft_id, store_id, item.id, size)
            if not aliases and not lines:
                raise _NothingToFill
    except _NothingToFill:
        return None, f"Nothing to fill in: every {item.name} line from {store_name} already has a size."
    return draft_id, _reply(store_name, item.name, size, aliases, lines)


def _stores_without_size(conn: psycopg.Connection, item_id: int) -> list[tuple[int, str]]:
    """Stores with a saved line or an alias for the item that has no size."""
    return conn.execute(
        "SELECT s.id, s.name FROM stores s WHERE"
        " EXISTS (SELECT 1 FROM receipt_lines l JOIN receipts r ON r.id = l.receipt_id"
        "         WHERE r.store_id = s.id AND l.item_id = %s AND l.pack_size IS NULL)"
        " OR EXISTS (SELECT 1 FROM store_aliases a WHERE a.store_id = s.id AND a.item_id = %s AND a.pack_size IS NULL)"
        " ORDER BY s.name",
        (item_id, item_id),
    ).fetchall()


def _fill_aliases(
    conn: psycopg.Connection, user_id: int, draft_id: int, store_id: int, item_id: int, size: dict
) -> int:
    keys = conn.execute(
        "UPDATE store_aliases SET pack_size = %s, pack_unit = %s, updated_at = now()"
        " WHERE store_id = %s AND item_id = %s AND pack_size IS NULL RETURNING raw_key",
        (size["pack_size"], size["pack_unit"], store_id, item_id),
    ).fetchall()
    for (key,) in keys:
        # An alias has no id of its own: its row is the store plus the printed name, kept in the log.
        pantry.log_change(
            conn,
            user_id,
            draft_id,
            "update",
            store_id,
            {"raw_key": key, "pack_size": None, "pack_unit": None},
            {"raw_key": key, **size},
            table="store_aliases",
        )
    return len(keys)


def _fill_lines(
    conn: psycopg.Connection, user_id: int, draft_id: int, store_id: int, item_id: int, size: dict
) -> int:
    ids = conn.execute(
        "UPDATE receipt_lines l SET pack_size = %s, pack_unit = %s FROM receipts r"
        " WHERE r.id = l.receipt_id AND r.store_id = %s AND l.item_id = %s AND l.pack_size IS NULL RETURNING l.id",
        (size["pack_size"], size["pack_unit"], store_id, item_id),
    ).fetchall()
    for (line_id,) in ids:
        pantry.log_change(
            conn,
            user_id,
            draft_id,
            "update",
            line_id,
            {"pack_size": None, "pack_unit": None},
            size,
            table="receipt_lines",
        )
    return len(ids)


def _number(amount: Decimal) -> str:
    """24.0 → "24", 2.50 → "2.5": as typed, and exact in the JSON log."""
    return format(amount.normalize(), "f")


def _reply(store: str, item: str, size: dict, aliases: int, lines: int) -> str:
    """'Costco eggs: 24 each.' then what was filled in."""
    filled = f"Filled in {lines} past line{'s' if lines != 1 else ''}" if lines else ""
    if aliases:
        filled = (
            f"{filled}, and remembered for the next receipt."
            if filled
            else "Remembered for the next receipt."
        )
    else:
        filled += "."
    return f"{store} {item}: {size['pack_size']} {size['pack_unit']}.\n{filled}"
