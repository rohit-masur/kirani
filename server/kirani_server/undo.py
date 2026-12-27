"""Undo: reverse the user's latest change, at once (design §6, §10; ADR 0017, 0019, 0021, 0024).

Every change_log row is reversed by one generic rule (update → its "before" state, create →
delete, delete → re-create), and the undo writes its own rows of those same kinds. So /undo
again reverses the undo with the same code.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import psycopg
from psycopg.types.json import Jsonb

from kirani_server import pantry


@dataclass(frozen=True)
class Step:
    log_id: int
    row_id: int
    name: str
    now: str | None  # the item's state today; None = it doesn't exist. A receipt: "saved" or None
    back_to: str | None  # the state to restore; None = remove it
    left_because: str | None = None  # why it's left as is (see LEFT_BECAUSE); None = it can be undone
    table: str = "items"  # or "receipts"

    @property
    def can_undo(self) -> bool:
        return self.left_because is None


# Why an undo leaves something as it is: it never overwrites or breaks someone's newer data.
CHANGED = "changed"  # the item's state changed since that save (ADR 0017)
REMOVED = "removed"  # the item was removed since
ADDED_AGAIN = "added again"  # can't come back: an item with that name was added since
ON_RECEIPT = "on receipt"  # can't be removed: another receipt lists it (ADR 0024)


class NotLatestError(Exception):
    """The Undo button of an older change: only the latest change can be undone (ADR 0019)."""


class AlreadyUndoneError(Exception):
    """That change was undone already (e.g. Undo tapped twice)."""


def latest_save(conn: psycopg.Connection, user_id: int) -> int | None:
    """The draft id of the user's most recent save that hasn't been undone."""
    row = conn.execute(
        "SELECT draft_id FROM change_log WHERE user_id = %s AND undone_by IS NULL AND draft_id IS NOT NULL"
        " ORDER BY id DESC LIMIT 1",
        (user_id,),
    ).fetchone()
    return row[0] if row else None


def plan_undo(conn: psycopg.Connection, draft_id: int) -> list[Step]:
    """What undoing that save would do, row by row, as things stand now."""
    rows = conn.execute(
        "SELECT id, table_name, row_id, before, after FROM change_log"
        " WHERE draft_id = %s AND undone_by IS NULL ORDER BY id",
        (draft_id,),
    ).fetchall()
    receipts = [_receipt_step(conn, *row) for row in rows if row[1] == "receipts"]
    removing = [s.row_id for s in receipts if s.can_undo and s.back_to is None]
    steps = [_item_step(conn, removing, *row) for row in rows if row[1] == "items"]
    sizes = [_size_step(conn, *row) for row in rows if row[1] in SIZE_TABLES]
    return receipts + steps + sizes


def _item_step(
    conn: psycopg.Connection,
    removing: list[int],
    log_id: int,
    _table: str,
    row_id: int,
    before: dict | None,
    after: dict | None,
) -> Step:
    # FOR UPDATE: inside undo_save's transaction this locks the item, so the other person's save
    # on it waits for the undo instead of being overwritten (ADR 0035).
    current = conn.execute("SELECT name, state FROM items WHERE id = %s FOR UPDATE", (row_id,)).fetchone()
    now = current[1] if current else None
    name = current[0] if current else _logged_name(conn, row_id)
    back_to = before["state"] if before else None
    why = None
    # Only undo if the item is still exactly as that save left it.
    if now != (after["state"] if after else None):
        why = CHANGED if now else REMOVED
    elif now is None and pantry.find_item(conn, name) is not None:  # re-creating: the name must be free
        why = ADDED_AGAIN
    elif back_to is None and _on_other_receipt(conn, row_id, removing):
        why = ON_RECEIPT
    return Step(log_id, row_id, name, now, back_to, why)


def _on_other_receipt(conn: psycopg.Connection, item_id: int, removing: list[int]) -> bool:
    """Is the item on a receipt line, other than the receipts this undo removes? Deleting it then
    would break that line (the database refuses it)."""
    return conn.execute(
        "SELECT EXISTS (SELECT 1 FROM receipt_lines WHERE item_id = %s AND NOT receipt_id = ANY(%s))",
        (item_id, removing),
    ).fetchone()[0]


# Pack sizes filled in by "Costco eggs are 24" (ADR 0027): a saved line (row = its id) or a store
# alias (row = the store; the printed name is in the logged values).
SIZE_TABLES = ("receipt_lines", "store_aliases")
NO_SIZE = "no size"


def _size_step(
    conn: psycopg.Connection, log_id: int, table: str, row_id: int, before: dict, after: dict
) -> Step:
    """Same rule as items: only undone if the size is still what that save set."""
    if table == "receipt_lines":
        current = conn.execute(
            "SELECT l.pack_size, l.pack_unit, s.name, i.name FROM receipt_lines l JOIN receipts r ON r.id = l.receipt_id"
            " JOIN stores s ON s.id = r.store_id LEFT JOIN items i ON i.id = l.item_id WHERE l.id = %s",
            (row_id,),
        ).fetchone()
    else:
        current = conn.execute(
            "SELECT a.pack_size, a.pack_unit, s.name, i.name FROM store_aliases a JOIN stores s ON s.id = a.store_id"
            " LEFT JOIN items i ON i.id = a.item_id WHERE a.store_id = %s AND a.raw_key = %s",
            (row_id, after["raw_key"]),
        ).fetchone()
    now = _size_text(current[0], current[1]) if current else None
    why = None
    if now is None:
        why = REMOVED
    elif now != _size_text(after["pack_size"], after["pack_unit"]):
        why = CHANGED
    name = f"{current[3]} at {current[2]}" if current and current[3] else _logged_size_name(conn, log_id)
    return Step(log_id, row_id, name, now, _size_text(before["pack_size"], before["pack_unit"]), why, table)


def _size_text(size: object, unit: str | None) -> str:
    """24.000 (as stored) and "24" (as logged) both read "24 each"."""
    return NO_SIZE if size is None else f"{format(Decimal(str(size)).normalize(), 'f')} {unit}"


def _logged_size_name(conn: psycopg.Connection, log_id: int) -> str:
    """The row is gone: name it from the save that set the size (its draft keeps store and item)."""
    store, item = conn.execute(
        "SELECT s.name, d.proposed->'pack'->>'item' FROM change_log c JOIN drafts d ON d.id = c.draft_id"
        " LEFT JOIN stores s ON s.id = (d.proposed->'pack'->>'store_id')::bigint WHERE c.id = %s",
        (log_id,),
    ).fetchone() or (None, None)
    return f"{item} at {store}" if item and store else "a pack size"


def _receipt_step(
    conn: psycopg.Connection, log_id: int, _table: str, row_id: int, before: dict | None, after: dict | None
) -> Step:
    """A saved receipt can't be edited, so it's always undoable: remove it, or bring back the copy."""
    saved = _receipt_copy(conn, row_id)
    copy = saved or before
    assert copy is not None
    when = date.fromisoformat(copy["purchased_on"])
    name = f"{copy['store']} receipt, {when.day} {when:%b %Y}"
    return Step(
        log_id, row_id, name, "saved" if saved else None, "saved" if before else None, table="receipts"
    )


def _receipt_copy(conn: psycopg.Connection, receipt_id: int) -> dict | None:
    """Every column of the receipt and its lines, plus the store's and items' names: enough to
    rebuild it exactly, with the same ids (ADR 0021)."""
    row = conn.execute(
        "SELECT to_jsonb(r) || jsonb_build_object('store', s.name, 'lines', coalesce(("
        "  SELECT jsonb_agg(to_jsonb(l) || jsonb_build_object('item_name', i.name) ORDER BY l.line_no)"
        "  FROM receipt_lines l LEFT JOIN items i ON i.id = l.item_id WHERE l.receipt_id = r.id), '[]'))"
        " FROM receipts r JOIN stores s ON s.id = r.store_id WHERE r.id = %s",
        (receipt_id,),
    ).fetchone()
    return row[0] if row else None


def _logged_name(conn: psycopg.Connection, row_id: int) -> str:
    """An item that no longer exists: find its name in the log (create/delete rows store it)."""
    row = conn.execute(
        "SELECT coalesce(after->>'name', before->>'name') AS name FROM change_log"
        " WHERE table_name = 'items' AND row_id = %s AND coalesce(after->>'name', before->>'name') IS NOT NULL"
        " ORDER BY id DESC LIMIT 1",
        (row_id,),
    ).fetchone()
    return row[0] if row else f"item {row_id}"


def undo_save(conn: psycopg.Connection, user_id: int, draft_id: int | None = None) -> list[Step] | None:
    """Undo the user's latest change at once (ADR 0019). `draft_id` is the save an Undo button
    belongs to; it must be that latest change. Returns the steps (None if nothing was ever saved).
    Items changed since are skipped (ADR 0017); if none can be undone, nothing is recorded."""
    with conn.transaction():
        # Lock the user's row: two quick taps on Undo take turns, and the second sees the first's result.
        conn.execute("SELECT 1 FROM users WHERE id = %s FOR UPDATE", (user_id,))
        if draft_id is not None:
            pantry.draft_kind(conn, draft_id, user_id)  # raises DraftNotFoundError if it isn't theirs
            total, undone = conn.execute(
                "SELECT count(*), count(undone_by) FROM change_log WHERE draft_id = %s", (draft_id,)
            ).fetchone()
            if total and total == undone:
                raise AlreadyUndoneError(draft_id)
        target = latest_save(conn, user_id)
        if draft_id is not None and draft_id != target:
            raise NotLatestError(draft_id)
        if target is None:
            return None
        steps = plan_undo(conn, target)
        if any(step.can_undo for step in steps):
            undo_id = pantry.record_draft(conn, user_id, "undo", {"undo_of": target}, {"undo_of": target})
            # Order matters for the receipt lines' links to items: a receipt is removed before the
            # items it created, and brought back after them.
            for step in sorted(steps, key=_order):
                if step.can_undo:
                    _apply(conn, user_id, undo_id, step)
    return steps


def _order(step: Step) -> int:
    if step.table == "receipts":
        return 0 if step.back_to is None else 2
    return 1


def _apply(conn: psycopg.Connection, user_id: int, draft_id: int, step: Step) -> None:
    if step.table == "receipts":
        log_id = _apply_receipt(conn, user_id, draft_id, step)
    elif step.table in SIZE_TABLES:
        log_id = _apply_size(conn, user_id, draft_id, step)
    elif step.back_to is None:  # that save created it: remove it
        conn.execute("DELETE FROM items WHERE id = %s", (step.row_id,))
        log_id = pantry.log_change(
            conn, user_id, draft_id, "delete", step.row_id, {"name": step.name, "state": step.now}, None
        )
    elif step.now is None:  # that save removed it: bring it back with its old id
        conn.execute(
            "INSERT INTO items (id, name, state, updated_by) VALUES (%s, %s, %s, %s)",
            (step.row_id, step.name, step.back_to, user_id),
        )
        log_id = pantry.log_change(
            conn, user_id, draft_id, "create", step.row_id, None, {"name": step.name, "state": step.back_to}
        )
    else:
        conn.execute(
            "UPDATE items SET state = %s, updated_at = now(), updated_by = %s WHERE id = %s",
            (step.back_to, user_id, step.row_id),
        )
        log_id = pantry.log_change(
            conn, user_id, draft_id, "update", step.row_id, {"state": step.now}, {"state": step.back_to}
        )
    conn.execute("UPDATE change_log SET undone_by = %s WHERE id = %s", (log_id, step.log_id))


def _apply_receipt(conn: psycopg.Connection, user_id: int, draft_id: int, step: Step) -> int:
    if step.back_to is None:  # remove it; its lines go with it (ON DELETE CASCADE)
        copy = _receipt_copy(conn, step.row_id)
        conn.execute("DELETE FROM receipts WHERE id = %s", (step.row_id,))
        return pantry.log_change(conn, user_id, draft_id, "delete", step.row_id, copy, None, table="receipts")
    row = conn.execute("SELECT before FROM change_log WHERE id = %s", (step.log_id,)).fetchone()
    copy = row[0]
    for line in copy["lines"]:
        # An item that couldn't come back (its name was taken since): link the line to the item
        # that has that name now, so it still points at the same food.
        if line["item_id"] is not None and not _item_exists(conn, line["item_id"]):
            item = pantry.find_item(conn, line["item_name"])
            line["item_id"] = item.id if item else None
    # jsonb_populate_record turns the copy back into a row of the table, every column and id included.
    conn.execute(
        "INSERT INTO receipts SELECT * FROM jsonb_populate_record(NULL::receipts, %s)", (Jsonb(copy),)
    )
    conn.execute(
        "INSERT INTO receipt_lines SELECT * FROM jsonb_populate_recordset(NULL::receipt_lines, %s)",
        (Jsonb(copy["lines"]),),
    )
    return pantry.log_change(
        conn,
        user_id,
        draft_id,
        "create",
        step.row_id,
        None,
        _receipt_copy(conn, step.row_id),
        table="receipts",
    )


def _item_exists(conn: psycopg.Connection, item_id: int) -> bool:
    return conn.execute("SELECT EXISTS (SELECT 1 FROM items WHERE id = %s)", (item_id,)).fetchone()[0]


def _apply_size(conn: psycopg.Connection, user_id: int, draft_id: int, step: Step) -> int:
    """Put the size back as it was before that save, and log it the other way round."""
    before, after = conn.execute(
        "SELECT before, after FROM change_log WHERE id = %s", (step.log_id,)
    ).fetchone()
    if step.table == "receipt_lines":
        conn.execute(
            "UPDATE receipt_lines SET pack_size = %s, pack_unit = %s WHERE id = %s",
            (before["pack_size"], before["pack_unit"], step.row_id),
        )
    else:
        conn.execute(
            "UPDATE store_aliases SET pack_size = %s, pack_unit = %s, updated_at = now()"
            " WHERE store_id = %s AND raw_key = %s",
            (before["pack_size"], before["pack_unit"], step.row_id, before["raw_key"]),
        )
    return pantry.log_change(conn, user_id, draft_id, "update", step.row_id, after, before, table=step.table)
