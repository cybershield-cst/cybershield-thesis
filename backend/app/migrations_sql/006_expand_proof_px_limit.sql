-- Migration 006: Expand proof_px check constraint to support enterprise high-res proofs up to 5000px
ALTER TABLE transfer_shares DROP CONSTRAINT IF EXISTS transfer_shares_proof_px_check;
ALTER TABLE transfer_shares ADD CONSTRAINT transfer_shares_proof_px_check CHECK (proof_px BETWEEN 400 AND 5000);

