-- Migration 011: When the upload finished and the ingest job was queued (POST /complete).
-- The cleanup used to fail any PROCESSING package an hour after created_at, which is when
-- the upload *started*: a slow upload (100 MB on a mobile link) was failed while still
-- running (bugs.md #6). Staleness of queued work is now counted from queued_at, and
-- uploads that never completed get a much longer allowance.
ALTER TABLE transfer_packages ADD COLUMN IF NOT EXISTS queued_at TIMESTAMPTZ;
