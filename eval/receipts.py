"""Real-model check of receipt reading (design §16, ADR 0014, 0020). Run on purpose, not with pytest.

Uses the saved receipts outside git: ~/kirani-receipts/expected/*.json (the right answers, each
listing its images) and ~/kirani-receipts/images/. From the Mac, with a tunnel to the server:
    ssh -N -L 11435:localhost:11434 server &
    .venv/bin/python eval/receipts.py --ollama http://localhost:11435 --telegram-size

--telegram-size first shrinks each photo the way Telegram does (1280 px JPEG), using the Mac's `sips`.
--match-only skips reading and scores only matching: the printed names in expected/ against
~/kirani-receipts/expected_items.json (ADR 0021). A full run scores both.
"""

import argparse
import base64
import json
import subprocess
import sys
import tempfile
import time
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from kirani_server import model
from kirani_server.matching import model_matches
from kirani_server.parsing import CouldNotParseError
from kirani_server.receipts import Receipt, read_receipt


def load_photo(path: Path, telegram_size: bool, scratch: Path) -> str:
    if telegram_size:
        small = scratch / (path.stem + ".jpg")
        subprocess.run(
            [
                "sips",
                "-s",
                "format",
                "jpeg",
                "-s",
                "formatOptions",
                "80",
                "-Z",
                "1280",
                str(path),
                "--out",
                str(small),
            ],
            check=True,
            capture_output=True,
        )
        path = small
    return base64.b64encode(path.read_bytes()).decode()


def lines_found(expected: list[dict], got: Receipt) -> int:
    """Expected lines that have a line with the same price (the spike's main measure)."""
    prices = [line.line_price for line in got.lines]
    found = 0
    for line in expected:
        price = Decimal(str(line["line_price"])).quantize(Decimal("0.01"))
        if price in prices:
            prices.remove(price)
            found += 1
    return found


def score(expected: dict, got: Receipt) -> list[str]:
    return [
        "ok" if expected["store"].lower() in got.store.lower() else f"x {got.store}",
        "ok"
        if got.date.isoformat() == expected["date"]
        else f"x {got.date}{' (unclear)' if got.date_unclear else ''}",
        "ok" if got.total == Decimal(str(expected["total"])).quantize(Decimal("0.01")) else f"x {got.total}",
        f"{lines_found(expected['lines'], got)}/{len(expected['lines'])} (read {len(got.lines)})",
        "yes" if got.adds_up else "no",
    ]


# Items "already tracked" when matching, so reusing a tracked name is tested too.
KNOWN_ITEMS = ["milk", "bread", "eggs", "tomatoes", "dahi", "chocolate", "toor dal", "atta"]


def score_matching(receipts: Path) -> None:
    """Match each receipt's printed names (as expected, so reading mistakes don't count here)."""
    wanted = json.loads((receipts / "expected_items.json").read_text())
    right = total = 0
    print("\nreceipt | printed | expected | model said")
    print("--- | --- | --- | ---")
    for path in sorted((receipts / "expected").glob("*.json")):
        printed = [line["raw_text"] for line in json.loads(path.read_text())["lines"]]
        start = time.monotonic()
        try:
            got = model_matches(printed, KNOWN_ITEMS)
        except CouldNotParseError as exc:
            print(f"{path.stem} | could not match: {exc}")
            continue
        for raw, ok, said in zip(printed, wanted[path.stem], got, strict=True):
            said_text = said or "skip"
            if ok != ["?"]:  # unknown expected item: shown, not scored
                total += 1
                right += said_text in ok
            mark = "" if ok == ["?"] or said_text in ok else "  <- wrong"
            print(f"{path.stem} | {raw} | {' / '.join(ok)} | {said_text}{mark}")
        print(f"{path.stem} | ({time.monotonic() - start:.0f} s)")
    print(f"\nMatching: {right}/{total} right")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ollama", default=model.OLLAMA_URL)
    parser.add_argument("--receipts", type=Path, default=Path("~/kirani-receipts").expanduser())
    parser.add_argument("--telegram-size", action="store_true")
    parser.add_argument("--match-only", action="store_true")
    args = parser.parse_args()
    model.OLLAMA_URL = args.ollama
    if not args.match_only:
        score_reading(args)
    score_matching(args.receipts)


def score_reading(args: argparse.Namespace) -> None:
    print("receipt | seconds | store | date | total | lines | adds up")
    print("--- | --- | --- | --- | --- | --- | ---")
    with tempfile.TemporaryDirectory() as scratch:
        for path in sorted((args.receipts / "expected").glob("*.json")):
            expected = json.loads(path.read_text())
            photos = [
                load_photo(args.receipts / "images" / name, args.telegram_size, Path(scratch))
                for name in expected["images"]
            ]
            # "Sent" the day after the purchase, so the 60-day check doesn't flag old test receipts.
            sent_on = date.fromisoformat(expected["date"]) + timedelta(days=1)
            start = time.monotonic()
            try:
                row = score(expected, read_receipt(photos, sent_on))
            except CouldNotParseError as exc:
                row = [f"could not read: {exc}"]
            print(" | ".join([path.stem, f"{time.monotonic() - start:.0f}", *row]))


if __name__ == "__main__":
    main()
