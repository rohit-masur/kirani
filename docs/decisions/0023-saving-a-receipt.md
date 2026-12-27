# 0023 — Saving a receipt: unknown lines and what the store aliases learn

- **Date:** 2026-12-07
- **Status:** accepted; the temporary /undo guard was replaced by receipt Undo in 5c-3 (ADR 0024)

## Context
Slice 5c-2 builds Save on a receipt draft. Two things weren't covered by the design or ADR 0021:
what to do with lines the model couldn't name (shown as "?"), and which saved lines teach the
store's aliases. Fix on a receipt draft only arrives in 5d, so until then a draft can only be
saved as it is or cancelled.

## Options
- Lines shown as "?":
  1. Save as unknown: the line and its price are kept, with no item, not skipped; no alias.
  2. Save as skipped: no item, price kept, and the alias learns "skip".
  3. Block Save until every line is named or skipped (only Cancel until 5d).
- Which saved lines teach the store's aliases:
  1. Every named or skipped line: Save means the person approved the draft.
  2. Only lines the person corrected with Fix (nothing is learned until 5d).
  3. Every line, but an alias is only used once two saved receipts agreed.

## Decision
- A "?" line is saved as unknown: `item_id` empty and `skipped` false, its price kept. It
  teaches no alias, so the next receipt asks the model again.
- Every saved line that is named or skipped teaches the store's aliases. A new line adds an
  alias; a line that came from an alias adds one to its `times_confirmed`.
- Until receipt Undo exists (5c-3), /undo after a receipt save answers that undoing a receipt
  comes in the next update, and the saved reply has no Undo button, so a receipt is never half
  undone. *(Claude's call: a temporary guard.)*

## Why
"Unknown" keeps "I chose to skip this" apart from "nobody knows yet", so a real pantry item the
model missed isn't skipped at that store forever. Learning from every saved line makes the next
receipt from that store faster, and a wrong entry is corrected by Fix (5d), which updates it.
Revisit if real use shows wrong aliases piling up unnoticed.
*(Claude's summary of the trade-offs; confirmed by the owner on 2026-12-10.)*
