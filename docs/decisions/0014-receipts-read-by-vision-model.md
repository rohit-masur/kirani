# 0014 — Receipts are read by the vision model directly (qwen3.5:4b)

- **Date:** 2026-12-02
- **Status:** accepted

## Context
Design §8 left the receipt-reading approach to a test (slice 2). The spike
(`spikes/receipt_reading/`) compared two approaches on 5 real receipts from 4 places (Costco ×2,
Safeway, Apni Mandi, a restaurant slip): a clean PDF, crumpled photos, pen marks, a sideways photo.
Everything ran on the server (CPU only), with design §8's JSON schema, temperature 0, `"think": false`.

## Options
1. **A: photo → qwen3.5:4b** (vision). Store 5/5, total 5/5, lines 24/25, dates 3/5 (after prompt
   rules). ~2 min per photo, ~4 min for a 2-page receipt. Reads crumpled, scribbled and sideways
   photos. No extra tools.
2. **B: Tesseract OCR → qwen3:8b** (text). Store 3/5, total 3/5, lines 17/25, dates 2/5.
   ~1–1.5 min per photo. Can only be as good as its OCR: garbled the crumpled photo, failed the
   sideways one completely. Needs Tesseract on the server.

## Decision
Option A. Receipts are read by qwen3.5:4b from the photos, with:
- the receipt format extended with `discount` per line plus `subtotal` and `tax` (Safeway's Member
  Savings and Costco's tax need them);
- Ollama's context set explicitly (`num_ctx` 8192; the default 4096 is too small for two photos);
- the prompt rules from the spike (`spikes/receipt_reading/common.py`, `RECEIPT_RULES`);
- photos turned upright before reading (iPhones store them sideways plus a marker Ollama ignores).

Item names from the model are proposals only: it got 4 of 14 abbreviated names wrong, 2 of them
with high confidence. Confirmed fixes become store aliases, as design §8 already says.

## Why
A was more accurate on every measure, especially on real, crumpled photos, and the owner accepts a
few minutes per receipt for a home tool. Its remaining mistakes (hard-to-read dates, an occasional
dropped or mispriced line) are the kind Python checks catch (ADR 0006).

## For slice 5 (not decided here)
- **Date check:** a date in the future or more than ~60 days old falls back to the day the receipt
  was sent, flagged in the draft. Both wrong dates in the spike would have been caught.
- **Adds-up check:** lines − discounts + tax = total (not lines = total).
- **Item numbers:** Costco and Safeway print a stable item number per product; aliases could key on it.
- **Non-grocery receipts** (a restaurant slip was in the test set): what should Kirani do with them?
- **Rotation:** phone photos carry a "rotate me" marker that must be applied first (Telegram may
  already do this; check). Upside down: a ~7 s check by the model on a small copy caught 2/2.
  Sideways: neither Tesseract nor the model detects it (0/4). Options: trust the full reading,
  measure text-line direction with an image library (new dependency), or rotate and retry when
  the checks fail. The fallback reply "try a straighter photo" covers the rest.
- **Prompt v3 ideas (not tested):** copy what's printed and let Python interpret (date as printed,
  quantity × unit price, items-sold count), label lines by kind instead of dropping them, read
  item numbers, shorter rules in a system message.
- **Time vs the bot's 10-minute limit (ADR 0012):** expected ~2–3½ min for a 1-photo receipt,
  ~5 for 2 photos, ~9–10 for 4 (estimate), plus ~2 min per photo if the automatic retry runs.
  Long receipts can pass the bot's 10-minute give-up point while the job still finishes on the
  server. Options: a longer limit for receipts, or the bot sending late results when they arrive.
- **Telegram photo size:** the spike used 1600 px images made on the Mac. Photos sent through
  Telegram arrive recompressed (typically ~1280 px). Check accuracy at that size first.
- **Machine heat:** the server ran at 87–93 °C on average, peaking at 99 °C, under this load.
- The prompt rules were tuned on the same 5 receipts; keep scoring new receipts with the spike scripts.
