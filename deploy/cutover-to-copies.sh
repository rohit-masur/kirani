#!/usr/bin/env bash
# One time only (ADR 0032, 0037): turn today's single Kirani into the dev copy, keeping its data.
# Copy this file over and run it with sudo, on the server first, then on the Pi:
#   server:  sudo bash cutover-to-copies.sh server <pi-ip>
#   Pi:      sudo bash cutover-to-copies.sh pi
# Then deploy dev (deploy/deploy.sh dev) and check the kirani-dev bot still knows today's pantry.
# It stops early, changing nothing, if this machine was already converted.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo." >&2; exit 1; }
machine="${1:-}"
[[ "$machine" =~ ^(server|pi)$ ]] || { echo "Usage: $0 server <pi-ip> | pi" >&2; exit 2; }
if id -u kirani_dev >/dev/null 2>&1; then echo "Already converted (kirani_dev exists)."; exit 0; fi
id -u kirani >/dev/null 2>&1 || { echo "No kirani user: nothing to convert." >&2; exit 1; }
step() { echo "== $*"; }

if [ "$machine" = server ]; then
  pi_ip="${2:-}"
  [[ "$pi_ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || { echo "Usage: $0 server <pi-ip>" >&2; exit 2; }
  as_postgres() { runuser -u postgres -- "$@"; }

  step "1. A final backup of today's data, kept in /var/backups/kirani/before-copies"
  systemctl start kirani-backup.service   # the old unit: waits until the backup is written
  step "2. Stop and remove the old single-copy services"
  systemctl disable --now kirani-server.service kirani-backup.timer
  rm -f /etc/systemd/system/kirani-server.service /etc/systemd/system/kirani-backup.service \
    /etc/systemd/system/kirani-backup.timer
  systemctl daemon-reload
  step "3. Rename the user and database: kirani -> kirani_dev"
  usermod -l kirani_dev kirani
  groupmod -n kirani_dev kirani
  as_postgres psql -Xq -v ON_ERROR_STOP=1 -c "ALTER ROLE kirani RENAME TO kirani_dev" \
    -c "ALTER DATABASE kirani RENAME TO kirani_dev"
  step "4. Move the receipt photos and rewrite their saved paths"
  install -d -o root -g root -m 755 /var/lib/kirani
  install -d -o kirani_dev -g kirani_dev -m 700 /var/lib/kirani/dev
  mv /var/lib/kirani/receipts /var/lib/kirani/dev/receipts
  old=/var/lib/kirani/receipts/ new=/var/lib/kirani/dev/receipts/
  # Saved receipts, and the jobs, drafts and change log entries that mention a photo.
  as_postgres psql -Xq -v ON_ERROR_STOP=1 -d kirani_dev -v old="$old" -v new="$new" <<'SQL'
BEGIN;
UPDATE receipts SET photo_paths = ARRAY(SELECT replace(p, :'old', :'new') FROM unnest(photo_paths) AS p);
UPDATE jobs SET input = replace(input::text, :'old', :'new')::jsonb WHERE input::text LIKE '%' || :'old' || '%';
UPDATE drafts SET source = replace(source::text, :'old', :'new')::jsonb WHERE source::text LIKE '%' || :'old' || '%';
UPDATE change_log SET before = replace(before::text, :'old', :'new')::jsonb WHERE before::text LIKE '%' || :'old' || '%';
UPDATE change_log SET after = replace(after::text, :'old', :'new')::jsonb WHERE after::text LIKE '%' || :'old' || '%';
COMMIT;
SQL
  step "5. Backups: one folder per copy; the old ones kept together"
  install -d -o root -g root -m 700 /var/backups/kirani/before-copies
  find /var/backups/kirani -maxdepth 1 -name 'kirani-*' -type d -exec mv {} /var/backups/kirani/before-copies/ \;
  chown root:root /var/backups/kirani
  chmod 711 /var/backups/kirani
  step "6. Settings: kirani.env -> dev.env, on port 8766"
  mv /etc/kirani/kirani.env /etc/kirani/dev.env
  echo "KIRANI_PORT=8766" >> /etc/kirani/dev.env
  ufw allow from "$pi_ip" to any port 8766 proto tcp comment "kirani dev"
else
  step "1. Stop and remove the old bot service"
  systemctl disable --now kirani-bot.service
  rm -f /etc/systemd/system/kirani-bot.service
  systemctl daemon-reload
  step "2. Rename the user: kirani -> kirani_dev"
  usermod -l kirani_dev kirani
  groupmod -n kirani_dev kirani
  step "3. Move the backlog to the dev copy's folder"
  install -d -o root -g root -m 755 /var/lib/kirani-bot
  install -d -o kirani_dev -g kirani_dev -m 700 /var/lib/kirani-bot/dev
  find /var/lib/kirani-bot -maxdepth 1 -name 'backlog.sqlite3*' -exec mv {} /var/lib/kirani-bot/dev/ \;
  step "4. Settings: kirani.env -> dev.env, pointing at port 8766"
  mv /etc/kirani/kirani.env /etc/kirani/dev.env
  sed -i 's#^\(KIRANI_API_URL=.*\):8765#\1:8766#' /etc/kirani/dev.env
fi

step "Last. Remove the old code folder's contents; each copy now has /opt/kirani/<copy>"
find /opt/kirani -mindepth 1 -maxdepth 1 \( -name server -o -name bot -o -name migrations -o -name deploy \
  -o -name venv -o -name DEPLOYED_COMMIT \) -exec rm -rf {} +
chown root:root /opt/kirani
chmod 755 /opt/kirani
echo "Converted. Next, from the Mac: deploy/deploy.sh dev $machine"
