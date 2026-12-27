# 0035 — Fixes from the independent review

- **Date:** 2026-12-10
- **Status:** accepted (amends ADR 0009 and ADR 0012)

## Context
An independent review before production (2026-12-10) found no data loss, but ten weaker spots.
Two needed the owner's choice: finding 2 (one worker runs jobs oldest first, so "out of milk" sent
after a 4-photo receipt can wait over 10 minutes; the bot then says "took too long" and the change
saves later without a message, and a late receipt draft's buttons are never shown), and finding 3
(the bot's main file has no tests; ADR 0009 allowed tests for the backlog only).

## Options
- Finding 2:
  1. Both: text messages run before waiting receipts, and the bot never gives up silently.
  2. Text messages first only.
  3. The bot keeps waiting only.
- Finding 3:
  1. Tests for the bot's risky paths, with stand-in Telegram and API objects.
  2. No handler tests; check by hand on the dev bot.
  3. Move the logic into a Telegram-free module first, then test that.

## Decision
- Finding 2: both. The worker takes text jobs before receipt jobs (each kind oldest first). When the
  usual wait runs out, the bot says it's still in the queue and keeps checking every 30 s for up to
  2 hours, recorded on the Pi so a restart keeps waiting. Amends ADR 0012.
- Finding 3: tests for the bot's risky paths. The Mac's test setup installs the bot's library
  (already a Kirani dependency). Amends ADR 0009.

Smaller fixes, Claude's calls:
- 1: each time the worker (re)connects to the database, jobs left "running" are put back, not only
  at service start (there is one worker, so such a job was cut off).
- 4: an edited Telegram message isn't treated as a new one; the bot says to send it again.
- 5: Retry is one conditional database statement, so two quick taps can't both run the job.
- 6: planning an undo locks the items it reads, so the other person's save on the same item waits
  for the undo and isn't overwritten.
- 7: receipt quantities and pack sizes must be at least 0.001 and fit the database column.
- 10: a 401/403 from the server (a wrong token) keeps the Pi's backlog and logs loudly.
- 8 (no backup before deploy) and 9 (systemd hardening, request limits) are handled by production
  steps 4 and 2 (ADR 0032).

## Why
Every answer should reach the person who asked, quick messages shouldn't wait behind slow
receipts, and the Pi's logic that must never lose or repeat a message deserves tests.
