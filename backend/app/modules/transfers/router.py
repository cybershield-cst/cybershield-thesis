"""CRUD for transfer packages (plan.md 3.1, 3.3).

Upload flow:
  1. POST /transfers                  -> PROCESSING row + presigned PUT URL
  2. browser PUTs the file to that URL (straight to the MinIO ingest bucket)
  3. POST /transfers/{id}/complete    -> checks the upload's size, queues the ingest job
  4. the worker (jobs/ingest.py) encrypts and vaults -> READY (poll GET /transfers/{id}),
     then runs the re-upload check (security/origin_check.py) on the raw file it still holds
"""
import io
import mimetypes
import os.path
import uuid
from datetime import UTC, datetime
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app.modules.auth.tokens import current_private_key, current_user
from app.modules.folders.router import ROOT, owned_folder
from app.modules.names import clean_name
from app.queue import JobError, QueueFull, enqueue_ingest
from app.security import watermark  # noqa: F401  (sets PIL's decompression-bomb limit)
from app.security.kdf import decrypt, open_sealed, package_aad, thumb_aad, thumb_key_for
from app.storage import (
    delete_cached_copies,
    delete_ingest_object,
    delete_objects,
    ingest_key_for,
    ingest_object_size,
    presigned_upload_url,
    read_vault_object,
    read_vault_object_if_exists,
)
from app.terms import TERMS_VERSION

router = APIRouter()

PREVIEW_PX = 320
SAFE_INLINE = {
    "image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp",
    "application/pdf", "text/plain", "video/mp4", "video/webm", "audio/mpeg",
}

# Not in every OS mime table; without these, HEIC downloads go out as application/octet-stream
mimetypes.add_type("image/heic", ".heic")
mimetypes.add_type("image/heif", ".heif")

# MVP demo limit (plan.md 6): the worker and download hold whole files in memory
MAX_FILE_BYTES = 100 * 1024 * 1024
UPLOAD_URL_TTL = 900


class PackageCreate(BaseModel):
    file_name: str = Field(min_length=1, max_length=255)
    file_size_bytes: int = Field(gt=0, le=MAX_FILE_BYTES)
    folder_id: UUID | None = None
    watermark_enabled: bool = True
    # Both required to share (and so to watermark/deliver) this file; upload works without
    rights_confirmed: bool = False  # "I own this image or hold a licence to distribute it"
    accept_terms: bool = False

    @field_validator("file_name")
    @classmethod
    def plain_name(cls, v: str) -> str:
        # Only used for display and Content-Disposition; still keep it a bare file name
        return clean_name(v)


class RightsConfirmation(BaseModel):
    rights_confirmed: bool
    accept_terms: bool


class PackageUpdate(BaseModel):
    file_name: str | None = Field(default=None, min_length=1, max_length=255)
    folder_id: UUID | str | None = None  # a folder id, or "root"
    watermark_enabled: bool | None = None

    @field_validator("file_name")
    @classmethod
    def plain_name(cls, v):
        return v if v is None else clean_name(v)


class PackageOut(BaseModel):
    package_id: UUID
    file_name: str
    file_size_bytes: int
    status: str
    created_at: datetime
    active_shares: int
    folder_id: UUID | None
    is_image: bool
    watermark_enabled: bool = True
    shareable: bool  # rights confirmed + Terms accepted


PACKAGE_SELECT = (
    "SELECT p.package_id, p.file_name, p.file_size_bytes, p.status::text AS status, p.created_at, "
    "  p.folder_id, lower(p.file_name) ~ '\\.(png|jpe?g|webp|tiff?|bmp|hei[cf]|mpo)$' AS is_image, "
    "  (p.rights_confirmed_at IS NOT NULL) AS shareable, "
    "  p.watermark_enabled, "
    "  (SELECT count(*) FROM share_items i JOIN transfer_shares s ON s.share_id = i.share_id "
    "     WHERE i.package_id = p.package_id AND i.wrapped_dek IS NOT NULL "
    "     AND s.status = 'ACTIVE' AND s.expires_at > now()) AS active_shares "
    "FROM transfer_packages p "
)


def _owned(db: Session, package_id: UUID, user: dict) -> dict:
    row = db.execute(
        text("SELECT package_id, status, storage_uuid_path, file_size_bytes, file_name FROM transfer_packages "
             "WHERE package_id = :id AND sender_id = :uid"),
        {"id": package_id, "uid": user["user_id"]},
    ).mappings().first()
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Package not found")
    return dict(row)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_package(body: PackageCreate, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    owned_folder(db, body.folder_id, user)
    confirmed = body.rights_confirmed and body.accept_terms
    package_id = uuid.uuid4()
    # Object keys use IDs only, never the user-supplied file name
    ingest_key = ingest_key_for(user["user_id"], package_id)
    db.execute(
        text(
            "INSERT INTO transfer_packages (package_id, sender_id, storage_uuid_path, file_name, file_size_bytes, "
            "  folder_id, watermark_enabled, rights_confirmed_at, terms_version) "
            "VALUES (:id, :uid, :path, :name, :size, :folder, :wm, :confirmed, :terms)"
        ),
        {"id": package_id, "uid": user["user_id"], "path": f"vault/{package_id}",
         "name": body.file_name, "size": body.file_size_bytes, "folder": body.folder_id,
         "wm": body.watermark_enabled,
         "confirmed": datetime.now(UTC) if confirmed else None, "terms": TERMS_VERSION if confirmed else None},
    )
    db.commit()
    return {
        "package_id": package_id,
        "upload_url": presigned_upload_url(ingest_key, UPLOAD_URL_TTL),
        "upload_method": "PUT",
        "expires_in": UPLOAD_URL_TTL,
    }


def _enqueue_ingest_or_raise(package_id: UUID) -> None:
    try:
        enqueue_ingest(package_id)
    except QueueFull:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Too many uploads are processing, try again shortly",
                            headers={"Retry-After": "30"}) from None
    except JobError as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Processing is unavailable right now, try again") from e


def _verify_uploaded_size(db: Session, package_id: UUID, ingest_key: str, expected_bytes: int) -> None:
    size = ingest_object_size(ingest_key)
    if size is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "The file hasn't been uploaded yet")
    if size != expected_bytes:
        # A presigned PUT can't bind the size, so it's enforced here, before any work is queued
        db.execute(text("UPDATE transfer_packages SET status = 'FAILED' WHERE package_id = :id AND status = 'PROCESSING'"),
                   {"id": package_id})
        db.commit()
        delete_ingest_object(ingest_key)
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "The uploaded file isn't the declared size")


@router.post("/{package_id}/complete", status_code=status.HTTP_202_ACCEPTED)
def complete_upload(
    package_id: UUID,
    user: dict = Depends(current_user),
    db: Session = Depends(get_db),
):
    # Queues the ingest job (plan.md 3.1 step 3), which encrypts the package and then runs
    # the re-upload check. Nothing heavy runs in the API. Safe to call again: the job
    # skips a package that is no longer PROCESSING.
    pkg = _owned(db, package_id, user)
    if pkg["status"] != "PROCESSING":
        return {"package_id": package_id, "status": pkg["status"]}

    _verify_uploaded_size(db, package_id, ingest_key_for(user["user_id"], package_id), pkg["file_size_bytes"])
    # The cleanup counts a stuck job from here, not from when the upload started (maintenance.py)
    db.execute(text("UPDATE transfer_packages SET queued_at = now() WHERE package_id = :id"), {"id": package_id})
    db.commit()
    _enqueue_ingest_or_raise(package_id)
    return {"package_id": package_id, "status": "PROCESSING"}


@router.get("", response_model=list[PackageOut])
def list_packages(
    folder_id: UUID | None = None,
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: dict = Depends(current_user),
    db: Session = Depends(get_db),
):
    """Files directly inside `folder_id` (omit it for the root)."""
    owned_folder(db, folder_id, user)
    rows = db.execute(
        text(
            PACKAGE_SELECT + "WHERE p.sender_id = :uid AND p.folder_id IS NOT DISTINCT FROM :f "
            "ORDER BY p.created_at DESC, p.package_id DESC LIMIT :limit OFFSET :offset"
        ),
        {"uid": user["user_id"], "f": folder_id, "limit": limit, "offset": offset},
    ).mappings().all()
    return [dict(r) for r in rows]


def _ensure_watermark_toggle_safe(db: Session, package_id: UUID) -> None:
    active_proof = db.execute(
        text(
            "SELECT 1 FROM share_items i JOIN transfer_shares s ON s.share_id = i.share_id "
            "WHERE i.package_id = :id AND i.wrapped_dek IS NOT NULL "
            "  AND s.mode = 'proof' AND s.status = 'ACTIVE' AND s.expires_at > now() LIMIT 1"
        ),
        {"id": package_id},
    ).first()
    if active_proof:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Cannot turn off watermarking while an active proof share uses this file",
        )


def _renamed(current: str, new: str) -> str:
    """The new name, keeping the file's extension. Whether a file is an image, its MIME
    type, proof eligibility and watermarking all come from it, so "photo.jpg" renamed to
    "photo" would silently become a non-image. A name typed without it gets it back."""
    ext = os.path.splitext(current)[1]
    new_ext = os.path.splitext(new)[1]
    if new_ext.lower() == ext.lower():
        return new
    if not new_ext:
        return new + ext
    detail = (f"Keep the {ext} extension: a rename can't change the file's type" if ext
              else "This file has no extension, and a rename can't add one: it would change the file's type")
    raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail)


def _build_package_update_fields(db: Session, package_id: UUID, user: dict, body: PackageUpdate,
                                 current_name: str) -> dict:
    fields: dict = {}
    if body.file_name is not None:
        fields["file_name"] = _renamed(current_name, body.file_name)
    if body.folder_id is not None:
        target = None if body.folder_id == ROOT else UUID(str(body.folder_id))
        owned_folder(db, target, user)
        fields["folder_id"] = target
    if body.watermark_enabled is False:
        _ensure_watermark_toggle_safe(db, package_id)
    if body.watermark_enabled is not None:
        fields["watermark_enabled"] = body.watermark_enabled
    return fields


def _invalidate_package_cache(db: Session, package_id: UUID) -> None:
    share_ids = db.execute(text("SELECT share_id FROM share_items WHERE package_id = :id"), {"id": package_id}).scalars().all()
    delete_cached_copies((sid, package_id) for sid in share_ids)


@router.patch("/{package_id}", response_model=PackageOut)
def update_package(package_id: UUID, body: PackageUpdate, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    """Rename and/or move a file, or toggle watermark."""
    pkg = _owned(db, package_id, user)
    fields = _build_package_update_fields(db, package_id, user, body, pkg["file_name"])
    if not fields:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Nothing to change")
    sets = ", ".join(f"{k} = :{k}" for k in fields)
    db.execute(text(f"UPDATE transfer_packages SET {sets} WHERE package_id = :id"), {**fields, "id": package_id})  # nosec B608
    db.commit()
    if "watermark_enabled" in fields:
        _invalidate_package_cache(db, package_id)
    return get_package(package_id, user, db)


@router.post("/{package_id}/confirm-rights", response_model=PackageOut)
def confirm_rights(package_id: UUID, body: RightsConfirmation, user: dict = Depends(current_user),
                   db: Session = Depends(get_db)):
    """Confirm rights for a file uploaded without confirmation, which makes it shareable."""
    _owned(db, package_id, user)
    if not (body.rights_confirmed and body.accept_terms):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "Confirm you own or are licensed to distribute this image, and accept the Terms")
    db.execute(
        text("UPDATE transfer_packages SET rights_confirmed_at = now(), terms_version = :v WHERE package_id = :id"),
        {"v": TERMS_VERSION, "id": package_id},
    )
    db.commit()
    return get_package(package_id, user, db)


def _owner_plaintext(db: Session, package_id: UUID, user: dict, private_key: bytes) -> tuple[bytes, str]:
    row = db.execute(
        text("SELECT file_name, storage_uuid_path, sealed_dek, status FROM transfer_packages "
             "WHERE package_id = :id AND sender_id = :uid"),
        {"id": package_id, "uid": user["user_id"]},
    ).mappings().first()
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    if row["status"] != "READY":
        raise HTTPException(status.HTTP_409_CONFLICT, f"File is {row['status']}")
    aad = package_aad(package_id)
    # Owner path: the sealed DEK opens with the owner's session private key; no share involved
    dek = open_sealed(private_key, bytes(row["sealed_dek"]), aad=aad)
    return decrypt(dek, read_vault_object(row["storage_uuid_path"]), aad=aad), row["file_name"]


@router.get("/{package_id}/content")
def download_own(
    package_id: UUID,
    inline: bool = False,
    user: dict = Depends(current_user),
    private_key: bytes = Depends(current_private_key),
    db: Session = Depends(get_db),
):
    """The owner's own copy: decrypted, not watermarked (watermarks trace recipients)."""
    data, name = _owner_plaintext(db, package_id, user, private_key)
    media_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    # Inline only for types a browser renders safely; never HTML/SVG from user uploads
    disposition = "inline" if inline and media_type in SAFE_INLINE else "attachment"
    return Response(data, media_type=media_type, headers={
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "private, no-store",
    })


def stored_thumbnail(package_id, storage_path: str, dek: bytes) -> bytes | None:
    """The encrypted thumbnail the ingest worker stored beside the file, decrypted, or
    None for files without one (non-images, unsupported formats, or uploaded before
    thumbnails existed). It's a JPEG our own encoder wrote, not the uploader's bytes."""
    blob = read_vault_object_if_exists(thumb_key_for(storage_path))
    return decrypt(dek, blob, aad=thumb_aad(package_id)) if blob is not None else None


def no_preview() -> HTTPException:
    return HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "No preview for this file")


@router.get("/{package_id}/preview")
def preview(
    package_id: UUID,
    user: dict = Depends(current_user),
    private_key: bytes = Depends(current_private_key),
    db: Session = Depends(get_db),
):
    """Small JPEG thumbnail, made only from the stored thumbnail. The API never decodes an
    uploaded original: this process holds every signed-in user's unlocked key, so
    untrusted image data must not reach a decoder here. Nothing decrypted is stored."""
    row = db.execute(
        text("SELECT storage_uuid_path, sealed_dek, status FROM transfer_packages "
             "WHERE package_id = :id AND sender_id = :uid"),
        {"id": package_id, "uid": user["user_id"]},
    ).mappings().first()
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    if row["status"] != "READY":
        raise no_preview()
    dek = open_sealed(private_key, bytes(row["sealed_dek"]), aad=package_aad(package_id))
    data = stored_thumbnail(package_id, row["storage_uuid_path"], dek)
    if data is None:
        raise no_preview()
    return Response(_render_preview_jpeg(data), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


def _render_preview_jpeg(data: bytes) -> bytes:
    try:
        img = Image.open(io.BytesIO(data), formats=["JPEG"])  # only ever our own JPEG
        img.thumbnail((PREVIEW_PX, PREVIEW_PX))
        out = io.BytesIO()
        img.convert("RGB").save(out, "JPEG", quality=80)
        return out.getvalue()
    except (UnidentifiedImageError, OSError, ValueError):
        raise no_preview() from None


@router.get("/{package_id}", response_model=PackageOut)
def get_package(package_id: UUID, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    row = db.execute(
        text(PACKAGE_SELECT + "WHERE p.package_id = :id AND p.sender_id = :uid"),
        {"id": package_id, "uid": user["user_id"]},
    ).mappings().first()
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Package not found")
    return dict(row)


@router.delete("/{package_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_package(package_id: UUID, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    pkg = _owned(db, package_id, user)
    share_ids = db.execute(text("SELECT share_id FROM share_items WHERE package_id = :id"), {"id": package_id}).scalars().all()
    # Crypto-shred the package. Its watermark_log rows stay: they are forensic evidence
    # (the recipients' marks and the custody chain of re-shares), which must outlive the
    # file, or deleting a re-shared copy would erase the trail of a leak (migration 008)
    db.execute(text("DELETE FROM transfer_packages WHERE package_id = :id"), {"id": package_id})
    db.commit()
    delete_objects(ingest_key_for(user["user_id"], package_id), pkg["storage_uuid_path"])
    delete_cached_copies((sid, package_id) for sid in share_ids)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
