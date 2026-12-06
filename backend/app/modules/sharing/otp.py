"""The recipient's emailed one-time code: hashing, attempt limits, lockout, and the code
a resend replaced (split out of sharing/router.py, which uses these)."""
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.security import keystore

OTP_TTL = timedelta(minutes=10)
OTP_MAX_ATTEMPTS = 5


def _otp_hash(share_id, code: str) -> str:
    return hashlib.sha256(f"{share_id}:{code}".encode()).hexdigest()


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
