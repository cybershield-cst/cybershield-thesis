"""Periodic cleanup (plan.md 3.3), run every few minutes from the API lifespan.

* Expired or used-up shares -> EXPIRED, and their wrapped DEK is destroyed, so the
  link is cryptographically dead, not just refused by a status check. "Used up" waits
  while a download session is still open (a broken download may be repeated for free,
  see keystore.count_session_download), and never applies to proof shares: their
  originals can still be released, which gives the downloads back.
* Packages stuck in PROCESSING -> FAILED, and any raw unencrypted upload left in the
  ingest bucket is deleted. Work queued by /complete is stuck after STALE_PROCESSING
  (the worker died); an upload that never completed gets STALE_UPLOAD, since a large
  file on a slow link can take well over an hour and must not be failed while running.
"""
import asyncio
import logging
from datetime import timedelta

from sqlalchemy import text

from app.db import SessionLocal
from app.security import keystore
from app.storage import cleanup_stale_forensics_staging, delete_ingest_object, ingest_key_for

log = logging.getLogger("cst.maintenance")

INTERVAL_SECONDS = 300
STALE_PROCESSING = timedelta(hours=1)
STALE_UPLOAD = timedelta(hours=6)
STALE_FORENSICS_STAGING = timedelta(minutes=10)


def run_cleanup() -> dict:
    grace = keystore.shares_in_download_grace()
    with SessionLocal() as db:
        # Expired, or every file used up: the whole share ends
        shares = db.execute(
            text(
                "UPDATE transfer_shares s SET status = 'EXPIRED', otp_hash = NULL, otp_expires_at = NULL "
                "WHERE s.status = 'ACTIVE' AND (s.expires_at <= now() OR ("
                # Used up counts only outside these: proof shares wait for a possible release of
                # the originals, and shares in download grace for a repeat of a broken download
                "  s.mode <> 'proof' AND NOT (s.share_id = ANY(CAST(:grace AS uuid[]))) AND NOT EXISTS ("
                "  SELECT 1 FROM share_items i WHERE i.share_id = s.share_id "
                "  AND i.wrapped_dek IS NOT NULL AND i.download_count < s.max_downloads)))"
            ),
            {"grace": grace},
        ).rowcount
        # Destroy the wrapped keys of ended shares and of used-up files, so those links
        # are cryptographically dead, not just refused by a status check
        db.execute(
            text(
                "UPDATE share_items i SET wrapped_dek = NULL FROM transfer_shares s "
                "WHERE s.share_id = i.share_id AND i.wrapped_dek IS NOT NULL "
                "  AND (s.status <> 'ACTIVE' OR (s.mode <> 'proof' AND NOT (s.share_id = ANY(CAST(:grace AS uuid[]))) "
                "    AND i.download_count >= s.max_downloads))"
            ),
            {"grace": grace},
        )
        stale = db.execute(
            text(
                "UPDATE transfer_packages SET status = 'FAILED' "
                "WHERE status = 'PROCESSING' AND COALESCE(queued_at + make_interval(secs => :queued), "
                "  created_at + make_interval(secs => :upload)) < now() "
                "RETURNING package_id, sender_id"
            ),
            {"queued": STALE_PROCESSING.total_seconds(), "upload": STALE_UPLOAD.total_seconds()},
        ).all()
        db.commit()

    for package_id, sender_id in stale:
        delete_ingest_object(ingest_key_for(sender_id, package_id))

    forensics_cleaned = cleanup_stale_forensics_staging(int(STALE_FORENSICS_STAGING.total_seconds()))

    result = {
        "shares_expired": shares,
        "packages_failed": len(stale),
        "forensics_staged_cleaned": forensics_cleaned,
    }
    if any((shares, stale, forensics_cleaned)):
        log.info("Cleanup: %s", result)
    return result


async def cleanup_loop() -> None:
    while True:
        try:
            await asyncio.to_thread(run_cleanup)
        except Exception:
            log.exception("Cleanup run failed")
        await asyncio.sleep(INTERVAL_SECONDS)
