#!/usr/bin/env bash
# Set up one copy of Kirani on this machine, once (ADR 0037). Copy this file over and run it with sudo:
#   server:  sudo bash new-copy.sh server <copy> <port> <pi-ip>
#   Pi:      sudo bash new-copy.sh pi <copy> <port> <server-ip>
# Then fill in the blanks with `sudoedit /etc/kirani/<copy>.env` and deploy: deploy/deploy.sh <copy>.
# Running it again changes nothing that already exists.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "Run with sudo." >&2; exit 1; }
usage() { echo "Usage: $0 server|pi <copy> <port> <other machine's IP>" >&2; exit 2; }
[ $# -eq 4 ] || usage
machine=$1 copy=$2 port=$3 other_ip=$4
[[ "$machine" =~ ^(server|pi)$ && "$copy" =~ ^[a-z][a-z0-9]*$ && "$port" =~ ^[0-9]{4,5}$ ]] || usage
[[ "$other_ip" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || usage
user=kirani_$copy
env=/etc/kirani/$copy.env

echo "== Linux user $user (no login, no home)"
id -u "$user" >/dev/null 2>&1 || useradd --system --user-group --no-create-home \
  --home-dir /nonexistent --shell /usr/sbin/nologin "$user"

echo "== Folders"
# Code is root's; deploy.sh fills it. Each copy's data folders are made by systemd, as its user.
install -d -o root -g root -m 755 /opt/kirani "/opt/kirani/$copy" /etc/kirani

if [ "$machine" = server ]; then
  echo "== Database $user, owned by $user (login without a password, ADR 0013)"
  as_postgres() { runuser -u postgres -- "$@"; }
  as_postgres psql -XtAc "SELECT 1 FROM pg_roles WHERE rolname = '$user'" | grep -q 1 \
    || as_postgres createuser "$user"
  as_postgres psql -XtAc "SELECT 1 FROM pg_database WHERE datname = '$user'" | grep -q 1 \
    || as_postgres createdb --owner="$user" "$user"
  # Backups: the parent only lets each copy reach its own folder (deploy.sh makes that).
  install -d -o root -g root -m 711 /var/backups/kirani
  echo "== Firewall: only the Pi may reach port $port"
  ufw allow from "$other_ip" to any port "$port" proto tcp comment "kirani $copy"
fi

if [ -e "$env" ]; then
  echo "== $env already exists: left as it is"
else
  echo "== Settings file $env, with blanks to fill in"
  if [ "$machine" = server ]; then
    settings="KIRANI_PORT=$port
KIRANI_DATABASE_URL=postgresql:///$user
# The same value as in this copy's file on the Pi; a different one for every copy.
KIRANI_API_TOKEN="
  else
    settings="# From BotFather: this copy's own bot.
KIRANI_TELEGRAM_TOKEN=
KIRANI_API_URL=http://$other_ip:$port
# The same value as in this copy's file on the server.
KIRANI_API_TOKEN=
# The household's Telegram ids, comma-separated.
KIRANI_ALLOWED_USER_IDS="
  fi
  # Readable by root and the copy's user only: it will hold tokens.
  install -o root -g "$user" -m 640 /dev/null "$env"
  printf '%s\n' "# $env (ADR 0037). Never commit real values." "$settings" > "$env"
fi
echo "Done. Next: sudoedit $env, then deploy/deploy.sh $copy from the Mac."
