# 0015 — Free-text updates: unknown items, new-item units, draft owners, eval set

- **Date:** 2026-12-02
- **Status:** accepted

## Context
Slice 3 (free-text pantry updates) raised four questions the design didn't answer.

## Options
- "Do we have X?" when X has never been logged:
  1. "I don't know about X yet": honest, avoids a confident wrong "no".
  2. "No": simpler, but wrong before the pantry is filled in.
- Unit of a new item created from free text (`items.unit`, used for price comparison):
  1. Leave it empty until receipts or price comparison need it.
  2. Default to "each": always filled, often wrong.
  3. The model guesses: usually right, one more field to check.
- Who can Save / Cancel a draft:
  1. Only its creator; anyone else's draft answers 404 (as with jobs).
  2. Either user.
- English vs Hindi names ("cumin" when "jeera" is tracked). A test of 7 such pairs: the current
  prompt matched 1, a prompt with a translation rule matched 2.
  1. Learned aliases (fix once, remembered): reliable, needs a new table.
  2. Add the translation rule: small gain.
  3. Leave it: occasional duplicate items; the draft shows the new name, so it can be cancelled.
- A real-model check for free text:
  1. `eval/free_text.py` now: ~15 saved messages with expected results, run on purpose.
  2. Later.

## Decision
"I don't know about X yet" for unknown items. New items get no unit (`items.unit` is nullable)
until slices 5–6 set one. Only a draft's creator can save or cancel it. `eval/free_text.py`
is added in slice 3. English/Hindi name pairs are left as they are for now; revisit if
duplicates actually bother us.

## Why
Each choice avoids a confident wrong answer or a guess that has to be undone later, and the eval
set shows whether prompt changes help (the spike got 3 of 5 messages right).
