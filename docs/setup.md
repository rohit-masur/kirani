# Setup and deployment runbook

Kirani runs as separate **copies** on the same two machines (ADR 0033, 0037): **prod** (our
household), **family** (the family household) and **dev** (for trying changes). Each copy has its
own bot, Linux user, database, port, settings file and backups. `deploy/deploy.sh <copy>` does every
update.

| Machine | Address | Runs |
|---|---|---|
| Mac | — | development, tests, deploys |
| Server | `<server-ip>` (`ssh server`) | `kirani-server@<copy>`, Postgres, Ollama |
| Pi | `<pi-ip>` (`ssh pi`) | `kirani-bot@<copy>` |

| Copy | Port | Linux user and database | Backups |
|---|---|---|---|
| prod | 8765 | `kirani_prod` | nightly |
| dev | 8766 | `kirani_dev` | none |
| family | 8767 | `kirani_family` | nightly |

Reserve both addresses in the router (DHCP reservation): the firewall rules use the Pi's IP, and the
bots' settings use the server's.

The `server` SSH alias, in `~/.ssh/config` on the Mac (ADR 0034):
```
Host server
  HostName <server-hostname>.local
  User <you>
```

## Secrets: where they live

| What | Secret? | Live copy | Backup |
|---|---|---|---|
| API token, one per copy | yes | `/etc/kirani/<copy>.env` on both machines | password manager |
| Telegram bot token, one per copy | yes | `/etc/kirani/<copy>.env` on the Pi | password manager |
| Telegram ids | no, but private | the Pi's settings file and the copy's `users` table | password manager |
| Postgres | no password (peer auth, ADR 0013) | — | — |

One password-manager entry per copy (**Kirani prod**, **Kirani family**, **Kirani dev**) with:
`API token`, `Telegram bot token`, `Bot username`, and the household's Telegram ids.

Rules:
- Never in git, chat, notes apps or screenshots. Type tokens in your own terminal window, not with
  `!` in a Claude Code session (that puts the output in the conversation).
- Make a token with `python3 -c "import secrets; print(secrets.token_urlsafe(32))"`.
- If a token leaks, replace it:
  - bot token: `/revoke` in @BotFather, put the new one in the Pi's `<copy>.env`,
    `sudo systemctl restart kirani-bot@<copy>`;
  - API token: make a new one, put it in the copy's file on **both** machines, restart both services.

## 1. A new machine (one time)

Done for both machines on 2026-12-02; kept for rebuilding one.

**Server**
```
sudo apt update && sudo apt install -y postgresql python3-venv rsync
```
`python3-venv` because Ubuntu leaves venv support out of Python.

**Ollama: localhost only** *(done 2026-12-02)*. Check:
```
systemctl show ollama -p Environment   # OLLAMA_HOST=127.0.0.1:11434
ss -ltn | grep 11434                   # 127.0.0.1:11434
sudo ufw status numbered               # no 11434 rule; keep 5353/udp (mDNS: the Mac finds the server by name)
```
To change it: `sudo systemctl edit ollama`, set `Environment="OLLAMA_HOST=127.0.0.1:11434"`, restart.
From the Mac, `ssh -L 11434:localhost:11434 server` reaches it through a tunnel.

**Pi**
```
sudo apt update && sudo apt install -y python3-venv rsync
```
Hardening (design §11):
- No SSH keys for the server on the Pi: `ls ~/.ssh` shows only `authorized_keys`. Deploys go Mac → Pi
  and Mac → server, never Pi → server.
- Anything else on the Pi runs as its own user, in none of the `kirani_<copy>` groups, so it can't
  read the settings files.

## 2. A new copy

For example a new household. `<copy>` is a lowercase word, not a person's name; pick an unused port.

**2.1 Before:** create the copy's bot in **@BotFather** (`/newbot`), and collect the household's
Telegram ids (each person messages **@userinfobot**). Save both in the password manager.

**2.2 Set it up on each machine (Mac)**
```
scp deploy/new-copy.sh server: && ssh -t server sudo bash new-copy.sh server <copy> <port> <pi-ip>
scp deploy/new-copy.sh pi:     && ssh -t pi     sudo bash new-copy.sh pi     <copy> <port> <server-ip>
```
Each makes the copy's Linux user, its root-owned code folder and a settings file with blanks; on the
server also its database and the firewall rule for its port. Safe to run again.

**2.3 Fill in the settings (your own terminal)**
```
python3 -c "import secrets; print(secrets.token_urlsafe(32))"   # the copy's API token
ssh -t server sudoedit /etc/kirani/<copy>.env    # KIRANI_API_TOKEN=<token>
ssh -t pi sudoedit /etc/kirani/<copy>.env        # the bot token, the same API token, the ids
```
No quotes around values. The Pi's file already has `KIRANI_API_URL` for the copy's port.

**2.4 Deploy (Mac, on `main`)**
```
deploy/deploy.sh <copy>
```
Asks for each machine's sudo password once. Ends with `Deployed <copy> on the server.` and
`Deployed <copy> on the Pi.` Safe to run again if it stops part way.

**2.5 Add the household's users (server)**
```
sudo -u kirani_<copy> bash -c 'set -a; . /etc/kirani/<copy>.env; PYTHONPATH=/opt/kirani/<copy>/server /opt/kirani/<copy>/venv/bin/python -m kirani_server.users add <telegram id> <name>'
```
Expected: `Added user <name> (id 1)`. Once per person. The name stays in that copy's database only.

**2.6 Check**
- Each person sends the bot "what do we have?": `The pantry is empty so far.` (a new copy) or its list.
- Server: `curl -s localhost:<port>/health` → `{"status":"ok"}`;
  `systemctl list-timers 'kirani-backup@*'` lists the copy (not for dev).
- From the Mac, `curl -m 5 http://<server-ip>:<port>/health` fails: only the Pi may connect.

## 3. The cutover to copies (one time, 2026-12)

Today's single Kirani becomes **dev**, keeping its data and the kirani-dev bot; prod and family start
empty (ADR 0032, 0037). About an hour.

**Before:** the `server` SSH alias works (`ssh server hostname`); the prod and family bots exist in
BotFather; the family's Telegram ids are at hand; the Mac is on an up-to-date `main`.

**3.1 Server (Mac)**
```
scp deploy/cutover-to-copies.sh server: && ssh -t server sudo bash cutover-to-copies.sh server <pi-ip>
```
Ends with `Converted.` It takes a final backup first (kept in `/var/backups/kirani/before-copies`),
then turns `kirani` into `kirani_dev` (user, database, photos, settings) on port 8766.

**3.2 Pi (Mac)**
```
scp deploy/cutover-to-copies.sh pi: && ssh -t pi sudo bash cutover-to-copies.sh pi
```
Ends with `Converted.`

**3.3 Deploy dev and check it**
```
deploy/deploy.sh dev
```
Then send the kirani-dev bot "what do we have?": the same pantry as before. Send it a receipt photo
too, which proves the photo folder and the hardening work. If anything fails, stop here: prod and
family don't exist yet, and the final backup has everything.

**3.4 Prod, then family:** section 2, with `prod` on port 8765 and `family` on 8767.

**3.5 Tidy up**
```
ssh server rm cutover-to-copies.sh new-copy.sh
ssh pi rm cutover-to-copies.sh new-copy.sh
```
Remove the machine's old alias from `~/.ssh/config`.

## Day to day

| Task | Command |
|---|---|
| Tests on GitHub | Every PR and push to main: the **Tests** check on the PR, or the repo's **Actions** tab |
| Code checks **(Mac)** | `.venv/bin/ruff check . && .venv/bin/ruff format --check .`; on GitHub the **checks** job also runs pip-audit, shellcheck and gitleaks |
| Deploy | **(Mac)** `deploy/deploy.sh <copy>`, or `deploy/deploy.sh <copy> server` / `pi`; `--dry-run` shows the commands. prod and family: from `main` only. |
| Is it running? | `systemctl status kirani-server@<copy>` (server) / `kirani-bot@<copy>` (Pi) |
| All copies at once | `systemctl list-units 'kirani-*'` |
| Quick check from the Mac | `ssh server 'curl -s localhost:8765/health'` (8766 dev, 8767 family) |
| Logs | `journalctl -u kirani-server@<copy> -f` / `journalctl -u kirani-bot@<copy> -f` |
| What's deployed? | `cat /opt/kirani/<copy>/DEPLOYED_COMMIT` |
| Look at the data | `sudo -u kirani_<copy> psql kirani_<copy>` |
| Back up now | `sudo systemctl start kirani-backup@<copy>` |
| Last backups | `systemctl list-timers 'kirani-backup@*'`; `sudo ls /var/backups/kirani/<copy>` |
| Prove a backup restores | `sudo /opt/kirani/<copy>/deploy/restore-check.sh <copy>` |
| Add a user | Step 2.5, then add the id to `KIRANI_ALLOWED_USER_IDS` in the Pi's `<copy>.env` and `sudo systemctl restart kirani-bot@<copy>` |
| Change a setting | `sudoedit /etc/kirani/<copy>.env`, then restart that copy's service |
| How locked down? | `systemd-analyze security kirani-server@<copy>` (lower is better) |

## Backups (ADR 0030, 0031, 0037)

Nightly around 03:00 on the server for prod and family, each in `/var/backups/kirani/<copy>`, newest
14 kept. Dev has none. There's no copy on another machine (ADR 0031): they cover mistakes, not a dead
disk or a lost laptop. The last backup of the single Kirani is in `/var/backups/kirani/before-copies`.

**Set up:** deploy.sh makes the folder and starts the timer for each copy except dev. Then check a
backup restores: `sudo systemctl start kirani-backup@<copy>`, then
`sudo /opt/kirani/<copy>/deploy/restore-check.sh <copy>`.

**Restore a backup** (e.g. after a bad migration or a wrong delete). This replaces all of that copy's
data with the backup's; other copies are not touched:
```
c=<copy>
sudo systemctl stop kirani-server@$c
sudo ls /var/backups/kirani/$c                    # pick one: kirani-<date>
b=/var/backups/kirani/$c/kirani-<date>
sudo -u postgres dropdb kirani_$c
sudo -u postgres createdb -O kirani_$c kirani_$c
# "<": sudo's root shell opens the file; pg_restore reads it as input.
sudo sh -c "runuser -u kirani_$c -- pg_restore --no-owner --dbname=kirani_$c < $b/kirani.dump"
sudo rm -rf /var/lib/kirani/$c/receipts
sudo tar -xzf $b/receipts.tar.gz -C /var/lib/kirani/$c
sudo chown -R kirani_$c:kirani_$c /var/lib/kirani/$c
sudo systemctl start kirani-server@$c
```
