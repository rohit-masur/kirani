-- Slice 5d-2: other names a store is printed under, e.g. "COSTCO WHOLESALE" for Costco (ADR 0025).
-- Learned when a receipt is saved, typically after "store is Costco" was fixed once.

CREATE TABLE store_names (
    raw_key    text PRIMARY KEY,                       -- the printed name, uppercased, single spaces
    store_id   bigint NOT NULL REFERENCES stores (id),
    created_at timestamptz NOT NULL DEFAULT now()
);
