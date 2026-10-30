-- Migration 002: Cascade delete watermark_log entries when transfer_packages are deleted.
-- Ensures that deleting an image from the vault also cleans up its forensic watermark delivery logs.

-- 1. Clean up any existing orphaned watermark_log rows where package_id was already deleted
DELETE FROM watermark_log
WHERE package_id NOT IN (SELECT package_id FROM transfer_packages);

-- 2. Add foreign key constraint with ON DELETE CASCADE
ALTER TABLE watermark_log
    ADD CONSTRAINT fk_watermark_log_package
    FOREIGN KEY (package_id)
    REFERENCES transfer_packages(package_id)
    ON DELETE CASCADE;

-- 3. Add index on package_id to ensure fast cascade deletion
CREATE INDEX IF NOT EXISTS watermark_log_package_idx ON watermark_log (package_id);
