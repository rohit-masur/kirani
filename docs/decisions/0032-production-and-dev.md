# 0032 — Production: prod and dev side by side, release and deploy on merge

- **Date:** 2026-12-10
- **Status:** accepted

## Context
Kirani has run as one dev setup (the kirani-dev bot) with deploys from the Mac. The owner wants a
clean, everyday "prod" bot, and a new version released and deployed each time something is merged
to main. GitHub's machines can't reach the server or the Pi (ufw, home network).

## Options
- Where dev lives:
  1. Side by side with prod on the same two machines (own bot, port, database, folder).
  2. Prod only on the machines; changes checked on the Mac (tests, evals) only.
  3. Prod only; try changes on prod, relying on Undo and backups.
- What happens on merge to main:
  1. Tests on GitHub, a numbered release, and an automatic prod deploy by a self-hosted runner on
     the server.
  2. Tests and a release; the owner deploys a release with one command.
  3. Each machine checks GitHub for new releases and installs them itself.
- Today's data:
  1. Prod starts empty; today's database becomes dev's.
  2. Prod and dev both start empty.
  3. Today's data is copied into prod.

## Decision
Dev and prod side by side; release and auto-deploy on merge; prod starts empty and today's data
becomes dev's (a final backup is kept).

Smaller points, Claude's calls (the plan in the conversation of 2026-12-10):
- Tests run on GitHub for every pull request and push to main. *(Changed 2026-12-11: GitHub's free
  plan has no branch protection for private repos, so a failing PR isn't blocked from merging. The
  owner chose to guard at release instead: a release, and so a prod deploy, is only made when the
  tests pass on main. GitHub Pro or a public repo would allow blocking merges.)*
- systemd template units run one copy per environment (`kirani-server@prod`, `@dev`).
- The runner lives only on the server, as its own user, allowed one root-owned deploy script
  through sudo. It deploys the Pi over SSH; the Pi gets no GitHub access.
- Each prod deploy backs up first. Rolling back means deploying an older release by hand;
  migrations aren't undone, so the backup covers them.
- Versions count up by one per merge (v1.0, v1.1, ...).

## Why
Everyday use needs a bot whose data isn't disturbed by trying changes, and a merge should reach
it without manual steps. The runner dials out to GitHub, so no port opens, and keeping it off the
Pi keeps GitHub access away from the less-trusted machine.
