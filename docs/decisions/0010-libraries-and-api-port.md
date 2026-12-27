# 0010 — Libraries for slice 1, and the API port

- **Date:** 2026-12-01
- **Status:** accepted

## Context
Slice 1 needs a web framework, a Telegram library and a Postgres driver (all new dependencies), and the API needs a port (design §15).

## Options
- Web framework: (1) FastAPI + uvicorn — typed request models reject bad input automatically, test client included; (2) Flask — small and familiar, validation by hand; (3) standard library http.server — no dependencies, everything by hand.
- Telegram: (1) python-telegram-bot — most used, best documented, brings httpx; (2) aiogram — powerful, steeper; (3) raw Bot API over httpx — no framework, more code.
- Postgres driver: (1) psycopg 3 — current standard, plain SQL; (2) psycopg2 — maintenance mode; (3) asyncpg — fast, async-only, own API.

## Decision
FastAPI (run by uvicorn), python-telegram-bot (its httpx is also the bot's API client), psycopg 3 (`psycopg[binary]`). The API listens on port 8765, opened by ufw to the Pi only. Test-only libraries (pytest, httpx) live in `server/requirements-dev.txt`.

## Why
Each is the mainstream, well-documented choice; FastAPI's automatic input checking also suits treating the Pi as less trusted.
