# 0020 — Receipt details for slice 5

- **Date:** 2026-12-03
- **Status:** accepted

## Context
Design §9 and ADR 0014 describe receipts but left these open for slice 5.

## Options
- How the Pi sends photos to POST /receipts:
  1. Base64 text inside the JSON body: no new dependency, about a third bigger.
  2. A multipart file upload: the standard way, needs the python-multipart package.
- A 4-photo receipt can take 9–10 minutes, past the bot's 10-minute limit (ADR 0012):
  1. Receipt jobs get a 25-minute limit; text jobs keep 10.
  2. Keep 10 minutes and send late results when they arrive (slice 7's job resume).
- Rotation (sideways photos can't be detected, ADR 0014):
  1. Trust Telegram to send photos upright; reply "try a straighter photo" if reading fails.
  2. A ~7 s upside-down check per photo, asking for a new photo.
  3. Add Pillow and rotate on the server.
- Undo after saving a receipt:
  1. Undo resets the items and removes the receipt and its lines from the purchase log.
  2. Undo resets the items only; the receipt stays.
  3. No Undo for receipts.
- Smaller points, each with a recommendation the owner accepted: the date check, alias keys,
  non-grocery receipts, pack units, where photos live, how Fix works on a receipt draft, and how
  the Pi collects an album.

## Decision
- Photos go as base64 in the JSON body.
- Receipt jobs: the bot waits up to 25 minutes ("still working" still comes at 2 minutes).
- No rotation code; Telegram's photos are trusted to be upright. The eval runs on
  Telegram-sized photos first to check.
- Undo on a saved receipt resets the items and removes the receipt and its lines. Learned
  aliases stay.
- A date in the future or more than 60 days old becomes the day the receipt was sent, marked
  "date unclear" in the draft.
- Aliases key on the printed name only (no item numbers yet).
- Non-grocery receipts get no special handling: the draft shows and can be cancelled.
- Pack units are kept as printed, from a fixed list: each, g, kg, oz, lb, ml, L, fl oz.
  Converting between them is slice 6.
- Photos are kept in `/var/lib/kirani/receipts/`, owned by the `kirani` user, and never deleted.
- Fix on a receipt draft takes one correction per tap; the draft comes back with Save · Fix · Cancel.
- The Pi waits 2 seconds after an album's last photo, then sends them all together.
- Slice 5 is built in four steps, one PR each: 5a reading, 5b photos in, 5c matching and Save,
  5d fixing.

## Why
Each choice keeps v1 free of new dependencies and makes no guesses that need undoing later, while
making sure a slow receipt is never lost and a wrong receipt can be taken back in one tap.
