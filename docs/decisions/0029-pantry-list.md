# 0029 — "What do we have?": listing the pantry

- **Date:** 2026-12-08
- **Status:** accepted

## Context
Asking "what do we have in pantry" got "I don't know about pantry contents yet." The design only
answered "do we have X?" about one item, so the model turned the whole pantry into an item named
"pantry contents". Nothing in the design listed the pantry.

## Options
1. A list with filters: "what do we have" lists everything grouped by state; "what's running
   low?" and "what are we out of?" list one group.
2. A list of everything only, no filtered questions.
3. No new feature; a better reply pointing to one-item questions.

## Decision
Option 1.

Smaller points, Claude's calls:
- Three new question kinds in the existing `kind` list (`list_all`, `list_low`, `list_out`), with
  an empty item, rather than a new field: the last new field (`pack`) cost an eval case (ADR 0027).
- An item the model adds to a list question anyway is dropped.
- The reply comes from the database, no model: groups in the order Running low, Finished, In stock
  (what needs buying first), each with a count and names A to Z; empty groups are left out.
- Not a shopping list (still out of scope, design §4): it only reads the pantry's states.

## Why
Seeing what's low or finished is the everyday question at the store, and one-item questions
can't answer it.
*(Claude's summary of the trade-offs; confirmed by the owner on 2026-12-10.)*
