# 0031 — Backups stay on the server; the Mac keeps none

- **Date:** 2026-12-09
- **Status:** accepted (amends ADR 0030)

## Context
ADR 0030 had the Mac copy each nightly backup every hour. The owner doesn't want the Mac taking
backups at all. Without it, no copy is off the server, whose single disk is shared with Windows.

## Options
1. Also copy the nightly backups to a USB drive left in the server: survives the disk failing,
   not theft or a power surge; needs a drive.
2. Keep the backups on the server only and accept the risk.
3. Have the Pi copy them: off the server, but the Pi is the less-trusted machine (OpenClaw) and
   would hold all the data and need access to the server. Claude advised against.

## Decision
Option 2. The Mac's hourly copy and its existing copies were removed.

Smaller points, Claude's calls:
- The nightly backup on the server is unchanged (03:00, newest 14 kept).
- The `kirani-backup` group is gone: it only let the Mac read the backups. The folder and files
  are now readable by kirani only.
- The restore check moved to the server (`sudo /opt/kirani/deploy/restore-check.sh`).

## Accepted risk
Backups protect against mistakes (a bad migration, a wrong delete) but not against the server's
disk dying or the laptop being lost: then the data and its backups are gone together.

## Why
The owner's call: the Mac should not take backups.
