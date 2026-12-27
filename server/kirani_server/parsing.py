"""Turn a free-text message into an update or a question (design §8, ADR 0006).

The model only proposes; Python checks every value before anything becomes a draft.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from kirani_server.model import ask_model
from kirani_server.pantry import Change, normalize_name

STATES = ("have", "low", "out")

PACK_UNITS = ("each", "g", "kg", "oz", "lb", "ml", "L", "fl oz")  # the receipt units (ADR 0020)
# Printed or typed spellings -> those units. Shared by receipts and "Costco eggs are 24" (ADR 0027).
UNITS = {
    "each": "each",
    "ea": "each",
    "ct": "each",
    "count": "each",
    "pc": "each",
    "pcs": "each",
    "pk": "each",
    "pack": "each",  # "12PK" = 12 of them
    "g": "g",
    "gm": "g",
    "gms": "g",
    "kg": "kg",
    "oz": "oz",
    "z": "oz",
    "lb": "lb",
    "lbs": "lb",
    "ml": "ml",
    "l": "L",
    "fl oz": "fl oz",
    "floz": "fl oz",
}

# list_* are about the whole pantry, so they have no item (ADR 0029).
LIST_KINDS = ("list_all", "list_low", "list_out")
QUESTION_KINDS = ("have", "cheapest", *LIST_KINDS)

TEXT_SCHEMA = {
    "type": "object",
    "required": ["intent", "changes", "question", "pack"],
    "properties": {
        "intent": {"type": "string", "enum": ["update", "question", "pack", "unknown"]},
        "changes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["item", "state"],
                "properties": {"item": {"type": "string"}, "state": {"type": "string", "enum": list(STATES)}},
            },
        },
        "question": {
            "type": ["object", "null"],
            "required": ["kind", "item"],  # without this the model sometimes left out the item
            "properties": {
                "kind": {"type": "string", "enum": list(QUESTION_KINDS)},
                "item": {"type": "string"},
            },
        },
        "pack": {
            "type": ["object", "null"],
            "required": ["store", "item", "size", "unit"],
            "properties": {
                "store": {"type": ["string", "null"]},
                "item": {"type": "string"},
                "size": {"type": "number"},
                "unit": {"type": "string", "enum": list(PACK_UNITS)},
            },
        },
    },
}

# Examples use made-up items, not the eval set's messages, so the eval stays a fair test.
RULES = """You turn a household pantry message into JSON.

intent "update": the message says what we have, are low on, or have run out of.
  For each item give a state:
  - "have": bought it, got it, restocked, there is plenty.
  - "low": used some or most of it, running low, almost gone, half left.
  - "out": finished it, used it all up, ran out, none left, threw it away.
intent "question": asking about the pantry. kind "have" for "do we have X?" / "any X left?",
  kind "cheapest" for "where is X cheapest?". About the whole pantry, with item "": kind "list_all"
  for "what do we have?", "list_low" for "what's running low?", "list_out" for "what are we out of?".
  A question never has changes.
intent "pack": the message tells the pack size of an item at a store ("<store> <item> is/are <size>",
  "the <item> at <store> is a <size> <unit> bag"). pack: store (null if none is named), item, size
  (a number), unit: one of each, g, kg, oz, lb, ml, L, fl oz. A count ("12", "a dozen") is "each".
intent "unknown": anything else (greetings, chat, requests Kirani can't do).

Item names: short, lowercase, no amounts or containers ("the jar of honey" -> "honey").
Use a tracked name (listed below) only when the message means the very same item, just spelled
differently or in another language: tracked "elaichi", message "cardamom" -> "elaichi";
tracked "chana dal", message "chana daal" -> "chana dal".
Different kinds or varieties are different items; keep the name from the message:
"masoor dal" is not "chana dal", "brown sugar" is not "sugar", "jasmine rice" is not "rice".

Examples:
"finished the oats, bought apples" -> update: oats out, apples have
"used most of the yogurt" -> update: yogurt low
"half a bag of lentils left" -> update: lentils low
"any butter left?" -> question: have, butter
"what's in the cupboard?" -> question: list_all
"what have we run out of?" -> question: list_out
"the Lidl yogurt is 500 g" -> pack: Lidl, yogurt, 500, g
"hi there" -> unknown
"""


# Fix asks for edits, and Python applies them to the draft (ADR 0018), so items the
# correction doesn't mention can't be lost.
FIX_SCHEMA = {
    "type": "object",
    "required": ["edits"],
    "properties": {
        "edits": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["action", "item"],
                "properties": {
                    "action": {"type": "string", "enum": ["set", "remove", "rename"]},
                    "item": {"type": "string"},
                    "state": {"type": "string", "enum": list(STATES)},
                    "new_name": {"type": "string"},
                },
            },
        }
    },
}

# Examples use made-up items, not the eval set's fixes.
FIX_RULES = """You turn a correction to a draft of household pantry changes into a list of edits.
Edits:
- {"action": "set", "item": X, "state": S}: change X's state, or add X if it's not in the draft
  (state "have" if none is given). States: "have" (bought, plenty), "low" (some or half left),
  "out" (finished, none left).
- {"action": "remove", "item": X}: take X out of the draft ("remove", "drop", "forget", "not X").
- {"action": "rename", "item": X, "new_name": Y}: X was the wrong item; it should be Y, same state
  ("it's Y not X", "I meant Y").
Only list what the correction asks for; items it doesn't mention stay as they are.
Item names: short, lowercase. Use a tracked name only for the very same item.

Examples:
Draft: oats: out, apples: have. Correction: "apples are low, not have" -> set apples low
Draft: yogurt: low. Correction: "remove the yogurt, add honey" -> remove yogurt; set honey have
Draft: lentils: out. Correction: "it was chickpeas, not lentils" -> rename lentils to chickpeas
"""

# Words that are never an item: states (the model once made an item called "low") and JSON
# values (receipt matching once named an item "false").
NOT_ITEM_NAMES = {*STATES, "finished", "none", "empty", "true", "false", "null"}


class BadReplyError(Exception):
    """The model's reply failed a check."""


class CouldNotParseError(Exception):
    """Two bad replies in a row: ask the user to rephrase (design §8)."""


@dataclass(frozen=True)
class Question:
    kind: str  # have / cheapest / list_all / list_low / list_out
    item: str


@dataclass(frozen=True)
class Edit:
    action: str  # set / remove / rename
    item: str
    state: str | None = None
    new_name: str | None = None


@dataclass(frozen=True)
class PackSize:
    store: str | None  # None: no store named (ADR 0027)
    item: str
    size: Decimal
    unit: str  # one of PACK_UNITS


@dataclass(frozen=True)
class ParsedMessage:
    intent: str  # update / question / pack / unknown
    changes: list[Change]
    question: Question | None
    pack: PackSize | None = None


def build_prompt(message: str, known_items: list[str]) -> str:
    known = ", ".join(known_items) if known_items else "(none yet)"
    return f"{RULES}\nItems we already track: {known}\n\nMessage: {message}"


def load_object(raw: str) -> dict:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise BadReplyError(f"not JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise BadReplyError("not a JSON object")
    return data


def check_reply(raw: str) -> ParsedMessage:
    """Check the model's JSON; raise BadReplyError if anything is off."""
    data = load_object(raw)
    intent = data.get("intent")
    if intent == "update":
        return ParsedMessage("update", _check_changes(data.get("changes")), None)
    if intent == "question":
        # Changes are dropped on purpose: a question must never change the pantry.
        return ParsedMessage("question", [], _check_question(data.get("question")))
    if intent == "pack":
        return ParsedMessage("pack", [], None, _check_pack(data.get("pack")))
    if intent == "unknown":
        return ParsedMessage("unknown", [], None)
    raise BadReplyError(f"unexpected intent: {intent!r}")


def _check_changes(changes: object, allow_empty: bool = False) -> list[Change]:
    if not isinstance(changes, list):
        raise BadReplyError("changes missing")
    if not changes and not allow_empty:
        raise BadReplyError("update without changes")
    by_name: dict[str, str] = {}
    for change in changes:
        if not isinstance(change, dict):
            raise BadReplyError("change is not an object")
        name = check_name(change.get("item"))
        state = change.get("state")
        if state not in STATES:
            raise BadReplyError(f"bad state: {state!r}")
        by_name.pop(name, None)  # same item twice: the later mention wins
        by_name[name] = state
    return [Change(name, state) for name, state in by_name.items()]


def check_name(raw: object) -> str:
    name = normalize_name(str(raw or ""))
    if not name:
        raise BadReplyError("empty item name")
    if name in NOT_ITEM_NAMES:
        raise BadReplyError(f"{name!r} is a state, not an item")
    return name


def _check_pack(pack: object) -> PackSize:
    if not isinstance(pack, dict):
        raise BadReplyError("pack missing")
    unit = UNITS.get(str(pack.get("unit", "")).strip().lower())  # "ct" → each, as on receipts
    if unit is None:
        raise BadReplyError(f"unknown unit {pack.get('unit')!r}: use one of {', '.join(PACK_UNITS)}")
    size = pack.get("size")
    try:
        amount = Decimal(str(size))
    except InvalidOperation as exc:
        raise BadReplyError(f"size {size!r} is not a number") from exc
    if not amount.is_finite() or not 0 < amount < 1_000_000:  # the table holds up to 7 digits
        raise BadReplyError(f"size {size!r} must be above 0")
    store = " ".join(str(pack.get("store") or "").split()) or None
    return PackSize(store, check_name(pack.get("item")), amount, unit)


def _check_question(question: object) -> Question:
    if not isinstance(question, dict):
        raise BadReplyError("question missing")
    kind, item = question.get("kind"), normalize_name(str(question.get("item", "")))
    if kind in LIST_KINDS:
        return Question(kind, "")  # the model sometimes names one anyway ("pantry contents")
    if kind not in QUESTION_KINDS or not item:
        raise BadReplyError(f"bad question: {question!r}")
    return Question(kind, item)


def parse_message(
    message: str, known_items: list[str], ask: Callable[[str, dict], str] = ask_model
) -> ParsedMessage:
    """Ask the model, check the reply, retry once on a bad reply (design §8)."""
    return ask_twice(build_prompt(message, known_items), TEXT_SCHEMA, check_reply, ask)


def build_fix_prompt(correction: str, current: list[Change], known_items: list[str]) -> str:
    known = ", ".join(known_items) if known_items else "(none yet)"
    draft = "\n".join(f"- {c.item}: {c.state}" for c in current)
    return f'{FIX_RULES}\nItems we already track: {known}\n\nDraft:\n{draft}\n\nCorrection: "{correction}"'


def check_fix_reply(raw: str) -> list[Edit]:
    edits = load_object(raw).get("edits")
    if not isinstance(edits, list):
        raise BadReplyError("edits missing")
    checked = []
    for edit in edits:
        if not isinstance(edit, dict):
            raise BadReplyError("edit is not an object")
        action, state = edit.get("action"), edit.get("state")
        if action not in ("set", "remove", "rename"):
            raise BadReplyError(f"unknown edit action: {action!r}")
        if state is not None and state not in STATES:
            raise BadReplyError(f"bad state: {state!r}")
        new_name = check_name(edit.get("new_name")) if action == "rename" else None
        checked.append(Edit(action, check_name(edit.get("item")), state, new_name))
    return checked


def apply_edits(current: list[Change], edits: list[Edit]) -> list[Change]:
    """Python applies the edits, so every item the correction didn't mention is kept as it was."""
    result = {c.item: c.state for c in current}  # dicts keep insertion order
    for edit in edits:
        if edit.action == "remove":
            result.pop(edit.item, None)  # removing something not in the draft: nothing to do
        elif edit.action == "rename":
            if edit.item not in result:
                raise BadReplyError(f"can't rename {edit.item!r}: it's not in the draft")
            # Rebuild so the new name takes the old one's place in the list.
            new_name = edit.new_name or edit.item  # always set for rename (check_fix_reply)
            result = {(new_name if k == edit.item else k): v for k, v in result.items()}
        elif edit.item in result:
            if edit.state is None:
                raise BadReplyError(f"no state given for {edit.item!r}")
            result[edit.item] = edit.state
        else:
            result[edit.item] = edit.state or "have"  # a new item with no state was bought
    return [Change(item, state) for item, state in result.items()]


def parse_fix(
    correction: str,
    current: list[Change],
    known_items: list[str],
    ask: Callable[[str, dict], str] = ask_model,
) -> list[Change]:
    """Fix: the draft + the user's correction → the corrected list of changes."""
    return ask_twice(
        build_fix_prompt(correction, current, known_items),
        FIX_SCHEMA,
        lambda raw: apply_edits(current, check_fix_reply(raw)),
        ask,
    )


def ask_twice[T](prompt: str, schema: dict, check: Callable[[str], T], ask: Callable[[str, dict], str]) -> T:
    try:
        return check(ask(prompt, schema))
    except BadReplyError as exc:
        # At temperature 0 the same prompt gives the same reply, so the retry says what was wrong.
        retry = f"{prompt}\n\nYour previous reply was rejected: {exc}. Reply again, fixing that."
    try:
        return check(ask(retry, schema))
    except BadReplyError as exc:
        raise CouldNotParseError(str(exc)) from exc
