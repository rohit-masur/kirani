"""From a user's message to the reply the Pi shows (design §7): a saved change, an answer, or help.

Every reply has the same shape (ADR 0016): {"text": ..., "buttons": [{"label", "action"}]}.
A button's action is the API path the Pi posts to when it's tapped.
Text updates save at once, with an Undo button (ADR 0019).
"""

import psycopg

from kirani_server import fix, pack_sizes, pantry, prices, receipt_fix, receipt_save, undo
from kirani_server.parsing import CouldNotParseError, parse_fix, parse_message
from kirani_server.receipt_drafts import draft_buttons, draft_text
from kirani_server.receipt_fix import parse_receipt_fix
from kirani_server.replies import reply

HELP = (
    "I keep track of the pantry. Try:\n"
    '• "out of milk" or "bought atta and toor dal"\n'
    '• "do we have rice?" or "what\'s running low?"\n'
    '• "where is atta cheapest?" (from your saved receipts)\n'
    "Changes save straight away; /undo takes back your latest one."
)
LIST_STATES = {"list_all": None, "list_low": "low", "list_out": "out"}  # question kind -> the group it lists
EXPIRED = "This draft expired (drafts last 24 hours). Send it again if it's still true."
REPHRASE = 'I couldn\'t read that. Try rephrasing, e.g. "out of milk".'
NOT_LATEST = "Only your latest change can be undone or fixed."
ALREADY_UNDONE = "That change was already undone."
FIX_PROMPT = 'What should I change? Type it, e.g. "make milk low, not out" or "remove the eggs".'
FIX_REPHRASE = 'I couldn\'t apply that fix. Try again, e.g. "make milk low, not out" or "remove the eggs".'
RECEIPT_FIX_PROMPT = 'What should I change? Type it, e.g. "3 is salad kit", "skip 5" or "store is Costco".'
RECEIPT_FIX_REPHRASE = 'I couldn\'t apply that fix. Try again, e.g. "3 is salad kit" or "skip 5".'
CANCEL_FIX = {"label": "Cancel", "action": "/cancel"}

# How each state reads in a reply. The owner asked for plain words, not "milk: have → out".
STATE_WORDS = {"have": "in stock", "low": "running low", "out": "finished"}


def _line(name: str, state: str, was: str | None = None, new: bool = False) -> str:
    """'• Onions: running low (was in stock)' / '• Ghee: in stock (new item)'"""
    text = f"• {name.capitalize()}: {STATE_WORDS[state]}"
    if new:
        return text + " (new item)"
    if was is not None and was != state:
        return text + f" (was {STATE_WORDS[was]})"
    return text


def _applied_lines(applied: list[tuple[str, str | None, str]]) -> str:
    return "\n".join(_line(name, after, was=before, new=before is None) for name, before, after in applied)


def handle_message(conn: psycopg.Connection, user_id: int, text: str) -> dict:
    # After Fix, the next message (within 10 minutes) is the correction (design §10).
    receipt = receipt_fix.fixing(conn, user_id)
    if receipt is not None:
        return _apply_receipt_fix(conn, user_id, *receipt, text)
    target = fix.fixing(conn, user_id)
    if target is not None:
        return _apply_fix(conn, user_id, target, text)
    try:
        parsed = parse_message(text, pantry.item_names(conn))
    except CouldNotParseError:
        return reply(REPHRASE)
    if parsed.intent == "update":
        return _save_reply(conn, user_id, text, parsed.changes)
    if parsed.intent == "pack" and parsed.pack is not None:
        # Saved at once with Undo, like an update; no Fix: Undo, then say it again (ADR 0027).
        draft_id, answer = pack_sizes.set_pack_size(conn, user_id, text, parsed.pack)
        return reply(answer, [_undo_button(draft_id)] if draft_id else [])
    if parsed.question is not None:
        if parsed.question.kind == "have":
            return reply(pantry.answer_have(conn, parsed.question.item))
        if parsed.question.kind in LIST_STATES:  # ADR 0029
            return reply(pantry.answer_list(conn, LIST_STATES[parsed.question.kind]))
        return reply(prices.answer_cheapest(conn, parsed.question.item))  # slice 6 (ADR 0026)
    return reply(HELP)


def _save_reply(conn: psycopg.Connection, user_id: int, text: str, changes: list[pantry.Change]) -> dict:
    """Save at once (ADR 0019) and say what changed, with Undo to take it back."""
    draft_id, applied = pantry.save_now(conn, user_id, text, changes)
    if not applied:
        return reply("Nothing to change: that's already how the pantry is.")
    return reply("Saved:\n" + _applied_lines(applied), _change_buttons(draft_id))


def _change_buttons(draft_id: int) -> list[dict[str, str]]:
    return [_undo_button(draft_id), {"label": "Fix", "action": f"/drafts/{draft_id}/fix"}]


def _undo_button(draft_id: int) -> dict[str, str]:
    return {"label": "Undo", "action": f"/drafts/{draft_id}/undo"}


def _state_lines(changes: list[pantry.Change]) -> str:
    return "\n".join(_line(c.item, c.state) for c in changes)


# --- Fix (ADR 0019): latest change only; the next message within 10 minutes is the correction


def fix_button(conn: psycopg.Connection, draft_id: int, user_id: int) -> dict:
    """Fix tapped. The bot shows this in place of the saved message, so the change is repeated."""
    if pantry.draft_kind(conn, draft_id, user_id) == "receipt":
        return _start_receipt_fix(conn, draft_id, user_id)
    try:
        changes = fix.start_fix(conn, user_id, draft_id)
    except undo.NotLatestError:
        return reply(NOT_LATEST)
    except undo.AlreadyUndoneError:
        return reply(ALREADY_UNDONE)
    return reply(_state_lines(changes) + "\n\n" + FIX_PROMPT, [CANCEL_FIX])


def _apply_fix(conn: psycopg.Connection, user_id: int, target: fix.FixTarget, correction: str) -> dict:
    try:
        corrected = parse_fix(correction, target.changes, pantry.item_names(conn))
    except CouldNotParseError:
        return reply(FIX_REPHRASE, [CANCEL_FIX])  # still waiting for the fix
    result = fix.apply_fix(conn, user_id, target, correction, corrected)
    lines = _applied_lines(result.applied).split("\n") if result.applied else []
    named = {name for name, _, _ in result.applied}
    # Items the fix took out (or put back as they were) appear only in the undo, so list them too.
    lines += [_undo_line(step) for step in result.undone if step.name not in named]
    buttons = _change_buttons(result.draft_id) if result.draft_id else []
    return reply("Fixed:\n" + "\n".join(lines), buttons)


def _start_receipt_fix(conn: psycopg.Connection, draft_id: int, user_id: int) -> dict:
    """Fix on a receipt draft (ADR 0025): the draft is shown again, with the prompt underneath."""
    try:
        proposed = receipt_fix.start_fix(conn, user_id, draft_id)
    except pantry.DraftExpiredError:
        return reply(EXPIRED)
    return reply(draft_text(proposed) + "\n\n" + RECEIPT_FIX_PROMPT, [CANCEL_FIX])


def _apply_receipt_fix(
    conn: psycopg.Connection, user_id: int, draft_id: int, proposed: dict, correction: str
) -> dict:
    try:
        corrected = parse_receipt_fix(
            correction, proposed, pantry.item_names(conn), known_stores=receipt_fix.known_stores(conn)
        )
    except CouldNotParseError:
        return reply(RECEIPT_FIX_REPHRASE, [CANCEL_FIX])  # still waiting for the fix
    try:
        corrected = receipt_fix.store_fix(conn, user_id, draft_id, corrected)
    except pantry.DraftExpiredError:
        return reply(EXPIRED)
    return reply(draft_text(corrected), draft_buttons(draft_id))


# --- Undo (ADR 0019): acts at once, only on the user's latest change


def undo_command(conn: psycopg.Connection, user_id: int) -> dict:
    """/undo: the user's latest change."""
    return _undo(conn, user_id, None)


def undo_button(conn: psycopg.Connection, draft_id: int, user_id: int) -> dict:
    """The Undo button under a saved change. Raises pantry.DraftNotFoundError for someone else's."""
    return _undo(conn, user_id, draft_id)


def _undo(conn: psycopg.Connection, user_id: int, draft_id: int | None) -> dict:
    try:
        steps = undo.undo_save(conn, user_id, draft_id)
    except undo.NotLatestError:
        return reply(NOT_LATEST)
    except undo.AlreadyUndoneError:
        return reply(ALREADY_UNDONE)
    if steps is None:
        return reply("Nothing to undo: you haven't changed anything yet.")
    # dict.fromkeys drops repeats: a pack size fills several rows, but reads as one line.
    done = list(dict.fromkeys(_undo_line(s) for s in steps if s.can_undo))
    skipped = list(dict.fromkeys(_undo_line(s) for s in steps if not s.can_undo))
    if not done:
        return reply("Your last change can't be undone: everything in it was changed since.")
    text = "Undone:\n" + "\n".join(done)
    if skipped:
        text += "\n\n" + "\n".join(skipped)
    return reply(text)


LEFT_BECAUSE = {
    undo.REMOVED: "removed since",
    undo.ADDED_AGAIN: "added again since",
    undo.ON_RECEIPT: "on another receipt",
}


def _undo_line(step: undo.Step) -> str:
    if step.table == "receipts":  # "Costco receipt, 29 Nov 2026": already capitalized as printed
        where = "removed from" if step.back_to is None else "back in"
        return f"• {step.name}: {where} the purchase log"
    if step.table in undo.SIZE_TABLES:
        return _size_undo_line(step)
    name = step.name.capitalize()
    if step.left_because == undo.CHANGED:
        return f"• {name}: left as is (changed since, now {STATE_WORDS[step.now]})"
    if step.left_because:
        return f"• {name}: left as is ({LEFT_BECAUSE[step.left_because]})"
    if step.back_to is None:
        return f"• {name}: removed from the pantry"
    if step.now is None:
        return f"• {name}: back in the pantry, {STATE_WORDS[step.back_to]}"
    return f"• {name}: back to {STATE_WORDS[step.back_to]}"


def _size_undo_line(step: undo.Step) -> str:
    """'• Eggs at Costco: pack size removed' (ADR 0027). Only the first letter is raised: a store
    name keeps its capitals."""
    name = step.name[:1].upper() + step.name[1:]
    if step.left_because == undo.CHANGED:
        return f"• {name}: left as is (changed since)"
    if step.left_because:
        return f"• {name}: left as is ({LEFT_BECAUSE[step.left_because]})"
    if step.back_to == undo.NO_SIZE:
        return f"• {name}: pack size removed"
    return f"• {name}: pack size back to {step.back_to}"


# --- pending drafts: not used by text updates any more; receipts will use them (slice 5)


def save(conn: psycopg.Connection, draft_id: int, user_id: int) -> dict:
    """Raises pantry.DraftNotFoundError / DraftClosedError; the API turns them into 404 / 409."""
    try:
        if pantry.draft_kind(conn, draft_id, user_id) == "receipt":
            # Undo only, no Fix: a receipt is reviewed before Save (ADR 0021).
            return reply(receipt_save.save_receipt(conn, draft_id, user_id), [_undo_button(draft_id)])
        applied = pantry.confirm_draft(conn, draft_id, user_id)
    except pantry.DraftExpiredError:
        return reply(EXPIRED)  # a normal reply, so the bot replaces the draft and removes its buttons
    if not applied:
        return reply("Saved. Nothing needed changing.")
    return reply("Saved:\n" + _applied_lines(applied))


def cancel(conn: psycopg.Connection, draft_id: int, user_id: int) -> dict:
    try:
        pantry.cancel_draft(conn, draft_id, user_id)
    except pantry.DraftExpiredError:
        return reply(EXPIRED)
    return reply("Cancelled. Nothing was changed.")


def cancel_open(conn: psycopg.Connection, user_id: int) -> dict:
    """/cancel: ends a fix in progress, or cancels the pending draft."""
    receipt = receipt_fix.end_fix(conn, user_id)
    if receipt is not None:  # the receipt draft stays, ready to Save, Fix or Cancel
        draft_id, proposed = receipt
        return reply(
            "Fix cancelled. The draft is as it was:\n\n" + draft_text(proposed), draft_buttons(draft_id)
        )
    target = fix.end_fix(conn, user_id)
    if target is not None:
        return reply(
            "Fix cancelled. Your change stays as it was:\n" + _state_lines(target.changes),
            _change_buttons(target.draft_id),
        )
    if pantry.cancel_open_draft(conn, user_id):
        return reply("Cancelled. Nothing was changed.")
    return reply("Nothing to cancel.")
