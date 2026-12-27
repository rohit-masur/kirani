# 0025 — Fixing a receipt draft: what can change, and remembering store names

- **Date:** 2026-12-08
- **Status:** accepted

## Context
Slice 5d adds Fix to a receipt draft. ADR 0020 settled the flow (one correction per tap; the draft
comes back with Save · Fix · Cancel) and ADR 0018 the method (the model returns edits, Python
applies them). Still open: what a correction may change, and review finding 7: stores are matched
by name ignoring capitals only, so a receipt printing "COSTCO WHOLESALE" shows "(new store)" next
to an existing "Costco" and would create a second store on Save.

## Options
- What a Fix can change:
  1. Which item a line is (or skipped, or unknown), the store, the date.
  2. Also prices, discounts, quantities, pack sizes and the total.
  3. Lines only.
- Recognizing a store printed under another name:
  1. Fix the store once; Kirani remembers the printed name as another name for that store
     (a new table, migration 0006), so the next receipt is matched automatically.
  2. The model picks from the known stores while reading.
  3. Fix it each time; nothing remembered.

## Decision
- A Fix changes which item a line is, skips or un-skips it, or marks it unknown; and the store
  and the date. A misread price or total: Cancel and send a clearer photo.
- A store fix is remembered: the printed name becomes another name for that store.
- Built in two steps: 5d-1 line fixes (with a real-model check of typical corrections), 5d-2
  store and date fixes and the store names table.

Smaller points, Claude's calls:
- The model returns edits by line number: `{"action": "item", "line": 3, "item": "salad kit"}`,
  `{"action": "skip", "line": 5}`, `{"action": "unknown", "line": 2}`. Python checks the line
  exists and the name follows the same rules as text updates, then redraws the draft.
- Tapping Fix shows the draft again with the prompt underneath and a Cancel button, since the
  bot replaces the draft message with the reply. /cancel during a receipt fix ends the fix only;
  the draft stays, with its buttons.
- The eval's fix cases are made up (no real receipts), so they are kept in git
  (`eval/receipt_fix.py`). Result on qwen3.5:4b: 10/10 corrections right, about 9 s each (the first
  run was 9/10; the rules now say naming an item also keeps a skipped line). With 5 store and date
  cases added in 5d-2: 15/15, about 10 s each.
- A fixed date may not be in the future, but may be older than 60 days (the person typed it).
- Fixing the store doesn't re-match the lines with that store's aliases: every line was already
  shown, and any line can be fixed.
- A known store shows under its own name in the draft ("Costco", not the printed "COSTCO
  WHOLESALE"). Undo of a receipt leaves learned store names, like aliases.

## Why
Item names are where reading goes wrong (numbers were right on 9 of 9 receipts), so the model's
job stays small and checkable. Remembering store names works like item aliases: fix once, right
from then on, without letting the model merge two different stores.
*(Claude's summary of the trade-offs; confirmed by the owner on 2026-12-10.)*
