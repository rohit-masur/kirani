# 0009 — Testing approach

- **Date:** 2026-12-01
- **Status:** accepted; amended by ADR 0028 (the bot's backlog module gets tests) and ADR 0035 (the bot's risky paths get tests)

## Context
The design had no testing section; the owner asked where the unit tests are (design §16).

## Options
- Database: (1) real Postgres test database; (2) in-memory fakes; (3) split.
- Model: (1) saved model replies in unit tests + a separate eval script; (2) real model in tests; (3) saved replies only.
- Bot: the owner chose not to test the Telegram bot — only Kirani's own functionality on the server.
- Where: (1) Mac, enforced by deploy.sh; (2) Mac + GitHub Actions; (3) Mac, manually; (4) server.

## Decision
Simple pytest cases for the server only, against a real `kirani_test` Postgres database on the Mac. Unit tests use saved model replies; a separate eval script measures the real model. deploy.sh refuses to deploy if tests fail.

## Why
The owner's call: test the app's functionality, start with simple cases, skip the bot. Real Postgres catches SQL and migration mistakes; saved replies keep tests fast and repeatable.