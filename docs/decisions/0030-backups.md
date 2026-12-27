# 0030 — Backups: nightly on the server, copied to the Mac

- **Date:** 2026-12-08
- **Status:** accepted; amended by ADR 0031 (no copies on the Mac)

## Context
v1 had no backups (design §4: "revisit once real data exists"). Real data exists now: receipts,
the price history, and store names learned from corrections; none of it can be rebuilt. The
server has a single disk, shared with Windows. The data is small (photos 2.4 MB).

## Options
- Where the copies live:
  1. Dumped nightly on the server; the Mac copies them whenever it's awake.
  2. On the server only: covers mistakes, not a dead disk or a stolen laptop.
  3. A USB drive left in the server: survives the disk failing, not theft or a power surge.
- What's in them:
  1. The database and the receipt photos.
  2. The database only.

## Decision
A nightly dump on the server, copied by the Mac; the database and the receipt photos.

Smaller points, Claude's calls:
- `deploy/backup.sh` at 03:00 (systemd timer, run at next start if the server was off): `pg_dump`
  custom format plus a tar of the photos, one folder per night, newest 14 kept, in
  `/var/backups/kirani`. A half-written backup has a hidden name until it's complete.
- Readable only by kirani and a `kirani-backup` group the owner's server user is in, so the
  Mac copies over the existing SSH without sudo. deploy.sh sets this up.
- The Mac (launchd, every hour) copies into `~/kirani-backups`, outside git; keeps 60 days;
  never mirrors deletions. If the newest copy is over 48 hours old, a Mac notification says so.
- `deploy/mac/restore-check.sh` restores the newest backup into a scratch database and prints
  row counts: a backup counts only once a restore has worked. Run it now and then.
- Not on the Pi: it's the less-trusted machine (OpenClaw). No cloud copy.

## Why
A copy on another machine survives the server's disk dying, and the Mac is already trusted with
SSH to it; Time Machine then covers the Mac too. The photos are tiny and are the proof behind each
saved receipt.
*(Claude's summary of the trade-offs; confirmed by the owner on 2026-12-10.)*
