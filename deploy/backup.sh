#!/usr/bin/env bash
# Server: nightly backup of the database and receipt photos (ADR 0030).
# Run by kirani-backup@<copy>.timer as that copy's user, which sets the folders and database
# (ADR 0037). Kept on the server only (ADR 0031).
set -euo pipefail

dest="${KIRANI_BACKUP_DIR:-/var/backups/kirani}"
photos="${KIRANI_PHOTO_DIR:-/var/lib/kirani/receipts}"
keep=14

# Only kirani can read the backups: they hold all the data.
umask 077
stamp=$(date +%Y-%m-%d-%H%M%S)  # seconds too: a second run in the same minute gets its own name
partial="$dest/.partial-$stamp"   # hidden until complete
rm -rf "$partial"
mkdir "$partial"

# Custom format: compressed, and pg_restore can restore all of it or single tables.
# No password: the kirani user logs in by peer auth (ADR 0013).
pg_dump --format=custom --dbname="${KIRANI_DATABASE_URL:-postgresql:///kirani}" --file="$partial/kirani.dump"
tar -czf "$partial/receipts.tar.gz" -C "$(dirname "$photos")" "$(basename "$photos")"

# Renaming is all-or-nothing, so a half-written backup never looks like a finished one.
mv "$partial" "$dest/kirani-$stamp"

# Keep the newest $keep. Names sort by date: newest first, then remove from number $keep+1 on.
find "$dest" -maxdepth 1 -name 'kirani-*' -type d | sort -r | tail -n "+$((keep + 1))" | while read -r old; do
  rm -rf "$old"
done
echo "Backed up to $dest/kirani-$stamp"
