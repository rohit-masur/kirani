#!/usr/bin/env bash
# Server: prove the newest backup restores (ADR 0030, 0031). Restores it into a scratch database,
# prints row counts to compare with real use, checks the photo archive opens, then removes the
# scratch copy. Run with sudo, naming the copy:  sudo /opt/kirani/prod/deploy/restore-check.sh prod
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo: only postgres can make the scratch database." >&2; exit 1; }
copy="${1:-}"
[[ "$copy" =~ ^[a-z][a-z0-9]*$ ]] || { echo "Usage: $0 <copy>, e.g. prod" >&2; exit 2; }
backups=/var/backups/kirani/$copy
dir=$(find "$backups" -maxdepth 1 -name 'kirani-*' -type d | sort | tail -n 1)
[ -n "$dir" ] || { echo "No backups in $backups yet." >&2; exit 1; }
db=kirani_restore_check
as_postgres() { runuser -u postgres -- "$@"; }

trap 'as_postgres dropdb --if-exists "$db" 2>/dev/null' EXIT   # always remove the scratch copy
as_postgres dropdb --if-exists "$db" 2>/dev/null
as_postgres createdb "$db"
# "<": root opens the dump (postgres can't read the backup folder); pg_restore reads it as input.
as_postgres pg_restore --no-owner --no-acl --exit-on-error --dbname="$db" < "$dir/kirani.dump"

echo "Backup ${dir##*/} restores. Rows:"
as_postgres psql -X -q -d "$db" -c "
  SELECT 'items' AS table_name, count(*) FROM items
  UNION ALL SELECT 'receipts', count(*) FROM receipts
  UNION ALL SELECT 'receipt_lines', count(*) FROM receipt_lines
  UNION ALL SELECT 'change_log', count(*) FROM change_log
  UNION ALL SELECT 'stores', count(*) FROM stores"
as_postgres psql -X -q -At -d "$db" -c "SELECT 'Newest migration: ' || max(name) FROM schema_migrations"
photos=$(tar -tzf "$dir/receipts.tar.gz" | grep -vc '/$' || true)   # grep -c exits 1 on zero
echo "Receipt photos in the archive: $photos"
