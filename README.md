<div align="center">

# Kirani

**A shared household pantry, kept up to date from Telegram and grocery receipts,<br/>running entirely on hardware at home.**

![Python](https://img.shields.io/badge/Python-3.13%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-service-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-18-4169E1?logo=postgresql&logoColor=white)
![Ollama](https://img.shields.io/badge/Ollama-qwen3.5%3A4b-000000?logo=ollama&logoColor=white)
![Telegram](https://img.shields.io/badge/Telegram-bot-26A5E4?logo=telegram&logoColor=white)
![Local AI](https://img.shields.io/badge/AI-runs%20locally-555555)

</div>

*Kirani* is Kannada for a grocery store. It keeps a record of what is in the pantry and what was
paid for it, so that a household:

- stops buying what it already has,
- notices before staples run out,
- wastes less food, and
- knows which store is cheapest for the things it buys.

Two people use it from their phones, through a Telegram chat. The language model that reads
their messages and receipts runs on a machine at home; no message or photo is sent to a cloud AI
service.

> A personal project, built for two households and shared for feedback. The setup guide describes
> our own machines, so expect to adapt it. Questions and suggestions are welcome as issues.

## Contents

- [In use](#in-use)
- [Features](#features)
- [Architecture](#architecture)
- [How a message is handled](#how-a-message-is-handled)
- [How a receipt is handled](#how-a-receipt-is-handled)
- [Reliability](#reliability)
- [Data model](#data-model)
- [Technology](#technology)
- [Repository layout](#repository-layout)
- [Development](#development)
- [Documentation](#documentation)
- [License](#license)

---

## In use

Plain sentences update the pantry; every change can be undone or corrected.

```text
You     finished the milk, bought paneer
Kirani  Saved:
        • Milk: finished (was in stock)
        • Paneer: in stock (new item)
        [ Undo ]  [ Fix ]
```

A photo of a receipt, or up to four for a long one, becomes a draft to check before saving.

```text
You     (receipt photo)
Kirani  Reading your receipt…
Kirani  Costco, 29 Nov 2026
        1. KS ORG QUINOA 4.5LB → quinoa: $12.99
        2. FRESH ROSES → skipped: $9.99
        3. SW CHEDDAR → cheddar (new item): $5.00 − $1.25
        Total $26.73
        [ Save ]  [ Fix ]  [ Cancel ]
```

Questions are answered from the database.

```text
You     where is atta cheapest?
Kirani  Atta, cheapest first:
        • Apni Mandi: $0.60/lb (20 lb, 29 Nov)
        • Costco: $0.70/lb (25 lb, 5 Dec)

You     what's running low?
Kirani  Running low (2): ghee, toor dal
```

---

## Features

| Area | What Kirani does |
|---|---|
| **Receipts** | Reads the store, date, items, quantities, prices and discounts from photos. Learns each store's abbreviations from corrections, and flags a receipt that looks already saved. |
| **Free-text updates** | Understands sentences such as "used most of the yogurt" or "out of atta, bought rice". Changes are saved at once, with Undo and Fix. |
| **Questions** | "Do we have rice?", "what do we have?", "what are we out of?" |
| **Prices** | Compares stores per lb, per fl oz or per item from saved receipts. Pack sizes can be taught in a sentence: "Costco eggs are 24". |
| **Corrections** | Fixes a change or a receipt draft from a plain-language correction ("3 is salad kit", "store is Costco"). `/undo` reverses the latest save, receipts included. |
| **Resilience** | Queues messages while the server is down and sends them, in order, when it returns. Failed jobs retry once, then offer a Retry button. |
| **Backups** | The database and receipt photos are backed up every night. |

---

## Architecture

```mermaid
flowchart LR
    subgraph phones["Phones"]
        direction TB
        u1["User 1"]
        u2["User 2"]
    end

    tg(["Telegram"])

    subgraph pi["Raspberry Pi"]
        direction TB
        bot["kirani-bot, one per copy<br/>Telegram bot"]
        backlog[("Backlog<br/>SQLite")]
    end

    subgraph server["Server"]
        direction TB
        api["kirani-server, one per copy<br/>FastAPI + job worker"]
        db[("PostgreSQL")]
        llm["Ollama<br/>qwen3.5:4b"]
        files[("Receipt photos")]
        bak[("Nightly backups")]
    end

    u1 <--> tg
    u2 <--> tg
    bot -- "long polling, outgoing only" --> tg
    bot <--> backlog
    bot -- "HTTP + token" --> api
    api --> db
    api --> llm
    api --> files
    db -. nightly .-> bak

    classDef part fill:#ffffff,stroke:#94a3b8,color:#0f172a
    classDef data fill:#f8fafc,stroke:#64748b,color:#0f172a
    class u1,u2,bot,api,llm part
    class backlog,db,files,bak data
    style phones fill:#eff6ff,stroke:#3b82f6,color:#1e3a8a
    style pi fill:#fdf2f8,stroke:#db2777,color:#831843
    style server fill:#f0fdf4,stroke:#16a34a,color:#14532d
    style tg fill:#e0f2fe,stroke:#0284c7,color:#0c4a6e
```

| Component | Role |
|---|---|
| **Raspberry Pi** | Runs the Telegram bot. It only makes outgoing connections, so nothing at home is exposed to the internet. It admits two Telegram accounts, forwards their messages and photos, relays the answers, and keeps a local backlog while the server is unavailable. It holds no pantry data. |
| **Server** | A laptop at home that runs the Kirani service, PostgreSQL and the language model. The database and the model accept local connections only; the service accepts the Pi alone, with a token, through the firewall. |

---

## How a message is handled

```mermaid
sequenceDiagram
    autonumber
    actor U as You
    participant T as Telegram
    participant B as Bot (Pi)
    participant S as Kirani service
    participant M as Ollama
    participant D as PostgreSQL

    U->>T: "finished the milk, bought paneer"
    T->>B: new message
    B->>S: POST /messages
    S->>D: create a job
    S-->>B: job id
    Note over S,M: The job worker picks up the job
    S->>M: parse, constrained by a JSON schema
    M-->>S: intent and changes
    S->>S: validate in Python, retry once if invalid
    S->>D: save the changes and the change log
    loop every 2 seconds
        B->>S: GET /jobs/:id
    end
    S-->>B: reply with Undo and Fix buttons
    B->>T: send the reply
    T->>U: "Saved: Milk finished, Paneer in stock"
```

The model never writes to the database. Its answer must match a schema, then pass checks in
Python, before code saves anything; a rejected answer gets one retry with the reason attached.

---

## How a receipt is handled

```mermaid
flowchart TD
    A["Receipt photos<br/>1 to 4, sent as one album"] --> B["Vision model reads<br/>store, date, lines, totals"]
    B --> C{"Checks pass?<br/>schema, totals, date"}
    C -- "no, after one retry" --> R["Asks for a clearer photo"]
    C -- "yes" --> D["Each line matched to a pantry item<br/>1. the store's learned names<br/>2. the model, choosing from known items"]
    D --> E["Duplicate check<br/>same store, date and total"]
    E --> F["Draft shown in Telegram"]
    F --> G{"Your choice"}
    G -- "Fix" --> H["Correction in plain words"]
    H --> F
    G -- "Cancel" --> X["Discarded"]
    G -- "Save" --> I["Purchase log updated<br/>Items marked in stock<br/>Store learns its abbreviations"]

    classDef step fill:#ffffff,stroke:#94a3b8,color:#0f172a
    classDef choice fill:#fefce8,stroke:#ca8a04,color:#713f12
    classDef good fill:#f0fdf4,stroke:#16a34a,color:#14532d
    classDef stop fill:#fef2f2,stroke:#dc2626,color:#7f1d1d
    class A,B,D,E,F,H step
    class C,G choice
    class I good
    class R,X stop
```

---

## Reliability

Every message becomes a job in PostgreSQL, so nothing is lost if a component restarts.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> pending: message or photo arrives
    pending --> running: worker claims it
    running --> done: answer ready
    running --> pending: first failure or cut off, retried automatically
    running --> failed: second failure
    failed --> pending: Retry button
    done --> [*]
```

- **Ordering.** Text messages run before receipts that are still waiting, so a quick update is
  not held up by a long receipt.
- **Server unavailable.** The Pi checks the server's health (database and model) every 30 seconds
  and keeps new messages and photos in its backlog until it answers, then sends them in order.
- **Restarts.** Jobs interrupted by a restart run again. The Pi records which answers it is
  waiting for, so a restart of the Pi loses none.
- **Slow jobs.** The bot reports progress and keeps checking for up to two hours.
- **Duplicates.** Each Telegram message creates at most one job, however often it is sent.
- **Backups.** A nightly dump of the database and the receipt photos, with a script that proves a
  backup restores.

---

## Data model

<details>
<summary>The main tables and how they relate (every column is described in <a href="docs/data-model.md">docs/data-model.md</a>)</summary>

```mermaid
erDiagram
    users ||--o{ jobs : sends
    users ||--o{ drafts : creates
    drafts ||--o{ change_log : records
    drafts ||--o| receipts : "saved as"
    stores ||--o{ receipts : issues
    receipts ||--|{ receipt_lines : contains
    items |o--o{ receipt_lines : "matched to"
    stores ||--o{ store_aliases : learns
    items |o--o{ store_aliases : means
    stores ||--o{ store_names : "printed as"

    items {
        bigint id PK
        text name "unique, lowercase"
        text state "have, low or out"
    }
    stores {
        bigint id PK
        text name
    }
    receipts {
        bigint id PK
        bigint store_id FK
        date purchased_on
        numeric total
    }
    receipt_lines {
        bigint receipt_id FK
        text raw_text "as printed"
        bigint item_id FK
        numeric quantity
        numeric pack_size
        numeric line_price
        numeric discount
    }
    store_aliases {
        bigint store_id FK
        text raw_key "printed name"
        bigint item_id FK
        boolean skipped
    }
    store_names {
        text raw_key PK
        bigint store_id FK
    }
    drafts {
        bigint id PK
        text kind "text, receipt or undo"
        text status
    }
    change_log {
        bigint id PK
        bigint draft_id FK
        text action "create, update or delete"
        jsonb before
        jsonb after
    }
    jobs {
        bigint id PK
        text kind "message or receipt"
        text status
        int attempts
    }
    users {
        bigint id PK
        bigint telegram_id
    }
```

</details>

Every saved change is written to `change_log` with its values before and after, which is what
makes any save, including a whole receipt, reversible.

---

## Technology

| Layer | Choice |
|---|---|
| Language | Python 3.13+ with type hints |
| Service | FastAPI, with a background job worker |
| Database | PostgreSQL 18 via psycopg 3; numbered SQL migrations |
| Language model | Ollama running `qwen3.5:4b`, for both text and receipt photos |
| Bot | python-telegram-bot, long polling |
| Pi backlog | SQLite |
| Operations | systemd services and timers, a deploy script over SSH, nightly `pg_dump` |
| Tests | pytest against a real PostgreSQL test database, plus evaluation scripts for the real model |

---

## Repository layout

| Path | Contents |
|---|---|
| `server/kirani_server/` | The Kirani service: API, jobs, parsing, receipts, prices, undo |
| `bot/kirani_bot/` | The Telegram bot and its backlog |
| `migrations/` | Numbered SQL migrations, applied on deploy |
| `tests/` | pytest tests for the service and the bot |
| `eval/` | Scripts that measure the real model on example messages and receipts |
| `deploy/` | Deploy script, systemd units, nightly backup and restore check |
| `docs/` | Design, decisions, data model and setup |

---

## Development

The tests need Python 3.13+ and a local PostgreSQL with an empty `kirani_test` database. They
refuse to run against any database whose name does not end in `_test`.

```bash
python3 -m venv .venv
.venv/bin/pip install -r server/requirements-dev.txt
createdb kirani_test
.venv/bin/pytest -q
```

The evaluations run the real model, so they need Ollama with `qwen3.5:4b`, on the server or
through an SSH tunnel to it:

```bash
ssh -N -L 11435:localhost:11434 server &   # Mac port 11435 -> the server's Ollama
.venv/bin/python eval/free_text.py --ollama http://localhost:11435
```

Kirani runs as separate copies on the same machines: `prod` and `family` for the two households,
`dev` for trying changes. Each has its own bot, database, port, settings and backups. Deploys go one
copy at a time; the script runs the tests first, and `prod` and `family` only receive `main` exactly
as it is on GitHub.

```bash
deploy/deploy.sh dev              # a committed branch, to try it
deploy/deploy.sh prod             # main, both machines
deploy/deploy.sh family --dry-run # show the commands without running them
```

Machine setup, day-to-day commands, backups and restoring are covered in
[docs/setup.md](docs/setup.md).

---

## Documentation

| Document | Purpose |
|---|---|
| [docs/design.md](docs/design.md) | What Kirani does and how. The source of truth. |
| [docs/architecture.md](docs/architecture.md) | Detailed diagrams of the components and the receipt flow. |
| [docs/decisions/](docs/decisions/) | One record per decision: the options, the choice and the reasoning. |
| [docs/data-model.md](docs/data-model.md) | Every table and column in plain language. |
| [docs/explained.md](docs/explained.md) | What each change did, in the order it was built. |
| [docs/setup.md](docs/setup.md) | Setting up the server and the Pi, operations and backups. |

---

## Working on it with Claude Code

Kirani is built with [Claude Code](https://claude.com/claude-code) as the coding assistant; the
owner makes every design decision. [CLAUDE.md](CLAUDE.md) is the working agreement, and these
commands live in `.claude/skills/`:

| Command | Purpose |
|---|---|
| `/slice <name>` | Plan the next piece of work; no code until the plan is approved |
| `/decide <question>` | Lay out options and trade-offs for a decision |
| `/adr <decision>` | Record a decision |
| `/review` | Review the diff before committing |
| `/explain <thing>` | Explain code or a library in plain language |

---

## License

[MIT](LICENSE)
