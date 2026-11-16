-- Migration 008: Forensic evidence outlives the files it was made from (reverts 002's cascade).
-- watermark_log is evidence: a delivery's row must survive deletion of its package, folder,
-- share or sender account, or a re-sharer could erase the custody chain (parent_mark_id)
-- by deleting their copy and a leak traced later would report "not found" (bug H-04).
-- Drops every foreign key from watermark_log to transfer_packages, whatever its name
-- (002 named it fk_watermark_log_package). Idempotent: a second run finds nothing to drop.
-- The package_id index from 002 is kept for lookups by package.
DO $$
DECLARE
    fk record;
BEGIN
    FOR fk IN
        SELECT con.conname
        FROM pg_constraint con
        WHERE con.contype = 'f'
          AND con.conrelid = 'watermark_log'::regclass
          AND con.confrelid = 'transfer_packages'::regclass
    LOOP
        EXECUTE 'ALTER TABLE watermark_log DROP CONSTRAINT IF EXISTS ' || quote_ident(fk.conname);
    END LOOP;
END
$$;
