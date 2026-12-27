# 0028 — Resilience: backlog, retries, resuming, late album photos, bot tests

- **Date:** 2026-12-08
- **Status:** accepted

## Context
Slice 7 builds design §10's recovery rows: the Pi's backlog while the server is down (ADR 0002),
/health counting Postgres and Ollama, jobs resuming after a restart, one automatic retry then a
Retry button, and the Pi resuming jobs it was waiting on after its own restart. Two things were
open: review finding 4 (an album whose photos arrive more than 2 s apart is split into two
receipts, and the second draft replaces the first), and whether the bot gets tests now that real
logic (the backlog) runs on the Pi; ADR 0009 said server tests only.

## Options
- A late album photo:
  1. The bot remembers recent albums for a minute; a late photo is added and the whole album is
     sent again as one receipt, replacing the partial draft.
  2. Wait 6 s instead of 2 s after the last photo.
  3. Leave it; Cancel and resend if it happens.
- Bot tests:
  1. Put the backlog in its own module and test it with pytest; Telegram handlers stay untested.
  2. No bot tests (ADR 0009); check the backlog by hand.
  3. Also test the handlers with stand-in Telegram objects.

## Decision
- A late photo of an album sent in the last minute: the album is sent again, all photos, as one
  receipt ("Got another photo for that receipt: reading all of them again.").
- The backlog lives in its own bot module, tested with pytest on the Mac. ADR 0009 is amended.

Smaller points, Claude's calls:
- Built in three changes: 7a server (resume, retry, Retry button, /health with Ollama), 7b bot
  (backlog, resuming waits after a Pi restart), 7c bot (late album photos).
- Only messages and photos go in the backlog. Commands and button taps still answer "unreachable":
  they act on the current state, so /undo an hour later could undo the wrong thing.
- While it has a backlog, the Pi checks /health every 30 s and sends in order once it answers.
- A failed job retries once by itself. After the second failure the reply gives the reason in
  plain words and a Retry button, which tries once more.
- Jobs left "running" by a service restart go back to "pending" when the worker starts.
- A reply that carries a `job_id` means "wait for this job"; the Retry button uses it.

## Why
Resending the whole album fixes the split without slowing every receipt, at the cost of one extra
reading in a rare case. Testing only the backlog covers the part that must never lose or
double-send a message, without building a fake Telegram.
*(Claude's summary of the trade-offs; confirmed by the owner on 2026-12-10.)*
