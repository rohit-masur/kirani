# 0037 — Running prod, family and dev as copies

- **Date:** 2026-12-11
- **Status:** accepted

## Context
Production step 2 (ADR 0032, 0033): your household's everyday copy (prod), the family household's
copy, and dev for trying changes, all on the same server and Pi. Questions the earlier ADRs left open:
the family copy's name, how the copies share the one model, when the family copy is set up, and
whether dev runs all the time. The plan for the layout was approved in the conversation of 2026-12-11.

## Options
Sharing the model (Ollama works on one request at a time; a 4-photo receipt takes ~8 minutes, and a
text message gave up after 2):
1. Wait longer: raise the text limit to 10 minutes. One line, no extra memory.
2. Two at once: let Ollama take 2 requests. Text doesn't wait, but both run slower on the shared
   processor, and memory rises on a 10 GB machine.
3. Leave as is: a clash gives "the model didn't answer" and a Retry button.

The family copy: now, in step 2, or later once adding a copy is one command.
Dev: always on, or started only when testing.

## Decision
- The family copy is called **family**, and is set up now, in step 2.
- Text messages wait up to **10 minutes** for the model (option 1).
- Dev runs **all the time**.

The layout (the approved plan):
- Copies `prod`, `family`, `dev`, each a systemd template instance: `kirani-server@<copy>` on the
  server, `kirani-bot@<copy>` on the Pi.
- Each copy has its own Linux user and database, both `kirani_<copy>` (same name, so login without a
  password still works, ADR 0013); its own API token, bot and allowed Telegram ids in
  `/etc/kirani/<copy>.env`; its own photo folder `/var/lib/kirani/<copy>/receipts` and Pi backlog
  `/var/lib/kirani-bot/<copy>/`.
- Ports: prod 8765, dev 8766, family 8767; ufw allows only the Pi on each.
- Code in `/opt/kirani/<copy>/`, owned by root, with its own venv, on both machines. Dev can run a
  branch while prod runs a release, and the services can't change their own code.
- Nightly backups for prod and family, each in its own folder; none for dev (a final backup of
  today's data is kept at the cutover).
- `deploy/deploy.sh <copy> [server|pi]`: prod and family only from `main` matching GitHub; dev from
  any committed branch. `deploy/new-copy.sh` sets up a copy; tokens are filled in by hand, never
  through the chat.
- Tighter systemd settings on both machines (review finding 9).
- Today's data becomes dev's (ADR 0032): the database, user and photo folder are renamed, and the
  saved photo paths rewritten.

## Why
*(Claude's summary of the trade-offs of the options the owner picked. Owner, please confirm or reword.)*
With two households, a text message rarely meets a receipt from the other copy, so a longer wait is
the simplest fix and costs no memory; the bot already says "Still working". Revisit with option 2 if
waits become common. Setting up the family copy now proves that adding a household works while the
details are fresh. An idle dev costs little and is ready whenever a change needs trying.
