#!/usr/bin/env bash
# Deploy one copy of Kirani from the Mac (ADR 0037):
#   deploy/deploy.sh <copy> [server|pi] [--dry-run]
# <copy> is prod, family or dev; with no machine named, the server first, then the Pi.
# A copy is set up once with deploy/new-copy.sh (docs/setup.md); this script only updates it.
# The ssh commands below are built here on the Mac, on purpose, from fixed names.
# shellcheck disable=SC2029
set -euo pipefail

SERVER=${KIRANI_SERVER_HOST:-server}   # ssh aliases in ~/.ssh/config
PI=${KIRANI_PI_HOST:-pi}

usage() { echo "Usage: $0 <copy> [server|pi] [--dry-run]" >&2; exit 2; }
copy="${1:-}"
[[ "$copy" =~ ^[a-z][a-z0-9]*$ ]] || usage
shift
machines=(server pi)
dry_run=false
for arg in "$@"; do
  case "$arg" in
    server|pi) machines=("$arg") ;;
    --dry-run) dry_run=true ;;
    *) usage ;;
  esac
done

cd "$(dirname "$0")/.."   # repo root, wherever the script is run from

echo "== 1. Tests"
.venv/bin/pytest -q || { echo "Tests failed: not deploying." >&2; exit 1; }

echo "== 2. What is being deployed"
if [ -n "$(git status --porcelain)" ]; then
  echo "Uncommitted changes: commit first, so what's deployed is always a commit." >&2
  $dry_run || exit 1
fi
commit=$(git rev-parse HEAD)
# Real households only get what is on GitHub's main; dev may run any committed branch.
if [ "$copy" != dev ]; then
  git fetch -q origin main
  if [ "$(git branch --show-current)" != main ] || [ "$commit" != "$(git rev-parse origin/main)" ]; then
    echo "$copy only gets main as it is on GitHub: switch to main and pull first." >&2
    exit 1
  fi
fi
echo "$copy <- $(git log --oneline -1)"

for machine in "${machines[@]}"; do
  if [ "$machine" = server ]; then
    host=$SERVER; parts=(server migrations deploy); reqs=server/requirements.txt
    units="kirani-server@.service kirani-backup@.service kirani-backup@.timer"
  else
    host=$PI; parts=(bot deploy); reqs=bot/requirements.txt; units="kirani-bot@.service"
  fi
  staging="kirani-staging/$copy"   # in the ssh user's home: the only place it may write

  echo "== 3. $machine: send the code to ~/$staging"
  if $dry_run; then echo "(dry run) rsync ${parts[*]} -> $host:$staging/"
  else
    ssh "$host" "mkdir -p $staging"
    rsync -az --delete --exclude __pycache__ "${parts[@]}" "$host:$staging/"
    echo "$commit" | ssh "$host" "cat > $staging/DEPLOYED_COMMIT"
  fi

  # The rest needs sudo, in one ssh session so it asks for the password once. The copy's name and
  # paths are fixed above (letters and digits only), so they are safe to put in the command.
  remote=$(cat <<EOF
set -euo pipefail
copy=$copy; machine=$machine; reqs=$reqs; units="$units"; staging=\$HOME/$staging
EOF
)
  remote+=$(cat <<'EOF'

code=/opt/kirani/$copy
test -f "/etc/kirani/$copy.env" || { echo "No /etc/kirani/$copy.env: set the copy up first (new-copy.sh)." >&2; exit 1; }
echo "== 4. Install the code in $code (owned by root, so the service can't change it)"
sudo install -d -o root -g root -m 755 "$code"
sudo rsync -a --delete --chown=root:root --exclude venv "$staging/" "$code/"
echo "== 5. Update the venv"
sudo test -x "$code/venv/bin/python" || sudo python3 -m venv "$code/venv"
sudo "$code/venv/bin/pip" install -q --disable-pip-version-check --root-user-action=ignore -r "$code/$reqs"
# The services can't write their read-only code folder, so compile the Python files now.
sudo "$code/venv/bin/python" -m compileall -q "$code"/server "$code"/bot 2>/dev/null || true
for unit in $units; do sudo install -m 644 "$code/deploy/$unit" /etc/systemd/system/; done
sudo systemctl daemon-reload
if [ "$machine" = server ]; then
  echo "== 6. Migrations"
  sudo -u "kirani_$copy" bash -c "set -a; . /etc/kirani/$copy.env;
    PYTHONPATH=$code/server $code/venv/bin/python -m kirani_server.migrate"
  echo "== 7. Restart and check"
  sudo systemctl enable --quiet "kirani-server@$copy"
  sudo systemctl restart "kirani-server@$copy"
  # Nightly backups for the households, not for dev (ADR 0037).
  if [ "$copy" != dev ]; then
    sudo install -d -o "kirani_$copy" -g "kirani_$copy" -m 700 "/var/backups/kirani/$copy"
    sudo systemctl enable --quiet --now "kirani-backup@$copy.timer"
  fi
  port=$(sudo sed -n 's/^KIRANI_PORT=//p' "/etc/kirani/$copy.env")
  for _ in $(seq 1 15); do
    if curl -fs "http://localhost:$port/health"; then echo; echo "Deployed $copy on the server."; exit 0; fi
    sleep 1
  done
  echo "Health check failed. Look at: journalctl -u kirani-server@$copy -n 50" >&2
  exit 1
else
  echo "== 6. Restart and check"
  sudo systemctl enable --quiet "kirani-bot@$copy"
  sudo systemctl restart "kirani-bot@$copy"
  sleep 5   # give it time to crash if a setting is wrong
  if systemctl is-active --quiet "kirani-bot@$copy"; then echo "Deployed $copy on the Pi."; exit 0; fi
  echo "Bot not running. Look at: journalctl -u kirani-bot@$copy -n 50" >&2
  exit 1
fi
EOF
)
  if $dry_run; then echo "(dry run) on $host, with sudo:"; echo "$remote"
  else ssh -t "$host" "$remote"
  fi
done
