# 0011 — Jobs run in a background worker inside the service

- **Date:** 2026-12-01
- **Status:** accepted

## Context
Jobs live in Postgres (ADR 0005), but the design didn't say what runs them.

## Options
1. A background loop inside the kirani-server process — one service, one deploy; jobs in the database survive restarts.
2. A separate kirani-worker systemd service — slow receipts can't slow the API; two services to deploy and watch.

## Decision
A background worker inside kirani-server picks up pending jobs from Postgres.

## Why
Simplest to run for two users, and nothing is lost on restart because jobs are stored.
Revisit if receipt reading makes the API sluggish — moving the loop to its own service is a small change.
