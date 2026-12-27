# Kirani — explained in plain words

A running guide to what gets built in this project and why, written for someone who
hasn't used these tools before. It's updated with every change.
Diagrams (what runs where, a receipt's journey, the data model): [architecture.md](architecture.md).

---

## Words you'll see

| Word | Plain meaning |
|---|---|
| **Database** | Where Kirani keeps everything it remembers. We use PostgreSQL ("Postgres"). |
| **Table** | One list inside the database, like a spreadsheet tab: `users`, `jobs`, … |
| **Row / column** | A row is one entry (one user). A column is one field of it (their name). |
| **Schema** | The shape of the database: which tables exist and what columns they have. |
| **Primary key (id)** | A number that uniquely names a row, so other tables can point to it. |
| **Foreign key** | A column that points at a row in another table (a job's `user_id` points at a user). |
| **Migration** | A small, numbered SQL file that changes the schema one step. See below. |
| **SQL** | The language for talking to a database: `CREATE TABLE …`, `SELECT … FROM …`. |
| **Transaction** | A group of database changes that are saved together, or not at all. |
| **JSONB** | A Postgres column type that can hold a small JSON document (flexible data). |
| **venv** | A private box of Python libraries for this project, so they don't clash with others. |
| **Dependency** | A library someone else wrote that our code uses (e.g. psycopg). |
| **pytest** | The tool that runs our tests. |
| **Fixture** | A pytest setup step a test asks for by name (e.g. "give me a fresh database"). |
| **API / endpoint** | The server service's "front desk". Each endpoint is one thing you can ask it, like `POST /messages`. |
| **Job** | A "work to do" ticket. The Pi drops one off and keeps asking "is it done yet?" |
| **FastAPI** | The library we build the API with. We describe each request's fields and types; it rejects anything that doesn't fit. |
| **uvicorn** | The program that actually runs the FastAPI app and listens on port 8765. |
| **Header** | A labelled extra line sent with a web request, outside the main content, e.g. `Authorization: Bearer <token>`. |
| **Bearer token** | A shared secret. Whoever "bears" (holds) it is let in. The Pi sends it on every request. |
| **Status code** | The number an API answers with: 200 OK, 202 accepted (work queued), 401 bad token, 403 not allowed, 404 not found, 422 bad input, 503 temporarily unavailable. |
| **Background worker** | A loop inside the service that keeps picking up pending jobs and doing them. |
| **systemd** | Linux's service manager: starts our programs at boot and restarts them if they crash. |
| **ufw** | The firewall: decides which machines may connect to which ports. |

---

## Migrations, in simple terms

The database starts empty: no tables at all. Over the life of the project we'll keep
adding tables and columns (users now, receipts later, maybe a new column next year).

A **migration** is one small file describing one step of that change, like a recipe step:

```
migrations/
  0001_init.sql        ← step 1: create users and jobs
  0002_pantry.sql      ← step 2 (later): create items
  0003_receipts.sql    ← step 3 (later): create stores, receipts, …
```

Why bother, instead of just editing the database by hand?
- **Every machine ends up identical.** The test database on the Mac and the real one
  on the server are built from the same steps, in the same order.
- **Nothing runs twice.** The database remembers which steps it has already done.
- **History.** The files are in git, so you can see when and why each table changed.
- **Your data is kept.** A new step changes the shape; it doesn't start over.

Rule of thumb: **never edit a migration that has already run on the server.** Add a new,
higher-numbered one instead.

### What `migrate.py` does, step by step

`server/kirani_server/migrate.py` is the small program that runs those steps.

1. **Makes sure there's a checklist table** called `schema_migrations`. It holds the
   name of every step already done. (Created on the very first run.)
2. **Reads the checklist**: e.g. "0001_init.sql is done".
3. **Goes through `migrations/` in number order** and skips any file already on the list.
4. **For each new file**, it runs the SQL and adds the file's name to the checklist —
   both inside one transaction, so if the SQL fails halfway, nothing is kept and
   the file isn't ticked off. You fix it and run again.
5. **Prints what it did**: `Applied: 0001_init.sql` or `Nothing to apply`.

deploy.sh will run it on the server on every deploy, so new steps are applied automatically.

---

## The data model

See [data-model.md](data-model.md): the diagram, where to start reading, and what every column means.

---

## What's been built so far

### Slice 1 · change 1: the database (2026-12-01)

| File | What it does, in plain words |
|---|---|
| `migrations/0001_init.sql` | Step 1 of the database: creates `users` (the two allowed people) and `jobs` (work tickets). A rule stops the same Telegram message from creating two jobs. |
| `server/kirani_server/db.py` | Opens a connection to the database. Reads *which* database from the `KIRANI_DATABASE_URL` setting, so the same code works on the Mac and the server. |
| `server/kirani_server/migrate.py` | Runs the migration steps that haven't run yet (see above). |
| `server/kirani_server/users.py` | Adds a user and looks one up. Also a command: `python -m kirani_server.users add <telegram_id> <name>`. Telegram ids are added by command so they never end up in git. |
| `server/kirani_server/__init__.py` | Empty. Its presence tells Python "this folder is a package you can import". |
| `server/requirements.txt` | The exact library versions the server needs (psycopg, the Postgres driver). |
| `server/requirements-dev.txt` | Extra libraries only for the Mac (pytest). |
| `tests/conftest.py` | Shared test setup: gives each test a fresh, empty test database. Refuses to run unless the database name ends in `_test`, so tests can never wipe real data. |
| `tests/test_migrate.py` | Checks migrations create the tables, and that running them twice does nothing. |
| `tests/test_users.py` | Checks adding a user works, a duplicate is refused, and an unknown user isn't found. |
| `pytest.ini` | Tells pytest where the code (`server/`) and tests (`tests/`) are. |

**On the Mac (not in git):** Postgres 18 (Homebrew), the `kirani_test` database, and `.venv/`.

**Try it:** `.venv/bin/pytest -v` runs the 5 tests.

### Slice 1 · change 2: the service API (2026-12-02)

What happens to a message now:
1. The Pi sends `POST /messages` with the token, your Telegram id, and the text.
2. The API checks the token (401 if wrong) and that you're a user (403 if not),
   checks the text (422 if empty or over 4000 characters), and creates a **job**.
   It answers straight away with the job's number: `{"job_id": 1}`.
3. The **background worker** notices the pending job within a second and does it.
   For now that just means replying `echo: <your text>`.
4. The Pi asks `GET /jobs/1` until the status is `done`, then shows the reply.

| File | What it does, in plain words |
|---|---|
| `server/kirani_server/app.py` | The API itself: the three endpoints (`/health`, `/messages`, `/jobs/{id}`), the token and user check, and the background worker that starts with the service. |
| `server/kirani_server/jobs.py` | Creates jobs (and hands back the same job if a message is sent twice), reads them, and runs the next pending one. Today "running" means echoing the text; slice 3 swaps in the AI model. |
| `server/kirani_server/config.py` | Reads the two settings the service needs, the database address and the secret token, and stops with a clear message if either is missing. |
| `tests/test_jobs.py` | Checks: a repeated message gives the same job, the worker echoes a pending job, and an empty queue does nothing. |
| `tests/test_api.py` | Checks: health works, bad tokens and strangers are refused, bad text is rejected, jobs are created and returned, and you can't read someone else's job. |
| `server/requirements.txt` | Now also lists FastAPI and uvicorn. `requirements-dev.txt` adds httpx, which the tests use to call the API. |

**Try it yourself** (from the repo folder, in your own terminal):
```
export KIRANI_DATABASE_URL=postgresql://localhost/kirani_test KIRANI_API_TOKEN=smoke PYTHONPATH=server
.venv/bin/uvicorn kirani_server.app:main_app --factory --port 8765
```
Then open http://localhost:8765/docs in a browser: FastAPI draws a page listing every
endpoint, and you can try them there.

### Slice 1 · change 3: the Pi bot (2026-12-01)

The last piece of the walking skeleton: a Telegram message now goes all the way round.

| File | What it does, in plain words |
|---|---|
| `bot/kirani_bot/main.py` | The bot. Ignores strangers, forwards your message to the server, checks the job every 2 seconds, and replies. Says "still working" after 2 minutes (ADR 0012). |
| `bot/kirani_bot/api_client.py` | The two calls to the server: send a message, check a job. |
| `bot/kirani_bot/config.py` | Reads the bot's four settings: Telegram token, API address, API token, allowed ids. |
| `bot/requirements.txt` | python-telegram-bot and httpx, pinned. |

**On the Mac (not in git):** `.venv-bot/`, the bot's own venv (its httpx version differs from the server's tests).


### Slice 1 · change 4: deploy (2026-12-01)

| File | What it does, in plain words |
|---|---|
| `deploy/deploy.sh` | Puts the code on the server or the Pi: tests, refuses uncommitted changes, copies, installs libraries, runs migrations, restarts and checks. |
| `deploy/kirani-server.service`, `kirani-bot.service` | Tell systemd how to run each service: as the `kirani` user, restarted if it crashes, started at boot. |
| `deploy/kirani.env.example` | What goes in each machine's settings file, without real values. |
| `docs/setup.md` | The runbook: the exact steps of the first deployment, with expected output, plus where secrets live. |


### Slice 2: receipt-reading spike (2026-12-02)

A throwaway experiment, not part of the app: does Kirani read receipts better by showing the photo
to a vision model (A), or by turning it into text with OCR first (B)?

| File | What it does, in plain words |
|---|---|
| `spikes/receipt_reading/read_receipts.py` | Reads each receipt both ways on the server and saves the answers and timings. |
| `spikes/receipt_reading/score.py` | Compares the answers with the correct ones and prints a table. |
| `spikes/receipt_reading/free_text_timing.py` | Times the small model on five pantry messages. |
| `spikes/receipt_reading/common.py` | The shared Ollama call, the answer format and the instructions. |

Result (5 receipts, 4 places): A wins. It read store and total right every time and 24 of 25 lines,
at about 2 minutes per photo; dates are its weak spot. B was faster but OCR garbled crumpled and
sideways photos. Decision: ADR 0014. Receipts themselves stay out of git.
`prep_images.py` turns iPhone photos upright before reading.


### Slice 3 · change 1: the pantry, without the model (2026-12-02)

| File | What it does, in plain words |
|---|---|
| `migrations/0002_pantry.sql` | Adds the pantry (`items`), changes waiting for Save (`drafts`) and the diary of saved changes (`change_log`). |
| `server/kirani_server/pantry.py` | Makes drafts, saves them (updating items and writing the diary in one go), cancels them, and answers "do we have X?". Only the person who made a draft can save or cancel it. |
| `tests/test_pantry.py` | Checks: a draft changes nothing until saved; saving updates items and logs before/after; a new item is created; a draft can't be saved twice or by someone else; "do we have X?" for each state and for unknown items. |
| `tests/test_migrate.py` | Now checks every migration file, not a fixed list. |


### Slice 3 · change 2: the parser (2026-12-02)

| File | What it does, in plain words |
|---|---|
| `server/kirani_server/model.py` | Sends a prompt to the local model and returns its JSON reply. |
| `server/kirani_server/parsing.py` | Builds the prompt (rules, examples, items we already track), checks the reply, asks once more if it's bad, then gives up politely. A question can never carry pantry changes. |
| `tests/test_parsing.py` | Uses saved model replies (good, malformed, wrong) instead of the real model. |


### Slice 3 · change 2b: the free-text eval (2026-12-02)

| File | What it does, in plain words |
|---|---|
| `eval/free_text.py` | Sends 33 sample messages (14 Indian groceries, 3 rice varieties) to the real model on the server (through an SSH tunnel) and scores the answers. Latest: 32/33, about 12 s per message. |


### Slice 3 · change 3: wiring (2026-12-02)

| File | What it does, in plain words |
|---|---|
| `server/kirani_server/messages.py` | Decides the reply: an update becomes a draft with Save / Cancel buttons, "do we have X?" is answered from the pantry, anything else gets help. Also words the Saved / Cancelled replies. |
| `server/kirani_server/jobs.py` | Message jobs now go to the model instead of echoing. |
| `server/kirani_server/app.py` | New: `POST /drafts/{id}/confirm` and `/cancel`. Someone else's draft → 404, already used → 409. |
| `server/kirani_server/pantry.py` | New `item_names()`: every tracked item, for the model's prompt. |
| `docs/decisions/0016` | Replies are text plus buttons; each button carries the API path the Pi calls when tapped. |
| `tests/test_messages.py`, `test_jobs.py`, `test_api.py` | Each kind of reply, Save/Cancel endpoints, and failures; the model is replaced by a fake (`monkeypatch`). |


### Slice 3 · change 4: the bot's buttons (2026-12-02)

| File | What it does, in plain words |
|---|---|
| `bot/kirani_bot/main.py` | Shows Save / Cancel under a draft. A tap calls the server and replaces the draft with "Saved" or "Cancelled", which also removes the buttons. Only plain API paths are accepted as button data, so a tampered button can't send our token elsewhere. |
| `bot/kirani_bot/api_client.py` | New `post_action()`: POSTs to a tapped button's path. |


### Slice 4 · change 1: one open draft, expiry, /cancel (2026-12-03)

| File | What it does, in plain words |
|---|---|
| `migrations/0003_drafts_fix_undo.sql` | Drafts can now be `undo` drafts and can be marked "being fixed"; the database refuses a second open draft for the same person. |
| `server/kirani_server/pantry.py` | A new update cancels your unsaved draft. Drafts older than 24 hours expire when someone next uses one. |
| `server/kirani_server/messages.py` | "Previous draft cancelled." in front of a new draft; "This draft expired" when an old one is tapped; the `/cancel` reply. |
| `server/kirani_server/app.py` | New `POST /cancel` and `GET /help`. |
| `tests/` | Replacing drafts, the one-draft rule in the database, 23 h vs 25 h, `/cancel`, `/help`. |


### Slice 4 · change 2: /undo (2026-12-03)

| File | What it does, in plain words |
|---|---|
| `server/kirani_server/undo.py` | Finds your last save and reverses it: states go back, items it added are removed. Items someone changed since are left alone and listed. Undoing twice brings the change back. |
| `server/kirani_server/messages.py` | The /undo preview with Undo / Keep, and the "Undone" reply. |
| `server/kirani_server/pantry.py` | Drafts of any kind (undo uses them); change-log rows return their id. |
| `server/kirani_server/app.py` | New `POST /undo`. |
| `tests/test_undo.py` | Undo an update, a new item, a whole save; undo twice; skip items changed since; only your own saves; re-check at Save. |


### Slice 4 · change 3: Fix (2026-12-03)

| File | What it does, in plain words |
|---|---|
| `server/kirani_server/parsing.py` | For a fix, the model says only what to change (set / remove / rename) and Python applies it to the draft, so nothing else gets lost. "low" or "out" can't be item names. A retry now tells the model what was wrong. |
| `server/kirani_server/messages.py` | Drafts get a Fix button. After tapping it, your next message corrects the draft and you get a new one to Save. |
| `server/kirani_server/pantry.py` | Marks a draft as "being fixed" and finds it again. |
| `server/kirani_server/app.py` | New `POST /drafts/{id}/fix`. |
| `docs/decisions/0018` | Why fixes are edits instead of a rewritten list (5/8 → 8/8 in the eval). |
| `eval/free_text.py` | 8 fix cases against the real model. |


### Slice 4 · change 4: the bot's commands (2026-12-03)

| File | What it does, in plain words |
|---|---|
| `bot/kirani_bot/main.py` | Understands /undo, /cancel, /help (and /start). Tells Telegram the command menu when it starts. Commands are never sent to the model as pantry updates. |
| `bot/kirani_bot/api_client.py` | New `command()`: calls a command's endpoint and gets the reply straight back. |


### Slice 4: plain-words replies (2026-12-03)

Replies no longer show "milk: have → out". States read as **in stock / running low / finished**:
"• Milk: finished (was in stock)", "• Ghee: in stock (new item)", and for /undo
"• Atta: remove from the pantry", "• Toor dal: back to in stock". One function in
`messages.py` (`_line`) words every list, so they all read the same way.

### Slice 4 · rework, change 1: updates save at once, Undo (2026-12-03)

The owner found the Save tap on every message to be friction (ADR 0019).

| File | What it does, in plain words |
|---|---|
| `server/kirani_server/messages.py` | An update is saved straight away: "Saved:" with what changed and an Undo button. /undo and the button undo your latest change at once; older messages' buttons say "Only your latest change can be undone or fixed." |
| `server/kirani_server/pantry.py` | `save_now`: saves and logs in one go. The save-and-log code is shared with receipts' Save. |
| `server/kirani_server/undo.py` | `undo_save`: undo at once, latest change only, refusing a second tap. |
| `server/kirani_server/app.py` | New `POST /drafts/{id}/undo` (the button). |
| `bot/kirani_bot/main.py` | Removes the buttons from your previous change's message when a new change arrives, so only the latest shows them. |
| `docs/decisions/0019` | Why updates save at once, and the details you picked. |

### Slice 4 · rework, change 2: Fix on your latest change (2026-12-03)

| File | What it does, in plain words |
|---|---|
| `server/kirani_server/fix.py` | Tap Fix under your latest change, type the correction within 10 minutes, and the corrected change replaces the original. Undo after that takes back the whole thing. |
| `migrations/0004_fix_window.sql` | Remembers when Fix was tapped, for the 10-minute window. |
| `server/kirani_server/messages.py` | Saved changes get Undo and Fix. /cancel ends a fix that's waiting. |
| `server/kirani_server/app.py` | `POST /drafts/{id}/fix` works on your latest saved change. |


### Slice 5 · step 5a: reading a receipt (2026-12-03)

Kirani can now read a receipt from 1–4 photos, but nothing sends photos to it yet (step 5b).

| File | What it does, in plain words |
|---|---|
| `server/kirani_server/receipts.py` | Sends the photos to the model with the spike's rules, then checks every value: prices not negative, units from a fixed list, a real date. A date in the future or over 60 days old becomes the day you sent it, marked unclear. Works out whether the lines add up to the total, for a warning later. |
| `server/kirani_server/model.py` | A second kind of call that includes photos, with more room for long receipts and a 15-minute limit. |
| `eval/receipts.py` | Runs the real model on the saved receipts and prints a score table. `--telegram-size` shrinks photos the way Telegram does first. |
| `docs/decisions/0020` | The receipt details you picked for slice 5. |


### Slice 5 · step 5b: sending a receipt to the bot (2026-12-03)

You can now send a receipt photo (or an album of up to 4) to the bot. It replies "Reading your
receipt…" and, a couple of minutes later, what it read. Nothing is saved to the pantry yet (step 5c).

| File | What it does, in plain words |
|---|---|
| `bot/kirani_bot/main.py` | Collects an album's photos, sends them to the server, waits up to 25 minutes for the result. |
| `server/kirani_server/photos.py` | Checks each photo really is a photo and not too big, then keeps it on the server. |
| `server/kirani_server/app.py` | New `POST /receipts`. |
| `server/kirani_server/jobs.py` | Receipt jobs: the worker reads the photos in the background. |
| `server/kirani_server/receipts.py` | The reply: store, date, lines, total, and warnings. |
| `deploy/kirani-server.service` | Creates the photo folder `/var/lib/kirani/receipts` on deploy. |

### Slice 5 · step 5c, change 1: matching lines to items, the receipt draft (2026-12-03)

A receipt now becomes a draft to review: each line shows which pantry item Kirani thinks it is,
or "skipped" for things that aren't pantry items (flowers, gift cards). Only Cancel for now; Save
comes in the next change.

| File | What it does, in plain words |
|---|---|
| `migrations/0005_receipts.sql` | The purchase log: stores, receipts, receipt lines, and what each store's printed names mean. |
| `server/kirani_server/matching.py` | For each line: a name this store taught us before, otherwise one question to the model for all the rest. |
| `server/kirani_server/receipt_drafts.py` | The receipt job: read, match, make the draft and its text, with warnings (new store, duplicate, unclear date, doesn't add up). |
| `eval/receipts.py` | Also scores matching: each printed name against the item you'd expect. |
| `docs/decisions/0021` | Skipping non-pantry lines, Undo only after Save, the matching eval, and smaller details. |

### Slice 5 · step 5c, change 2: saving a receipt (2026-12-07)

A receipt draft now has a Save button. Saving files the trip in the purchase log, marks its items
"in stock" (adding new ones), and teaches the store's memory what each printed line means, so the
next receipt from that store needs the model less. Lines the model couldn't name are kept with
their price, without an item (ADR 0023). Undoing a saved receipt came in the next change (5c-3).

| File | What it does, in plain words |
|---|---|
| `server/kirani_server/receipt_save.py` | The save: store, receipt, lines, items, store memory and change log, all or nothing. |
| `server/kirani_server/messages.py` | Save sends a receipt draft to the new code; /undo after a receipt save says it's coming. |
| `server/kirani_server/receipt_drafts.py` | The draft now has Save and Cancel. |
| `server/kirani_server/pantry.py` | The change log can record a receipt, not only items. |
| `server/kirani_server/undo.py` | Refuses to half-undo a saved receipt until receipt Undo exists. |
| `docs/decisions/0023` | "?" lines saved as unknown; every saved line teaches the store's memory. |

### Slice 5 · step 5c, change 3: undoing a saved receipt (2026-12-08)

The "Saved" reply under a receipt now has an Undo button, and /undo works after a receipt too. It
takes the receipt and its lines out of the purchase log and puts each item back the way it was.
/undo again brings the receipt back exactly. An item that another receipt still lists is left as
it is and the reply says so; before this, undo failed with an error in that case, also for text
updates (ADR 0024).

| File | What it does, in plain words |
|---|---|
| `server/kirani_server/undo.py` | Undo now knows receipts: removes one (keeping a full copy in the change log) or rebuilds it from that copy. Says why something is left as is. |
| `server/kirani_server/messages.py` | The Undo button under a saved receipt, and the receipt line in the "Undone" reply. The temporary "comes in the next update" answer is gone. |
| `docs/decisions/0024` | An item another receipt still lists is left as is. |

### Slice 5 · step 5d, change 1: fixing a receipt draft's lines (2026-12-08)

A receipt draft now has Save · Fix · Cancel. Tap Fix and type one correction, like "2 is salad
kit", "skip 7" or "not sure what 1 is"; the draft comes back corrected, ready to save or fix
again. Lines the correction doesn't mention can't change, because the model only says what to
change and Python does the changing. Checked on the real model: 10 of 10 typical corrections
right, about 9 seconds each. Fixing the store and the date comes next (5d-2).

| File | What it does, in plain words |
|---|---|
| `server/kirani_server/receipt_fix.py` | The prompt, the checks on the model's edits, applying them, and the "waiting for a correction" state. |
| `server/kirani_server/messages.py` | Fix on a receipt draft, the correction message, and /cancel during a receipt fix. |
| `server/kirani_server/receipt_drafts.py` | The draft gets a Fix button. |
| `server/kirani_server/replies.py` | The shape of a reply, in its own small file so two files don't need each other. |
| `eval/receipt_fix.py` | The real-model check: 10 made-up corrections on a made-up draft. |
| `docs/decisions/0025` | What a fix can change, remembering store names, and the edit format. |

### Slice 5 · step 5d, change 2: fixing the store and the date; store names (2026-12-08)

Fix can now change the store ("store is Costco") and the date ("date is 29 Nov"). A store you fix
is remembered on Save: if the receipt printed "COSTCO WHOLESALE", the next receipt printed that way
is filed under Costco without a fix (review finding 7). A known store now shows under its own
name in the draft. After a store or date fix, the "already saved" warning is checked again.
Real-model check: 15 of 15 corrections right, about 10 seconds each. This finishes slice 5.

| File | What it does, in plain words |
|---|---|
| `migrations/0006_store_names.sql` | The new table: other names a store is printed under. |
| `server/kirani_server/matching.py` | Finding a store also checks its other names. |
| `server/kirani_server/receipt_fix.py` | Store and date corrections; matching a typed store to a known one. |
| `server/kirani_server/receipt_drafts.py` | Shows a known store's own name; keeps the printed one for Save. |
| `server/kirani_server/receipt_save.py` | Remembers the printed store name on Save. |
| `eval/receipt_fix.py` | Five store and date cases added. |

### Slice 6 · step 6a: "where is X cheapest?" (2026-12-08)

Ask "where is atta cheapest?" (or "which store has the cheapest atta?", "best price for olive
oil?") and Kirani answers from your saved receipts: each store's latest price per lb, per fl oz or
per each, cheapest first, with the pack size and date (ADR 0026). Lines without a pack size can't
be compared; the answer says how many were left out. No model call for the answer itself.

| File | What it does, in plain words |
|---|---|
| `server/kirani_server/prices.py` | The unit price maths and the answer. |
| `server/kirani_server/messages.py` | A "cheapest" question now gets the answer; /help mentions it. |
| `eval/free_text.py` | Three more ways of asking, all recognized by the real model. |
| `docs/decisions/0026` | Latest price per store, US units, weight and count as separate lists. |

### Slice 6 · step 6b: "Costco eggs are 24" (2026-12-08)

Tell Kirani a pack size the receipt didn't print, like "Costco eggs are 24" or "the atta at Apni
Mandi is a 20 lb bag". It fills in that store's past lines and its memory for that item where
the size is missing (never changing a printed size), so "where are eggs cheapest?" can use them,
and the next receipt already knows. Saved at once with Undo. No store named: if only one store
has such lines it's that one, otherwise Kirani asks. The price answer now says how to add a
missing size. Real model: pack-size messages 8/8; all text messages 42/44 (one new miss, a
spelling: "toor daal"; accepted, ADR 0027); about 2 seconds slower per message.

| File | What it does, in plain words |
|---|---|
| `server/kirani_server/parsing.py` | A fourth kind of message, "pack size"; unit spellings shared with receipts. |
| `server/kirani_server/pack_sizes.py` | Fills in the missing sizes, logged so Undo can take them back. |
| `server/kirani_server/undo.py` | Undo knows pack sizes. |
| `server/kirani_server/messages.py` | The pack-size reply with Undo; one "Undone" line per pack size. |
| `server/kirani_server/prices.py` | "Not compared" now says how to add the size. |
| `eval/free_text.py` | Eight pack-size messages, and one that must stay an update. |
| `docs/decisions/0027` | Which lines get the size, saving at once, no store named. |

### Slice 7 · step 7a: retries, Retry, and restarts on the server (2026-12-08)

When a job fails (say the model times out), Kirani now tries once more by itself. If that fails
too, the reply says why in plain words and has a Retry button. Jobs cut off by a service restart
run again when it starts. /health now also checks the model is running, so the Pi will know the
server can't do the work (used by the backlog in 7b).

| File | What it does, in plain words |
|---|---|
| `server/kirani_server/jobs.py` | One automatic retry, the failed reply with Retry, retrying on request, picking up interrupted jobs. |
| `server/kirani_server/app.py` | `POST /jobs/{id}/retry`; /health checks Ollama too; the worker picks up interrupted jobs at start. |
| `server/kirani_server/model.py` | `ollama_ok`: is the model answering? |
| `bot/kirani_bot/main.py` | Shows a failed job's reason and Retry button, and waits for the job after Retry. |
| `docs/decisions/0028` | The slice 7 decisions: late album photos, bot tests, and the smaller calls. |

### Slice 7 · step 7b: the Pi's backlog (2026-12-08)

When the server is off, or up but the database or model isn't, the Pi no longer says "Server
unreachable" to a message or receipt. It keeps it in a small file and replies "Saved. I'll process
it when the server is back." Every 30 seconds it checks; once the server is healthy, it sends what
it kept, in order, and answers each as usual. The Pi also remembers which answers it's waiting for,
so a Pi restart doesn't lose them. Commands (/undo, /cancel) and buttons still say "unreachable".

| File | What it does, in plain words |
|---|---|
| `bot/kirani_bot/backlog.py` | The notebook: what's queued, and which jobs are being waited on (SQLite). |
| `bot/kirani_bot/main.py` | Queues when the server is down, sends the queue when it's back, resumes waits at start. |
| `bot/kirani_bot/api_client.py` | `healthy()`: asks /health. |
| `bot/kirani_bot/config.py` | Where the backlog file lives. |
| `deploy/kirani-bot.service` | Creates the bot's own folder for the file (`StateDirectory`). |
| `tests/test_backlog.py` | The backlog's tests: order, removal, waits, surviving a restart. |
| `pytest.ini` | Tests can now import the bot package too. |

### Slice 7 · step 7c: late album photos (2026-12-08)

Sometimes one photo of an album reaches the Pi a few seconds after the others, and used to be read
as a separate receipt that replaced the first draft. Now, if a photo belongs to an album sent in
the last minute, the bot says "Got another photo for that receipt: reading all of them again." and
sends all the photos together; the new draft replaces the partial one.

| File | What it does, in plain words |
|---|---|
| `bot/kirani_bot/albums.py` | Remembers albums sent in the last minute and merges a late photo into one. |
| `bot/kirani_bot/main.py` | Uses it when a photo arrives. |
| `tests/test_albums.py` | Its tests: merging, the one-minute limit, photo order. |

### "What do we have?" (2026-12-08)

Asking "what do we have in pantry" used to get "I don't know about pantry contents yet", because
Kirani only understood questions about one item. Now it lists the pantry, what needs buying
first:

```
Running low (2): atta, ghee
Finished (1): milk
In stock (14): amul milk, basmati rice, ...
```

"What's running low?" and "what are we out of?" show just that group.

| File | What it does, in plain words |
|---|---|
| `server/kirani_server/parsing.py` | Three new question kinds for the model to pick, with examples. |
| `server/kirani_server/pantry.py` | `answer_list`: builds the list from the database. |
| `server/kirani_server/messages.py` | Sends list questions to it; help mentions it. |
| `eval/free_text.py` | Six new cases on the real model. |
| `docs/decisions/0029` | The decision. |

### Backups (2026-12-08; server only since 2026-12-09)

Every night at 3 a.m. the server saves a copy of the database and the receipt photos, keeping
two weeks. The copies stay on the server (ADR 0031), so they undo mistakes but don't survive the
server's disk dying. A check script proves a backup actually restores.

| File | What it does, in plain words |
|---|---|
| `deploy/backup.sh` | Makes one backup and removes ones older than the newest 14. |
| `deploy/kirani-backup.service`, `.timer` | Run it every night at 03:00. |
| `deploy/deploy.sh` | Sets up the backup folder and the timer. |
| `deploy/restore-check.sh` | Restores the newest backup into a throwaway database to prove it works. |
| `docs/setup.md` | Setup, and how to restore a backup. |
| `docs/decisions/0030`, `0031` | The decisions. |

### The main machine is now "the server" (2026-12-10)

The docs, learning notes and code comments call the main machine "the server" instead of its
brand name (ADR 0034). Its SSH name (and the
`deploy.sh` target) changes later, with the production work.

### A reader-friendly README (2026-12-10)

`README.md` now explains what Kirani is and why, shows a sample Telegram conversation, lists what
it does, draws how the Pi and the server fit together, and points to the right document for each
question. The Claude Code shortcuts moved to the end.

### Fixes from the independent review, part 1: the server (2026-12-10)

An outside review before production (ADR 0035) found no data loss, but some weak spots. On the
server:
- Text messages now run before receipts still waiting their turn, so "out of milk" doesn't wait
  10 minutes behind a 4-photo receipt.
- A job cut off by a lost database connection is picked up on the worker's next pass, not only
  after a restart.
- Tapping Retry twice quickly can't run the job twice.
- Undo can't overwrite the other person's change made at the same moment.
- Receipt quantities and pack sizes too small or too big for the database are rejected.

| File | What changed |
|---|---|
| `server/kirani_server/jobs.py` | Text first; `run_pending`; Retry in one statement. |
| `server/kirani_server/app.py` | The worker uses `run_pending` each pass. |
| `server/kirani_server/undo.py` | Locks items while undoing. |
| `server/kirani_server/receipts.py` | Amount limits. |
| `docs/decisions/0035` | The decisions; ADR 0009 and 0012 marked as amended. |

### Fixes from the independent review, part 2: the bot (2026-12-10)

- A slow answer is no longer lost: after the usual wait the bot says it's still in the queue and
  keeps checking for up to 2 hours.
- If the server refuses the bot's token (say, after changing it on one machine only), queued
  messages are kept, not thrown away.
- Editing a sent message now gets "I don't read edited messages: send it again as a new message."
  instead of the old answer repeated.
- The bot's risky paths now have tests, run on the Mac with the rest (ADR 0035).

| File | What changed |
|---|---|
| `bot/kirani_bot/main.py` | Longer waiting, token refusal kept, edits answered, `handlers()`. |
| `tests/test_bot.py` | 13 tests with stand-ins for Telegram and the server. |
| `server/requirements-dev.txt` | The Mac's test setup installs the bot's packages too (httpx 0.28.1, which python-telegram-bot needs). |

### Production step 1: tests on GitHub (2026-12-11)

Every pull request and every change to main now runs all the tests on a fresh GitHub machine with
its own database, and the PR shows a tick or a cross. GitHub's free plan can't block merging a
failing PR in a private repo, so the guard moves to the release step (step 3): only a main whose
tests pass is released and deployed.

| File | What it does |
|---|---|
| `.github/workflows/ci.yml` | The "Tests" workflow. |
| `tests/test_undo.py` | One test connected in a way that drops the password; it now uses the shared test address. |
| `docs/decisions/0032` | Notes the change from branch protection to guarding at release. |

### Code formatting with ruff (2026-12-11)

All Python files now follow one layout, applied by `ruff format` (settings in `pyproject.toml`,
line length 110). Layout only: the code itself is unchanged, checked by comparing each file's parsed
code before and after, and all tests pass. The lint fixes and the CI checks follow in their own
changes (ADR 0036, still to be written).

| File | What changed |
|---|---|
| `pyproject.toml` | New: settings for the development tools. |
| `server/requirements-dev.txt` | `ruff`, for the Mac and GitHub only. |
| 42 Python files | Reformatted. |

### Lint fixes with ruff (2026-12-11)

`ruff check` now passes with a wider set of rules: likely bugs, import order, modern syntax,
simpler code and the common security checks. `pyproject.toml` lists the rules, and each one
switched off has its reason beside it. No behaviour changes; all tests pass.

- One-letter `l` variables renamed `line` (easy to misread as `1`).
- `zip(..., strict=True)` where two lists must be the same length: receipt lines and their
  matches, and the receipt evaluation. A mismatch now stops with an error instead of silently
  dropping the extra lines.
- The worker's deliberate "catch everything" and the calls to the local Ollama address are marked
  as intended, with the reason.
- Smaller automatic fixes: import order, `Decimal(24)` instead of `Decimal("24")` in tests,
  unused suppression comments removed, a newer way to write the album helper's type.
- `spikes/` (early throwaway experiments) is left out of formatting and lint.

### Code checks on GitHub (2026-12-11)

Every PR and push to main now also runs a **checks** job: lint and formatting (ruff), known
vulnerabilities in our packages (pip-audit), the deploy scripts (shellcheck) and secrets anywhere in
the git history (gitleaks). The tests report coverage (87%), and Dependabot opens weekly PRs for newer
package versions. First runs, previewed on the Mac: no secrets in 36 commits, no vulnerable packages,
one intended line in `deploy.sh` marked (ADR 0036).

| File | What it does |
|---|---|
| `.github/workflows/ci.yml` | The **checks** job; coverage on the tests job. |
| `.github/dependabot.yml` | Weekly update PRs for pip and GitHub Actions. |
| `server/requirements-dev.txt` | pytest-cov and pip-audit (dev only). |
| `deploy/deploy.sh` | One deliberate line marked for shellcheck. |
| `.gitignore` | Tool caches and coverage data. |
| `docs/decisions/0036` | The choice of checks, and no mypy for now. |

### Production step 2, part 1: room for a shared model (2026-12-11)

Prod, family and dev will share one model on the server, which works on one request at a time. A
text message now waits up to 10 minutes for it (was 2), so it can wait its turn behind another
copy's receipt instead of failing. ADR 0037 records the whole plan for the copies.

| File | What changed |
|---|---|
| `server/kirani_server/model.py` | `TIMEOUT_SECONDS` 120 → 600. |
| `tests/test_model.py` | Checks the text call's limit. |
| `docs/decisions/0037` | Copies, names, ports, folders, deploy guards, the 10-minute limit. |

### Dependabot, tidied after its first run (2026-12-11)

The first run opened seven PRs. Two pairs failed: httpx 0.29 (python-telegram-bot needs below 0.29)
and psycopg and psycopg-binary separately (they must be the same version). Dependabot now groups
small updates into one PR a week per kind (Python packages, GitHub Actions) and skips httpx 0.29+
until python-telegram-bot allows it. psycopg and psycopg-binary moved to 3.3.10 together here.

### Production step 2, part 2: one service file per kind, many copies (2026-12-11)

The service files are now templates: `kirani-server@.service` runs as `kirani-server@prod`,
`@family` or `@dev`, and `%i` in the file becomes the copy's name, so each copy gets its own user,
settings file, port, photo folder, backlog and backups from the same file (ADR 0037). They are
hardened too: read-only everywhere except their own folders, and no devices, kernel settings or
privilege changes (review finding 9).

`deploy/deploy.sh <copy> [server|pi] [--dry-run]` deploys one copy. Prod and family only get `main`
exactly as it is on GitHub; dev takes any committed branch. Code goes to a staging folder first, then
sudo installs it in `/opt/kirani/<copy>`, owned by root, so a service can't change its own code.
`--dry-run` prints every command without running anything.

Not usable yet: the copies are set up in the next change (`new-copy.sh` and the cutover).

| File | What changed |
|---|---|
| `deploy/kirani-server@.service`, `kirani-bot@.service`, `kirani-backup@.service`, `.timer` | Templates, hardened; replace the four single-copy files. |
| `deploy/deploy.sh` | One copy at a time, with the main-only guard, staging and `--dry-run`. |
| `deploy/restore-check.sh` | Takes the copy's name. |
| `deploy/backup.sh` | Comment only: the unit sets its folders per copy. |

### Production step 2, part 3: setting up copies, and the cutover (2026-12-11)

Two scripts, each run with sudo on the machine itself.

- `deploy/new-copy.sh server|pi <copy> <port> <other machine's IP>` sets up a copy once: its Linux
  user (no login), its database (server), the firewall rule for its port (server), its root-owned
  code folder, and a settings file with blanks for the tokens, readable only by root and the copy's
  user. Tokens are typed in by hand with `sudoedit`, so they never pass through a chat or a log.
  Running it again changes nothing that exists.
- `deploy/cutover-to-copies.sh server <pi-ip>` / `pi`, once: today's Kirani becomes the dev copy.
  It takes a final backup (kept in `/var/backups/kirani/before-copies`), stops the old services,
  renames the user and database `kirani` to `kirani_dev`, moves the photos to the dev folder and
  rewrites their saved paths (tested on a throwaway database first), moves the Pi's backlog, and
  puts dev on port 8766. It stops at once if the machine was already converted.

| File | What it does |
|---|---|
| `deploy/new-copy.sh` | Sets up one copy on one machine. |
| `deploy/cutover-to-copies.sh` | One-time conversion of today's data into dev. |

### Production step 2, part 4: the docs for copies (2026-12-11)

The runbook (`docs/setup.md`) is rewritten around copies: setting up a new machine, setting up a new
copy (section 2, also how to add a household later), the one-time cutover (section 3), and every
day-to-day command per copy, including restoring one copy's backup without touching the others. The
SSH alias is now `server` everywhere (ADR 0034). The old settings template is gone: `new-copy.sh`
writes each copy's file.

| File | What changed |
|---|---|
| `docs/setup.md` | Rewritten for copies, with the cutover steps. |
| `docs/design.md` | §11 secrets and ports per copy, §12 copies and the new deploy, §13 layout. |
| `CLAUDE.md` | Project facts: the `server` alias, the copies. |
| `README.md` | Development section and diagram labels. |
| `docs/data-model.md`, `docs/architecture.md` | Paths and the alias. |
| `deploy/kirani.env.example` | Removed. |
