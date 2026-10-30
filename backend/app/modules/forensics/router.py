"""Leak tracing (plan.md 4.2): upload a leaked copy, learn which recipient it came from.

Two independent signals: the invisible forensic mark (survives re-encoding, names the
recipient) and the C2PA manifest (only survives if the file is untouched, but proves
the copy came from this platform and whether it was edited).

Reading the mark, in order:
  1. blind:       as-is, then resynced to each size this sender delivered (undoes resizing)
  2. registered:  if that fails, align the leak against the sender's own originals
                  (security/registration.py), which undoes crops, rotations, flips,
                  screenshots and some perspective. Needs the owner's in-RAM key to
                  open the candidates' DEKs, so it only runs in the owner's session;
                  the worker receives those per-file DEKs, never the private key.
"""
import json
import logging
import threading
import time
import uuid
from uuid import UUID

from cryptography.exceptions import InvalidTag
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app.jobs.forensics import MAX_TRACE_BYTES
from app.modules.auth.tokens import current_private_key, current_user
from app.queue import enqueue_forensics, get_job_status, run_forensics
from app.security.kdf import base_key_for, decrypt, encrypt, new_dek, open_sealed, package_aad, report_aad, seal
from app.storage import (
    delete_vault_object,
    presigned_vault_upload_url,
    read_vault_object,
    vault_object_size,
    write_vault_object,
)

router = APIRouter()
log = logging.getLogger("cst.forensics")

MAX_CANDIDATES = 100  # originals the worker may register the leak against


def _validate_staging_key(staging_key: str, expected_user_id: UUID | str) -> None:
    parts = staging_key.split("/")
    if len(parts) != 3 or parts[0] != "forensics-staging":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid staging key format")
    try:
        key_user_id = UUID(parts[1])
        UUID(parts[2])
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid staging key format") from None
    if str(key_user_id) != str(expected_user_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Staging key does not belong to user")


def _candidates(db: Session, user: dict, private_key: bytes) -> list[dict]:
    """The owner's vault originals (both delivered and unwatermarked vault uploads), each with its DEK opened."""
    rows = db.execute(
        text(
            "SELECT p.package_id, p.storage_uuid_path, p.sealed_dek, p.file_name, "
            "  array_agg(DISTINCT w.width || 'x' || w.height) FILTER (WHERE w.width IS NOT NULL) AS sizes "
            "FROM transfer_packages p "
            "LEFT JOIN watermark_log w ON w.package_id = p.package_id "
            "WHERE p.sender_id = :uid AND p.status = 'READY' AND p.sealed_dek IS NOT NULL "
            "GROUP BY p.package_id, p.storage_uuid_path, p.sealed_dek, p.file_name, p.created_at "
            "ORDER BY COALESCE(max(w.created_at), p.created_at) DESC LIMIT :lim"
        ),
        {"uid": user["user_id"], "lim": MAX_CANDIDATES},
    ).mappings().all()
    out = []
    for r in rows:
        dek = open_sealed(private_key, bytes(r["sealed_dek"]), aad=package_aad(r["package_id"]))
        # Aligned against the 1600 px working copy, never the full original
        out.append({
            "package_id": str(r["package_id"]),
            "file_name": r["file_name"],
            "base_key": base_key_for(r["storage_uuid_path"]),
            "dek_hex": dek.hex(),
            "sizes": [s for s in (r["sizes"] or []) if s is not None],
        })
    return out


@router.post("/upload-url")
def get_trace_upload_url(user: dict = Depends(current_user)):
    """Generate a presigned S3/MinIO upload URL for suspect images to bypass FastAPI memory."""
    staging_key = f"forensics-staging/{user['user_id']}/{uuid.uuid4()}"
    upload_url = presigned_vault_upload_url(staging_key)
    return {"staging_key": staging_key, "upload_url": upload_url}


@router.get("/jobs/{job_id}")
def get_trace_job_status(job_id: str, user: dict = Depends(current_user)):
    """Check asynchronous trace job execution status and retrieve result."""
    info = get_job_status(job_id)
    if not info or str(info.get("owner_id")) != str(user["user_id"]):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found or expired")
    if info.get("status") == "COMPLETED" and info.get("result"):
        _remember(user["user_id"], info["result"])
    return info


@router.post("/trace")
def trace(
    response: Response,
    file: UploadFile | None = File(None),
    staging_key: str | None = Form(None),
    filename: str | None = Form(None),
    async_run: bool = Query(False),
    user: dict = Depends(current_user),
    private_key: bytes = Depends(current_private_key),
    db: Session = Depends(get_db),
):
    actual_staging_key = None
    file_name = filename or ""

    if staging_key:
        _validate_staging_key(staging_key, user["user_id"])
        sz = vault_object_size(staging_key)
        if sz is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Staged file not found")
        if sz > MAX_TRACE_BYTES:
            delete_vault_object(staging_key)
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large")
        actual_staging_key = staging_key
    elif file is not None:
        data = file.file.read(MAX_TRACE_BYTES + 1)
        if len(data) > MAX_TRACE_BYTES:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large")
        actual_staging_key = f"forensics-staging/{user['user_id']}/{uuid.uuid4()}"
        write_vault_object(actual_staging_key, data)
        file_name = file_name or file.filename or ""
    else:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Either 'file' or 'staging_key' must be provided")

    # Sizes this sender delivered, and those of later re-shares descending from their
    # deliveries (custody chain): lets extraction undo a resize (e.g. a social media upload)
    sizes = db.execute(
        text(
            "WITH RECURSIVE tree AS ("
            "  SELECT mark_id, width, height FROM watermark_log WHERE sender_id = :uid "
            "  UNION SELECT w.mark_id, w.width, w.height FROM watermark_log w "
            "  JOIN tree t ON w.parent_mark_id = t.mark_id"
            ") SELECT DISTINCT width, height FROM tree WHERE width IS NOT NULL LIMIT 500"
        ),
        {"uid": user["user_id"]},
    ).all()

    payload = {
        "staging_key": actual_staging_key,
        "user_id": str(user["user_id"]),
        "user_email": user["email"],
        # Only the per-file keys of the originals it may compare against; the owner's
        # private key never leaves this process
        "candidates": _candidates(db, user, private_key),
        "filename": file_name[:255],
        "sizes": [[w, h] for w, h in sizes],
    }

    if async_run:
        try:
            job_id = enqueue_forensics(payload)
        except Exception:
            delete_vault_object(actual_staging_key)
            raise
        response.status_code = status.HTTP_202_ACCEPTED
        return {"job_id": job_id, "status": "QUEUED"}

    # Heavy extraction and OpenCV feature matching run in the worker (jobs/forensics.py).
    # The leak is staged briefly in the vault bucket and deleted right after analysis.
    result = None
    try:
        result = run_forensics(payload)
    except Exception as e:
        log.exception("Forensics job failed: %s", e)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Tracing is unavailable right now, try again") from e
    finally:
        delete_vault_object(actual_staging_key)

    if not isinstance(result, dict) or "error" in result:
        log.error("Forensics job failed: %s", result.get("error") if isinstance(result, dict) else "no response")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Tracing is unavailable right now, try again")

    # All parsing of the uploaded file (image decode, EXIF/XMP, C2PA) happened in the
    # worker. The API never decodes it: this process holds every signed-in user's
    # unlocked key, so attacker-supplied image data must not reach a decoder here.
    result = jsonable_encoder(result)

    # Held briefly so the owner can choose to save it; only saved reports persist
    _remember(user["user_id"], result)
    return result


# --- Saved reports ("My reports") ----------------------------------------------

RECENT_TTL_S = 3600
_recent: dict[tuple[str, str], tuple[float, dict]] = {}
_recent_lock = threading.Lock()


def _remember(owner_id, result: dict) -> None:
    now = time.monotonic()
    with _recent_lock:
        for k in [k for k, (exp, _) in _recent.items() if exp < now]:
            del _recent[k]
        _recent[(str(owner_id), result["analysis"]["report_id"])] = (now + RECENT_TTL_S, result)


class SaveReport(BaseModel):
    report_id: UUID
    title: str | None = Field(default=None, max_length=200)


REPORT_LIST_COLUMNS = "report_id, title, file_name, sha256, found, recipient_email, analysed_at, saved_at"


def _report_key(owner_id, report_id) -> str:
    return f"reports/{owner_id}/{report_id}.json.enc"


@router.post("/reports", status_code=status.HTTP_201_CREATED)
def save_report(body: SaveReport, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    """Persist a trace result to the vault bucket, encrypted like a stored file.

    Only the report ID comes from the browser: the stored content is the server's own
    copy of that trace, so a saved report can't be forged. Its DEK is sealed to the
    owner's public key, so only the owner's signed-in session can open it again.
    """
    with _recent_lock:
        entry = _recent.get((str(user["user_id"]), str(body.report_id)))
    if entry is None or entry[0] < time.monotonic():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This trace has expired; run it again to save it")
    r = entry[1]
    title = (body.title or "").strip() or None

    existing = db.execute(
        text("SELECT owner_id FROM trace_reports WHERE report_id = :id"), {"id": body.report_id},
    ).first()
    if existing:
        if str(existing[0]) != str(user["user_id"]):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
        db.execute(text("UPDATE trace_reports SET title = :t WHERE report_id = :id"), {"t": title, "id": body.report_id})
        db.commit()
        return {"report_id": body.report_id, "saved": True}

    public_key = db.execute(text("SELECT public_key FROM users WHERE user_id = :u"), {"u": user["user_id"]}).scalar()
    aad = report_aad(body.report_id)
    dek = new_dek()
    key = _report_key(user["user_id"], body.report_id)
    write_vault_object(key, encrypt(dek, json.dumps(r).encode(), aad=aad))
    sealed = seal(bytes(public_key), dek, aad=aad)
    db.execute(
        text(
            "INSERT INTO trace_reports (report_id, owner_id, title, file_name, sha256, found, recipient_email, "
            "  analysed_at, storage_key, sealed_dek) "
            "VALUES (:id, :uid, :title, :file, :sha, :found, :recipient, :at, :key, :sealed)"
        ),
        {"id": body.report_id, "uid": user["user_id"], "title": title, "file": r["analysis"]["file_name"],
         "sha": r["analysis"]["sha256"], "found": r["found"], "recipient": r.get("recipient_email"),
         "at": r["analysis"]["analysed_at"], "key": key, "sealed": sealed},
    )
    db.commit()
    return {"report_id": body.report_id, "saved": True}


@router.get("/reports")
def list_reports(user: dict = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(
        text(f"SELECT {REPORT_LIST_COLUMNS} FROM trace_reports WHERE owner_id = :uid ORDER BY saved_at DESC LIMIT 500"),  # nosec B608
        {"uid": user["user_id"]},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/reports/{report_id}")
def get_report(
    report_id: UUID,
    user: dict = Depends(current_user),
    private_key: bytes = Depends(current_private_key),
    db: Session = Depends(get_db),
):
    row = db.execute(
        text(f"SELECT {REPORT_LIST_COLUMNS}, storage_key, sealed_dek FROM trace_reports "  # nosec B608
             "WHERE report_id = :id AND owner_id = :uid"),
        {"id": report_id, "uid": user["user_id"]},
    ).mappings().first()
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    aad = report_aad(report_id)
    try:
        dek = open_sealed(private_key, bytes(row["sealed_dek"]), aad=aad)
        result = json.loads(decrypt(dek, read_vault_object(row["storage_key"]), aad=aad))
    except InvalidTag:
        log.error("Integrity check failed for report %s", report_id)
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Report integrity check failed") from None
    info = {k: v for k, v in dict(row).items() if k not in ("storage_key", "sealed_dek")}
    return {**info, "result": result}


@router.delete("/reports/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_report(report_id: UUID, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    # Deleting the row destroys the only sealed DEK (crypto-shred); the object goes too
    gone = db.execute(
        text("DELETE FROM trace_reports WHERE report_id = :id AND owner_id = :uid RETURNING storage_key"),
        {"id": report_id, "uid": user["user_id"]},
    ).first()
    db.commit()
    if not gone:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    delete_vault_object(gone[0])
    return Response(status_code=status.HTTP_204_NO_CONTENT)