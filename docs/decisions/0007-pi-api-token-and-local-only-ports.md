# 0007 — Pi→API shared token + ufw; Ollama and Postgres local-only

- **Date:** 2026-12-01
- **Status:** accepted

## Context
What's exposed on the home network, and how does the service know a request comes from the Pi (design §11)?

## Options
- API auth: (1) shared token header + ufw; (2) ufw only; (3) token + HTTPS with a self-signed certificate.
- Ollama: (1) localhost only, Mac dev via SSH tunnel; (2) keep LAN access; (3) LAN, Mac IP only.

## Decision
The API port is open only to the Pi's IP, and every request carries a shared secret token. Plain HTTP on the LAN. Ollama and Postgres listen on localhost only. Secrets live in a systemd environment file, readable only by root and the service user.

## Why
Two cheap locks instead of one, without certificate upkeep; nothing else on the network can use the models or the database.
Revisit HTTPS if the network stops being trusted.
