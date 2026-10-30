-- Migration 005: Add suspended_by_admin flag to enforce admin-only reactivation
ALTER TABLE users ADD COLUMN IF NOT EXISTS suspended_by_admin BOOLEAN NOT NULL DEFAULT FALSE;
CREATE INDEX IF NOT EXISTS users_suspended_by_admin_idx ON users (suspended_by_admin);
