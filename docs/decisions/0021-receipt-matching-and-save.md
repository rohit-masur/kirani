# 0021 — Receipt matching, Save and Undo

- **Date:** 2026-12-03
- **Status:** accepted; skip rule amended 2026-12-07 (below)

## Context
Design §8–9 say receipt lines are matched to pantry items (aliases first, then the model) and that
Save writes the purchase log. Slice 5c needed the details.

## Options
- Lines that aren't pantry items (flowers, gift cards, clothes, fees):
  1. The model suggests skipping them; the draft shows them as skipped.
  2. Every line becomes an item unless the person skips it with Fix.
- Buttons after a receipt is saved:
  1. Undo only: receipts are reviewed before Save.
  2. Undo and Fix, as for text updates: more code (fixing a saved purchase log and aliases).
- A real-model check of matching:
  1. Now: expected items for the 5 saved receipts, scored by `eval/receipts.py`.
  2. Later, from real use.
- Smaller points, each the recommendation the owner accepted: how stores and aliases are keyed,
  repeated items, how Undo keeps a deleted receipt, item units.

## Decision
- The model marks lines that aren't pantry items; they show as "skipped" in the draft, are kept in
  the purchase log, and create or change no item. Household supplies count as pantry items (design §9).
- A saved receipt's reply has Undo only. To correct a saved receipt: Undo, then send it again.
- `eval/receipts.py` scores matching against expected items the owner confirmed (kept outside git
  with the receipts).
- Stores are matched by name, ignoring case; an unknown store is created on Save.
- Aliases are per store, keyed by the printed text ignoring case and extra spaces. An alias stores
  the item, or that the line is skipped, plus the pack size if known.
- Two lines for the same item: one "in stock" change; both lines go in the purchase log.
- Undo deletes the receipt and its lines and keeps a full copy in the change log, so undoing the
  undo rebuilds it with the same rule as every other undo.
- `items.unit` stays empty until slice 6 (ADR 0015).

## Why
The model's "not a pantry item" call was right in the spike (roses, a gift card), so suggesting the
skip saves a fix on most receipts while still showing every line. Undo-only keeps Save simple
because the review happens before saving. The eval gives a number for the spike's weakest spot
(4 of 14 abbreviated names wrong) before relying on it.
*(Claude's summary of the trade-offs; confirmed by the owner on 2026-12-10.)*

## Amendment (2026-12-07): skip only what is clearly not a pantry item
The eval on 9 receipts (4 new: a restaurant, fuel, a Safeway trip with fees, Whole Foods) scored
matching 25/39. The model skipped real food (blueberries, grapes, soda, cupcakes) and pulled
similar items onto tracked names (Greek yogurt -> dahi, bread -> atta). The owner approved five fixes:
- Lines are pantry items unless clearly not (restaurant dishes, fees, deposits, gift cards, fuel,
  flowers, clothes, electronics, and medicine: the owner's call, 2026-12-07); when unsure, an item.
  Wrongly skipping food you bought is worse than an extra item you can Fix.
- Tracked names are used only for the very same item; similar items keep their own name.
- Receipt reading: a weight line ("WT 2.54 lb @ $0.59 /lb") is the item's pack size, not a new line.
- An unknown unit drops only the pack size instead of rejecting the reading (Whole Foods "12PK"
  failed the whole receipt); "PK" now means "each".
- "true", "false" and "null" are refused as item names (the model named an item "false").

Result: reading 9/9 receipts (was 8/9); matching 27/39 (was 25/39). Real food is no longer skipped,
but restaurant dishes are now often named as items (paneer, naan) and brands slip through
("fage", "lindor chocolate sticks"). Weight lines are still read as extra lines.
Options weighed next: (1) a receipt-kind field (grocery / restaurant / fuel / other), skipping
every line of a non-grocery receipt in Python, plus Python merging weight lines; (2) more prompt
tuning; (3) accept as is. **The owner chose (3):** the draft review, Fix and store aliases correct
the rest (a restaurant receipt can simply be cancelled). Option 1 stays the first thing to try if
real use shows too many fixes.
