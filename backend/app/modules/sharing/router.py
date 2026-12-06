"""Tokenized link handshakes and download delivery (plan.md 3.2, 3.3).

A share delivers one file, or a whole folder (gallery, including subfolders),
to one recipient. Each file in it is a share item holding that file's DEK wrapped
under the share token, and its own download count (max_downloads is per file).

Recipient flow (no account needed):
  1. POST /shares/claim          {token}          -> checks the share, emails a 6-digit code (Resend)
  2. POST /shares/claim/verify   {token, code}    -> short-lived download_token
  3. POST /shares/items          {token, download_token} -> the files in the share
     POST /shares/preview        {..., package_id} -> small, visibly marked thumbnail
  4. POST /shares/download       {..., package_id} -> protected copy, built once per file by
                                                      the worker's delivery job and cached encrypted

The link token travels in request bodies, never URL paths, so it stays out of
server logs. It is also Secret B for this share's keys (security/kdf.py).
"""
import hashlib
import logging
import mimetypes
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from urllib.parse import quote
from uuid import UUID

import resend
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.modules.auth.tokens import current_private_key, current_user, decode, issue
from app.modules.folders.router import owned_folder
from app.modules.sharing import email_templates
from app.modules.transfers.router import no_preview, stored_thumbnail
from app.queue import JobError, prepare_copies, run_delivery
from app.security import delivery, keystore, watermark
from app.security.kdf import (
    SHARE_KEY_CONTEXT,
    decrypt,
    derive_kek,
    encrypt,
    hash_share_token,
    open_sealed,
    package_aad,
    server_secret_a,
    share_item_aad,
)
from app.security.turnstile import verify_turnstile
from app.storage import (
    cache_key_for,
    invalidate_share_cache,
    read_vault_object_with_meta,
    vault_object_exists,
)

router = APIRouter()
log = logging.getLogger("cst.sharing")

OTP_TTL = timedelta(minutes=10)
OTP_MAX_ATTEMPTS = 5
DOWNLOAD_TOKEN_TTL = timedelta(minutes=15)
MAX_SHARE_LIFETIME = timedelta(days=30)
MAX_GALLERY_ITEMS = 1000
IMAGE_NAME = re.compile(r"\.(png|jpe?g|webp|tiff?|bmp|hei[cf]|mpo)$", re.IGNORECASE)
GONE = "This link is invalid or no longer available"


@dataclass(frozen=True)
class NewShareContext:
    share_id: UUID
    token: str
    title: str
    items: list[dict]


@dataclass(frozen=True)
class DownloadItemContext:
    share: dict
    item: dict
    dek: bytes
    cache_key: str
    session_jti: str = ""
    counted: bool = True  # took one of the file's downloads (refunded if delivery fails)


def _gone() -> HTTPException:
    # Same answer for unknown, revoked, expired or used-up links
    return HTTPException(status.HTTP_410_GONE, GONE)


# --- Sender side -------------------------------------------------------------

class ShareCreate(BaseModel):
    package_id: UUID | None = None
    folder_id: UUID | None = None  # gallery: every ready file in it and its subfolders
    recipient_email: EmailStr
    max_downloads: int = Field(default=3, ge=1, le=100)  # per file
    expires_at: datetime
    email_link: bool = True
    # proof: downscaled, visibly watermarked copies; originals can be released later
    mode: Literal["original", "proof"] = "original"
    proof_px: Literal[800, 1200, 1600, 2500, 5000] = delivery.DEFAULT_PROOF_PX

    @model_validator(mode="after")
    def _one_target(self):
        if (self.package_id is None) == (self.folder_id is None):
            raise ValueError("give exactly one of package_id or folder_id")
        return self


class ShareUpdate(BaseModel):
    max_downloads: int | None = Field(default=None, ge=1, le=100)
    status: Literal["REVOKED"] | None = None
    mode: Literal["original"] | None = None  # release a proof share; no downgrade


def _share_kek(token: str) -> bytes:
    return derive_kek(server_secret_a(), token.encode(), SHARE_KEY_CONTEXT)


def _open_deks(private_key: bytes, packages) -> list[tuple]:
    """(package_id, DEK) of each file, opened with the owner's session private key."""
    return [(p["package_id"], open_sealed(private_key, bytes(p["sealed_dek"]), aad=package_aad(p["package_id"])))
            for p in packages]


def _wrap_items(share_id, token: str, deks: list[tuple]) -> list[dict]:
    """Each file's DEK wrapped under the share token: the link alone can open it later."""
    kek = _share_kek(token)
    return [{"sid": share_id, "pid": pid, "wrapped": encrypt(kek, dek, aad=share_item_aad(share_id, pid))}
            for pid, dek in deks]


def _prepare_copies(share_id, deks: list[tuple]) -> None:
    """Queue the background build of these files' recipient copies (originals or proofs,
    as the share's mode says), so a client's first download doesn't wait for it: a proof
    otherwise took ~1 s to watermark on the first click. Best effort: a download that
    finds a copy missing builds it then."""
    try:
        prepare_copies(share_id, deks)
    except JobError as e:  # includes QueueFull
        log.warning("Could not queue originals for share %s: %s", share_id, e)


def current_user_session(
    user: dict = Depends(current_user),
    private_key: bytes = Depends(current_private_key),
) -> tuple[dict, bytes]:
    return user, private_key


def _validate_package_ready(pkg: dict) -> None:
    if pkg["status"] != "READY" or pkg["sealed_dek"] is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "File is not ready to share")
    if pkg["rights_confirmed_at"] is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Confirm you own or are licensed to distribute this image before sharing it")


def _validate_package_mode(pkg: dict, mode: str) -> None:
    if mode == "proof":
        if not IMAGE_NAME.search(pkg["file_name"]):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Proofs are only available for images")
        if not pkg.get("watermark_enabled", True):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Proofs require watermarking to be enabled")


def _validate_package_shareable(pkg: dict, mode: str) -> None:
    _validate_package_ready(pkg)
    _validate_package_mode(pkg, mode)


def _share_single_package(db: Session, package_id: UUID, mode: str, user_id: UUID) -> tuple[list[dict], str]:
    rows = db.execute(
        text("SELECT package_id, file_name, sealed_dek, status, rights_confirmed_at, watermark_enabled FROM transfer_packages "
             "WHERE package_id = :id AND sender_id = :uid"),
        {"id": package_id, "uid": user_id},
    ).mappings().all()
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not found")
    _validate_package_shareable(rows[0], mode)
    return [dict(r) for r in rows], rows[0]["file_name"]


def _filter_proof_items(rows) -> list:
    return [r for r in rows if IMAGE_NAME.search(r["file_name"]) and r.get("watermark_enabled", True)]


def _share_folder_packages(db: Session, folder_id: UUID | None, mode: str, user: dict) -> tuple[list[dict], str]:
    owned_folder(db, folder_id, user)
    title = db.execute(text("SELECT name FROM folders WHERE folder_id = :f"), {"f": folder_id}).scalar()
    rows = db.execute(
        text(
            "WITH RECURSIVE down AS ("
            "  SELECT folder_id FROM folders WHERE folder_id = :f AND owner_id = :uid "
            "  UNION ALL SELECT f.folder_id FROM folders f JOIN down d ON f.parent_id = d.folder_id"
            ") SELECT package_id, file_name, sealed_dek, watermark_enabled FROM transfer_packages "
            "WHERE folder_id IN (SELECT folder_id FROM down) AND sender_id = :uid "
            "  AND status = 'READY' AND sealed_dek IS NOT NULL "
            "  AND rights_confirmed_at IS NOT NULL "
            "ORDER BY file_name LIMIT :lim"
        ),
        {"f": folder_id, "uid": user["user_id"], "lim": MAX_GALLERY_ITEMS + 1},
    ).mappings().all()
    if mode == "proof":
        rows = _filter_proof_items(rows)
    if not rows:
        msg = ("No shareable watermarked images in this folder (ready, with rights confirmed and watermark enabled)"
               if mode == "proof" else "No shareable files in this folder (ready, with rights confirmed)")
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, msg)
    if len(rows) > MAX_GALLERY_ITEMS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Galleries are limited to {MAX_GALLERY_ITEMS} files")
    return [dict(r) for r in rows], title


def _share_packages(db: Session, body: ShareCreate, user: dict) -> tuple[list[dict], str]:
    """The READY files a new share will deliver, and its title."""
    if body.package_id is not None:
        return _share_single_package(db, body.package_id, body.mode, user["user_id"])
    return _share_folder_packages(db, body.folder_id, body.mode, user)


def _validate_share_lifetime(expires_at: datetime) -> None:
    now = datetime.now(UTC)
    if expires_at.tzinfo is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "expires_at needs a timezone")
    if not (now < expires_at <= now + MAX_SHARE_LIFETIME):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "expires_at must be within 30 days")


def _check_user_active(db: Session, user_id: UUID) -> None:
    if db.execute(text("SELECT deactivated_at FROM users WHERE user_id = :u"), {"u": user_id}).scalar():
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Your account is deactivated. Reactivate it to share")


def _insert_share_records(db: Session, body: ShareCreate, ctx: NewShareContext) -> None:
    db.execute(
        text(
            "INSERT INTO transfer_shares (share_id, transfer_package_id, folder_id, title, recipient_email, "
            "access_token, max_downloads, expires_at, mode, proof_px) "
            "VALUES (:sid, :pid, :fid, :title, :email, :hash, :max, :exp, :mode, :px)"
        ),
        {
            "sid": ctx.share_id, "pid": body.package_id, "fid": body.folder_id, "title": ctx.title,
            "email": body.recipient_email.lower(), "hash": hash_share_token(ctx.token),
            "max": body.max_downloads, "exp": body.expires_at, "mode": body.mode, "px": body.proof_px,
        },
    )
    db.execute(text("INSERT INTO share_items (share_id, package_id, wrapped_dek) VALUES (:sid, :pid, :wrapped)"), ctx.items)
    db.commit()


VERIFY_TO_EMAIL = "Verify your email address to send shares by email"


def _require_verified_sender(user: dict) -> None:
    """403 unless the sender's address is verified (bug H-01): share emails present it as
    the sender, from CyberShield's domain, so an unverified one would make the platform a
    phishing relay. Link-only shares stay allowed: the sender passes the link on
    themselves and CyberShield's mail never claims to be from them."""
    if not user.get("email_verified"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, VERIFY_TO_EMAIL)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_share(
    body: ShareCreate,
    session: tuple[dict, bytes] = Depends(current_user_session),
    db: Session = Depends(get_db),
):
    user, private_key = session
    if body.email_link:
        _require_verified_sender(user)  # before anything is created
    _validate_share_lifetime(body.expires_at)
    _check_user_active(db, user["user_id"])

    packages, title = _share_packages(db, body, user)
    share_id = uuid.uuid4()
    token = secrets.token_urlsafe(32)
    deks = _open_deks(private_key, packages)
    items = _wrap_items(share_id, token, deks)

    ctx = NewShareContext(share_id=share_id, token=token, title=title, items=items)
    _insert_share_records(db, body, ctx)
    _prepare_copies(share_id, deks)

    link = _link(token)
    emailed = body.email_link and _email_link(
        body.recipient_email, link, user["email"], _describe(title, len(items), body.folder_id is not None), body.expires_at,
    )
    # The only time the link exists outside the recipient's hands: the DB keeps just its
    # hash, because the token is this share's Secret B. The fragment (#) is never sent
    # to any server by the browser.
    return {"share_id": share_id, "link": link, "emailed": emailed, "items": len(items)}


@router.post("/{share_id}/rotate")
def rotate_link(
    share_id: UUID,
    session: tuple[dict, bytes] = Depends(current_user_session),
    db: Session = Depends(get_db),
):
    """Issue a fresh link for a share whose link was lost. The old link stops working:
    its hash no longer matches and every key it unwrapped is replaced. The new link is
    emailed to the recipient only if the sender's address is verified (bug H-01);
    otherwise it is returned for the sender to pass on, with email_blocked set."""
    user, private_key = session
    share = db.execute(
        text(
            "SELECT s.recipient_email, s.expires_at, s.title, s.folder_id FROM transfer_shares s "
            "WHERE s.share_id = :sid AND s.status = 'ACTIVE' AND s.expires_at > now() "
            "  AND EXISTS (SELECT 1 FROM share_items i JOIN transfer_packages p ON p.package_id = i.package_id "
            "              WHERE i.share_id = s.share_id AND p.sender_id = :uid)"
        ),
        {"sid": share_id, "uid": user["user_id"]},
    ).mappings().first()
    if not share:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Share not found or no longer active")
    packages = db.execute(
        text("SELECT p.package_id, p.sealed_dek FROM share_items i JOIN transfer_packages p "
             "ON p.package_id = i.package_id WHERE i.share_id = :sid AND i.wrapped_dek IS NOT NULL"),
        {"sid": share_id},
    ).mappings().all()

    token = secrets.token_urlsafe(32)
    items = _wrap_items(share_id, token, _open_deks(private_key, packages))
    db.execute(
        text("UPDATE transfer_shares SET access_token = :hash, otp_hash = NULL, otp_expires_at = NULL, "
             "otp_attempts = 0 WHERE share_id = :sid"),
        {"hash": hash_share_token(token), "sid": share_id},
    )
    db.execute(text("UPDATE share_items SET wrapped_dek = :wrapped WHERE share_id = :sid AND package_id = :pid"), items)
    db.commit()
    invalidate_share_cache(share_id)
    keystore.clear_share_failures(share_id)

    link = _link(token)
    if not user.get("email_verified"):
        return {"share_id": share_id, "link": link, "emailed": False, "email_blocked": VERIFY_TO_EMAIL}
    emailed = _email_link(share["recipient_email"], link, user["email"],
                          _describe(share["title"], len(items), share["folder_id"] is not None), share["expires_at"])
    return {"share_id": share_id, "link": link, "emailed": emailed}


def _link(token: str) -> str:
    return f"{settings.frontend_origin}/share/#{token}"


FOLDER_PREFIX = "the folder "


def _describe(title: str | None, count: int, gallery: bool) -> str:
    title = title or "files"
    return f'{FOLDER_PREFIX}"{title}" ({count} file{"s" if count != 1 else ""})' if gallery else title


def _as_heading(what: str) -> str:
    """`what` as an email heading: capitalise our own 'the folder "…"' phrase, but never a
    file name, which must stay exactly as it is ('iPhone_export.zip', 'eBook.pdf')."""
    if what.startswith(FOLDER_PREFIX):
        return "T" + what[1:]
    return what


SHARE_COLUMNS = (
    "SELECT s.share_id, s.recipient_email, s.title, s.mode, s.proof_px, s.max_downloads, "
    "  s.expires_at, s.created_at, (s.folder_id IS NOT NULL) AS gallery, "
    "  CASE WHEN s.status = 'ACTIVE' AND s.expires_at <= now() THEN 'EXPIRED' ELSE s.status::text END AS status, "
    "  (SELECT count(*) FROM share_items i WHERE i.share_id = s.share_id) AS items, "
    "  (SELECT coalesce(sum(i.download_count), 0) FROM share_items i WHERE i.share_id = s.share_id) AS downloads "
    "FROM transfer_shares s "
)


@router.get("")
def list_shares(package_id: UUID | None = None, folder_id: UUID | None = None,
                user: dict = Depends(current_user), db: Session = Depends(get_db)):
    """Shares of one file (including galleries that contain it), or of one folder."""
    if (package_id is None) == (folder_id is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "give exactly one of package_id or folder_id")
    if folder_id is not None:
        owned_folder(db, folder_id, user)
        where, params = "WHERE s.folder_id = :f ", {"f": folder_id}
    else:
        where = ("WHERE EXISTS (SELECT 1 FROM share_items i JOIN transfer_packages p ON p.package_id = i.package_id "
                 "WHERE i.share_id = s.share_id AND i.package_id = :pid AND p.sender_id = :uid) ")
        params = {"pid": package_id, "uid": user["user_id"]}
    rows = db.execute(text(SHARE_COLUMNS + where + "ORDER BY s.created_at DESC"), params).mappings().all()
    return [dict(r) for r in rows]


def _owned_share(db: Session, share_id: UUID, user: dict) -> None:
    owns = db.execute(
        text("SELECT 1 FROM share_items i JOIN transfer_packages p ON p.package_id = i.package_id "
             "WHERE i.share_id = :sid AND p.sender_id = :uid LIMIT 1"),
        {"sid": share_id, "uid": user["user_id"]},
    ).first()
    if not owns:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Share not found or already revoked")


def _handle_share_revocation(db: Session, share_id: UUID) -> None:
    invalidate_share_cache(share_id)
    db.execute(text("UPDATE share_items SET wrapped_dek = NULL WHERE share_id = :sid"), {"sid": share_id})


def _handle_share_release(db: Session, share_id: UUID, private_key: bytes) -> None:
    invalidate_share_cache(share_id)
    # Downloads used on proofs don't count against the originals: without this, a client
    # who downloaded every proof would find no downloads left once originals are released
    db.execute(text("UPDATE share_items SET download_count = 0 WHERE share_id = :sid"), {"sid": share_id})
    db.commit()
    packages = db.execute(
        text("SELECT p.package_id, p.sealed_dek FROM share_items i JOIN transfer_packages p "
             "ON p.package_id = i.package_id WHERE i.share_id = :sid AND i.wrapped_dek IS NOT NULL"),
        {"sid": share_id},
    ).mappings().all()
    _prepare_copies(share_id, _open_deks(private_key, packages))


def _update_share_record(db: Session, share_id: UUID, body: ShareUpdate) -> dict:
    row = db.execute(
        text(
            "UPDATE transfer_shares s SET "
            "  max_downloads = COALESCE(:max, s.max_downloads), "
            "  status = COALESCE(CAST(:status AS share_status_enum), s.status), "
            "  mode = COALESCE(:mode, s.mode) "
            "WHERE s.share_id = :sid AND s.status <> 'REVOKED' "
            "RETURNING s.share_id, s.status, s.max_downloads, s.mode"
        ),
        {"max": body.max_downloads, "status": body.status, "mode": body.mode, "sid": share_id},
    ).mappings().first()
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Share not found or already revoked")
    return dict(row)


def _should_release_originals(mode: str | None, was_proof: bool, current_status: str) -> bool:
    if mode != "original":
        return False
    if not was_proof:
        return False
    return current_status != "REVOKED"


@router.patch("/{share_id}")
def update_share(
    share_id: UUID,
    body: ShareUpdate,
    session: tuple[dict, bytes] = Depends(current_user_session),
    db: Session = Depends(get_db),
):
    user, private_key = session
    _owned_share(db, share_id, user)
    was_proof = db.execute(text("SELECT mode FROM transfer_shares WHERE share_id = :sid"),
                           {"sid": share_id}).scalar() == "proof"
    row = _update_share_record(db, share_id, body)
    if body.status == "REVOKED":
        _handle_share_revocation(db, share_id)
    db.commit()
    if _should_release_originals(body.mode, was_proof, row["status"]):
        _handle_share_release(db, share_id, private_key)
    return row


# --- Recipient side ----------------------------------------------------------

class ClaimBody(BaseModel):
    token: str = Field(min_length=20, max_length=128)
    turnstile_token: str | None = None


class VerifyBody(ClaimBody):
    code: str = Field(pattern=r"^\d{6}$")


class SessionBody(ClaimBody):
    download_token: str


class ItemBody(SessionBody):
    package_id: UUID | None = None  # optional for single-file shares


def _otp_hash(share_id, code: str) -> str:
    return hashlib.sha256(f"{share_id}:{code}".encode()).hexdigest()


def _active_share(db: Session, token: str, respect_quota: bool = True) -> dict:
    """Middleware checks from plan.md 3.2: token exists, ACTIVE, not expired, a file left to
    download. With respect_quota False (a verified session), a file that is used up still
    counts as there: the session may repeat a download (download()), and the recipient
    should see "Limit reached" rather than "This link is invalid"."""
    share = db.execute(
        text(
            "SELECT s.share_id, s.recipient_email, s.status, s.expires_at, s.max_downloads, s.mode, s.proof_px, "
            "  s.title, (s.folder_id IS NOT NULL) AS gallery, s.otp_hash, s.otp_expires_at, s.otp_attempts "
            "FROM transfer_shares s WHERE s.access_token = :hash"
        ),
        {"hash": hash_share_token(token)},
    ).mappings().first()
    if not share or share["status"] != "ACTIVE":
        raise _gone()
    if share["expires_at"] <= datetime.now(UTC):
        db.execute(text("UPDATE transfer_shares SET status = 'EXPIRED' WHERE share_id = :sid"), {"sid": share["share_id"]})
        db.commit()
        raise _gone()
    available = db.execute(
        text("SELECT count(*) FROM share_items i JOIN transfer_packages p ON p.package_id = i.package_id "
             "JOIN users u ON u.user_id = p.sender_id "
             "WHERE i.share_id = :sid AND i.wrapped_dek IS NOT NULL AND p.status = 'READY' "
             "  AND (NOT :quota OR i.download_count < :max) "
             "  AND u.deactivated_at IS NULL"),  # paused while the sender is deactivated
        {"sid": share["share_id"], "max": share["max_downloads"], "quota": respect_quota},
    ).scalar()
    if not available:
        raise _gone()
    return dict(share)


def _verified_session(db: Session, body: SessionBody) -> tuple[dict, dict]:
    """The share and the download token's claims, for a recipient who entered their code."""
    share = _active_share(db, body.token, respect_quota=False)
    claims = decode(body.download_token, "download")
    if claims["sub"] != str(share["share_id"]):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Download token is for another share")
    return share, claims


def _verified_share(db: Session, body: SessionBody) -> dict:
    return _verified_session(db, body)[0]


def _item(db: Session, share: dict, package_id: UUID | None) -> dict:
    """One file of the share (any file if the share has exactly one)."""
    rows = db.execute(
        text(
            "SELECT i.package_id, i.wrapped_dek, i.download_count, p.sender_id, p.file_name, p.storage_uuid_path, "
            "  p.foreign_origin "
            "FROM share_items i JOIN transfer_packages p ON p.package_id = i.package_id "
            "WHERE i.share_id = :sid AND p.status = 'READY' AND (CAST(:pid AS uuid) IS NULL OR i.package_id = :pid) "
            "LIMIT 2"
        ),
        {"sid": share["share_id"], "pid": package_id},
    ).mappings().all()
    if len(rows) != 1 or rows[0]["wrapped_dek"] is None:
        # Several rows = package_id required; none = not in this share
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File not in this share")
    return dict(rows[0])


def _unwrap(token: str, share_id, item: dict) -> bytes:
    return decrypt(_share_kek(token), bytes(item["wrapped_dek"]),
                   aad=share_item_aad(share_id, item["package_id"]))


def _mask(email: str) -> str:
    name, _, domain = email.partition("@")
    return f"{name[:1]}***@{domain}"


def _send_email(to: str, subject: str, text_body: str, html_body: str, *, dev_log: str = "") -> bool:
    """Send via Resend. Without an API key (local dev) log `dev_log` instead and return True."""
    # `RESEND_API_KEY=` in .env loads as an empty SecretStr, not None
    if settings.resend_api_key is None or not settings.resend_api_key.get_secret_value():
        log.warning("RESEND_API_KEY unset; %s", dev_log)
        return True
    resend.api_key = settings.resend_api_key.get_secret_value()
    try:
        payload: dict = {
            "from": settings.email_from, "to": [to], "subject": subject,
            "text": text_body, "html": html_body,
        }
        if f"cid:{email_templates.LOGO_CID}" in html_body:
            payload["attachments"] = [dict(email_templates.logo_attachment())]
        resend.Emails.send(payload)
        return True
    except resend.exceptions.ResendError:
        # Not the subject: the code email's subject contains the one-time code
        log.exception("Resend failed sending to %s", _mask(to))
        return False


def _send_code(email: str, code: str, what: str) -> None:
    """Email the one-time code. Mail apps (Gmail's "Copy code" button, Apple Mail's code
    autofill) find codes heuristically, so the subject, preview line and first sentence all
    say "verification code" next to the code, and the file name (which can hold other
    numbers, e.g. 'the folder "Holiday 2026" (48 files)') is kept out of those sentences."""
    minutes = int(OTP_TTL.total_seconds() // 60)
    sent = _send_email(
        email,
        f"{code} is your CyberShield verification code",
        f"Your verification code is {code}\n\n"
        f"Use it to open {what}.\n"
        f"It expires in {minutes} minutes and works once.\n\n"
        "If you weren't expecting files, ignore this email.",
        email_templates.render(email_templates.Email(
            preheader=f"Your verification code is {code}",
            eyebrow="Verification code",
            heading="Your verification code is",
            code=code,
            paragraphs=[f"Use it to open {what}. It expires in {minutes} minutes and works once."],
            note="If you weren't expecting files, ignore this email.",
        )),
        dev_log=f"recipient code for {email}: {code}",
    )
    if not sent:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not send the code, try again")


def _email_link(to: str, link: str, sender_email: str, what: str, expires_at: datetime) -> bool:
    """Deliver the share link to the recipient. False (not an error) if sending failed:
    the sender still has the link on screen."""
    expires = expires_at.astimezone(UTC).strftime("%d %b %Y, %H:%M UTC")
    return _send_email(
        to,
        f"{sender_email} sent you {what}",
        f"{sender_email} sent you {what}.\n\n"
        f"Open it here: {link}\n\n"
        f"The link expires {expires}. You'll be emailed a one-time code to confirm it's you.\n"
        "Your copies are watermarked to you. Don't forward this link.",
        email_templates.render(email_templates.Email(
            preheader=f"{sender_email} shared {what} with you on CyberShield",
            eyebrow="Secure share",
            heading=_as_heading(what),
            paragraphs=[f"{sender_email} sent you this through CyberShield. Open the link to download. "
                        "You'll be emailed a one-time code to confirm it's you."],
            button=("Open secure download", link),
            details=[("Link expires", expires)],
            note="Your copies are watermarked to you, so please don't forward this link.",
        )),
        dev_log=f"share link for {to}: {link}",
    )


def _share_locked_exception(remaining: int) -> HTTPException:
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        "Too many failed verification attempts. Share is temporarily locked.",
        headers={"Retry-After": str(remaining)},
    )


def _check_share_lockout(sid: str) -> None:
    is_locked, remaining = keystore.is_share_locked(sid)
    if is_locked:
        raise _share_locked_exception(remaining)


def _enforce_claim_limits(sid: str, share: dict) -> None:
    # 1. Enforce share lockout from cumulative failed verification attempts
    _check_share_lockout(sid)

    # 2. Enforce resend cooldown and rate allowance
    is_exhausted = (
        share["otp_attempts"] >= OTP_MAX_ATTEMPTS
        or (share["otp_expires_at"] is not None and share["otp_expires_at"] <= datetime.now(UTC))
    )
    is_limited, retry_after, reason = keystore.check_share_resend_cooldown(sid, is_exhausted=is_exhausted)
    if is_limited:
        msg = ("Maximum code requests exceeded for this share. Please try again later."
               if reason == "cap" else "Please wait before requesting another code.")
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            msg,
            headers={"Retry-After": str(retry_after)},
        )


@router.post("/claim")
def claim(body: ClaimBody, request: Request, db: Session = Depends(get_db)):
    client_ip = request.client.host if request.client else None
    verify_turnstile(
        body.turnstile_token, client_ip=client_ip, request_obj=request, expected_action="share_claim"
    )

    share = _active_share(db, body.token)
    sid = str(share["share_id"])
    _enforce_claim_limits(sid, share)

    code = f"{secrets.randbelow(10**6):06d}"
    with keystore.share_guard(sid):
        _keep_replaced_code(sid, share)
        db.execute(
            text("UPDATE transfer_shares SET otp_hash = :h, otp_expires_at = :exp, otp_attempts = 0 WHERE share_id = :sid"),
            {"h": _otp_hash(share["share_id"], code), "exp": datetime.now(UTC) + OTP_TTL, "sid": share["share_id"]},
        )
        count = db.execute(text("SELECT count(*) FROM share_items WHERE share_id = :sid"), {"sid": share["share_id"]}).scalar()
        db.commit()
    _send_code(share["recipient_email"], code, _describe(share["title"], count, share["gallery"]))
    return {
        "title": share["title"],
        "file_name": share["title"],  # kept for older clients
        "gallery": share["gallery"],
        "items": count,
        "proof": share["mode"] == "proof",
        "code_sent_to": _mask(share["recipient_email"]),
        "downloads_per_file": share["max_downloads"],
    }


def _keep_replaced_code(sid: str, share: dict) -> None:
    """The code this claim replaces keeps working until it would have expired anyway:
    emails arrive late or out of order, and people type the first code they see."""
    remaining = 0
    if not _is_otp_expired(share):  # unused, unexpired and attempts left
        remaining = int((share["otp_expires_at"] - datetime.now(UTC)).total_seconds())
    keystore.keep_previous_otp(sid, share["otp_hash"], remaining)


def _code_matches(sid: str, share: dict, code: str) -> bool:
    """The current code, or (spent once) the one a resend replaced."""
    want = _otp_hash(share["share_id"], code)
    if secrets.compare_digest(share["otp_hash"], want):
        return True
    return keystore.take_previous_otp(sid, want)


def _is_otp_expired(share: dict) -> bool:
    if share["otp_hash"] is None:
        return True
    if share["otp_expires_at"] <= datetime.now(UTC):
        return True
    return share["otp_attempts"] >= OTP_MAX_ATTEMPTS


def _handle_invalid_otp(db: Session, sid: str, share_id: UUID) -> None:
    db.execute(
        text(
            "UPDATE transfer_shares SET otp_attempts = otp_attempts + 1 "
            "WHERE share_id = :sid AND otp_attempts < :max_attempts"
        ),
        {"sid": share_id, "max_attempts": OTP_MAX_ATTEMPTS},
    )
    db.commit()
    _, locked_now = keystore.record_share_failure(sid)
    if locked_now:
        _, lock_rem = keystore.is_share_locked(sid)
        raise _share_locked_exception(lock_rem)
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid code")


def _consume_verified_otp(db: Session, sid: str, share_id: UUID, expected_hash: str) -> None:
    res = db.execute(
        text(
            "UPDATE transfer_shares SET otp_hash = NULL, otp_expires_at = NULL "
            "WHERE share_id = :sid AND otp_hash = :expected_hash"
        ),
        {"sid": share_id, "expected_hash": expected_hash},
    )
    if res.rowcount != 1:
        db.rollback()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Code expired or already used")
    db.commit()
    keystore.clear_share_failures(sid)


@router.post("/claim/verify")
def verify_claim(body: VerifyBody, db: Session = Depends(get_db)):
    share = _active_share(db, body.token)
    sid = str(share["share_id"])

    with keystore.share_guard(sid):
        # Re-read share inside guard so otp_hash and otp_attempts reflect refreshed state
        share = _active_share(db, body.token)
        _check_share_lockout(sid)

        # Check current OTP code expiry and per-code attempt limit
        if _is_otp_expired(share):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Code expired, request a new one")

        if not _code_matches(sid, share, body.code):
            _handle_invalid_otp(db, sid, share["share_id"])

        # Successful verification: clear OTP code in DB and clear cumulative failures in Redis
        _consume_verified_otp(db, sid, share["share_id"], share["otp_hash"])

        # Proofs are rendered on first download, not here: pre-rendering would log a delivery
        # (watermark_log) for files the recipient never downloads. Originals are prepared when
        # the share is created or released, since full resolution takes a while.
        download_token, _ = issue(share["share_id"], "download", DOWNLOAD_TOKEN_TTL)
        return {"download_token": download_token, "expires_in": int(DOWNLOAD_TOKEN_TTL.total_seconds())}


@router.post("/items")
def list_items(body: SessionBody, db: Session = Depends(get_db)):
    share = _verified_share(db, body)
    rows = db.execute(
        text(
            "SELECT i.package_id, p.file_name, p.file_size_bytes, p.watermark_enabled, "
            "  greatest(:max - i.download_count, 0) AS downloads_left "
            "FROM share_items i JOIN transfer_packages p ON p.package_id = i.package_id "
            "WHERE i.share_id = :sid AND i.wrapped_dek IS NOT NULL AND p.status = 'READY' "
            "ORDER BY p.file_name"
        ),
        {"sid": share["share_id"], "max": share["max_downloads"]},
    ).mappings().all()
    return {
        "title": share["title"], "gallery": share["gallery"], "proof": share["mode"] == "proof",
        "items": [_recipient_item(r) for r in rows],
    }


def _recipient_item(row) -> dict:
    """One file as the recipient sees it. `watermarked`: its delivered copy carries the
    forensic watermark (an image with watermarking left on; jobs/delivery.py), so the
    page only promises a watermark where there will be one."""
    item = dict(row)
    is_image = bool(IMAGE_NAME.search(item["file_name"]))
    watermark_on = item.pop("watermark_enabled", True) is not False
    return {**item, "is_image": is_image, "watermarked": is_image and watermark_on}


@router.post("/preview")
def preview_item(body: ItemBody, db: Session = Depends(get_db)):
    """Small thumbnail for the recipient's gallery view. Always visibly marked, never
    counts as a download, and never the original, whatever the share mode."""
    share = _verified_share(db, body)
    item = _item(db, share, body.package_id)
    # Only the stored 480 px thumbnail (encrypted with the file's DEK) is ever decoded
    # here, never the uploaded original: see transfers.preview
    source = stored_thumbnail(item["package_id"], item["storage_uuid_path"],
                               _unwrap(body.token, share["share_id"], item))
    if source is None:
        raise no_preview()
    try:
        data = delivery.render_preview(source, share["recipient_email"])
    except watermark.UnsupportedImage:
        raise no_preview() from None
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


def _check_still_deliverable(db: Session, share: dict, package_id) -> None:
    """For a free repeat: the file must still be deliverable (not revoked, share not
    expired), exactly as _reserve_download_quota checks, minus the quota."""
    ok = db.execute(
        text(
            "SELECT 1 FROM share_items i JOIN transfer_shares s ON s.share_id = i.share_id "
            "WHERE i.share_id = :sid AND i.package_id = :pid AND i.wrapped_dek IS NOT NULL "
            "  AND s.status = 'ACTIVE' AND s.expires_at > now()"
        ),
        {"sid": share["share_id"], "pid": package_id},
    ).first()
    if not ok:
        raise _gone()


def _refund(db: Session, share_id, package_id) -> None:
    """Give a download back when delivery failed after the quota was taken."""
    db.execute(
        text("UPDATE share_items SET download_count = greatest(download_count - 1, 0) "
             "WHERE share_id = :sid AND package_id = :pid"),
        {"sid": share_id, "pid": package_id},
    )
    db.commit()


def _worker_failed(db: Session, ctx: "DownloadItemContext", reason) -> HTTPException:
    share, item = ctx.share, ctx.item
    if ctx.counted:
        _refund(db, share["share_id"], item["package_id"])
        keystore.forget_session_download(ctx.session_jti, str(item["package_id"]))
    log.error("Delivery job failed for share %s item %s: %s", share["share_id"], item["package_id"], reason)
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Your copy could not be prepared, try again")


def _reserve_download_quota(db: Session, share: dict, package_id: UUID) -> None:
    taken = db.execute(
        text(
            "UPDATE share_items SET download_count = download_count + 1 "
            "WHERE share_id = :sid AND package_id = :pid AND wrapped_dek IS NOT NULL "
            "  AND download_count < :max "
            "  AND EXISTS (SELECT 1 FROM transfer_shares s WHERE s.share_id = :sid "
            "              AND s.status = 'ACTIVE' AND s.expires_at > now()) "
            "RETURNING download_count"
        ),
        {"sid": share["share_id"], "pid": package_id, "max": share["max_downloads"]},
    ).first()
    if not taken:
        db.rollback()
        raise _gone()
    db.commit()


def _ensure_delivery_cached(db: Session, ctx: DownloadItemContext) -> None:
    try:
        if vault_object_exists(ctx.cache_key):
            return
        res = run_delivery(ctx.share["share_id"], ctx.item["package_id"], ctx.dek)
    except Exception as e:
        raise _worker_failed(db, ctx, e) from e
    if not isinstance(res, dict) or res.get("status") not in ("READY", "CACHED"):
        err = res.get("error") if isinstance(res, dict) else "no response"
        raise _worker_failed(db, ctx, err)


def _build_delivery_response(db: Session, ctx: DownloadItemContext) -> Response:
    try:
        blob, meta = read_vault_object_with_meta(ctx.cache_key)
        data = decrypt(ctx.dek, blob, aad=share_item_aad(ctx.share["share_id"], ctx.item["package_id"]))
    except Exception as e:
        raise _worker_failed(db, ctx, e) from e

    media_type = mimetypes.guess_type(ctx.item["file_name"])[0] or "application/octet-stream"
    proof = ctx.share["mode"] == "proof"
    name = f"PROOF - {ctx.item['file_name']}" if proof else ctx.item["file_name"]
    return Response(data, media_type=media_type, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "private, no-store",
        "X-CST-Watermarked": "1" if meta.get("watermarked") == "1" else "0",
        "X-CST-Proof": "1" if proof else "0",
        "X-CST-Provenance": "c2pa" if meta.get("provenance") == "1" else "none",
        # Whether this download used one of the file's downloads (a free repeat doesn't)
        "X-CST-Download-Counted": "1" if ctx.counted else "0",
    })


@router.post("/download")
def download(body: ItemBody, db: Session = Depends(get_db)):
    share, claims = _verified_session(db, body)
    item = _item(db, share, body.package_id)
    dek = _unwrap(body.token, share["share_id"], item)
    cache_key = cache_key_for(share["share_id"], item["package_id"], share["mode"])
    # Within one verified session a file counts once, and a few repeats are free: they
    # deliver the same cached copy (keystore.count_session_download)
    counted = keystore.count_session_download(claims["jti"], str(item["package_id"]),
                                              int(DOWNLOAD_TOKEN_TTL.total_seconds()))
    ctx = DownloadItemContext(share=share, item=item, dek=dek, cache_key=cache_key,
                              session_jti=claims["jti"], counted=counted)

    if counted:
        # Take one download off this file's quota atomically, so parallel requests can't
        # overspend it. Refunded below if the copy can't be delivered.
        try:
            _reserve_download_quota(db, share, item["package_id"])
        except HTTPException:
            keystore.forget_session_download(claims["jti"], str(item["package_id"]))
            raise
        keystore.start_download_grace(str(share["share_id"]), int(DOWNLOAD_TOKEN_TTL.total_seconds()))
    else:
        _check_still_deliverable(db, share, item["package_id"])
    _ensure_delivery_cached(db, ctx)
    return _build_delivery_response(db, ctx)
