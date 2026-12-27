# Kirani — data model

> A picture and plain-words guide to what `docs/design.md` §6 says. If they disagree, design.md wins.

All tables are built: `users`, `jobs` (slice 1); `items`, `drafts`, `change_log` (slice 3); `stores`, `receipts`, `receipt_lines`, `store_aliases` (slice 5, migration 0005).

## The diagram

Each box is a **table** (like a spreadsheet tab). Each line inside is a **column**.
A line between boxes means one table points to another, e.g. every job belongs to one user.

How to read the line ends: `||` = exactly one, `o{` = zero or more, `|{` = one or more, `o|` = zero or one.
`PK` = the row's own id. `FK` = a pointer to a row in another table. `UK` = must be unique.

```mermaid
erDiagram
  USERS ||--o{ JOBS : "submits"
  USERS ||--o{ DRAFTS : "has open"
  USERS ||--o{ RECEIPTS : "uploaded"
  USERS ||--o{ CHANGE_LOG : "made"
  STORES ||--o{ RECEIPTS : "printed"
  RECEIPTS ||--|{ RECEIPT_LINES : "contains"
  ITEMS |o--o{ RECEIPT_LINES : "is linked to"
  STORES ||--o{ STORE_ALIASES : "has"
  STORES ||--o{ STORE_NAMES : "also printed as"
  ITEMS ||--o{ STORE_ALIASES : "is meant by"
  DRAFTS |o--o{ CHANGE_LOG : "becomes, once saved"

  USERS {
    bigint id PK
    bigint telegram_id UK
    text name
  }
  JOBS {
    bigint id PK
    bigint user_id FK
    bigint telegram_message_id
    text kind
    text status "pending, running, done, failed"
    int attempts
    jsonb input
    jsonb result
  }
  ITEMS {
    bigint id PK
    text name UK "eggs, basmati rice"
    text unit "each, kg, L, or empty"
    text state "have, low, out"
  }
  STORES {
    bigint id PK
    text name
  }
  STORE_NAMES {
    text raw_key PK "COSTCO WHOLESALE"
    bigint store_id FK
  }
  RECEIPTS {
    bigint id PK
    bigint store_id FK
    date purchased_on
    numeric subtotal
    numeric tax
    numeric total
    text_list photo_paths
    bigint draft_id FK
    bigint created_by FK
  }
  RECEIPT_LINES {
    bigint id PK
    bigint receipt_id FK
    int line_no
    bigint item_id FK "empty if skipped"
    text raw_text "KS ORG EGGS 24CT"
    numeric quantity
    numeric pack_size
    text pack_unit
    numeric line_price
    numeric discount
    bool skipped
  }
  STORE_ALIASES {
    bigint store_id FK
    text raw_key "KS ORG EGGS 24CT"
    bigint item_id FK "empty if skipped"
    bool skipped
    numeric pack_size
    text pack_unit
    int times_confirmed
  }
  DRAFTS {
    bigint id PK
    bigint user_id FK
    text kind "text, receipt, undo"
    jsonb source
    jsonb proposed
    text status "pending, confirmed, cancelled, expired"
    timestamptz fixing_since
  }
  CHANGE_LOG {
    bigint id PK
    bigint user_id FK
    bigint draft_id FK
    text action "create, update"
    text table_name
    bigint row_id
    jsonb before
    jsonb after
    bigint undone_by FK
  }
```

## Where to start
Read the tables in this order. Each one builds on the ones before it:

1. **users**: who is talking to Kirani.
2. **jobs**: how a message becomes work for the server.
3. **items**: the pantry itself. This is the heart of the app.
4. **stores → receipts → receipt_lines**: a shopping trip, from the store down to each printed line.
5. **store_aliases**: Kirani's memory of what each store's abbreviations mean.
   **store_names**: the other names a store is printed under ("COSTCO WHOLESALE" is Costco).
6. **drafts**: changes waiting for you to press Save.
7. **change_log**: the diary of everything that was saved, and what /undo reads.

## One receipt's story (how the tables work together)
1. You send a Costco receipt. A **job** is created for your **user**.
2. The model reads it. Kirani finds or proposes the **store** (Costco), and for each
   printed line checks **store_aliases** ("KS ORG EGGS 24CT at Costco = eggs").
3. All of that becomes a **draft**, which isn't saved yet.
4. You press Save. Kirani writes a **receipt**, its **receipt_lines** (each linked to an
   **item**, or to none if skipped or not recognized), sets those items to "have", learns
   **store_aliases** from every named or skipped line (ADR 0023), and writes one
   **change_log** entry per item change plus one for the receipt.
5. If it was wrong, Undo (the button under "Saved", or /undo) reads the **change_log**: it
   removes the **receipt** and its lines, keeping a full copy in a new change_log entry, and puts
   the items back. Aliases stay. An item another receipt still lists is left as is (ADR 0024).
   /undo again rebuilds the receipt from that copy, with the same ids.

## Columns every table has
| Column | Meaning |
|---|---|
| `id` | The row's own number, assigned automatically. Other tables use it to point here. |
| `created_at` | When the row was made, filled in automatically. |

## Tables, column by column

### users (built)
The two people allowed to use Kirani.

| Column | Meaning |
|---|---|
| `telegram_id` | Your Telegram account number. That's how Kirani knows who's talking. Must be unique. |
| `name` | A display name, e.g. "User 1". |

### jobs (built)
A "work to do" ticket. The Pi drops one off and keeps asking "is it done yet?".

| Column | Meaning |
|---|---|
| `user_id` | Which user sent it (points to **users**). |
| `telegram_message_id` | Telegram's number for the message. Together with `user_id` it must be unique, so a resent message can't create a second job. |
| `kind` | What sort of work: `message` now; `receipt` later. |
| `status` | `pending` (waiting) → `running` → `done` or `failed`. A first failure goes back to `pending` for one automatic retry; a job left `running` by a restart goes back to `pending` when the service starts (ADR 0028). |
| `attempts` | How many times Kirani has tried it (it retries once). |
| `input` | What to work on, e.g. `{"text": "we finished the rice"}`. |
| `result` | The answer once done, e.g. the reply text and buttons for the Pi to show. A failed job's result is a reply too (the reason and a Retry button), plus the technical `error`. |

### items (built)
One row per *kind* of thing in the pantry: "eggs", not "Kirkland eggs 24 pack".

| Column | Meaning |
|---|---|
| `name` | e.g. "eggs", "basmati rice". Unique. Stored in lowercase with single spaces, so "Basmati  Rice" and "basmati rice" are the same item. |
| `unit` | Not used. Price comparison takes the unit from each receipt line instead (ADR 0026), so this stays empty. |
| `state` | `have`, `low` or `out`. This is what "do we have X?" reads. |
| `updated_at`, `updated_by` | When it last changed, and who changed it. |

### stores (built)
| Column | Meaning |
|---|---|
| `name` | e.g. "Costco". "COSTCO" and "Costco" are the same store: a unique index on `lower(name)` (ADR 0021). |

### store_names (built, slice 5d-2)
Other names a store is printed under. Learned on Save when the printed name isn't the store's own,
typically after you fixed "store is Costco" once (ADR 0025). When a receipt is read, Kirani looks
for the store by its own name first, then here; the draft then shows the store's own name.

| Column | Meaning |
|---|---|
| `raw_key` | The printed name, uppercased with single spaces, e.g. "COSTCO WHOLESALE". Unique: one printed name means one store. |
| `store_id` | Which store it is. |

Undo of a receipt leaves these, like store_aliases.

### receipts (built)
One row per shopping trip.

| Column | Meaning |
|---|---|
| `store_id` | Which store (points to **stores**). |
| `purchased_on` | The date printed on the receipt (or the day it was sent, if that date looked wrong, ADR 0020). |
| `subtotal`, `tax`, `total` | As printed. Used to warn if the lines don't add up, and to spot a duplicate (same store, date and total). |
| `photo_paths` | Where the 1–4 photos are saved on the server: `/var/lib/kirani/receipts/`. |
| `draft_id` | The draft it was saved from: the Undo button and the change log point to it. |
| `created_by` | Which user sent it. |

### receipt_lines (built)
Each printed line of a receipt: the raw facts for price comparison. Deleting a receipt deletes its
lines too (`ON DELETE CASCADE`), which is how Undo removes a receipt.

| Column | Meaning |
|---|---|
| `receipt_id` | Which receipt it's on. |
| `line_no` | 1, 2, 3 … in printed order. |
| `raw_text` | Exactly as printed, e.g. "KS ORG EGGS 24CT". |
| `item_id` | Which pantry item it is (empty if you skipped the line). |
| `quantity` | How many you bought, e.g. 2. |
| `pack_size`, `pack_unit` | Size of one pack, e.g. 24 `each`, or 2 `kg`. Empty if not printed; such a line can't be price-compared. |
| `line_price` | The price on the line, before discount. |
| `discount` | Any discount attached to it, e.g. 3.00 (0 if none). |
| `skipped` | true for things that aren't pantry items (e.g. flowers, a gift card); the price is still kept. The model suggests these (ADR 0021). |
| `brand` | Optional, e.g. "Kirkland". |

Price per unit = (line_price − discount) ÷ (quantity × pack_size).

### store_aliases (built)
Kirani's memory of what a store's abbreviation means. It learns from every saved receipt.

| Column | Meaning |
|---|---|
| `store_id` + `raw_key` | The store and its printed text, uppercased with single spaces, e.g. Costco + "KS ORG EGGS 24CT". Unique together. |
| `item_id` | What that text means, e.g. eggs. Empty when the line is skipped. If the item is deleted, the alias goes too. |
| `skipped` | true: this printed text isn't a pantry item (e.g. "FRESH ROSES"). |
| `pack_size`, `pack_unit` | The pack size, if you've told it once. |
| `times_confirmed` | How often you've accepted this match. Higher means more trusted. |

### drafts (built)
Every save and undo has a row here: it keeps the message it came from, and it's what the change log and the Undo button point to. Text updates and undos are saved at once, so their row starts as `confirmed` (ADR 0019). A receipt (slice 5) waits as `pending` until Save.

| Column | Meaning |
|---|---|
| `user_id` | Whose draft it is. Only this person can save or cancel it (ADR 0015). **At most one `pending` draft per person**: a new update cancels the old one, and a unique index makes the database refuse a second. |
| `kind` | `text` (a message), `receipt`, or `undo` (a record of an undo, ADR 0019). |
| `source` | What it came from, as JSON: `{"text": "out of milk"}`, or the photo paths. |
| `proposed` | The changes it will make if saved, as JSON: `{"changes": [{"item": "milk", "state": "out"}]}`. |
| `status` | `pending` → `confirmed`, `cancelled`, or `expired`. A pending draft older than 24 h is marked `expired` the next time any draft is used; there's no cleanup job. |
| `fixing_since` | When Fix was tapped on this change, or on a receipt draft (ADR 0025); empty otherwise. For 10 minutes, the person's next message is the correction (ADR 0019). A receipt fix changes the draft's `proposed` only; nothing is saved until Save. |

### change_log (built)
A diary of every saved change.

| Column | Meaning |
|---|---|
| `at`, `user_id` | When, and who. |
| `draft_id` | Which draft it came from. |
| `action` | What happened: `create` (a new item or receipt), `update` (a state change) or `delete` (an item or receipt removed, only by undo). Undo writes ordinary rows of these kinds, so an undo can itself be undone. |
| `table_name` + `row_id` | Which row changed, e.g. `items` row 7. A pack size (ADR 0027) logs `receipt_lines` rows, and `store_aliases` rows, whose `row_id` is the store and whose printed name is in `before`/`after` (an alias has no id of its own). |
| `before`, `after` | The values before and after, as JSON, e.g. `{"state": "have"}` → `{"state": "out"}`. `before` is empty for a new item. /undo writes `before` back. A change that leaves the state as it was isn't logged. For a receipt removed by undo, `before` is a full copy: every column of the receipt and its lines, so it can be rebuilt exactly. |
| `undone_by` | If it was undone, the log entry that undid it. |

## On the Pi: the backlog (SQLite, slice 7b)
Not in Postgres: a small SQLite file on the Pi, one per copy, `/var/lib/kirani-bot/<copy>/backlog.sqlite3`
(ADR 0002, 0028, 0037). Each copy (prod, family, dev) also has its own Postgres database,
`kirani_<copy>`, with the tables above.

### queued
Messages and receipts that arrived while the server was down, sent oldest first once it's back.

| Column | Meaning |
|---|---|
| `id` | Arrival order (only grows). |
| `telegram_user_id`, `chat_id`, `message_id` | Who sent it, and the message the answer replies to. The server uses `message_id` to ignore repeats. |
| `kind` | `message` or `receipt`. |
| `text` | A message's text. |
| `photos` | A receipt's photos, as a JSON list of base64 text. |

### waiting
Jobs the bot sent and is waiting on, so a Pi restart keeps waiting for them.

| Column | Meaning |
|---|---|
| `job_id` | The server's job. |
| `telegram_user_id`, `chat_id`, `message_id` | Where the answer goes. |
| `kind` | `message` or `receipt` (a receipt is allowed longer). |
