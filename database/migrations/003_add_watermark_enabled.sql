-- Migration 003: Add per-file watermark toggle to transfer_packages
ALTER TABLE transfer_packages ADD COLUMN IF NOT EXISTS watermark_enabled BOOLEAN NOT NULL DEFAULT TRUE;
