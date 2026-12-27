# 0005 — Slow jobs: the Pi submits, then checks back

- **Date:** 2026-12-01
- **Status:** accepted

## Context
Reading a receipt may take 30–90 s. The Pi needs the result to send the draft to Telegram (design §7).

## Options
1. Pi submits, gets a job id, polls GET /jobs/{id} every few seconds — survives restarts of either machine; no port on the Pi.
2. Pi holds one HTTP request open until done — least code; a dropped connection loses track of the job.
3. The server calls the Pi back — instant; the Pi needs its own open port, firewall rule and auth.

## Decision
All text and photo requests return a job id; the Pi polls until the job is done. Jobs and drafts live on the server.

## Why
Robust to restarts and keeps the Pi closed to incoming connections. 
