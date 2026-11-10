"""Re-upload detection: does an uploaded file carry another account's forensic mark?

If so, the file is a copy someone else delivered through the platform (for example
a photo account A licensed to account B). The package is flagged `foreign_origin` and
records the found mark (`origin_mark_id`), which links it into the custody chain
(security/custody.py): B's deliveries credit A, the original owner, with every
re-sharer listed as distributor, and A can still trace leaks of B's deliveries.
No one is alerted or blocked.

Runs in the worker's ingest job (jobs/ingest.py), the only place the raw upload is in
hand. Reading the mark of a large photo can take a gigabyte or more of memory, so it must not
run in the API process, where it could exhaust memory and fail every in-flight request
(including ones holding users' unlocked keys).
"""
import logging

from sqlalchemy import text

from app.security import watermark
from app.security.delivery import ORIGINAL_MAX_PIXELS
from app.security.kdf import server_secret_a

log = logging.getLogger("cst.origin")

MAX_SIZES = 500


def check(db, plaintext: bytes, package_id, uploader_id) -> bool:
    """Flag the package if it carries another account's mark. Returns True if flagged.
    `db` is a SQLAlchemy Session or Connection. The package is marked checked only
    once the check completes (non-images count as checked)."""
    try:
        flagged = _check(db, plaintext, package_id, uploader_id)
    except watermark.UnsupportedImage:
        flagged = False
    db.execute(text("UPDATE transfer_packages SET origin_checked = TRUE WHERE package_id = :p"), {"p": package_id})
    db.commit()
    return flagged


def _check(db, plaintext: bytes, package_id, uploader_id) -> bool:
    # Every copy the platform delivers is at most ORIGINAL_MAX_PIXELS, so a larger upload
    # can't be one, and is never decoded at full size here (raises UnsupportedImage)
    watermark.open_image(plaintext, max_pixels=ORIGINAL_MAX_PIXELS)
    # Delivered sizes across all accounts, so a resized copy is still recognised
    
    # LIMIT: prevents this query from reading hundreds of thousands of rows when a new account uploads its first few photos.
    # for production Pushing the aspect ratio calculation into SQL
    # or using a small delivered_sizes lookup table makes the check fast and accurate, even with billions of records.   
    sizes = db.execute(
        text("SELECT DISTINCT width, height FROM watermark_log WHERE width IS NOT NULL LIMIT :n"), {"n": MAX_SIZES},
    ).all()
    mark = watermark.extract(plaintext, server_secret_a(), sizes=[(w, h) for w, h in sizes])
    if mark is None:
        return False
    sender = db.execute(text("SELECT sender_id FROM watermark_log WHERE mark_id = :m"), {"m": mark.hex()}).scalar()
    if sender is None or str(sender) == str(uploader_id):
        return False  # not a platform delivery, or the owner re-uploading their own delivered copy
    # The found mark links this upload into the custody chain (security/custody.py)
    db.execute(text("UPDATE transfer_packages SET foreign_origin = TRUE, origin_mark_id = :m WHERE package_id = :p"),
               {"m": mark.hex(), "p": package_id})
    return True
