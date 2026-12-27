-- Slice 4 rework: Fix works on a saved change and waits 10 minutes for the correction (ADR 0019).
-- 0003's true/false flag can't say when Fix was tapped, so it's replaced by a time.
ALTER TABLE drafts DROP COLUMN fixing;
ALTER TABLE drafts ADD COLUMN fixing_since timestamptz;  -- when Fix was tapped; null = not fixing
