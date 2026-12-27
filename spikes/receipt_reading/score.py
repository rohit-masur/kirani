"""Compare the saved answers with the correct ones and print a table.

Run:  python3 score.py ~/kirani-receipts      (folder with expected/ and results/)
"""

import json
import sys
from difflib import SequenceMatcher
from pathlib import Path


def same_money(a: object, b: object) -> bool:
    return isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) < 0.005


def amount(line: dict) -> tuple[float, str]:
    """Total amount bought, e.g. (0.68, "lb") or (3, ""), however it was split.

    "0.68 lb of ginger" can be quantity 0.68 or 1 pack of 0.68 lb; both mean the same.
    """
    size = line.get("pack_size")
    unit = str(line.get("pack_unit") or "").lower().strip().rstrip("s") if size else ""
    return round((line.get("quantity") or 1) * (size or 1), 3), unit


def match_lines(expected: list[dict], got: list[dict]) -> list[tuple[dict, dict]]:
    """Pair correct lines with the model's lines of the same price, closest names first.

    Closest-first across all lines matters: several items can share a price (three 1.79 Lindt bars).
    """
    options = sorted(
        ((SequenceMatcher(None, str(g.get("raw_text")).upper(), w["raw_text"].upper()).ratio(), i, j)
         for i, w in enumerate(expected) for j, g in enumerate(got)
         if same_money(g.get("line_price"), w["line_price"])),
        reverse=True,
    )
    pairs, used_w, used_g = [], set(), set()
    for _, i, j in options:
        if i not in used_w and j not in used_g:
            pairs.append((expected[i], got[j]))
            used_w.add(i)
            used_g.add(j)
    return pairs


def score(expected: dict, answer: dict) -> dict:
    row = {"seconds": answer.get("seconds")}
    try:
        got = json.loads(answer["raw"])
    except (KeyError, json.JSONDecodeError):
        return row | {"valid": "no"}
    lines = got.get("lines", [])
    pairs = match_lines(expected["lines"], lines)
    with_discount = [w for w, _ in pairs if w["discount"]]
    net = sum((l.get("line_price") or 0) - (l.get("discount") or 0) for l in lines) + (got.get("tax") or 0)
    return row | {
        "valid": "yes",
        "store": "ok" if expected["store"].lower() in str(got.get("store")).lower() else f"x {got.get('store')}",
        "date": "ok" if got.get("date") == expected["date"] else f"x {got.get('date')}",
        "total": "ok" if same_money(got.get("total"), expected["total"]) else f"x {got.get('total')}",
        "lines": f"{len(pairs)}/{len(expected['lines'])} +{len(lines) - len(pairs)} extra",
        "names": f"{sum(SequenceMatcher(None, str(g.get('raw_text')).upper(), w['raw_text'].upper()).ratio() for w, g in pairs) / max(len(pairs), 1):.0%}",
        "discounts": f"{sum(same_money(g.get('discount'), w['discount']) for w, g in pairs if w['discount'])}/{len(with_discount)}",
        "amounts": f"{sum(amount(g) == amount(w) for w, g in pairs)}/{len(pairs)}",
        "adds up": "yes" if same_money(round(net, 2), got.get("total")) else "no",
    }


def main(base: Path) -> None:
    columns = ["receipt", "approach", "seconds", "valid", "store", "date", "total", "lines", "names", "discounts", "amounts", "adds up"]
    print(" | ".join(columns))
    print(" | ".join("---" for _ in columns))
    for path in sorted((base / "expected").glob("*.json")):
        expected = json.loads(path.read_text())
        for approach in ("A", "B"):
            result = base / "results" / f"{path.stem}.{approach}.json"
            if not result.exists():
                continue
            row = {"receipt": path.stem, "approach": approach} | score(expected, json.loads(result.read_text()))
            print(" | ".join(str(row.get(c, "")) for c in columns))


if __name__ == "__main__":
    main(Path(sys.argv[1]).expanduser())
