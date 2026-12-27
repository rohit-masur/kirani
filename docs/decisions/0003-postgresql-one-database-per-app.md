# 0003 — PostgreSQL, one database per app

- **Date:** 2026-12-01
- **Status:** accepted

## Context
The Kirani service needs somewhere to store items, receipts, aliases, drafts and history (design §6).

## Options
1. SQLite — one file, built into Python, backup by copying; one writer at a time.
2. PostgreSQL — full database server with rich features; another service to install, secure, back up and upgrade.
3. JSON files — readable, but fragile and no queries.

## Decision
PostgreSQL on the server. One Postgres installation, a separate database and login role per app (`kirani` for this one), local connections only.

## Why
The owner's reasons: its rich features, scalability, and being able to reuse the same server for future apps.
Cost accepted: a Python driver (new dependency, decided in slice 1) and pg_dump for backups when they come.
