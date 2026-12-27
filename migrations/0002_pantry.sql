-- Slice 3: the pantry, drafts waiting for Save, and the change log (design §6, ADR 0004).

CREATE TABLE items (
    id         bigserial PRIMARY KEY,
    -- Stored lowercased with single spaces (pantry.normalize_name), so "Milk" and "milk" are one item.
    name       text NOT NULL UNIQUE,
    -- For price comparison; empty until a receipt or price comparison sets it (ADR 0015).
    unit       text CHECK (unit IN ('each', 'kg', 'L')),
    state      text NOT NULL CHECK (state IN ('have', 'low', 'out')),
    updated_at timestamptz NOT NULL DEFAULT now(),
    updated_by bigint REFERENCES users (id)
);

CREATE TABLE drafts (
    id         bigserial PRIMARY KEY,
    user_id    bigint NOT NULL REFERENCES users (id),
    kind       text NOT NULL CHECK (kind IN ('text', 'receipt')),
    source     jsonb NOT NULL,   -- what it came from, e.g. {"text": "out of milk"}
    proposed   jsonb NOT NULL,   -- the changes to make on Save
    status     text NOT NULL DEFAULT 'pending'
               CHECK (status IN ('pending', 'confirmed', 'cancelled', 'expired')),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE change_log (
    id         bigserial PRIMARY KEY,
    at         timestamptz NOT NULL DEFAULT now(),
    user_id    bigint NOT NULL REFERENCES users (id),
    draft_id   bigint REFERENCES drafts (id),
    action     text NOT NULL,    -- create / update (undo adds its own in slice 4)
    table_name text NOT NULL,
    row_id     bigint NOT NULL,
    before     jsonb,            -- null when the row was created
    after      jsonb,
    undone_by  bigint REFERENCES change_log (id)
);
