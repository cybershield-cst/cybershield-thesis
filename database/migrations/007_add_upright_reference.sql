-- Migration 007: Mark packages whose working copy was made upright (EXIF Orientation applied).
-- Rows ingested before this are FALSE: their working copy may be on the raw stored grid,
-- so leak tracing also tries turned views of it. Ingest sets TRUE for every new package.
ALTER TABLE transfer_packages ADD COLUMN IF NOT EXISTS upright_reference BOOLEAN NOT NULL DEFAULT FALSE;
