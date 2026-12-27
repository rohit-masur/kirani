"""Read every receipt two ways and save the answers and timings.

  A: photo -> vision model (qwen3.5:4b)
  B: photo -> Tesseract OCR -> text model (qwen3:8b)

Run on the server:  python3 read_receipts.py ~/kirani-spike [A|B]   (both if omitted)
That folder holds images/ and expected/ (expected/<receipt>.json lists the receipt's images).
Answers go to results/<receipt>.<A|B>.json.
"""

import base64
import json
import subprocess
import sys
import time
from pathlib import Path

from common import RECEIPT_RULES, RECEIPT_SCHEMA, chat

VISION_MODEL = "qwen3.5:4b"
TEXT_MODEL = "qwen3:8b"


def ocr(image: Path) -> str:
    # --psm 4: "a single column of text of variable sizes", which is what a receipt is.
    result = subprocess.run(
        ["tesseract", str(image), "stdout", "--psm", "4"], capture_output=True, text=True, check=True
    )
    return result.stdout


def warm_up(model: str) -> float:
    """Load the model into memory first, so the load time isn't counted as reading time."""
    _, seconds = chat(model, "Reply with OK.")
    return seconds


def read_a(images: list[Path]) -> dict:
    b64 = [base64.b64encode(p.read_bytes()).decode() for p in images]
    prompt = RECEIPT_RULES + f"\nThe {len(images)} image(s) are the pages of one receipt, in order."
    text, seconds = chat(VISION_MODEL, prompt, b64, RECEIPT_SCHEMA)
    return {"approach": "A", "model": VISION_MODEL, "seconds": round(seconds, 1), "raw": text}


def read_b(images: list[Path]) -> dict:
    start = time.monotonic()
    ocr_text = "\n\n--- next page ---\n\n".join(ocr(p) for p in images)
    ocr_seconds = time.monotonic() - start
    prompt = RECEIPT_RULES + "\nThe receipt text below was read by OCR and may contain mistakes.\n\n" + ocr_text
    text, seconds = chat(TEXT_MODEL, prompt, None, RECEIPT_SCHEMA)
    return {"approach": "B", "model": TEXT_MODEL, "seconds": round(ocr_seconds + seconds, 1),
            "ocr_seconds": round(ocr_seconds, 1), "ocr_text": ocr_text, "raw": text}


def main(base: Path, only: str | None = None) -> None:
    results = base / "results"
    results.mkdir(exist_ok=True)
    receipts = sorted((base / "expected").glob("*.json"))
    # One approach at a time, so each model stays loaded for all its receipts.
    for approach, read in (("A", read_a), ("B", read_b)):
        if only and approach != only:
            continue
        model = VISION_MODEL if approach == "A" else TEXT_MODEL
        print(f"Loading {model}: {warm_up(model):.1f}s")
        for path in receipts:
            images = [base / "images" / name for name in json.loads(path.read_text())["images"]]
            try:
                answer = read(images)
            except Exception as exc:  # a spike: record the failure and carry on
                answer = {"approach": approach, "error": repr(exc)}
            (results / f"{path.stem}.{approach}.json").write_text(json.dumps(answer, indent=2))
            print(f"{path.stem} {approach}: {answer.get('seconds', 'error')}s")


if __name__ == "__main__":
    main(Path(sys.argv[1]).expanduser(), sys.argv[2] if len(sys.argv) > 2 else None)
