"""Account settings (GDPR-oriented): name, password, data export, deactivation, deletion.

Sensitive actions re-authenticate: current password, plus an authenticator code for
password change and deletion. Deletion erases everything held about the account
(files and their encrypted objects, shares, folders, saved reports). The account's
delivery log is pseudonymised rather than deleted (see _anonymise_deliveries), because
it is also other accounts' forensic evidence, retained under GDPR Art. 17(3)(e). The
public report-verification records also remain; they hold no personal data.
"""
import json
import logging
import uuid
from datetime import UTC, datetime

from argon2.exceptions import InvalidHashError, VerifyMismatchError
from cryptography.exceptions import InvalidTag
from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app.modules.auth.router import (
    SESSION_COOKIE,
    CodeAlreadyUsed,
    _check_mfa_lockout,
    _matching_totp_step,
    _user_kek,
    hasher,
)
from app.modules.auth.tokens import current_private_key, current_user
from app.security import keystore
from app.security.kdf import decrypt, encrypt, new_salt, open_sealed, report_aad
from app.storage import delete_cached_copies, delete_objects, delete_vault_object, ingest_key_for, read_vault_object

router = APIRouter()
log = logging.getLogger("cst.account")

DELETE_PHRASE = "DELETE"
# Stands in for erased personal text in a retained delivery record (NOT NULL columns)
ERASED = "[erased]"


# --- helpers ------------------------------------------------------------------

def _account(db: Session, user_id) -> dict:
    return dict(db.execute(
        text("SELECT user_id, email, display_name, created_at, deactivated_at, "
             "COALESCE(suspended_by_admin, FALSE) AS suspended_by_admin, "
             "password_hash, mfa_secret, kdf_salt, wrapped_private_key FROM users WHERE user_id = :u"),
        {"u": user_id},
    ).mappings().first())


def _check_password(acct: dict, password: str) -> None:
    try:
        hasher.verify(acct["password_hash"], password)
    except (VerifyMismatchError, InvalidHashError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Current password is incorrect") from None


def _check_code(db: Session, acct: dict, code: str) -> None:
    """Authenticator code, single use (same replay rule as sign-in)."""
    step = _matching_totp_step(acct["mfa_secret"], code) if acct["mfa_secret"] else None
    if step is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid authenticator code")
    fresh = db.execute(
        text("UPDATE users SET totp_last_step = :s WHERE user_id = :u AND totp_last_step < :s RETURNING user_id"),
        {"s": step, "u": acct["user_id"]},
    ).first()
    db.commit()
    if not fresh:
        raise CodeAlreadyUsed()


def _reauthenticate(db: Session, acct: dict, password: str, code: str | None = None) -> None:
    """Re-check the password (and the code) before a sensitive change. Failures count
    toward the same budget and lockout as sign-in, so a signed-in session left open
    can't be used to guess the password or the code without limit."""
    uid = acct["user_id"]
    _check_mfa_lockout(uid)
    try:
        _check_password(acct, password)
        if code is not None:
            _check_code(db, acct, code)
    except CodeAlreadyUsed:
        raise  # a correct code, just spent: not a guess
    except HTTPException:
        keystore.record_mfa_failure(uid)
        raise
    keystore.clear_mfa_failures(uid)


# --- read / name ----------------------------------------------------------------

class AccountOut(BaseModel):
    email: str
    display_name: str | None
    created_at: datetime
    deactivated_at: datetime | None


@router.get("", response_model=AccountOut)
def get_account(user: dict = Depends(current_user), db: Session = Depends(get_db)):
    return _account(db, user["user_id"])


class NameUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=100)

    @field_validator("display_name")
    @classmethod
    def _clean(cls, v):
        if v is None:
            return None
        v = v.strip()
        if any(ord(c) < 32 for c in v):
            raise ValueError("control characters are not allowed")
        return v or None


@router.patch("", response_model=AccountOut)
def update_name(body: NameUpdate, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    db.execute(text("UPDATE users SET display_name = :n WHERE user_id = :u"), {"n": body.display_name, "u": user["user_id"]})
    db.commit()
    return _account(db, user["user_id"])


# --- password -------------------------------------------------------------------

class PasswordChange(BaseModel):
    current_password: str = Field(max_length=256)
    new_password: str = Field(min_length=12, max_length=256)
    code: str = Field(pattern=r"^\d{6}$")


@router.post("/password")
def change_password(body: PasswordChange, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    """The private key is locked with a key derived from the password, so it's unlocked
    with the old password and re-locked with the new one; otherwise every file would
    become unreadable. Other sessions are signed out."""
    # Before the code is checked: checking it spends it, and a retry with the same code
    # would then fail with "Code already used"
    if body.new_password == body.current_password:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose a password different from the current one")
    acct = _account(db, user["user_id"])
    _reauthenticate(db, acct, body.current_password, body.code)

    email = acct["email"]
    try:
        private_key = decrypt(_user_kek(body.current_password, bytes(acct["kdf_salt"])),
                              bytes(acct["wrapped_private_key"]), aad=email.encode())
    except InvalidTag:
        log.error("Private key unwrap failed during password change for %s", user["user_id"])
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Could not re-secure your key; nothing was changed") from None
    salt = new_salt()
    wrapped = encrypt(_user_kek(body.new_password, salt), private_key, aad=email.encode())
    db.execute(
        text("UPDATE users SET password_hash = :h, kdf_salt = :s, wrapped_private_key = :w WHERE user_id = :u"),
        {"h": hasher.hash(body.new_password), "s": salt, "w": wrapped, "u": user["user_id"]},
    )
    db.commit()
    ended = keystore.end_sessions(str(user["user_id"]), keep=user["session_jti"])
    return {"ok": True, "other_sessions_ended": ended}


# --- deactivation ---------------------------------------------------------------

class PasswordOnly(BaseModel):
    password: str = Field(max_length=256)


@router.post("/deactivate", response_model=AccountOut)
def deactivate(body: PasswordOnly, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    """Reversible pause: every share link stops working and nothing new can be shared.
    Files and settings are kept; you can still sign in and reactivate."""
    acct = _account(db, user["user_id"])
    _reauthenticate(db, acct, body.password)
    db.execute(text("UPDATE users SET deactivated_at = COALESCE(deactivated_at, now()) WHERE user_id = :u"),
               {"u": user["user_id"]})
    db.commit()
    return _account(db, user["user_id"])


@router.post("/reactivate", response_model=AccountOut)
def reactivate(user: dict = Depends(current_user), db: Session = Depends(get_db)):
    acct = _account(db, user["user_id"])
    if acct.get("suspended_by_admin"):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "This account was suspended by an administrator and cannot be self-reactivated. Please contact an administrator.",
        )
    db.execute(text("UPDATE users SET deactivated_at = NULL WHERE user_id = :u"), {"u": user["user_id"]})
    db.commit()
    return _account(db, user["user_id"])


# --- data export (GDPR Art. 15 / 20) ----------------------------------------------

@router.get("/export")
def export_data(
    user: dict = Depends(current_user),
    private_key: bytes = Depends(current_private_key),
    db: Session = Depends(get_db),
):
    """Everything held about the account, as JSON. Security secrets (password hash,
    authenticator secret, keys) are deliberately left out: they're not useful to you
    and would weaken your account if the file leaked."""
    uid = user["user_id"]
    q = lambda sql: [dict(r) for r in db.execute(text(sql), {"u": uid}).mappings().all()]  # noqa: E731

    acct = _account(db, uid)
    profile = db.execute(
        text("SELECT creator_name, copyright_notice, website, ai_training, ai_generative_training, ai_inference, "
             "data_mining, ai_policy_url, report_recipient, report_show_file_name, report_show_analyst "
             "FROM users WHERE user_id = :u"), {"u": uid},
    ).mappings().first()

    reports = []
    for r in q("SELECT report_id, title, file_name, sha256, found, recipient_email, analysed_at, saved_at, "
               "storage_key, sealed_dek FROM trace_reports WHERE owner_id = :u ORDER BY saved_at"):
        entry = {k: v for k, v in r.items() if k not in ("storage_key", "sealed_dek")}
        try:
            aad = report_aad(r["report_id"])
            dek = open_sealed(private_key, bytes(r["sealed_dek"]), aad=aad)
            entry["result"] = json.loads(decrypt(dek, read_vault_object(r["storage_key"]), aad=aad))
        except Exception:
            entry["result"] = None
            entry["note"] = "Could not decrypt this saved report"
        reports.append(entry)

    export = {
        "export": {
            "generated_at": datetime.now(UTC).isoformat(),
            "about": "Personal data CyberShield holds about this account (GDPR Art. 15 and 20). "
                     "Your files themselves can be downloaded individually from My files.",
            "not_included": "Password hash, authenticator secret, recovery-code hashes and encryption keys, "
                            "including the recovery-key copy of your private key (security secrets).",
        },
        "account": {k: acct[k] for k in ("email", "display_name", "created_at", "deactivated_at")},
        "profile": dict(profile),
        "folders": q("SELECT folder_id, name, parent_id, created_at FROM folders WHERE owner_id = :u ORDER BY created_at"),
        "files": q("SELECT package_id, file_name, file_size_bytes, status::text AS status, folder_id, created_at, "
                   "rights_confirmed_at, terms_version FROM transfer_packages WHERE sender_id = :u ORDER BY created_at"),
        "shares": q(
            "SELECT DISTINCT s.share_id, s.recipient_email, s.title, s.mode, s.proof_px, s.status::text AS status, "
            "  s.max_downloads, s.expires_at, s.created_at, (s.folder_id IS NOT NULL) AS gallery "
            "FROM transfer_shares s JOIN share_items i ON i.share_id = s.share_id "
            "JOIN transfer_packages p ON p.package_id = i.package_id WHERE p.sender_id = :u ORDER BY s.created_at"),
        "deliveries": q("SELECT recipient_email, file_name, mode, width, height, created_at AS delivered_at, share_id "
                        "FROM watermark_log WHERE sender_id = :u ORDER BY created_at"),
        "saved_reports": reports,
    }
    body = json.dumps(jsonable_encoder(export), indent=2, ensure_ascii=False)
    stamp = datetime.now(UTC).strftime("%Y-%m-%d")
    return Response(body, media_type="application/json", headers={
        "Content-Disposition": f'attachment; filename="cybershield-data-{stamp}.json"',
        "Cache-Control": "no-store",
    })


# --- deletion with erasure (GDPR Art. 17) -------------------------------------------

class DeleteAccount(BaseModel):
    password: str = Field(max_length=256)
    code: str = Field(pattern=r"^\d{6}$")
    confirm_erasure: bool
    confirm_text: str


def _anonymise_deliveries(db: Session, uid) -> int:
    """Pseudonymise the account's own delivery records instead of deleting them: the
    direct identifiers are removed, the records themselves are kept (GDPR Art. 17(3)(e):
    retained for establishing and defending legal claims, here the leak evidence of
    other accounts). They are de-identified, not anonymous: see "Still linkable" below.
    Returns how many.

    Whose evidence each watermark_log row is:
      * Rows the account SENT (sender_id = uid). Other accounts depend on them: a
        re-share's row links the custody chain (parent_mark_id) back to the original
        owner, who traces leaks of every later copy through it; a later re-share of a
        copy the account delivered points at it (origin_mark_id -> parent_mark_id); and
        re-upload detection (origin_check) uses the mark to recognise a delivered copy
        as someone else's work. Deleting them would let a re-sharer erase their trail
        by deleting their account, as file deletion could (bug H-04). They are kept,
        all of them, since a row with no children today can gain them when its copy is
        re-uploaded later. Their direct identifiers are removed:
          - sender_id becomes one random UUID per deletion, unrelated to the account
            id, so the chain still tells the deleted account's deliveries apart from
            others'. Its profile is gone, so credit falls back to the file's own
            metadata and tracing names it "a deleted account".
          - recipient_email and file_name become ERASED: they are only ever shown to
            the sender (a tracing account sees the re-sharing accounts, never their
            recipients), so once the sender is gone they serve no one.
          - Kept as they are: mark_id, parent_mark_id, mode, size and time (the chain
            and leak matching need them), and the share_id and package_id values, which
            now dangle (the share and package rows are deleted) but stay as internal
            references.
        Still linkable: a re-share row's parent_mark_id points at the upstream owner's
        own delivery record, which keeps the deleted user's email as its recipient (see
        the next point). Through that record the upstream owner can tell which of their
        recipients re-shared the copy. This is deliberate and retained under Art.
        17(3)(e): it is the custody chain that lets the owner trace a leak.
      * Rows where the account is the RECIPIENT of another account's delivery are left
        unchanged: they are the sender's own record of whom they delivered to (as is
        their transfer_shares row, which account deletion also leaves), and the
        recipient's email is exactly the evidence the sender relies on to trace a leak.
    """
    return db.execute(
        text("UPDATE watermark_log SET sender_id = :anon, recipient_email = :erased, file_name = :erased "
             "WHERE sender_id = :u"),
        {"anon": uuid.uuid4(), "erased": ERASED, "u": uid},
    ).rowcount


@router.post("/delete")
def delete_account(body: DeleteAccount, response: Response, user: dict = Depends(current_user),
                   db: Session = Depends(get_db)):
    """Permanent. Erases files (and their stored objects), shares, folders, saved reports
    (and their objects) and the account. The account's delivery records are pseudonymised,
    not deleted (_anonymise_deliveries: de-identified, retained under GDPR Art. 17(3)(e));
    the public report-verification records also remain and hold no personal data."""
    if not body.confirm_erasure or body.confirm_text.strip() != DELETE_PHRASE:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            f'Tick the erasure confirmation and type "{DELETE_PHRASE}" to delete your account')
    acct = _account(db, user["user_id"])
    _reauthenticate(db, acct, body.password, body.code)
    uid = user["user_id"]

    packages = db.execute(text("SELECT package_id, storage_uuid_path FROM transfer_packages WHERE sender_id = :u"),
                          {"u": uid}).all()
    report_keys = [r[0] for r in db.execute(text("SELECT storage_key FROM trace_reports WHERE owner_id = :u"),
                                            {"u": uid}).all()]
    cached = db.execute(text("SELECT i.share_id, i.package_id FROM share_items i JOIN transfer_packages p "
                             "ON p.package_id = i.package_id WHERE p.sender_id = :u"), {"u": uid}).all()
    counts = {"files": len(packages), "saved_reports": len(report_keys)}

    # Database first (atomic): once committed, every key that could decrypt the
    # stored objects is gone, so they're unreadable even before the objects are removed
    counts["deliveries_anonymised"] = _anonymise_deliveries(db, uid)
    db.execute(text("DELETE FROM transfer_shares s WHERE s.share_id IN ("
                    "  SELECT i.share_id FROM share_items i JOIN transfer_packages p ON p.package_id = i.package_id "
                    "  WHERE p.sender_id = :u)"), {"u": uid})
    db.execute(text("DELETE FROM transfer_packages WHERE sender_id = :u"), {"u": uid})
    db.execute(text("DELETE FROM users WHERE user_id = :u"), {"u": uid})  # cascades folders, saved reports
    db.commit()

    for package_id, vault_key in packages:
        try:
            delete_objects(ingest_key_for(uid, package_id), vault_key)
        except Exception:
            log.exception("Could not remove stored object for package %s", package_id)
    delete_cached_copies(cached)
    for key in report_keys:
        try:
            delete_vault_object(key)
        except Exception:
            log.exception("Could not remove stored report %s", key)

    keystore.end_sessions(str(uid))
    _forget_recent_traces(uid)
    response.delete_cookie(SESSION_COOKIE)
    return {"deleted": True, "erased": counts}


def _forget_recent_traces(uid) -> None:
    from app.modules.forensics import router as forensics
    with forensics._recent_lock:
        for k in [k for k in forensics._recent if k[0] == str(uid)]:
            del forensics._recent[k]
