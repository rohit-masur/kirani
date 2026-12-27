"""Real-model check of Fix on a receipt draft (ADR 0025). Run on purpose, not with pytest.

The drafts are made up (no real receipts), so this file lives in git. From the Mac, with a tunnel
to the server's Ollama (the Mac's own Ollama already uses 11434):
    ssh -N -L 11435:localhost:11434 server &
    .venv/bin/python eval/receipt_fix.py --ollama http://localhost:11435
"""

import argparse
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from kirani_server import model
from kirani_server.parsing import CouldNotParseError
from kirani_server.receipt_fix import parse_receipt_fix

KNOWN_ITEMS = ["milk", "eggs", "atta", "toor dal", "paneer", "bananas", "dahi", "paper towels"]
KNOWN_STORES = ["Apni Mandi", "Costco", "Safeway"]
TODAY = date(2026, 12, 8)  # fixed, so "29 Nov" always means the same day

# Each line: (printed text, what the draft shows: an item, "?" or "skipped").
DRAFT = [
    ("KS ORG A2 PR", "milk"),  # 1
    ("ORG MEDITERR", "?"),  # 2
    ("KS PAPER TWL", "paper towels"),  # 3
    ("GRK YGRT 32OZ", "dahi"),  # 4
    ("FRESH ROSES", "skipped"),  # 5
    ("BNNA ORG 3LB", "bananas"),  # 6
    ("SHRIMP CKTL", "?"),  # 7
    ("BAG FEE", "skipped"),  # 8
]

# (correction, what should change: line numbers → targets, or "store" / "date"; the rest must stay).
# None of these appear among the prompt's examples. Stores compare ignoring capitals (store_fix
# matches them to a known store).
CASES: list[tuple[str, dict[int | str, str]]] = [
    ("2 is salad kit", {2: "salad kit"}),
    ("skip 7", {7: "skipped"}),
    ("line 4 is greek yogurt, not dahi", {4: "greek yogurt"}),
    ("the dahi is actually greek yogurt", {4: "greek yogurt"}),
    ("2 is a salad kit and 7 is shrimp", {2: "salad kit", 7: "shrimp"}),
    ("roses aren't skipped, they're flowers", {5: "flowers"}),
    ("not sure what 1 is", {1: "?"}),
    ("skip 3 and 6", {3: "skipped", 6: "skipped"}),
    ("7 is shrimp cocktail", {7: "shrimp cocktail"}),
    ("bananas should be skipped", {6: "skipped"}),
    ("store is Costco", {"store": "costco"}),
    ("this is from safeway", {"store": "safeway"}),
    ("date is 29 Nov", {"date": "2026-11-29"}),
    ("bought on 3 December", {"date": "2026-12-03"}),
    ("it was apni mandi on the 1st, and skip 7", {"store": "apni mandi", "date": "2026-12-01", 7: "skipped"}),
]


def proposed() -> dict:
    lines = [
        {
            "raw_text": raw,
            "quantity": "1",
            "pack_size": None,
            "pack_unit": None,
            "line_price": "1.00",
            "discount": "0",
            "item": None if shown in ("?", "skipped") else shown,
            "skipped": shown == "skipped",
            "new_item": False,
        }
        for raw, shown in DRAFT
    ]
    return {
        "store": "COSTCO WHOLESALE",
        "new_store": True,
        "date": "2026-12-08",
        "date_unclear": True,
        "lines": lines,
    }


def shown(line: dict) -> str:
    return "skipped" if line["skipped"] else line["item"] or "?"


def same_name(a: str, b: str) -> bool:
    """'salad kit' and 'salad kits' count as the same; anything else must match exactly."""
    return a == b or a.rstrip("s") == b.rstrip("s")


def outcome(draft: dict) -> dict[int | str, str]:
    lines = {n: shown(line) for n, line in enumerate(draft["lines"], 1)}
    return {"store": draft["store"].lower(), "date": draft["date"], **lines}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ollama", default=model.OLLAMA_URL, help="Ollama address")
    model.OLLAMA_URL = parser.parse_args().ollama

    passed, times = 0, []
    for correction, expected in CASES:
        start = time.monotonic()
        try:
            before = outcome(proposed())
            got = outcome(
                parse_receipt_fix(correction, proposed(), KNOWN_ITEMS, known_stores=KNOWN_STORES, today=TODAY)
            )
            want = {**before, **expected}
            ok = all(same_name(got[k], want[k]) for k in want)
            result = ", ".join(f"{k}: {got[k]}" for k in got if got[k] != before[k]) or "(nothing changed)"
        except CouldNotParseError as exc:
            ok, result = False, f"could not parse ({exc})"
        times.append(time.monotonic() - start)
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'}  {times[-1]:5.1f}s  {correction!r:44} -> {result}")

    print(
        f"\nReceipt fixes {passed}/{len(CASES)} right"
        f" · median {sorted(times)[len(times) // 2]:.1f}s · slowest {max(times):.1f}s"
    )


if __name__ == "__main__":
    main()
