# 0013 — Deploy layout, database login, and sudo during deploy

- **Date:** 2026-12-01
- **Status:** accepted

## Context
Design §12 says how code is deployed (ADR 0008) but not where it lives on each machine,
how the server logs in to Postgres, or how deploy.sh gets sudo to restart services.

## Options
- Code location:
  1. `/opt/kirani`, owned by your SSH user, read-only to the `kirani` service user. The service can't rewrite its own code; rsync needs no sudo.
  2. `/home/kirani/app`, owned by the service user. Simple, but the service could modify its own code, and every copy needs sudo.
- Database login:
  1. Peer auth over the local socket: the `kirani` Linux user is the `kirani` database role. No password to store or leak.
  2. A password in `kirani.env`. One more secret to manage.
- sudo during deploy:
  1. `ssh -t`, so sudo asks for your password once per deploy. Nothing to configure.
  2. A sudoers rule for those commands only. Smoother, but a sudoers file to get right.

## Decision
Code and venv in `/opt/kirani`, owned by the SSH user, read-only to `kirani`. The server
connects with peer auth (`postgresql:///kirani`), no database password. deploy.sh runs
its sudo steps in one `ssh -t` session and sudo prompts for the password.

## Why
Each option keeps one less thing that can leak or be changed by a compromised service, with
nothing extra to configure.
