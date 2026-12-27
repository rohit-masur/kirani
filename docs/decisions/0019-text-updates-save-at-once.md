# 0019 — Text updates save at once, with Undo and Fix on the latest change

- **Date:** 2026-12-03
- **Status:** accepted. Replaces the confirm-first rule for text updates (design §3, §8) and the
  undo preview from ADR 0017.

## Context
Slice 3/4 made every text update a draft that waited for Save. Using the bot, the owner found
that tap on every message to be friction: most updates are short and right (32/33 in the eval),
and every save can already be undone.

## Options
- When a text update is saved:
  1. Save updates to known items at once; ask first only when a new item would be created.
  2. Always save at once, with Undo and Fix on the reply.
  3. Keep asking for Save (as built).
- Undo (button or /undo): act at once, or show a preview to confirm.
- The Undo button on an older message: undo that message's change, or only the latest change.
- How long Fix waits for the correction: 10 minutes, until the next message, or 24 hours.
- Removing buttons from older messages: the Pi remembers each person's last message with buttons,
  in memory or in a file.

## Decision
- Text updates always save at once. The reply lists what changed, in plain words, with Undo
  (and Fix, change 2). Receipts (slice 5) keep a review step.
- Undo acts at once, button or /undo, and only on the user's latest change. Older messages'
  buttons answer "Only your latest change can be undone or fixed."
- Fix waits 10 minutes for the correction; the corrected change replaces the original.
- Only the latest change's message shows buttons: the Pi remembers, in memory, each person's
  last message with buttons and removes them when a new one is sent. After a Pi restart one old
  message may keep its buttons; the server still refuses them.
- A save or undo is recorded as a draft row that is already `confirmed`; pending drafts, Save /
  Cancel, one open draft and expiry stay for receipts.

## Why
Removes a tap from every update while keeping everything reversible and logged. The risk is a
wrong reading saved until someone notices; the reply shows exactly what changed, so it's visible
at once, and one tap takes it back.
