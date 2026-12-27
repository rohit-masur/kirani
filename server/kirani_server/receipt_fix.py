"""Fix on a receipt draft (design §7, §9; ADR 0018, 0020, 0025).

Tap Fix → for 10 minutes your next message is the correction → the model turns it into edits by
line number → Python checks and applies them, so lines the correction doesn't mention can't change
→ the draft comes back, ready to Save, Fix again or Cancel. Nothing is saved until Save.
"""

import copy
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import psycopg
from psycopg.types.json import Jsonb

from kirani_server import pantry
from kirani_server.matching import find_store
from kirani_server.model import ask_model
from kirani_server.parsing import BadReplyError, ask_twice, check_name, load_object
from kirani_server.receipt_drafts import already_saved

FIX_WINDOW = "10 minutes"  # as for text fixes (ADR 0019)
LINE_ACTIONS = ("item", "skip", "unknown")
ACTIONS = (*LINE_ACTIONS, "store", "date")

RECEIPT_FIX_SCHEMA = {
    "type": "object",
    "required": ["edits"],
    "properties": {
        "edits": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["action"],
                "properties": {
                    "action": {"type": "string", "enum": list(ACTIONS)},
                    "line": {"type": "integer"},
                    "item": {"type": "string"},
                    "name": {"type": "string"},
                    "date": {"type": "string"},
                },
            },
        }
    },
}

# Examples use made-up lines and stores, not the eval's cases.
RECEIPT_FIX_RULES = """You turn a correction to a grocery receipt draft into a list of edits.
The draft shows the store, the date, and each line numbered: "N. PRINTED NAME -> what it is".
"?" means not known yet; "skipped" means not a pantry item.
Edits:
- {"action": "item", "line": N, "item": X}: line N is the pantry item X ("3 is X", "line 3 should
  be X", "the Y is actually X"). Also for a skipped line that should be kept ("don't skip 5, it's X").
- {"action": "skip", "line": N}: line N is not a pantry item ("skip 5", "5 isn't food").
- {"action": "unknown", "line": N}: nobody knows what line N is ("not sure what 2 is").
- {"action": "store", "name": S}: the store is S ("store is S", "this is from S"). If it's one of
  the stores we know, use that name exactly.
- {"action": "date", "date": "YYYY-MM-DD"}: the receipt's date ("date is 3 Jan", "bought on the
  3rd"). No year given: the latest such date that isn't after today.
Only list what the correction asks for; everything it doesn't mention stays as it is.
Item names: short, lowercase, no brand. Use a tracked name only for the very same item.

Examples:
Correction: "4 is oat milk" -> item, line 4, "oat milk"
Correction: "skip 2 and 6" -> skip line 2; skip line 6
Correction: "the bread is actually bagels" (line 7 shows bread) -> item, line 7, "bagels"
Correction: "it's from Lidl, 14 Feb" -> store "Lidl"; date 14 Feb of the right year
"""


@dataclass(frozen=True)
class ReceiptEdit:
    action: str  # item / skip / unknown (a line), store, date
    line: int | None = None  # 1, 2, 3 ... as numbered in the draft
    value: str | None = None  # the item's name, the store's name, or the date (YYYY-MM-DD)


def parse_receipt_fix(
    correction: str,
    proposed: dict,
    known_items: list[str],
    ask: Callable[[str, dict], str] = ask_model,
    known_stores: list[str] | None = None,
    today: date | None = None,
) -> dict:
    """The draft + the user's correction → the corrected draft (a new dict; `proposed` is unchanged).
    A store is as typed here; store_fix matches it to a known store."""
    today = today or date.today()
    prompt = build_receipt_fix_prompt(correction, proposed, known_items, known_stores or [], today)
    count = len(proposed["lines"])
    return ask_twice(
        prompt,
        RECEIPT_FIX_SCHEMA,
        lambda raw: apply_receipt_edits(proposed, check_receipt_fix_reply(raw, count, today), known_items),
        ask,
    )


def build_receipt_fix_prompt(
    correction: str, proposed: dict, known_items: list[str], known_stores: list[str], today: date
) -> str:
    items = ", ".join(known_items) if known_items else "(none yet)"
    stores = ", ".join(known_stores) if known_stores else "(none yet)"
    store = proposed["store"] + (" (new store)" if proposed["new_store"] else "")
    day = proposed["date"] + (" (unclear)" if proposed["date_unclear"] else "")
    lines = "\n".join(
        f"{n}. {line['raw_text']} -> {_shown_as(line)}" for n, line in enumerate(proposed["lines"], 1)
    )
    return (
        f"{RECEIPT_FIX_RULES}\nItems we already track: {items}\nStores we know: {stores}\n"
        f"Today: {today.isoformat()}\n\nDraft:\nStore: {store}\nDate: {day}\n{lines}\n\n"
        f'Correction: "{correction}"'
    )


def _shown_as(line: dict) -> str:
    return "skipped" if line["skipped"] else line["item"] or "?"


def check_receipt_fix_reply(raw: str, line_count: int, today: date) -> list[ReceiptEdit]:
    edits = load_object(raw).get("edits")
    if not isinstance(edits, list) or not edits:
        raise BadReplyError("no edits: list at least one")
    checked = []
    for edit in edits:
        if not isinstance(edit, dict):
            raise BadReplyError("edit is not an object")
        action = edit.get("action")
        if action in LINE_ACTIONS:
            checked.append(_check_line_edit(action, edit, line_count))
        elif action == "store":
            name = " ".join(str(edit.get("name") or "").split())
            if not name:
                raise BadReplyError("no store name given")
            checked.append(ReceiptEdit("store", value=name))
        elif action == "date":
            checked.append(ReceiptEdit("date", value=_check_date(edit.get("date"), today)))
        else:
            raise BadReplyError(f"unknown edit action: {action!r}")
    return checked


def _check_line_edit(action: str, edit: dict, line_count: int) -> ReceiptEdit:
    line = edit.get("line")
    # bool is a kind of int in Python, so rule it out by name.
    if not isinstance(line, int) or isinstance(line, bool) or not 1 <= line <= line_count:
        raise BadReplyError(f"there is no line {line!r}: lines are 1 to {line_count}")
    return ReceiptEdit(action, line, check_name(edit.get("item")) if action == "item" else None)


def _check_date(raw: object, today: date) -> str:
    """A real date, not in the future. Older than 60 days is fine here: the person typed it
    (the 60-day check on reading catches misreads, ADR 0020)."""
    try:
        day = date.fromisoformat(str(raw))
    except ValueError as exc:
        raise BadReplyError(f"date {raw!r} isn't YYYY-MM-DD") from exc
    if day > today:
        raise BadReplyError(f"date {day} is after today ({today})")
    return day.isoformat()


def apply_receipt_edits(proposed: dict, edits: list[ReceiptEdit], known_items: list[str]) -> dict:
    corrected = copy.deepcopy(proposed)  # a failed second try must not leave half the edits behind
    known = set(known_items)
    for edit in edits:
        if edit.action == "store":
            corrected["store"] = edit.value
        elif edit.action == "date":
            corrected.update(date=edit.value, date_unclear=False)
        else:
            assert edit.line is not None
            line = corrected["lines"][edit.line - 1]
            if edit.action == "item":
                line.update(item=edit.value, skipped=False, new_item=edit.value not in known)
            else:  # skip, or unknown ("?"): no item either way
                line.update(item=None, skipped=edit.action == "skip", new_item=False)
    return corrected


# --- the draft waiting for a correction (drafts.fixing_since, as for text fixes)


def start_fix(conn: psycopg.Connection, user_id: int, draft_id: int) -> dict:
    """Fix tapped on a receipt draft. Returns the draft. Raises pantry.DraftNotFoundError /
    DraftClosedError / DraftExpiredError, as Save does."""
    pantry.expire_old_drafts(conn)  # outside the transaction, as in pantry.confirm_draft
    with conn.transaction():
        proposed = pantry.lock_open_draft(conn, draft_id, user_id)
        conn.execute(
            "UPDATE drafts SET fixing_since = NULL WHERE user_id = %s", (user_id,)
        )  # one fix at a time
        conn.execute("UPDATE drafts SET fixing_since = now() WHERE id = %s", (draft_id,))
    return proposed


def fixing(conn: psycopg.Connection, user_id: int) -> tuple[int, dict] | None:
    """The receipt draft waiting for a correction: Fix tapped in the last 10 minutes, still open."""
    row = conn.execute(
        "SELECT id, proposed FROM drafts WHERE user_id = %s AND kind = 'receipt' AND status = 'pending'"
        " AND fixing_since > now() - %s::interval",
        (user_id, FIX_WINDOW),
    ).fetchone()
    return (row[0], row[1]) if row else None


def store_fix(conn: psycopg.Connection, user_id: int, draft_id: int, corrected: dict) -> dict:
    """Keep the corrected draft; the fix is done. Returns it, with the store matched to a known one
    and the duplicate warning checked again. Raises as start_fix does (e.g. saved meanwhile)."""
    store = find_store(conn, corrected["store"])
    corrected = {
        **corrected,
        "store": store[1] if store else corrected["store"],
        "new_store": store is None,
        "duplicate": store is not None and _already_saved(conn, store[0], corrected),
    }
    pantry.expire_old_drafts(conn)
    with conn.transaction():
        pantry.lock_open_draft(conn, draft_id, user_id)
        conn.execute(
            "UPDATE drafts SET proposed = %s, fixing_since = NULL WHERE id = %s", (Jsonb(corrected), draft_id)
        )
    return corrected


def _already_saved(conn: psycopg.Connection, store_id: int, proposed: dict) -> bool:
    return already_saved(conn, store_id, date.fromisoformat(proposed["date"]), Decimal(proposed["total"]))


def known_stores(conn: psycopg.Connection) -> list[str]:
    return [row[0] for row in conn.execute("SELECT name FROM stores ORDER BY name").fetchall()]


def end_fix(conn: psycopg.Connection, user_id: int) -> tuple[int, dict] | None:
    """/cancel during a receipt fix: the draft stays as it was. Returns it, if there was one."""
    target = fixing(conn, user_id)
    if target is not None:
        conn.execute("UPDATE drafts SET fixing_since = NULL WHERE id = %s", (target[0],))
    return target
