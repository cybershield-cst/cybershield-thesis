-- Migration 009: Email verification (bug H-01). Set when the account owner opens the link
-- emailed to them (POST /auth/verify-email). NULL = not verified: CyberShield then sends no
-- email that presents this address (share links by email). Existing accounts are NOT
-- marked verified here: they keep signing in as before and are asked to verify.
ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified_at TIMESTAMP WITH TIME ZONE;
