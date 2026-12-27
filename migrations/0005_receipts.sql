-- Slice 5: stores, saved receipts and their lines (the purchase log), and what each store's printed
-- names mean (design §6, §9; ADR 0020, 0021).

CREATE TABLE stores (
    id         bigserial PRIMARY KEY,
    name       text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
-- "COSTCO" and "Costco" are one store (ADR 0021).
CREATE UNIQUE INDEX stores_name_idx ON stores (lower(name));

CREATE TABLE receipts (
    id           bigserial PRIMARY KEY,
    store_id     bigint NOT NULL REFERENCES stores (id),
    purchased_on date NOT NULL,
    subtotal     numeric(10, 2),
    tax          numeric(10, 2),
    total        numeric(10, 2) NOT NULL,
    photo_paths  text[] NOT NULL,             -- the photos in /var/lib/kirani/receipts (ADR 0020)
    draft_id     bigint NOT NULL REFERENCES drafts (id),
    created_by   bigint NOT NULL REFERENCES users (id),
    created_at   timestamptz NOT NULL DEFAULT now()
);
-- The duplicate check: same store, date and total as a saved receipt (design §9).
CREATE INDEX receipts_same_idx ON receipts (store_id, purchased_on, total);

CREATE TABLE receipt_lines (
    id         bigserial PRIMARY KEY,
    receipt_id bigint NOT NULL REFERENCES receipts (id) ON DELETE CASCADE,  -- Undo deletes the receipt
    line_no    integer NOT NULL,              -- 1, 2, 3 ... as printed
    raw_text   text NOT NULL,                 -- the name exactly as printed
    item_id    bigint REFERENCES items (id),  -- empty when skipped
    brand      text,
    quantity   numeric(10, 3) NOT NULL,
    pack_size  numeric(10, 3),
    pack_unit  text CHECK (pack_unit IN ('each', 'g', 'kg', 'oz', 'lb', 'ml', 'L', 'fl oz')),
    line_price numeric(10, 2) NOT NULL,       -- before the discount
    discount   numeric(10, 2) NOT NULL DEFAULT 0,
    skipped    boolean NOT NULL DEFAULT false, -- in the log, but no pantry item (design §9)
    UNIQUE (receipt_id, line_no)
);

-- What a store's printed name means, learned from saved receipts (design §8).
CREATE TABLE store_aliases (
    store_id        bigint NOT NULL REFERENCES stores (id),
    raw_key         text NOT NULL,            -- the printed name, uppercased, single spaces
    item_id         bigint REFERENCES items (id) ON DELETE CASCADE,  -- empty when skipped
    skipped         boolean NOT NULL DEFAULT false,
    pack_size       numeric(10, 3),
    pack_unit       text CHECK (pack_unit IN ('each', 'g', 'kg', 'oz', 'lb', 'ml', 'L', 'fl oz')),
    times_confirmed integer NOT NULL DEFAULT 1,
    updated_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (store_id, raw_key),
    CHECK (skipped OR item_id IS NOT NULL)
);
