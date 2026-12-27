-- Slice 4: one open draft per person, undo drafts, and the Fix state (design §10, ADR 0017).

-- An /undo preview waits for as a draft of kind 'undo'.
ALTER TABLE drafts DROP CONSTRAINT drafts_kind_check;
ALTER TABLE drafts ADD CONSTRAINT drafts_kind_check CHECK (kind IN ('text', 'receipt', 'undo'));

-- true after Fix is tapped: the user's next message corrects this draft (ADR 0017).
ALTER TABLE drafts ADD COLUMN fixing boolean NOT NULL DEFAULT false;

-- Each person has at most one open draft (design §10). The code replaces the old one first;
-- this index makes the database refuse a second one even if two messages race.
CREATE UNIQUE INDEX drafts_one_open_per_user ON drafts (user_id) WHERE status = 'pending';
