# 0008 — Deploy with an rsync script, venv + pinned requirements, numbered SQL migrations

- **Date:** 2026-12-01
- **Status:** accepted

## Context
How code gets from the Mac to the server and Pi, how Python dependencies are managed, and how schema changes are applied (design §12).

## Options
- Deploy: (1) script that rsyncs over the existing ssh aliases and restarts systemd; (2) git pull on each machine (needs GitHub deploy keys); (3) Ansible (new tool).
- Python: (1) built-in venv + pinned requirements.txt; (2) uv (new tool); (3) apt packages.
- Migrations: (1) numbered SQL files + a tiny runner; (2) Alembic (pulls in SQLAlchemy).

## Decision
`deploy/deploy.sh server|pi`: runs tests, refuses a dirty working tree, rsyncs, updates the venv, runs migrations (server), restarts the service and checks it. venv with pinned requirements per machine. Numbered SQL migrations recorded in `schema_migrations`.

## Why
No new tools or dependencies, and every step is plain and readable.