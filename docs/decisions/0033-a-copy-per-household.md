# 0033 — More households: one Kirani copy per household, nothing shared

- **Date:** 2026-12-10
- **Status:** accepted

## Context
The owner wants a second household (family) using Kirani before production starts; design §15
left the approach open. Production (ADR 0032) already runs separate copies of Kirani for prod and
dev on the same machines.

## Options
1. One Kirani copy per household: its own bot, database and services, as one more copy alongside
   prod and dev. Almost no code change; strongest separation; nothing shared; one more copy to set
   up, deploy and back up; all copies share the one model.
2. One Kirani with a households table: one bot and database, every table and query gets a
   household. A slice the size of slice 5 before prod; allows sharing stores and prices; leads
   toward a hosted service; separation depends on every query being right.
3. Not now: decide after a few weeks of prod use.

Asked separately, for the shared-database case: what households would share. The owner chose
nothing.

## Decision
Option 1, nothing shared. Each household is a separate copy (e.g. `kirani-server@<household>`),
set up in production step 2 with its own bot, database, Linux user, port and backups, and deployed
on each release like prod.

## Why
Separate databases keep households apart without relying on every query being right, and the
production work makes another copy cheap.
