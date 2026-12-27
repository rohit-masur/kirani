# 0002 — The Pi keeps a backlog while the server is down

- **Date:** 2026-12-01
- **Status:** accepted

## Context
The server is almost always on, but reboots, updates and power cuts happen. What should the bot do with messages and receipts meanwhile (design §5, §10)?

## Options
1. Pi keeps a backlog (SQLite file) and sends it when the service is back — nothing lost; a little storage and retry code on the Pi.
2. Reply "server is off, try again later" — minimal code; the user must remember to resend.
3. Let Telegram hold updates — no code; Telegram keeps them only ~24 h and the bot can't say it's down.

## Decision
The Pi stores messages and photos in a local SQLite backlog, replies "Saved — I'll process it when the server is back", and sends them in order once /health answers.

## Why
Nothing is lost and nobody has to remember to resend, for a small amount of code.
Revisit if outages turn out to be so rare that the code isn't worth keeping.
