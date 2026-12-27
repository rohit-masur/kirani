"""The pantry: items, drafts waiting for Save, and the change log (design §6, §10)."""

from dataclasses import asdict, dataclass

import psycopg
from psycopg.types.json import Jsonb


class DraftNotFoundError(Exception):
    """No such draft, or it belongs to someone else (ADR 0015: only its creator may use it)."""


class DraftClosedError(Exception):
    """The draft was already saved or cancelled."""


class DraftExpiredError(Exception):
    """The draft is more than 24 hours old (design §10)."""


DRAFT_LIFETIME = "24 hours"


@dataclass(frozen=True)
class Change:
    item: str
    state: str  # have / low / out


@dataclass(frozen=True)
class Item:
    id: int
    name: str
    state: str


def normalize_name(name: str) -> str:
    """'  Basmati   Rice ' -> 'basmati rice', so the same item is never stored twice."""
    return " ".join(name.lower().split())


def find_item(conn: psycopg.Connection, name: str) -> Item | None:
    row = conn.execute(
        "SELECT id, name, state FROM items WHERE name = %s", (normalize_name(name),)
    ).fetchone()
    return Item(*row) if row else None


def item_names(conn: psycopg.Connection) -> list[str]:
    """Every tracked item's name, for the model's prompt (design §8)."""
    return [row[0] for row in conn.execute("SELECT name FROM items ORDER BY name").fetchall()]


def expire_old_drafts(conn: psycopg.Connection) -> None:
    """Mark pending drafts older than 24 h as expired. Run before any draft is used (ADR 0017:
    checked when needed, so no cleanup job)."""
    conn.execute(
        "UPDATE drafts SET status = 'expired' WHERE status = 'pending' AND created_at < now() - %s::interval",
        (DRAFT_LIFETIME,),
    )


def create_draft(
    conn: psycopg.Connection, user_id: int, text: str, changes: list[Change]
) -> tuple[int, bool]:
    """Create the user's draft, replacing any open one. Returns (draft id, replaced an open draft)."""
    return insert_draft(conn, user_id, "text", {"text": text}, {"changes": [asdict(c) for c in changes]})


def insert_draft(
    conn: psycopg.Connection, user_id: int, kind: str, source: dict, proposed: dict
) -> tuple[int, bool]:
    """Any kind of draft (text, undo, receipt). Each person has one open draft (design §10)."""
    with conn.transaction():
        # Lock the user's row so two messages arriving together take turns here.
        conn.execute("SELECT 1 FROM users WHERE id = %s FOR UPDATE", (user_id,))
        expire_old_drafts(conn)
        replaced = cancel_open_draft(conn, user_id)
        row = conn.execute(
            "INSERT INTO drafts (user_id, kind, source, proposed) VALUES (%s, %s, %s, %s) RETURNING id",
            (user_id, kind, Jsonb(source), Jsonb(proposed)),
        ).fetchone()
    assert row is not None
    return row[0], replaced


def draft_kind(conn: psycopg.Connection, draft_id: int, user_id: int) -> str:
    row = conn.execute(
        "SELECT kind FROM drafts WHERE id = %s AND user_id = %s", (draft_id, user_id)
    ).fetchone()
    if row is None:
        raise DraftNotFoundError(draft_id)
    return row[0]


def cancel_open_draft(conn: psycopg.Connection, user_id: int) -> bool:
    """Cancel the user's pending draft, if any (/cancel, or a new update replacing it)."""
    expire_old_drafts(conn)
    row = conn.execute(
        "UPDATE drafts SET status = 'cancelled' WHERE user_id = %s AND status = 'pending' RETURNING id",
        (user_id,),
    ).fetchone()
    return row is not None


def lock_open_draft(conn: psycopg.Connection, draft_id: int, user_id: int) -> dict:
    """Lock the user's pending draft and return its proposed changes. Use inside a transaction."""
    # FOR UPDATE: two taps on Save at once can't both apply the draft.
    row = conn.execute(
        "SELECT status, proposed FROM drafts WHERE id = %s AND user_id = %s FOR UPDATE",
        (draft_id, user_id),
    ).fetchone()
    if row is None:
        raise DraftNotFoundError(draft_id)
    if row[0] == "expired":
        raise DraftExpiredError(draft_id)
    if row[0] != "pending":
        raise DraftClosedError(draft_id)
    return row[1]


def confirm_draft(conn: psycopg.Connection, draft_id: int, user_id: int) -> list[tuple[str, str | None, str]]:
    """Apply a draft. Returns (item, state before, state after) for each item that changed."""
    # Outside the transaction: raising DraftExpiredError inside it would roll the 'expired' mark back.
    expire_old_drafts(conn)
    # One transaction: the items, the log and the draft's status change together or not at all.
    with conn.transaction():
        proposed = lock_open_draft(conn, draft_id, user_id)
        applied = apply_changes(conn, user_id, draft_id, [Change(**c) for c in proposed["changes"]])
        conn.execute("UPDATE drafts SET status = 'confirmed' WHERE id = %s", (draft_id,))
    return applied


def save_now(
    conn: psycopg.Connection, user_id: int, text: str, changes: list[Change], fix: str | None = None
) -> tuple[int, list[tuple[str, str | None, str]]]:
    """A text update saves at once (ADR 0019). The draft row is kept as the record of the save:
    its message (and the correction, if it came from Fix), and the id the change log and the
    Undo / Fix buttons point to."""
    source = {"text": text, "fix": fix} if fix else {"text": text}
    with conn.transaction():
        draft_id = record_draft(conn, user_id, "text", source, {"changes": [asdict(c) for c in changes]})
        applied = apply_changes(conn, user_id, draft_id, changes)
    return draft_id, applied


def record_draft(conn: psycopg.Connection, user_id: int, kind: str, source: dict, proposed: dict) -> int:
    """A draft that is already confirmed: a save or an undo that happened at once.
    It doesn't touch the user's pending draft (a receipt waiting for review stays open)."""
    row = conn.execute(
        "INSERT INTO drafts (user_id, kind, source, proposed, status) VALUES (%s, %s, %s, %s, 'confirmed') RETURNING id",
        (user_id, kind, Jsonb(source), Jsonb(proposed)),
    ).fetchone()
    assert row is not None
    return row[0]


def apply_changes(
    conn: psycopg.Connection, user_id: int, draft_id: int, changes: list[Change]
) -> list[tuple[str, str | None, str]]:
    """Set each item's state and log it. Returns (item, before, after) for each item that changed.
    Call inside a transaction."""
    applied = []
    for change in changes:
        name, state = normalize_name(change.item), change.state
        item = find_item(conn, name)
        if item is None:
            row = conn.execute(
                "INSERT INTO items (name, state, updated_by) VALUES (%s, %s, %s) RETURNING id",
                (name, state, user_id),
            ).fetchone()
            assert row is not None
            log_change(conn, user_id, draft_id, "create", row[0], None, {"name": name, "state": state})
            applied.append((name, None, state))
        elif item.state != state:
            conn.execute(
                "UPDATE items SET state = %s, updated_at = now(), updated_by = %s WHERE id = %s",
                (state, user_id, item.id),
            )
            log_change(conn, user_id, draft_id, "update", item.id, {"state": item.state}, {"state": state})
            applied.append((name, item.state, state))
    return applied


def cancel_draft(conn: psycopg.Connection, draft_id: int, user_id: int) -> None:
    expire_old_drafts(conn)  # outside the transaction, as in confirm_draft
    with conn.transaction():
        lock_open_draft(conn, draft_id, user_id)
        conn.execute("UPDATE drafts SET status = 'cancelled' WHERE id = %s", (draft_id,))


def log_change(
    conn: psycopg.Connection,
    user_id: int,
    draft_id: int,
    action: str,
    row_id: int,
    before: dict | None,
    after: dict | None,
    table: str = "items",
) -> int:
    """One change_log row (action create / update / delete). Returns its id."""
    row = conn.execute(
        "INSERT INTO change_log (user_id, draft_id, action, table_name, row_id, before, after)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
        (
            user_id,
            draft_id,
            action,
            table,
            row_id,
            Jsonb(before) if before else None,
            Jsonb(after) if after else None,
        ),
    ).fetchone()
    assert row is not None
    return row[0]


# The order a list reads in: what needs buying first (ADR 0029).
LIST_GROUPS = {"low": "Running low", "out": "Finished", "have": "In stock"}
NOTHING_IN = {"low": "Nothing is running low.", "out": "Nothing is finished."}


def answer_list(conn: psycopg.Connection, state: str | None = None) -> str:
    """Answer "what do we have?" (or only what's low / out) from the database; no model involved."""
    names: dict[str, list[str]] = {s: [] for s in LIST_GROUPS}
    for name, item_state in conn.execute("SELECT name, state FROM items").fetchall():
        names[item_state].append(name)
    shown = [state] if state else list(LIST_GROUPS)
    lines = [f"{LIST_GROUPS[s]} ({len(names[s])}): {', '.join(sorted(names[s]))}" for s in shown if names[s]]
    if lines:
        return "\n".join(lines)
    return NOTHING_IN[state] if state else "The pantry is empty so far."


def answer_have(conn: psycopg.Connection, name: str) -> str:
    """Answer "do we have X?" from the database; no model involved (design §8)."""
    item = find_item(conn, name)
    shown = normalize_name(name)
    if item is None:
        return f"I don't know about {shown} yet."  # ADR 0015: not a confident "no"
    return {
        "have": f"Yes, we have {shown}.",
        "low": f"We're low on {shown}.",
        "out": f"No, we're out of {shown}.",
    }[item.state]
