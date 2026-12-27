# 0001 — The Pi talks to the server over an HTTP API

- **Date:** 2026-12-01
- **Status:** accepted

## Context
The Telegram bot runs on the Pi and the pantry service on the server. They need a way to talk to each other (design §5).

## Options
1. HTTP API on the server, called by the Pi — easy to test (even with curl), one ufw rule; needs a web framework.
2. Message queue (Redis/MQTT) — messages wait while the server is off; another service to run and secure, and confirm/reply flows get harder to follow.
3. Shared SQLite file over SSH/rsync — no new port; fragile, slow, laggy confirmations.

## Decision
A small HTTP API on the server, reachable only from the Pi.

## Why
Simplest to build, test and debug for two machines on a home network.
Revisit if more clients than the Pi need to reach the service.
