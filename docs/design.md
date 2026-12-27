# Kirani — design

> The owner owns this document. Claude Code treats this file as the source of truth and asks before going beyond it.
> Decisions behind it are recorded in `docs/decisions/`.
> The server is the machine that runs the Kirani service, Postgres and Ollama; its SSH alias is
> `server` (ADR 0034, 0037).

## 1. Goal
Kirani keeps a shared record of what's in our pantry and what we paid for it, so we stop
buying duplicates, notice before staples run out, waste less food, and can see which
grocery store is cheapest for the things we buy.

It's working when:
- Both of us log every grocery trip (receipt photo).
- When we ask "do we have X?" at the store, the answer is right.
- We can ask where an item is cheapest and get a useful answer.
- We notice fewer duplicate buys and less food thrown away.

## 2. Users
Two users in one household, each on their own allowed Telegram account, sharing one pantry.
Both have the same rights: either of us can log, correct, and change anything.
Every change records who made it.

## 3. What it does (in scope)
- Send a receipt photo from any grocery store; Kirani reads the store, date, and each
  line's item, quantity and price, and shows a list to confirm or correct before saving.
- While confirming, each receipt line is linked to a pantry item (e.g. "eggs"); Kirani
  suggests the link and learns each store's abbreviations from our corrections.
- Keep a purchase log: date, store, item, quantity, pack size, price.
- Track pantry state per item as have / low / out.
- Update the pantry with free-text messages ("we used half the can of tomatoes, had
  guests"); the local model parses them and the change saves at once. The reply says
  what changed, with Undo and Fix to take it back or correct it (ADR 0019).
- Ask whether we have an item, in free text (e.g. "do we have rice?").
- Ask what we have, or only what's running low or finished ("what do we have?",
  "what are we out of?"); the reply lists items grouped by state (ADR 0029).
- Compare an item's price per unit across stores.
- Undo your own most recent save with /undo.

## 4. Out of scope (for now)
- Expiry dates and reminders (purchase dates are stored, so this can come later).
- Exact stock counts; the pantry tracks have / low / out only.
- Fixed bot commands as the main way to update (free text and receipts cover v1).
  The only commands are /help, /cancel and /undo.
- Shopping-list generation.

## 5. Components

Diagrams: [architecture.md](architecture.md).

**Raspberry Pi — Telegram bot (entry point)**
- The only part that talks to Telegram. Accepts messages and photos only from the two
  allowed accounts.
- Forwards each message or receipt photo to the server service over HTTP on the home
  network, and relays the service's replies (lists to confirm, answers) back to Telegram.
- Replies straight away ("reading your receipt…") when a request will take a while.
- Checks a job every 2 seconds. After 2 minutes it replies "Still working, I'll message you
  when it's done" and keeps checking up to 10 minutes (ADR 0012).
- Backlog: if the server can't be reached, the bot saves the message or photo locally,
  replies "Saved — I'll process it when the server is back", and sends the backlog in
  order once the service responds again. The server is almost always on, so this is
  for rare outages (reboots, updates, power cuts).
- Keeps no pantry data. The backlog is stored in a small SQLite file on the Pi, using
  Python's built-in sqlite3, so no new dependency.

**Server — Kirani service**
- Owns all pantry data: items, pantry state, purchases, stores, learned abbreviations,
  change history.
- Exposes a small HTTP API, reachable only from the Pi (ufw rule for the Pi's IP).
- Calls the local model through Ollama (http://localhost:11434) to read receipts
  and parse free text.
- Holds pending confirmations ("drafts") too, so the Pi stays thin. Receipts wait in a
  draft until confirmed; text updates save at once (ADR 0019).

**Fully local at runtime:** no cloud AI calls. Telegram is the only outside service.

## 6. Data model

Diagram and column descriptions: [data-model.md](data-model.md).

Stored in PostgreSQL on the server, in its own `kirani` database and login role.
The Postgres server only accepts local connections. Current state lives in normal
tables, and every confirmed change is also written to a change log.

**users**: id, telegram_id, name

**items**: one row per generic pantry item ("eggs", "basmati rice")
- id, name (unique), unit (not used: price comparison takes the unit from each receipt line,
  ADR 0026), state (have / low / out), updated_at, updated_by
- A free-text update like "used half the can of tomatoes" becomes a state change
  (e.g. have → low); the original message is kept with the draft and the log entry.

**stores**: id, name

**receipts**: id, store_id, purchase date, total, photo_paths, created_by, created_at
- The photos (1–4 per receipt) are files on the server's disk, in `/var/lib/kirani/receipts/`
  (ADR 0020); the row stores their paths.

**receipt_lines**: id, receipt_id, raw_text (as printed), item_id, brand (optional),
  quantity, pack_size + pack_unit (e.g. 24 each, 2 kg), line_price, discount (default 0),
  skipped (true / false)
- Unit price = (line_price − discount) ÷ (quantity × pack_size), shown per lb, per fl oz or per
  each (ADR 0026).
  Calculated when asked, not stored.

**store_aliases**: what each store's printed text means, learned from our corrections
- store_id, raw_text, item_id, pack_size + pack_unit (if known), times_confirmed,
  updated_at. One row per store + raw_text.

**drafts**: anything waiting for confirmation
- id, user_id, kind (receipt / text / undo, ADR 0017), source (message text or photo paths),
  proposed changes (JSONB), status (pending / confirmed / cancelled / expired), created_at

**jobs**: work the Pi submits and checks back on (see §7)
- id, user_id, telegram message id, kind, status, attempts, input (JSONB: what to
  process), result, created_at. One job per user + telegram message id.

**change_log**: one row per confirmed change
- id, at, user_id, draft_id, action, table + row id, before (JSONB), after (JSONB),
  undone_by (the log entry that reversed it, if any)
- Undo applies the "before" values and writes its own log entry, so the undo itself
  can also be undone.

## 7. Interfaces

### Bot (what you do in Telegram)
- **Free text**: updates ("we finished the rice"), questions ("do we have eggs?",
  "where are eggs cheapest?"), pack sizes ("Costco eggs are 24", ADR 0027), and fixes to an open draft ("line 3 is paper towels,
  12 rolls").
- **Photos**: a grocery receipt from any store, 1–4 photos sent as one album.
- **/help**: what Kirani understands, with examples.
- **/cancel**: cancel your open draft (a receipt waiting for review) or a Fix in progress.
- **/undo**: undoes your own latest change straight away (ADR 0019).
- A text update saves at once. The reply lists what changed, in plain words, with
  buttons: Undo · Fix (ADR 0019).
  - Only your latest change shows the buttons; the bot removes them from older messages.
  - Fix: you type the correction within 10 minutes, the model applies it, and the corrected
    change replaces the original.
  - Questions get an answer and change nothing.
- Receipts (slice 5) still show a draft with buttons: Save · Fix · Cancel.
- Slow work (receipts) gets an immediate "reading your receipt…" reply.
- Changes save quietly; the other person isn't notified.

### Service API (on the server, called only by the Pi). JSON over HTTP.
| Endpoint | Does |
|---|---|
| POST /messages | free text from a user → job id |
| POST /receipts | 1–4 receipt photos (base64 in JSON, JPEG or PNG, ≤ 10 MB each) from a user → job id (ADR 0020) |
| GET /jobs/{id} | status (pending / done / failed) and, when done, the reply |
| POST /jobs/{id}/retry | run a failed job again |
| POST /drafts/{id}/confirm | save the draft and write the change log |
| POST /drafts/{id}/fix | start fixing: the draft waits for the user's next message, which POST /messages turns into a corrected draft (ADR 0017) |
| POST /drafts/{id}/cancel | discard the draft |
| POST /undo | preview the user's most recent save as an undo draft; applies it (ADR 0017) |
| POST /cancel | cancel the user's open draft (/cancel) |
| GET /help | the /help text |
| GET /health | is the service up (used to flush the Pi's backlog) |

- Text and photos follow the same pattern: submit → job id → the Pi checks every few
  seconds until it's done. Jobs and drafts live on the server, so they survive a
  restart of either machine.
- Each request carries the Telegram user id and message id. The service ignores a
  message id it has already seen, so a resent backlog item isn't processed twice.
- Every request (except GET /health) sends two headers: `Authorization: Bearer <token>`
  and `X-Telegram-User-Id: <id>`. Wrong or missing token → 401; unknown user → 403.
  The message id goes in the JSON body.
- A user can only read their own jobs; anyone else's job answers 404, as if it
  doesn't exist.
- If the database is down, the API answers 503, which the Pi treats as "server
  unavailable".
- The service returns ready-to-show reply text plus the buttons to attach, so the Pi
  stays thin and only relays.
  Shape: `{"text": ..., "buttons": [{"label": "Save", "action": "/drafts/7/confirm"}]}`;
  a tap makes the Pi POST to the action path (ADR 0016).

## 8. Using the AI model

**The model is used for:** reading receipts, understanding free-text messages
(updates, questions, fixes), and matching new text to pantry items.
**Not used for:** confirming, saving, undo, price maths, alias lookups, answering
"do we have X?" once the item is known, listing the pantry. Plain code does all of these.
The model never writes to the database: its output is checked by code, and code saves it.
Text updates are saved straight away (they can be undone); receipts wait in a draft until
Save (ADR 0019).

**Models**
- Free text and fixes: qwen3.5:4b with `"think": false`.
- Receipts: qwen3.5:4b reads the photos directly (ADR 0014, from the slice 2 test on 5
  real receipts). About 2 minutes per photo on the server. Context size set explicitly
  (`num_ctx` 8192), photos turned upright first.

**Output format.** Every call passes a JSON schema in Ollama's `format`, so the reply
has a fixed shape. Python then checks the values: known units, prices ≥ 0, state is
have/low/out, dates are valid. If the check fails: retry once, telling the model what was wrong (ADR 0018),
then reply "I couldn't
read that — try rephrasing / a clearer photo".

Text message →
```json
{"intent": "update | question | unknown",
 "changes": [{"item": "tomatoes", "state": "low"}],
 "question": {"kind": "have | cheapest", "item": "eggs"}}
```
Receipt →
```json
{"store": "Costco", "date": "2026-11-29", "subtotal": 82.02, "tax": 2.15, "total": 84.17,
 "lines": [{"raw_text": "KS ORG EGGS 24CT", "quantity": 1,
            "pack_size": 24, "pack_unit": "each", "line_price": 7.99, "discount": 0}]}
```
If lines − discounts + tax don't add up to the total, the draft shows a warning (ADR 0014).
Fix → the model returns edits to the draft; Python applies them, so items the correction
doesn't mention are kept (ADR 0018):
```json
{"edits": [{"action": "rename", "item": "besan", "new_name": "poha"},
           {"action": "set", "item": "sooji", "state": "low"}]}
```

**Matching text to items**
1. Receipt lines: look up that store's learned aliases first (exact match, no model).
2. Anything still unmatched: the model gets the list of existing item names and picks
   one, or proposes a new item (shown as "new item?" in the draft).
3. Each confirmed fix updates the store's aliases.
- Embedding search (nomic-embed-text) can be added later if the item list grows too
  long for one prompt.

## 9. Receipts

**Getting a receipt in**
- Send 1–4 photos as one Telegram album; they're read as one receipt (for long
  receipts). The Pi collects the album's photos and sends them together to
  POST /receipts.
- Any grocery store. The model reads the store name, date, total and each line.
  A store Kirani hasn't seen before shows as "new store?" in the draft and is
  created when you save.

**Turning lines into pantry items**
- Store aliases first, then the model picks an existing item or proposes a new one
  (see §8). Confirmed fixes teach that store's aliases.
- Every line goes into the purchase log, so its price is kept. Household items (paper
  towels, detergent) can be pantry items too. Lines you mark "skip" (clothes,
  one-offs) stay in the log but don't create or update an item. You skip lines with a
  free-text fix, e.g. "skip 7 and 9".
- Saving a receipt sets each linked item's state to "have".

**Discounts**
- A discount line (e.g. Costco instant savings "−3.00") is attached to the item above
  it. The line stores the list price and the discount, and comparisons use the net
  price. The draft shows "$12.99 − $3.00".

**Pack size**
- If the receipt doesn't show one ("EGGS", "BANANAS"), the line saves without it and
  is left out of price comparison. Once you set it (e.g. "Costco eggs are 24"),
  that store's alias remembers it for next time. Saving is never blocked.
- Units are converted for comparison within weight (g, kg, oz, lb) and volume
  (ml, L, fl oz). "each" is only compared with "each".
- "Where is X cheapest?" lists each store's latest unit price, cheapest first, per lb, per fl oz
  or per each; an item bought both by weight and by count gets one list per kind (ADR 0026).

**Duplicate receipt**: same store, date and total as a saved receipt → the draft warns
"looks like a receipt you already saved".

## 10. Failure and recovery

| What goes wrong | What happens |
|---|---|
| Server off / unreachable | Pi saves it to its backlog, replies "Saved — I'll process it when the server is back", sends it once /health answers |
| Postgres or Ollama down on the server | /health reports unhealthy, so the Pi treats it like "server off" |
| Reading fails (timeout, unreadable photo, bad output twice) | Job retries once automatically, then the bot gives the reason and shows Retry. Photos are kept, so no need to resend |
| Model gets it wrong | A text update is saved, and the reply shows exactly what changed: Undo takes it back, Fix corrects it. Receipts aren't saved without Save |
| Same Telegram message sent twice (e.g. backlog resend) | Service ignores a message id it has already seen |
| Same receipt sent twice | Draft warns "looks like a receipt you already saved" |
| New receipt while one is waiting for review | Each person has at most one open draft; the new one replaces it ("previous draft cancelled"). Text updates and questions don't touch it |
| Draft left alone | Expires after 24 h; its buttons then say "expired" |
| Saved something wrong | Undo (button or /undo) takes back your own latest change at once; items someone changed since are left as is. Undo is written to the change log too, so /undo again brings it back |
| Pi restarts while waiting on a job | The Pi records job ids it's waiting on in its SQLite file and resumes checking after restart |

Typed text counts as a fix only after you tap Fix, and only for 10 minutes. Otherwise it's a
new message. This keeps "fix my last change" and "new update" from being confused.

## 11. Security and privacy

**Who can use it**
- Only the two allowed Telegram user ids. The Pi ignores anyone else, sends no reply,
  and logs their user id (also how we find ids during setup).
- The service also checks the user id against its users table, so a request with an
  unknown user is refused even if it reaches the API.

**Pi → server**
- The service API port accepts connections only from the Pi's IP (ufw rule).
- Every request carries a shared secret token in a header. The service rejects
  requests without it.
- Plain HTTP on the home network; no HTTPS for now.

**What's exposed on the network**
| Port | Where | Open to |
|---|---|---|
| Kirani API: prod 8765, dev 8766, family 8767 | Server | Pi only (ufw), one rule per copy |
| Postgres 5432 | Server | localhost only |
| Ollama 11434 | Server | localhost only (dev from the Mac via SSH tunnel) |
| Pi | none | the bot only makes outgoing calls (Telegram, server) |

**Secrets** (Telegram bot token, API token), one set per copy (ADR 0037). Postgres needs no
password: each copy logs in as its own `kirani_<copy>` Linux user over the local socket (peer auth,
ADR 0013).
- In a systemd environment file per copy on each machine (`/etc/kirani/<copy>.env`), readable only
  by root and that copy's user. Never in the repo or in logs.
- Backup copy of the tokens and Telegram ids in the owner's password manager (one entry per copy).
- Each copy's services run as its own non-root user, hardened by systemd (read-only system, no
  devices or privilege changes; review finding 9).

**Privacy**
- Pantry data, receipts and photos stay on the server. No cloud AI.
- Telegram carries our messages and photos; that's the one outside service we accept.

## 12. Deployment

**Copies** (ADR 0033, 0037): Kirani runs as separate copies on the same two machines: `prod` (our
household), `family` (the family household) and `dev` (trying changes). Each has its own bot, Linux
user and database (`kirani_<copy>`), port, settings, photo folder, backlog and backups; nothing is
shared but the machines and the model. `deploy/new-copy.sh` sets one up.

**Getting code onto the machines**: `deploy/deploy.sh <copy> [server|pi]`, run from the Mac:
1. Runs the tests (pytest) on the Mac and stops if any fail.
2. Refuses uncommitted changes, so what's deployed is always a commit. prod and family only
   get `main` exactly as it is on GitHub; dev takes any committed branch.
3. Copies the code with rsync over the `ssh server` / `ssh pi` aliases to a staging folder, then
   installs it in `/opt/kirani/<copy>`, owned by root.
4. Updates the copy's venv from its pinned `requirements.txt`.
5. Server only: applies any new database migrations to the copy's database.
6. Restarts the copy's service and checks it came back (server: GET /health on its port).

**Python**: a venv per machine (Python's built-in `venv`), with exact versions pinned
in `requirements.txt`. The server and bot have separate requirements files, so the Pi
only installs what the bot needs.

**Services** (systemd templates): `kirani-server@<copy>` on the server, `kirani-bot@<copy>` on the
Pi. Each runs as `kirani_<copy>`, loads `/etc/kirani/<copy>.env`, and restarts on failure.

**Where things live** (ADR 0013, 0037): each copy's code and venv in `/opt/kirani/<copy>`, owned by
root and read-only to the service; photos in `/var/lib/kirani/<copy>/receipts`; the Pi's backlog in
`/var/lib/kirani-bot/<copy>/`. deploy.sh does its sudo steps in one `ssh -t` session per machine
(one password prompt each).

**Database changes**: numbered SQL files (`migrations/0001_init.sql`, …). A small
script applies the ones not yet run and records them in a `schema_migrations` table.

**First-time machine setup** (creating users, installing Postgres, ufw rules, env
files, binding Ollama to localhost) is a written checklist in `docs/setup.md`, not
automated.

**Backups** (ADR 0030, 0031, 0037): `kirani-backup@<copy>.timer` dumps a copy's database and
receipt photos nightly around 03:00 into `/var/backups/kirani/<copy>` (newest 14 kept), on the server
only, for prod and family (not dev). They cover
mistakes, not a dead disk or a lost laptop (accepted risk). `deploy/restore-check.sh` proves a
backup restores.

## 13. Repo layout
```
kirani/
├── server/             the Kirani service (runs on the server)
│   ├── kirani_server/  API, database, model calls, receipts, parsing
│   └── requirements.txt
├── bot/                Pi Telegram bot
│   ├── kirani_bot/     Telegram handling, backlog, API client
│   └── requirements.txt
├── tests/              server tests only (see §16)
├── migrations/         numbered SQL files
├── deploy/             deploy.sh, new-copy.sh, systemd unit templates, backups
├── spikes/             throwaway tests (e.g. the receipt-reading test)
└── docs/               design.md, decisions/, setup.md
```
- The bot and server share no code. The JSON API in §7 is the only contract between
  them, so each can be deployed on its own.

## 14. Slices (build order)
1. **Walking skeleton**: Telegram → Pi → POST /messages → job → Pi checks → reply
   (echo, no model). Postgres with migrations, users table, token auth, ufw,
   deploy.sh, systemd on both machines, docs/setup.md.
2. **Receipt-reading spike** (throwaway, in spikes/): vision vs OCR+text on 5–10 real
   receipts; also time qwen3.5:4b on free text. Result → ADR.
3. **Free-text pantry updates**: parse → draft → Save/Cancel → items + change_log;
   "do we have X?".
4. **Fix, /undo, one open draft per person, 24 h expiry.**
5. **Receipts → purchase log**: albums, aliases, discounts, skip, new store,
   duplicate warning; saving sets items to "have".
6. **Price comparison**: pack sizes, unit conversion, "where is X cheapest?".
7. **Resilience**: Pi backlog, job resume after restart, auto-retry + Retry.

## 15. Open questions
- Settled in slice 1: FastAPI, python-telegram-bot, psycopg 3, API port 8765 (ADR 0010);
  jobs run in a worker inside the service (ADR 0011).
- Settled in slice 2: receipts are read by the vision model, no OCR (ADR 0014). Slice 5's
  details (date check, aliases by printed name, non-grocery receipts, photo upload, the 25-minute
  wait, rotation, Undo for receipts) are in ADR 0020.
- Decided, not yet built: unrecognized receipt products are looked up by barcode in Open Food
  Facts, a second outside service (ADR 0022). §5 and §11 change when it's built, after receipt Save.
- Backups: settled once real data existed (ADR 0030); server only (ADR 0031).
- More households: one Kirani copy per household, nothing shared (ADR 0033); built with
  production (ADR 0032).

## 16. Testing
- pytest, tests written before the code (see CLAUDE.md). Start simple: a few clear
  cases per feature (one normal case, one edge case, one bad input), more only when
  a bug shows a gap.
- **What's tested:** the server service, meaning Kirani's own functionality: parsing
  results into drafts, confirm/fix/undo, pantry state, receipts and aliases, unit
  prices, API endpoints.
- **Not tested:** the Telegram bot on the Pi. It's checked by hand when deployed.
- **Database:** tests run against a real Postgres test database (`kirani_test`),
  rebuilt from the migrations, never the real `kirani` database.
- **AI model:** unit tests never call Ollama. They use saved model replies (good,
  malformed, wrong) to test checking, retry and drafts. A separate eval script
  (`spikes/` → later `eval/`) runs the real model on saved receipts and messages and
  reports accuracy; it's run on purpose, not with every test run.
- **Where and when:** tests run on the Mac, where Postgres hosts `kirani_test`.
  deploy.sh refuses to deploy if any test fails.
- Folder: `tests/` (server only).
