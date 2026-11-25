"""Leak tracing (plan.md 4.2): upload a leaked copy, learn which recipient it came from.

Two independent signals: the invisible forensic mark (survives re-encoding, names the
recipient) and the C2PA manifest (only survives if the file is untouched, but proves
the copy came from this platform and whether it was edited).

Reading the mark, in order:
  1. blind:       as-is, then resynced to each size this sender delivered (undoes resizing)
  2. registered:  if that fails, align the leak against the sender's own originals
                  (security/registration.py), which undoes crops, rotations, flips,
                  screenshots and some perspective. Needs the owner's session key to
                  open the candidates' DEKs, so it only runs in the owner's session;
                  the worker receives those per-file DEKs, never the private key.
"""
import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass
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
from app.security import watermark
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


class TraceUploadInput:
    def __init__(
        self,
        file: UploadFile | None = File(None),
        staging_key: str | None = Form(None),
        filename: str | None = Form(None),
    ):
        self.file = file
        self.staging_key = staging_key
        self.filename = filename


@dataclass(frozen=True)
class ReportRecordData:
    report_id: UUID
    title: str | None
    trace_data: dict


def current_forensics_context(
    user: dict = Depends(current_user),
    private_key: bytes = Depends(current_private_key),
    db: Session = Depends(get_db),
) -> tuple[dict, bytes, Session]:
    return user, private_key, db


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
            "SELECT p.package_id, p.storage_uuid_path, p.sealed_dek, p.file_name, p.upright_reference, "
            "  array_agg(DISTINCT w.width || 'x' || w.height) FILTER (WHERE w.width IS NOT NULL) AS sizes "
            "FROM transfer_packages p "
            "LEFT JOIN watermark_log w ON w.package_id = p.package_id "
            "WHERE p.sender_id = :uid AND p.status = 'READY' AND p.sealed_dek IS NOT NULL "
            "GROUP BY p.package_id, p.storage_uuid_path, p.sealed_dek, p.file_name, p.upright_reference, "
            "  p.created_at "
            "ORDER BY COALESCE(max(w.created_at), p.created_at) DESC LIMIT :lim"
        ),
        {"uid": user["user_id"], "lim": MAX_CANDIDATES},
    ).mappings().all()
    out = []
    for r in rows:
        dek = open_sealed(private_key, bytes(r["sealed_dek"]), aad=package_aad(r["package_id"]))
        # Aligned against the working copy (long edge <= BASE_PX), never the full original
        out.append({
            "package_id": str(r["package_id"]),
            "file_name": r["file_name"],
            "base_key": base_key_for(r["storage_uuid_path"]),
            "dek_hex": dek.hex(),
            "sizes": [s for s in (r["sizes"] or []) if s is not None],
            # Working copy made upright at ingest: tracing reads it only as is
            "upright_reference": bool(r["upright_reference"]),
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


def _handle_provided_staging_key(staging_key: str, user_id: UUID | str) -> str:
    _validate_staging_key(staging_key, user_id)
    sz = vault_object_size(staging_key)
    if sz is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Staged file not found")
    if sz > MAX_TRACE_BYTES:
        delete_vault_object(staging_key)
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large")
    return staging_key


def _stage_uploaded_file(file: UploadFile, user_id: UUID | str) -> str:
    """Validate uploaded file as a supported image and stage it into vault storage."""
    data = file.file.read(MAX_TRACE_BYTES + 1)
    if len(data) > MAX_TRACE_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large")
    try:
        watermark.open_image(data)
    except watermark.UnsupportedImage as e:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"The uploaded file is not a supported image format: {e}",
        ) from e
    key = f"forensics-staging/{user_id}/{uuid.uuid4()}"
    write_vault_object(key, data)
    return key


def _resolve_staged_suspect(
    user_id: UUID | str,
    file: UploadFile | None,
    staging_key: str | None,
    filename: str | None,
) -> tuple[str, str]:
    if staging_key:
        return _handle_provided_staging_key(staging_key, user_id), filename or ""
    if file is not None:
        key = _stage_uploaded_file(file, user_id)
        name = filename or file.filename or ""
        return key, name
    raise HTTPException(status.HTTP_400_BAD_REQUEST, "Either 'file' or 'staging_key' must be provided")


def _get_delivered_sizes(db: Session, user_id: UUID | str) -> list[list[int]]:
    rows = db.execute(
        text(
            "WITH RECURSIVE tree AS ("
            "  SELECT mark_id, width, height FROM watermark_log WHERE sender_id = :uid "
            "  UNION SELECT w.mark_id, w.width, w.height FROM watermark_log w "
            "  JOIN tree t ON w.parent_mark_id = t.mark_id"
            ") SELECT DISTINCT width, height FROM tree WHERE width IS NOT NULL LIMIT 500"
        ),
        {"uid": user_id},
    ).all()
    return [[w, h] for w, h in rows]


def _build_forensics_payload(
    db: Session,
    user: dict,
    private_key: bytes,
    target: tuple[str, str],
) -> dict:
    staging_key, filename = target
    sizes = _get_delivered_sizes(db, user["user_id"])
    return {
        "staging_key": staging_key,
        "user_id": str(user["user_id"]),
        "user_email": user["email"],
        "candidates": _candidates(db, user, private_key),
        "filename": filename[:255],
        "sizes": sizes,
    }


def _dispatch_async_trace(payload: dict, staging_key: str, response: Response) -> dict:
    try:
        job_id = enqueue_forensics(payload)
    except Exception:
        delete_vault_object(staging_key)
        raise
    response.status_code = status.HTTP_202_ACCEPTED
    return {"job_id": job_id, "status": "QUEUED"}


def _execute_sync_trace(payload: dict, staging_key: str) -> dict:
    result = None
    try:
        result = run_forensics(payload)
    except Exception as e:
        log.exception("Forensics job failed: %s", e)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Tracing is unavailable right now, try again") from e
    finally:
        delete_vault_object(staging_key)

    if not isinstance(result, dict) or "error" in result:
        err = result.get("error") if isinstance(result, dict) else "no response"
        log.error("Forensics job failed: %s", err)
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Tracing is unavailable right now, try again")
    return jsonable_encoder(result)


@router.post("/trace")
def trace(
    response: Response,
    upload: TraceUploadInput = Depends(),
    async_run: bool = Query(False),
    ctx: tuple[dict, bytes, Session] = Depends(current_forensics_context),
):
    user, private_key, db = ctx
    staging_target = _resolve_staged_suspect(
        user["user_id"], upload.file, upload.staging_key, upload.filename,
    )
    staging_key, _ = staging_target
    try:
        payload = _build_forensics_payload(db, user, private_key, staging_target)
    except Exception:
        try:
            delete_vault_object(staging_key)
        except Exception:
            pass
        raise

    if async_run:
        return _dispatch_async_trace(payload, staging_key, response)

    result = _execute_sync_trace(payload, staging_key)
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


def _get_recent_trace(user_id: UUID | str, report_id: UUID) -> dict:
    with _recent_lock:
        entry = _recent.get((str(user_id), str(report_id)))
    if entry is None or entry[0] < time.monotonic():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This trace has expired; run it again to save it")
    return entry[1]


def _update_existing_report(db: Session, user_id: UUID | str, report_id: UUID, title: str | None) -> bool:
    existing = db.execute(
        text("SELECT owner_id FROM trace_reports WHERE report_id = :id"), {"id": report_id},
    ).first()
    if not existing:
        return False
    if str(existing[0]) != str(user_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Report not found")
    db.execute(text("UPDATE trace_reports SET title = :t WHERE report_id = :id"), {"t": title, "id": report_id})
    db.commit()
    return True


def _is_vault_match(trace_data: dict) -> bool:
    """A visual match to an unwatermarked vault original: no delivery, so no recipient."""
    return bool(trace_data.get("found")) and (
        trace_data.get("mode") == "vault_original" or bool(trace_data.get("visual_only"))
    )


def _report_recipient(trace_data: dict) -> str | None:
    # The worker labels vault matches with a placeholder recipient string for display;
    # the saved-report row keeps NULL so lists and leak counts don't treat it as a leak
    if _is_vault_match(trace_data):
        return None
    return trace_data.get("recipient_email")


def _insert_trace_report(
    db: Session,
    user_id: UUID | str,
    data: ReportRecordData,
) -> None:
    public_key = db.execute(text("SELECT public_key FROM users WHERE user_id = :u"), {"u": user_id}).scalar()
    aad = report_aad(data.report_id)
    dek = new_dek()
    key = _report_key(user_id, data.report_id)
    write_vault_object(key, encrypt(dek, json.dumps(data.trace_data).encode(), aad=aad))
    sealed = seal(bytes(public_key), dek, aad=aad)
    db.execute(
        text(
            "INSERT INTO trace_reports (report_id, owner_id, title, file_name, sha256, found, recipient_email, "
            "  analysed_at, storage_key, sealed_dek) "
            "VALUES (:id, :uid, :title, :file, :sha, :found, :recipient, :at, :key, :sealed)"
        ),
        {"id": data.report_id, "uid": user_id, "title": data.title, "file": data.trace_data["analysis"]["file_name"],
         "sha": data.trace_data["analysis"]["sha256"], "found": data.trace_data["found"],
         "recipient": _report_recipient(data.trace_data),
         "at": data.trace_data["analysis"]["analysed_at"], "key": key, "sealed": sealed},
    )
    db.commit()


@router.post("/reports", status_code=status.HTTP_201_CREATED)
def save_report(body: SaveReport, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    """Persist a trace result to the vault bucket, encrypted like a stored file.

    Only the report ID comes from the browser: the stored content is the server's own
    copy of that trace, so a saved report can't be forged. Its DEK is sealed to the
    owner's public key, so only the owner's signed-in session can open it again.
    """
    trace_data = _get_recent_trace(user["user_id"], body.report_id)
    title = (body.title or "").strip() or None
    if _update_existing_report(db, user["user_id"], body.report_id, title):
        return {"report_id": body.report_id, "saved": True}

    record_data = ReportRecordData(report_id=body.report_id, title=title, trace_data=trace_data)
    _insert_trace_report(db, user["user_id"], record_data)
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
