# 0034 — Call the main machine "the server"

- **Date:** 2026-12-10
- **Status:** accepted

## Context
The docs named the main machine by its brand. The owner doesn't like the name. A role
name stays right if the hardware is ever replaced. "Server" already names the `server/` code and
the `kirani-server` service, which run on that machine.

## Options
- The name: "server", "home server", or "hub".
- How far: docs now and the rest (SSH alias, deploy.sh target, CLAUDE.md) in production step 2;
  everything at once; or docs only, keeping the old SSH alias for good.
- The Pi: keep "Pi", or give it a role name too.

## Decision
"Server", in docs, learning notes, code comments and scripts' comments; where the code also
matters, say "the server machine" or name the folder. The SSH alias, the deploy.sh
target and CLAUDE.md change in production step 2 (ADR 0032). The Pi stays "Pi". Past ADRs
kept the old name at first; it was replaced there too before the repo was made public.

## Why
The owner's call: name the machine by its job, not its brand.
