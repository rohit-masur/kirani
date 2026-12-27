"""Shared bits for the receipt spike: the Ollama call, the receipt schema and the prompt.

Throwaway code (design §14, slice 2). Standard library only, so it runs on the server without a venv.
"""

import json
import time
import urllib.error
import urllib.request
from typing import Any

OLLAMA_URL = "http://localhost:11434/api/chat"

# Design §8's receipt format, plus discount, subtotal and tax (see README: findings).
RECEIPT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["store", "date", "subtotal", "tax", "total", "lines"],
    "properties": {
        "store": {"type": "string"},
        "date": {"type": "string", "description": "YYYY-MM-DD"},
        "subtotal": {"type": ["number", "null"]},
        "tax": {"type": ["number", "null"]},
        "total": {"type": "number"},
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["raw_text", "quantity", "pack_size", "pack_unit", "line_price", "discount"],
                "properties": {
                    "raw_text": {"type": "string"},
                    "quantity": {"type": "number"},
                    "pack_size": {"type": ["number", "null"]},
                    "pack_unit": {"type": ["string", "null"]},
                    "line_price": {"type": "number"},
                    "discount": {"type": "number"},
                },
            },
        },
    },
}

RECEIPT_RULES = """You read grocery receipts. Return JSON only.
- store: the chain name, e.g. "Costco", "Safeway".
- date: the purchase date as YYYY-MM-DD. US receipts write month/day/year, often with a two-digit
  year: "3/7/25" is 2025-03-07, "11/04/2027" is 2027-11-04.
- subtotal, tax, total: as printed (null if not printed).
- lines: one entry per purchased item, in printed order.
  - raw_text: the item name exactly as printed, without the item number.
  - line_price: the amount charged for the whole line (the right-hand amount), before any discount.
    Never the per-unit or per-pound price:
    "2 x $2.50 ... $5.00" -> quantity 2, line_price 5.00.
    "NET 1.20 lb @ $2.99/lb ... $3.59" -> quantity 1, pack_size 1.2, pack_unit "lb", line_price 3.59.
  - Lines with no price of their own (options such as "Regular", "No onion", "Large") are not items.
  - discount lines ("Member Savings", "Instant Savings", amounts like -0.13 under an item) are NOT
    items: put the amount, as a positive number, in "discount" of the item above. Otherwise 0.
  - quantity: 1 unless the receipt shows a quantity.
  - pack_size and pack_unit when a size is printed anywhere in the name ("48Z" = 48 oz,
    "24CT" = 24 each, "1.5kg" = 1.5 kg, "12oz" = 12 oz), or a weight is printed under it. Otherwise null.
    Keep the number and unit exactly as printed; never convert units ("250g" stays 250 g, not lb).
- Do not list subtotal, tax, total, payment, savings summary or points lines as items."""


def chat(model: str, prompt: str, images_b64: list[str] | None = None,
         schema: dict[str, Any] | None = None) -> tuple[str, float]:
    """One Ollama chat call. Returns (reply text, seconds taken)."""
    message: dict[str, Any] = {"role": "user", "content": prompt}
    if images_b64:
        message["images"] = images_b64
    body: dict[str, Any] = {
        "model": model,
        "messages": [message],
        "stream": False,
        "think": False,  # quick parsing, no reasoning trace (CLAUDE.md)
        # temperature 0: same input, same answer, so runs are comparable.
        # num_ctx: Ollama's default of 4096 tokens is too small for two receipt pages (~4200).
        "options": {"temperature": 0, "num_ctx": 8192},
        "keep_alive": "10m",
    }
    if schema:
        body["format"] = schema
    request = urllib.request.Request(
        OLLAMA_URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )
    start = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=900) as response:
            reply = json.load(response)
    except urllib.error.HTTPError as exc:
        # Ollama explains a 400 in the response body; keep it.
        raise RuntimeError(f"Ollama {exc.code}: {exc.read().decode()[:500]}") from exc
    return reply["message"]["content"], time.monotonic() - start
