"""Real-model check of free-text parsing (design §16, ADR 0015). Run on purpose, not with pytest.

From the Mac, with a tunnel to the server's Ollama (the Mac's own Ollama already uses 11434):
    ssh -N -L 11435:localhost:11434 server &
    .venv/bin/python eval/free_text.py --ollama http://localhost:11435
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from kirani_server import model
from kirani_server.pantry import Change
from kirani_server.parsing import CouldNotParseError, ParsedMessage, parse_fix, parse_message

# Items "already tracked" when the eval runs, so name reuse is tested too.
KNOWN_ITEMS = [
    "milk",
    "rice",
    "tomatoes",
    "coffee",
    "olive oil",
    "toor dal",
    "jeera",
    "atta",
    "basmati rice",
    "sona masoori rice",
]

# (message, expected). Updates: {item: state}. Questions: ("have" | "cheapest", item), or (list kind, "").
# Pack sizes: ("pack", store or None, item, size, unit). Else "unknown".
# None of these appear among the prompt's examples, so the prompt can't simply copy them.
CASES: list[tuple[str, object]] = [
    ("out of milk", {"milk": "out"}),
    ("we finished the rice", {"rice": "out"}),
    ("used half the can of tomatoes, had guests", {"tomatoes": "low"}),
    ("bought eggs and bread", {"eggs": "have", "bread": "have"}),
    ("running low on coffee", {"coffee": "low"}),
    ("got paneer, spinach and onions", {"paneer": "have", "spinach": "have", "onions": "have"}),
    ("no more sugar", {"sugar": "out"}),
    ("threw away the old cilantro", {"cilantro": "out"}),
    ("almost out of olive oil", {"olive oil": "low"}),
    ("restocked toilet paper and dish soap", {"toilet paper": "have", "dish soap": "have"}),
    ("milk is low and we're out of bread", {"milk": "low", "bread": "out"}),
    ("do we have rice?", ("have", "rice")),
    ("is there any ghee left", ("have", "ghee")),
    ("where are eggs cheapest?", ("cheapest", "eggs")),
    ("thanks!", "unknown"),
    ("what's the weather tomorrow", "unknown"),
    # Indian groceries: Hindi names, dals and spices, and names we already track spelled differently.
    ("out of methi", {"methi": "out"}),
    ("used up the urad dal", {"urad dal": "out"}),
    ("bought besan, sooji and poha", {"besan": "have", "sooji": "have", "poha": "have"}),
    ("running low on toor daal", {"toor dal": "low"}),  # spelling differs from the tracked name
    ("half packet of jeera left", {"jeera": "low"}),
    ("we're out of cumin", {"jeera": "out"}),  # known miss: English name for a tracked Hindi one (ADR 0015)
    ("finished the ghee jar", {"ghee": "out"}),
    ("got fresh curry leaves and coriander", {"curry leaves": "have", "coriander": "have"}),
    ("paneer is almost over", {"paneer": "low"}),
    ("threw away the spoiled dahi", {"dahi": "out"}),
    ("restocked haldi and garam masala", {"haldi": "have", "garam masala": "have"}),
    ("atta is low, need to buy more", {"atta": "low"}),
    ("do we have moong dal?", ("have", "moong dal")),
    ("where is basmati rice cheapest", ("cheapest", "basmati rice")),
    ("which store has the cheapest atta?", ("cheapest", "atta")),
    ("where should I buy toor dal", ("cheapest", "toor dal")),
    ("best price for olive oil?", ("cheapest", "olive oil")),
    ("what do we have in pantry", ("list_all", "")),
    ("show me everything", ("list_all", "")),
    ("what is running low?", ("list_low", "")),
    ("what are we out of?", ("list_out", "")),
    ("which things are almost finished", ("list_low", "")),
    ("do we have rice in the pantry?", ("have", "rice")),  # one item, not the whole list
    ("costco eggs are 24", ("pack", "costco", "eggs", 24, "each")),
    ("the atta at apni mandi is a 20 lb bag", ("pack", "apni mandi", "atta", 20, "lb")),
    ("safeway milk is 1 gallon, so 128 fl oz", ("pack", "safeway", "milk", 128, "fl oz")),
    ("bananas are 3 lb", ("pack", None, "bananas", 3, "lb")),
    ("the costco paneer is 2 kg", ("pack", "costco", "paneer", 2, "kg")),
    ("toor dal from apni mandi comes in 4 lb packs", ("pack", "apni mandi", "toor dal", 4, "lb")),
    ("eggs at safeway are a dozen", ("pack", "safeway", "eggs", 12, "each")),
    ("we have 24 eggs", {"eggs": "have"}),
    # Rice varieties: all three are tracked, so short forms and spellings must pick the right one.
    ("used up the basmati", {"basmati rice": "out"}),
    ("out of sona masuri", {"sona masoori rice": "out"}),
    ("running low on rice", {"rice": "low"}),
]


# Fix: (the draft, the correction, the expected full corrected list). Not the fix prompt's examples.
FIX_CASES: list[tuple[dict[str, str], str, dict[str, str]]] = [
    ({"milk": "out"}, "make it low, not out", {"milk": "low"}),
    ({"eggs": "have", "bread": "have"}, "remove the bread", {"eggs": "have"}),
    ({"atta": "have"}, "also add ghee", {"atta": "have", "ghee": "have"}),
    ({"besan": "have", "sooji": "have"}, "it's poha not besan", {"poha": "have", "sooji": "have"}),
    ({"toor dal": "out"}, "only low, not finished", {"toor dal": "low"}),
    ({"paneer": "have", "methi": "have"}, "methi is out actually", {"paneer": "have", "methi": "out"}),
    ({"rice": "out"}, "I meant basmati rice", {"basmati rice": "out"}),
    ({"milk": "have", "eggs": "have"}, "drop the eggs and add curd as low", {"milk": "have", "curd": "low"}),
]


def same_name(a: str, b: str) -> bool:
    """'onion' and 'onions' count as the same; anything else must match exactly."""
    return a == b or a.rstrip("s") == b.rstrip("s")


def is_right(parsed: ParsedMessage, expected: object) -> bool:
    if expected == "unknown":
        return parsed.intent == "unknown"
    if isinstance(expected, tuple) and expected[0] == "pack":
        p, (_, store, item, size, unit) = parsed.pack, expected
        return (
            parsed.intent == "pack"
            and p is not None
            and same_name(p.item, item)
            and p.size == size
            and p.unit == unit
            and (p.store or "").lower() == (store or "")
        )
    if isinstance(expected, tuple):
        q = parsed.question
        return (
            parsed.intent == "question"
            and q is not None
            and q.kind == expected[0]
            and same_name(q.item, expected[1])
        )
    assert isinstance(expected, dict)
    got = {c.item: c.state for c in parsed.changes}
    if parsed.intent != "update" or len(got) != len(expected):
        return False
    return all(any(same_name(g, e) and got[g] == s for g in got) for e, s in expected.items())


def same_changes(got: list[Change], expected: dict[str, str]) -> bool:
    found = {c.item: c.state for c in got}
    return len(found) == len(expected) and all(
        any(same_name(g, e) and found[g] == s for g in found) for e, s in expected.items()
    )


def show(parsed: ParsedMessage) -> str:
    if parsed.intent == "update":
        return ", ".join(f"{c.item} {c.state}" for c in parsed.changes)
    if parsed.question:
        return f"question {parsed.question.kind}: {parsed.question.item}"
    if parsed.pack:
        return f"pack {parsed.pack.store}: {parsed.pack.item} {parsed.pack.size} {parsed.pack.unit}"
    return parsed.intent


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ollama", default=model.OLLAMA_URL, help="Ollama address")
    model.OLLAMA_URL = parser.parse_args().ollama

    passed, times = 0, []
    for message, expected in CASES:
        start = time.monotonic()
        try:
            parsed = parse_message(message, KNOWN_ITEMS)
            ok, got = is_right(parsed, expected), show(parsed)
        except CouldNotParseError as exc:
            ok, got = False, f"could not parse ({exc})"
        times.append(time.monotonic() - start)
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'}  {times[-1]:5.1f}s  {message!r:48} -> {got}")

    print("\nFix")
    fixed = 0
    for draft, correction, expected in FIX_CASES:
        start = time.monotonic()
        current = [Change(item, state) for item, state in draft.items()]
        try:
            result = parse_fix(correction, current, KNOWN_ITEMS)
            ok, got = (
                same_changes(result, expected),
                ", ".join(f"{c.item} {c.state}" for c in result) or "(empty)",
            )
        except CouldNotParseError as exc:
            ok, got = False, f"could not parse ({exc})"
        times.append(time.monotonic() - start)
        fixed += ok
        print(f"{'PASS' if ok else 'FAIL'}  {times[-1]:5.1f}s  {correction!r:48} -> {got}")

    print(
        f"\nMessages {passed}/{len(CASES)} · fixes {fixed}/{len(FIX_CASES)} right"
        f" · median {sorted(times)[len(times) // 2]:.1f}s · slowest {max(times):.1f}s"
    )


if __name__ == "__main__":
    main()
