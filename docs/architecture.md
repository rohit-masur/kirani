# Kirani — architecture diagrams

> Pictures of what `docs/design.md` says. If they ever disagree, design.md wins — update this file to match.

Colors: blue = phones, grey = Telegram, pink = Raspberry Pi, green = server, orange = stored data.

## What runs where (design §5, §11)

```mermaid
flowchart LR
  subgraph Phones
    R["User 1<br/>Telegram app"]
    W["User 2<br/>Telegram app"]
  end
  TG(("Telegram<br/>cloud"))

  subgraph Pi["Raspberry Pi — kirani-bot"]
    BOT["Bot<br/>allowlist · album grouping<br/>job polling · relays replies"]
    BL[("backlog.sqlite<br/>queued messages<br/>+ job ids")]
  end

  subgraph Server["Server — kirani-server"]
    API["HTTP API<br/>token + user check<br/>jobs · drafts · undo"]
    PG[("PostgreSQL<br/>kirani db")]
    OL["Ollama<br/>qwen3.5:4b · qwen3:8b"]
    PH[/"receipt photos<br/>on disk"/]
  end

  R <--> TG
  W <--> TG
  BOT -- "outgoing only" --> TG
  BOT <--> BL
  BOT -- "HTTP + token<br/>(ufw: Pi only)" --> API
  API -- "localhost:5432" --> PG
  API -- "localhost:11434" --> OL
  API --> PH

  classDef phone fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
  classDef cloud fill:#e5e7eb,stroke:#6b7280,color:#111827
  classDef pi fill:#fce7f3,stroke:#db2777,color:#831843
  classDef server fill:#dcfce7,stroke:#16a34a,color:#14532d
  classDef data fill:#ffedd5,stroke:#ea580c,color:#7c2d12

  class R,W phone
  class TG cloud
  class BOT pi
  class API,OL server
  class BL,PG,PH data

  style Phones fill:#eff6ff,stroke:#2563eb,color:#1e3a8a
  style Pi fill:#fdf2f8,stroke:#db2777,color:#831843
  style Server fill:#f0fdf4,stroke:#16a34a,color:#14532d
```

## A receipt, from photo to saved (design §7, §9)

```mermaid
sequenceDiagram
  box rgba(37,99,235,0.15) Phone
    actor U as You (Telegram)
  end
  box rgba(219,39,119,0.15) Raspberry Pi
    participant B as Pi bot
  end
  box rgba(22,163,74,0.15) Server
    participant S as Kirani service
    participant M as Ollama
    participant D as Postgres
  end

  U->>B: receipt photos (album)
  B-->>U: "reading your receipt..."
  B->>S: POST /receipts (token, user id, message id)
  S->>D: create job
  S-->>B: job id
  S->>M: photos + JSON schema
  M-->>S: store, date, lines (JSON)
  S->>D: alias lookup, save draft
  loop every few seconds
    B->>S: GET /jobs/{id}
  end
  S-->>B: done: draft text + buttons
  B-->>U: draft with Save / Fix / Cancel buttons
  U->>B: Save
  B->>S: POST /drafts/{id}/confirm
  S->>D: receipt + lines, items set to "have", change_log
  S-->>B: "Saved"
  B-->>U: "Saved"
```

Data model diagram and column descriptions: [data-model.md](data-model.md).
