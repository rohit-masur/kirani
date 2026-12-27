"""Fix: correct your latest change (ADR 0019).

Tap Fix → for 10 minutes your next message is the correction → the model turns it into edits
(ADR 0018) → the original change is undone and the corrected one saved, both logged.
"""

from dataclasses import dataclass

import psycopg

from kirani_server import pantry, undo
from kirani_server.pantry import Change

FIX_WINDOW = "10 minutes"


@dataclass(frozen=True)
class FixTarget:
    draft_id: int
    text: str  # the original message
    changes: list[Change]  # what it asked for


@dataclass(frozen=True)
class FixResult:
    draft_id: int | None  # the corrected save; None if nothing was saved
    applied: list[tuple[str, str | None, str]]
    undone: list[undo.Step]


def start_fix(conn: psycopg.Connection, user_id: int, draft_id: int) -> list[Change]:
    """Fix tapped. Same rules as the Undo button: own (404), not undone, latest. Returns its changes."""
    with conn.transaction():
        conn.execute("SELECT 1 FROM users WHERE id = %s FOR UPDATE", (user_id,))
        target = _target(conn, draft_id, user_id)
        _check_latest(conn, user_id, draft_id)
        conn.execute("UPDATE drafts SET fixing_since = NULL WHERE user_id = %s", (user_id,))
        conn.execute("UPDATE drafts SET fixing_since = now() WHERE id = %s", (draft_id,))
    return target.changes


def fixing(conn: psycopg.Connection, user_id: int) -> FixTarget | None:
    """The change waiting for a correction: Fix tapped in the last 10 minutes, and still the
    user's latest change (an /undo in between ends the fix)."""
    row = conn.execute(
        "SELECT id FROM drafts WHERE user_id = %s AND fixing_since > now() - %s::interval",
        (user_id, FIX_WINDOW),
    ).fetchone()
    if row is None or undo.latest_save(conn, user_id) != row[0]:
        return None
    return _target(conn, row[0], user_id)


def end_fix(conn: psycopg.Connection, user_id: int) -> FixTarget | None:
    """/cancel during a fix. Returns the change that was being fixed, if any."""
    target = fixing(conn, user_id)
    conn.execute(
        "UPDATE drafts SET fixing_since = NULL WHERE user_id = %s AND fixing_since IS NOT NULL", (user_id,)
    )
    return target


def apply_fix(
    conn: psycopg.Connection, user_id: int, target: FixTarget, correction: str, corrected: list[Change]
) -> FixResult:
    """Undo the original change and save the corrected one, in one transaction."""
    with conn.transaction():
        conn.execute("UPDATE drafts SET fixing_since = NULL WHERE id = %s", (target.draft_id,))
        undone = undo.undo_save(conn, user_id, target.draft_id) or []
        new_id, applied = None, []
        if corrected:
            new_id, applied = pantry.save_now(conn, user_id, target.text, corrected, fix=correction)
    return FixResult(new_id if applied else None, applied, undone)


def _target(conn: psycopg.Connection, draft_id: int, user_id: int) -> FixTarget:
    row = conn.execute(
        "SELECT source, proposed FROM drafts WHERE id = %s AND user_id = %s AND kind = 'text'",
        (draft_id, user_id),
    ).fetchone()
    if row is None:
        raise pantry.DraftNotFoundError(draft_id)
    source, proposed = row
    return FixTarget(draft_id, source["text"], [Change(**c) for c in proposed["changes"]])


def _check_latest(conn: psycopg.Connection, user_id: int, draft_id: int) -> None:
    total, undone = conn.execute(
        "SELECT count(*), count(undone_by) FROM change_log WHERE draft_id = %s", (draft_id,)
    ).fetchone()
    if total and total == undone:
        raise undo.AlreadyUndoneError(draft_id)
    if undo.latest_save(conn, user_id) != draft_id:
        raise undo.NotLatestError(draft_id)
