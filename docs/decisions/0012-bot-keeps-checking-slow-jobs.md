# 0012 — The bot keeps checking a slow job in the background

- **Date:** 2026-12-01
- **Status:** accepted; amended by ADR 0035 (after the usual wait, keep checking every 30 s for up to 2 hours)

## Context
The Pi checks a job every 2 seconds until it's done (ADR 0005). The design didn't say what
happens when a job takes longer than expected, which is likely once receipts are read by the model.

## Options
1. After 2 minutes, reply "Still working, I'll message you when it's done" and keep checking
   in the background, up to 10 minutes. The answer still arrives; a few more lines of code.
2. After 2 minutes, reply "Took too long, try again" and stop. Simplest, but the job may still
   finish on the server and the answer is never shown.

## Decision
Option 1: tell the user it's still working, keep checking up to 10 minutes, then send the answer.
After 10 minutes, reply that it didn't finish.

## Why
Nothing the server finishes should be lost to the user.
