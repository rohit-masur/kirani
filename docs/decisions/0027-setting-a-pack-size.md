# 0027 — Setting a pack size by text ("Costco eggs are 24")

- **Date:** 2026-12-08
- **Status:** accepted

## Context
Design §9: a line without a printed pack size ("EGGS", "BANANAS") is saved without one and left
out of price comparison; "once you set it (e.g. "Costco eggs are 24"), that store's alias remembers
it for next time." Slice 6b builds that. Open: which lines get the size, whether it saves at once,
and what to do when no store is named.

## Options
- Which lines get the size:
  1. That store's lines and aliases for the item that have no size yet, past and future.
  2. All of them, overwriting printed sizes.
- Saving:
  1. At once, with Undo, like text updates (ADR 0019).
  2. Shown first, with Save / Cancel.
- No store named ("eggs are 24"):
  1. If the item's lines without a size are at one store only, use it; otherwise ask which store.
  2. Always ask.
  3. Every store.

## Decision
- The size fills that store's aliases and saved lines for the item that have no size. A printed
  size is never overwritten ("KS EGGS 18CT" stays 18).
- It saves at once; the reply says what was filled in and has an Undo button. Undo puts the sizes
  back to empty, logged like any other change, so /undo again brings them back.
- No store named: if only one store has lines of that item without a size, that store; otherwise
  "Which store? e.g. "Costco eggs are 24"".

Smaller points, Claude's calls:
- A new message intent, `pack`: store (or none), item, size, unit. Units are the receipt units
  (each, g, kg, oz, lb, ml, L, fl oz); "24" or "a dozen" means each. Python checks the size is above
  0, the item is tracked and the store is known.
- The price answer's "Not compared" line adds the hint: Tell me e.g. "Costco eggs are 24".
- No Fix button on the reply: Undo, then say it again.
- Built in two changes deployed together: 6b-1 recognizing and saving, 6b-2 Undo.

## Real-model check
`eval/free_text.py` on qwen3.5:4b, run on the server: pack-size messages 8/8 (and "we have 24
eggs" stays an update); all messages 42/44 (35/36 before); fixes 8/8. Typical time per message
13.5 s (11.8 s before). One regression: "running low on toor daal" now gives a new item "toor
daal" instead of the tracked "toor dal". It comes from the new `pack` field in the reply shape,
not the rule's wording (it stays with the rule removed, and with the field optional). **The owner
chose to accept it:** the reply shows "(new item)" and Undo or Fix corrects it. If misspelled
names show up in real use, the next step is a Python spelling check (doubled letters, a trailing
s) before saving a new name.

## Why
Filling only empty sizes can't damage what the receipt printed, while making past receipts
comparable right away. Saving at once keeps every text message working the same way. Guessing
the store only when there's one candidate saves a message without ever picking the wrong store.
*(Claude's summary of the trade-offs; confirmed by the owner on 2026-12-10.)*
