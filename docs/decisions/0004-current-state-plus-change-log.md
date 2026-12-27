# 0004 — Current-state tables plus a change log

- **Date:** 2026-12-01
- **Status:** accepted

## Context
We want a history of every change so mistakes can be undone (design §6, §10).

## Options
1. Current-state tables + a change_log row per confirmed change (who, when, source, before/after in JSONB) — simple queries, full history, undo applies "before".
2. Event log only, state computed from events — perfect replay; every query harder and an unfamiliar pattern.
3. Backups only — least work; no undo, no record of who changed what.

## Decision
Normal tables hold current state; every confirmed change also writes a change_log row with before/after JSONB. Undo applies the "before" values and logs itself.

## Why
Keeps everyday queries simple while still giving full history and undo.
Revisit if we need to rebuild state at an arbitrary point in time.
