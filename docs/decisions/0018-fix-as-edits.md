# 0018 — Fix: the model returns edits, Python applies them

- **Date:** 2026-12-03
- **Status:** accepted

## Context
Fix sends the model the draft's changes plus the user's correction. The first version asked
for the full corrected list. On 8 eval fixes it got 5 right: it dropped an item the correction
didn't mention ("it's poha not besan" lost sooji), treated "I meant basmati rice" as an addition,
and read "drop the eggs" as "eggs: out".

## Options
1. **Full corrected list** (`{"changes": [...]}`): simplest; keeping unmentioned items depends
   on the model. 5/8, ~9 s.
2. **Edits applied by Python** (`{"edits": [{"action": "set|remove|rename", ...}]}`): the model
   only says what to change; code applies it to the draft, so unmentioned items can't be lost.
   7/8, ~7 s. Its miss named no item ("only low, not finished" → an item called "low").

## Decision
Option 2. Also: words that describe a state ("have", "low", "out", "finished"…) are rejected as
item names, and a retry tells the model why its first reply was rejected (at temperature 0 a
plain retry would repeat the same reply). This retry change applies to every model call.

## Why
The correction usually touches one item; the risk worth removing is silently losing the others.
With edits, keeping them is guaranteed by code instead of hoped for from the model.
