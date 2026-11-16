"""Upload ingest job (plan.md 3.1 steps 3-4).

ingest object -> size check -> encrypt with a fresh DEK -> vault
(+ for images: a working copy (long edge <= BASE_PX) and a 480 px thumbnail, same DEK;
 the original is decoded only this once, everything later works from these copies)
-> seal the DEK to the sender's public key -> package READY -> delete the raw upload
-> re-upload check: does the file carry another account's forensic mark? (origin_check)

The job holds Secret A only to read forensic marks. It never sees a password or a
share token, so it still can't unwrap any stored key.
"""
import io
import logging
from uuid import UUID

from PIL import Image
from sqlalchemy import text

from app.db import SessionLocal
from app.jobs import is_transient
from app.security import (
    delivery,
    origin_check,
    watermark,  # also sets Pillow's decompression-bomb limit
)
from app.security.kdf import (
    base_aad,
    base_key_for,
    encrypt,
    new_dek,
    package_aad,
    seal,
    thumb_aad,
    thumb_key_for,
)
from app.storage import (
    delete_ingest_object,
    ingest_key_for,
    ingest_object_size,
    read_ingest_object,
    write_vault_object,
)

log = logging.getLogger("cst.jobs.ingest")

THUMB_PX = 480  # the larger of the owner (320) and recipient (480) preview sizes
# upright_reference: the working copy (and the original, as traced) follows the EXIF
# Orientation, so leak tracing reads it as is, without turned views (migration 007)
_MARK_READY = text(
    "UPDATE transfer_packages SET status = 'READY', sealed_dek = :s, upright_reference = TRUE "
    "WHERE package_id = :id AND status = 'PROCESSING'"
)


def _thumbnail(img: Image.Image) -> bytes:
    """JPEG preview (flattened on white) made from the working copy. Re-encoded by our
    own encoder, so the API only ever decodes thumbnails this worker produced, never
    the uploader's bytes."""
    img = img.copy()
    img.thumbnail((THUMB_PX, THUMB_PX), Image.Resampling.LANCZOS)
    if img.mode not in ("RGB", "L"):
        background = Image.new("RGB", img.size, "white")
        background.paste(img, mask=img.convert("RGBA").getchannel("A"))
        img = background
    out = io.BytesIO()
    img.convert("RGB").save(out, "JPEG", quality=85)
    return out.getvalue()


def _derived_copies(data: bytes) -> tuple[bytes, bytes] | None:
    """(working copy, long edge <= BASE_PX; 480 px thumbnail), or None if not a supported image
    (PDF, GIF, over watermark.SOURCE_MAX_PIXELS, ...): stored, but no preview or proofs."""
    try:
        base, img = delivery.working_copy(data)
        return base, _thumbnail(img)
    except (watermark.UnsupportedImage, OSError, ValueError, Image.DecompressionBombError):
        return None


def process_package(package_id: UUID) -> str:
    """Returns the resulting status: READY, FAILED, or SKIPPED (not PROCESSING, or another
    run holds it). Transient errors (database or MinIO briefly unreachable) are raised,
    leaving the package PROCESSING, so the worker retries the job."""
    with SessionLocal() as db:
        # Claim the package: the row stays locked for the whole run, so a repeated job
        # (a retried /complete, a redelivery after a crash) can't process it twice at once
        row = db.execute(
            text(
                "SELECT p.file_name, p.file_size_bytes, p.storage_uuid_path, p.status, "
                "  u.public_key, u.user_id "
                "FROM transfer_packages p JOIN users u ON u.user_id = p.sender_id "
                "WHERE p.package_id = :id FOR UPDATE OF p SKIP LOCKED"
            ),
            {"id": package_id},
        ).mappings().first()
        if not row:
            return "SKIPPED"  # deleted meanwhile, or another run is processing it right now

        ingest_key = ingest_key_for(row["user_id"], package_id)
        if row["status"] != "PROCESSING":
            db.rollback()
            # Already processed. Finish a run that died before its cleanup, if any.
            delete_ingest_object(ingest_key)
            return "SKIPPED"

        data = None
        try:
            # Checked before reading, so an oversized upload never reaches memory
            # (a presigned PUT can't bind the size)
            size = ingest_object_size(ingest_key)
            if size != row["file_size_bytes"]:
                raise ValueError(f"upload size {size} != declared {row['file_size_bytes']}")
            data = read_ingest_object(ingest_key)
            if len(data) != row["file_size_bytes"]:
                raise ValueError(f"size {len(data)} != declared {row['file_size_bytes']}")

            dek = new_dek()
            aad = package_aad(package_id)
            write_vault_object(row["storage_uuid_path"], encrypt(dek, data, aad=aad))
            # Working copy and preview, encrypted with the same DEK: proofs, previews and
            # tracing use these, so the full original never needs decoding again
            derived = _derived_copies(data)
            if derived is not None:
                base, thumb = derived
                write_vault_object(base_key_for(row["storage_uuid_path"]), encrypt(dek, base, aad=base_aad(package_id)))
                write_vault_object(thumb_key_for(row["storage_uuid_path"]),
                                   encrypt(dek, thumb, aad=thumb_aad(package_id)))
            sealed = seal(bytes(row["public_key"]), dek, aad=aad)
            del dek, derived

            db.execute(
                _MARK_READY,
                {"s": sealed, "id": package_id},
            )
            db.commit()
            result = "READY"
        except Exception as e:
            db.rollback()
            if is_transient(e):
                raise  # still PROCESSING; the raw upload stays for the retry
            log.exception("Processing failed for package %s", package_id)
            db.execute(
                text("UPDATE transfer_packages SET status = 'FAILED' WHERE package_id = :id AND status = 'PROCESSING'"),
                {"id": package_id},
            )
            db.commit()
            result = "FAILED"

        # The raw, unencrypted upload must not outlive processing, whatever the outcome.
        # Deleted before the origin check, so even a check that runs out of memory or
        # time can't leave it behind (a repeated job then finds the package READY).
        delete_ingest_object(ingest_key)

        # Re-upload detection, last and best-effort: the package is already READY, so
        # a failure here only leaves origin_checked = FALSE
        if result == "READY":
            try:
                if origin_check.check(db, data, package_id, row["user_id"]):
                    log.info("Package %s carries another account's mark (re-shared delivery)", package_id)
            except Exception:
                log.exception("Origin check failed for package %s", package_id)
                db.rollback()
        del data

    log.info("Package %s -> %s", package_id, result)
    return result


def run(payload: dict) -> dict:
    package_id = UUID(payload["package_id"])
    return {"package_id": str(package_id), "status": process_package(package_id)}
