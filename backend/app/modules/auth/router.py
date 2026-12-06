"""Identity management, MFA, session token tracking (plan.md 2.2)."""
import hashlib
import hmac
import logging
import secrets
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from cryptography.exceptions import InvalidTag
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.modules.auth import email_verification
from app.modules.auth.tokens import (
    MFA_PENDING_TTL,
    SESSION_COOKIE,
    SESSION_TTL,
    current_user,
    decode,
    issue,
)
from app.security import keystore
from app.security.kdf import (
    decrypt,
    derive_kek,
    encrypt,
    generate_keypair,
    new_salt,
    password_secret_b,
    server_secret_a,
)
from app.security.turnstile import verify_turnstile

log = logging.getLogger("cst.auth")

router = APIRouter()
hasher = PasswordHasher()  # Argon2id

# Verified against when the email is unknown, so response time doesn't reveal which emails exist
_DUMMY_HASH = hasher.hash("timing-equaliser")

ISSUER = "CyberShield Transfer"
USER_KEY_CONTEXT = b"user-private-key"


def _user_kek(password: str, salt: bytes) -> bytes:
    return derive_kek(server_secret_a(), password_secret_b(password, salt), USER_KEY_CONTEXT)


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=256)
    turnstile_token: str | None = None


class VerifyEmailBody(BaseModel):
    token: str = Field(min_length=1, max_length=256)


class LoginBody(BaseModel):
    email: EmailStr
    password: str = Field(max_length=256)
    turnstile_token: str | None = None


class MfaVerify(BaseModel):
    mfa_token: str
    # Exactly one: the authenticator code, or a one-time recovery code
    code: str | None = Field(default=None, pattern=r"^\d{6}$")
    recovery_code: str | None = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def _one_factor(self):
        if (self.code is None) == (self.recovery_code is None):
            raise ValueError("give exactly one of code or recovery_code")
        return self


# --- Recovery codes (table recovery_codes, migrations_sql/001_init.sql) ----------

RECOVERY_CODE_COUNT = 10
# No 0/O, 1/I/L: easy to copy by hand. 31 symbols, so ~4.95 bits per character:
# a 10-character recovery code carries ~50 bits.
_RECOVERY_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def _normalise_recovery(code: str) -> str:
    return "".join(c for c in code.upper() if c in _RECOVERY_ALPHABET)


def _recovery_hash(user_id, code: str) -> str:
    """Bound to the account, so equal codes on two accounts hash differently."""
    return hashlib.sha256(f"cst-recovery|{user_id}|{_normalise_recovery(code)}".encode()).hexdigest()


def new_recovery_codes(db: Session, user_id) -> list[str]:
    """The account's recovery codes, created once at sign-up; returned for one-time display."""
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(10))
        codes.append(f"{raw[:5]}-{raw[5:]}")
    db.execute(text("INSERT INTO recovery_codes (user_id, code_hash) VALUES (:u, :h)"),
               [{"u": user_id, "h": _recovery_hash(user_id, c)} for c in codes])
    return codes


def use_recovery_code(db: Session, user_id, code: str) -> bool:
    """Spend one recovery code (atomically, so it works exactly once)."""
    used = db.execute(
        text("UPDATE recovery_codes SET used_at = now() "
             "WHERE user_id = :u AND code_hash = :h AND used_at IS NULL RETURNING user_id"),
        {"u": user_id, "h": _recovery_hash(user_id, code)},
    ).first()
    db.commit()
    return used is not None


# --- Account recovery key (users.recovery_wrapped_private_key, 001_init.sql) ----------
# A second wrapping of the private key, under KEK(Secret A, recovery key). The recovery
# key is random (30 characters, ~149 bits), shown once at sign-up and never stored, so
# the server alone still can't unwrap anything. With it, a forgotten password can be
# replaced without losing files.

RECOVERY_KEY_CONTEXT = b"user-private-key-recovery"


def new_recovery_key() -> str:
    raw = "".join(secrets.choice(_RECOVERY_ALPHABET) for _ in range(30))
    return "-".join(raw[i:i + 5] for i in range(0, 30, 5))


def _recovery_kek(recovery_key: str) -> bytes:
    # High-entropy random input, so HKDF alone suffices (no slow hash needed)
    return derive_kek(server_secret_a(), _normalise_recovery(recovery_key).encode(), RECOVERY_KEY_CONTEXT)


class CodeAlreadyUsed(HTTPException):
    """A correct code whose time step was already spent. Not a guess: it doesn't count as
    an MFA failure (a phone clock running ahead can spend the next steps early)."""

    def __init__(self):
        super().__init__(status.HTTP_401_UNAUTHORIZED, "Code already used, wait for the next one")


def _accept_totp(db: Session, user_id, secret: str | None, code: str) -> None:
    """Check an authenticator code and spend its time step, so each code works once."""
    step = _matching_totp_step(secret, code) if secret else None
    if step is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid code")
    fresh = db.execute(
        text("UPDATE users SET totp_last_step = :s WHERE user_id = :id AND totp_last_step < :s RETURNING user_id"),
        {"s": step, "id": user_id},
    ).first()
    db.commit()
    if not fresh:
        raise CodeAlreadyUsed()


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(body: Credentials, request: Request, db: Session = Depends(get_db)):
    client_ip = request.client.host if request.client else None
    verify_turnstile(
        body.turnstile_token, client_ip=client_ip, request_obj=request, expected_action="register"
    )
    email = body.email.lower()
    mfa_secret = pyotp.random_base32()
    salt = new_salt()
    private_key, public_key = generate_keypair()
    wrapped = encrypt(_user_kek(body.password, salt), private_key, aad=email.encode())
    recovery_key = new_recovery_key()
    recovery_wrapped = encrypt(_recovery_kek(recovery_key), private_key, aad=email.encode())
    try:
        user_id = db.execute(
            text(
                "INSERT INTO users (email, password_hash, mfa_secret, kdf_salt, public_key, wrapped_private_key, "
                "  recovery_wrapped_private_key) "
                "VALUES (:email, :hash, :mfa, :salt, :pub, :wrapped, :rwrapped) RETURNING user_id"
            ),
            {
                "email": email, "hash": hasher.hash(body.password), "mfa": mfa_secret,
                "salt": salt, "pub": public_key, "wrapped": wrapped, "rwrapped": recovery_wrapped,
            },
        ).scalar()
        recovery_codes = new_recovery_codes(db, user_id)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered") from None

    # Shown once: the frontend renders the URI as a QR code for the authenticator app,
    # and lists the recovery codes and recovery key to save. Codes are stored only as
    # hashes; the recovery key is not stored at all.
    uri = pyotp.TOTP(mfa_secret).provisioning_uri(name=body.email, issuer_name=ISSUER)
    return {"otpauth_uri": uri, "recovery_codes": recovery_codes, "recovery_key": recovery_key,
            "verification_email_sent": _send_first_verification(user_id, email)}


def _send_first_verification(user_id, email: str) -> bool:
    """Registration's verification email. Best effort: the account exists either way and
    the user can ask for another one (POST /verify-email/resend)."""
    try:
        if not keystore.check_email_send_allowed(user_id)[0]:
            return False
        return email_verification.send_verification(user_id, email)
    except Exception:
        log.exception("Could not send the verification email for a new account")
        return False


@router.post("/verify-email")
def verify_email(body: VerifyEmailBody, db: Session = Depends(get_db)):
    """Confirm the account's email address with the token from the emailed link
    (/verify-email/#<token>). Idempotent: the same link works again, and an address
    verified earlier stays verified."""
    invalid = HTTPException(status.HTTP_400_BAD_REQUEST, "This verification link is invalid or has expired")
    parsed = email_verification.parse_token(body.token)
    if parsed is None:
        raise invalid
    user_id, secret = parsed
    email = db.execute(text("SELECT email FROM users WHERE user_id = :u"), {"u": user_id}).scalar()
    if email is None or not email_verification.consume_token(user_id, email, secret):
        raise invalid
    db.execute(
        text("UPDATE users SET email_verified_at = COALESCE(email_verified_at, now()) WHERE user_id = :u"),
        {"u": user_id},
    )
    db.commit()
    return {"verified": True}


@router.post("/verify-email/resend")
def resend_verification(user: dict = Depends(current_user)):
    """Email a new verification link to the signed-in user (cooldown and daily cap)."""
    if user["email_verified"]:
        return {"verified": True, "sent": False}
    email_verification.check_send_allowed(user["user_id"])
    if not email_verification.send_verification(user["user_id"], user["email"]):
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not send the email, try again")
    return {"verified": False, "sent": True}


def _check_mfa_lockout(user_id: str | int) -> None:
    """Raise HTTPException 429 during account MFA backoff or lockout.

    Retry-After gives the remaining wait in seconds. Otherwise return normally;
    Redis errors propagate, while an unconfigured Redis client skips the check.
    """
    locked, remaining = keystore.is_mfa_locked(user_id)
    if locked:
        minutes = max(1, (remaining + 59) // 60)
        msg = (
            f"Too many failed verification attempts. Please try again in {remaining} seconds."
            if remaining < 60
            else f"Too many failed verification attempts. Please try again in {minutes} minute{'s' if minutes != 1 else ''}."
        )
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            msg,
            headers={"Retry-After": str(remaining)},
        )


def _check_user_not_suspended(db: Session, user_id: Any) -> None:
    user_check = db.execute(
        text("SELECT COALESCE(suspended_by_admin, FALSE) AS suspended_by_admin FROM users WHERE user_id = :id"),
        {"id": user_id},
    ).mappings().first()
    if user_check and user_check["suspended_by_admin"]:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "This account has been suspended by an administrator. Please contact an administrator.",
        )


@router.post("/login")
def login(body: LoginBody, request: Request, db: Session = Depends(get_db)):
    """Verify the password and return a five-minute mfa_token for factor verification.

    Cache the private key for the pending challenge without creating a session or
    clearing the account's MFA failure budget. Raise HTTPException 401 for invalid
    credentials, or 429 with Retry-After in seconds for MFA backoff or lockout.
    Database and Redis errors, and InvalidTag when unwrapping the key, propagate.
    """
    client_ip = request.client.host if request.client else None
    verify_turnstile(
        body.turnstile_token, client_ip=client_ip, request_obj=request, expected_action="login"
    )
    email = body.email.lower()
    row = db.execute(
        text(
            "SELECT user_id, password_hash, kdf_salt, wrapped_private_key, "
            "COALESCE(suspended_by_admin, FALSE) AS suspended_by_admin "
            "FROM users WHERE email = :email"
        ),
        {"email": email},
    ).mappings().first()

    try:
        hasher.verify(row["password_hash"] if row else _DUMMY_HASH, body.password)
    except (VerifyMismatchError, InvalidHashError):
        row = None
    if not row:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")

    user_id = str(row["user_id"])
    with keystore.mfa_guard(user_id):
        _check_user_not_suspended(db, row["user_id"])
        _check_mfa_lockout(user_id)

        # The password is only in hand now, so unwrap the private key here and park it
        # under the MFA token until the code is verified
        private_key = decrypt(
            _user_kek(body.password, bytes(row["kdf_salt"])),
            bytes(row["wrapped_private_key"]),
            aad=email.encode(),
        )

        # Password alone never grants a session: only this short-lived, MFA-only token
        mfa_token, mfa_jti = issue(row["user_id"], "mfa_pending", MFA_PENDING_TTL)
        keystore.put(mfa_jti, private_key, MFA_PENDING_TTL.total_seconds(), owner=user_id)
        return {"mfa_token": mfa_token}


def _matching_totp_step(secret: str, code: str) -> int | None:
    """Time step of the code if valid now or up to two steps either side (clock drift)."""
    totp = pyotp.TOTP(secret)
    current = int(time.time() // totp.interval)
    for step in (current - 2, current - 1, current, current + 1, current + 2):
        if hmac.compare_digest(totp.at(step * totp.interval), code):
            return step
    return None


@dataclass(frozen=True)
class SecondFactorChallenge:
    user_id: str
    mfa_secret: str | None
    code: str | None = None
    recovery_code: str | None = None
    jti: str | None = None


def _handle_mfa_failure(user_id: str, jti: str | None = None) -> None:
    _, jti_fails, is_now_locked = keystore.record_mfa_failure(user_id, jti)
    if is_now_locked:
        _check_mfa_lockout(user_id)
    if jti is not None and jti_fails >= keystore.MFA_MAX_CHALLENGE_ATTEMPTS:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Too many invalid attempts for this login challenge. Please sign in again.",
        ) from None


def _check_factor(db: Session, challenge: SecondFactorChallenge) -> None:
    if challenge.recovery_code is None:
        _accept_totp(db, challenge.user_id, challenge.mfa_secret, challenge.code)
    elif not use_recovery_code(db, challenge.user_id, challenge.recovery_code):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or already used recovery code")


def _verify_second_factor_attempt(db: Session, challenge: SecondFactorChallenge) -> None:
    try:
        _check_factor(db, challenge)
    except CodeAlreadyUsed:
        raise
    except HTTPException as exc:
        if exc.status_code == status.HTTP_401_UNAUTHORIZED:
            _handle_mfa_failure(challenge.user_id, challenge.jti)
        raise


def _validate_pending_challenge(jti: str) -> None:
    if keystore.get(jti) is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Login expired or already used, sign in again")


def _get_mfa_user(db: Session, user_id: Any) -> Mapping[str, Any]:
    row = db.execute(
        text("SELECT user_id, mfa_secret FROM users WHERE user_id = :id"),
        {"id": user_id},
    ).mappings().first()
    if not row or not row["mfa_secret"]:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "MFA not configured")
    return row


def _pop_challenge_private_key(jti: str) -> bytes:
    private_key = keystore.pop(jti)
    if private_key is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Login expired, sign in again")
    return private_key


def _establish_session(response: Response, user_id: Any, private_key: bytes) -> None:
    session, session_jti = issue(user_id, "session", SESSION_TTL)
    keystore.put(session_jti, private_key, SESSION_TTL.total_seconds(), owner=str(user_id))
    response.set_cookie(
        SESSION_COOKIE,
        session,
        max_age=int(SESSION_TTL.total_seconds()),
        httponly=True,
        secure=settings.cookie_secure,  # HTTPS only when the site is served over HTTPS
        samesite="lax",
    )


@router.post("/mfa/verify")
def verify_mfa(body: MfaVerify, response: Response, db: Session = Depends(get_db)):
    """Exchange a pending login token and a TOTP or recovery code for a session.

    Consume the accepted factor and pending key, cache the session key, set an
    HttpOnly session cookie on response, and return {"ok": True}. An accepted
    factor clears account and challenge failures even if the pending key then expires.
    Rejected factors count against both budgets and can consume the challenge.

    Raise HTTPException 401 for invalid, expired, or wrong-type tokens, unavailable
    challenges or MFA setup, or invalid or reused factors. Missing or undecryptable
    pending keys count as expired challenges. Account backoff or lockout raises 429
    with Retry-After in seconds, including when triggered by this attempt.
    Database and Redis errors propagate.
    """
    claims = decode(body.mfa_token, "mfa_pending")
    user_id = str(claims["sub"])
    jti = claims["jti"]

    with keystore.mfa_guard(user_id):
        _check_mfa_lockout(user_id)
        _validate_pending_challenge(jti)
        row = _get_mfa_user(db, claims["sub"])

        challenge = SecondFactorChallenge(
            user_id=user_id,
            mfa_secret=row["mfa_secret"],
            code=body.code,
            recovery_code=body.recovery_code,
            jti=jti,
        )
        _verify_second_factor_attempt(db, challenge)

        keystore.clear_mfa_failures(user_id, jti)
        private_key = _pop_challenge_private_key(jti)
        _check_user_not_suspended(db, claims["sub"])
        _establish_session(response, row["user_id"], private_key)
        return {"ok": True}


class PasswordReset(BaseModel):
    email: EmailStr
    recovery_key: str = Field(max_length=64)
    # Second factor, exactly one: the authenticator code, or a one-time recovery code
    code: str | None = Field(default=None, pattern=r"^\d{6}$")
    recovery_code: str | None = Field(default=None, max_length=32)
    new_password: str = Field(min_length=12, max_length=256)
    turnstile_token: str | None = None

    @model_validator(mode="after")
    def _one_factor(self):
        if (self.code is None) == (self.recovery_code is None):
            raise ValueError("give exactly one of code or recovery_code")
        return self


@dataclass(frozen=True)
class PasswordResetCommit:
    user_id: Any
    email: str
    new_password: str
    private_key: bytes


def _get_recovery_user(db: Session, email: str) -> Mapping[str, Any]:
    row = db.execute(
        text("SELECT user_id, mfa_secret, recovery_wrapped_private_key FROM users WHERE email = :e"),
        {"e": email},
    ).mappings().first()
    if not row or row["recovery_wrapped_private_key"] is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Email or recovery key is incorrect")
    return row


def _unwrap_recovery_key(recovery_key: str, wrapped_key: bytes, email: str) -> bytes:
    try:
        return decrypt(_recovery_kek(recovery_key), wrapped_key, aad=email.encode())
    except InvalidTag:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Email or recovery key is incorrect") from None


def _commit_password_reset(db: Session, commit_data: PasswordResetCommit) -> None:
    salt = new_salt()
    wrapped = encrypt(_user_kek(commit_data.new_password, salt), commit_data.private_key, aad=commit_data.email.encode())
    db.execute(
        text("UPDATE users SET password_hash = :h, kdf_salt = :s, wrapped_private_key = :w WHERE user_id = :u"),
        {
            "h": hasher.hash(commit_data.new_password),
            "s": salt,
            "u": commit_data.user_id,
            "w": wrapped,
        },
    )
    db.commit()
    keystore.end_sessions(str(commit_data.user_id))


@router.post("/password-reset")
def reset_password(body: PasswordReset, request: Request, db: Session = Depends(get_db)):
    """Forgotten password: the recovery key unwraps the private key, which is re-wrapped
    under the new password, so every file stays readable. Needs a second factor too, so
    a stolen recovery key alone can't take over the account. Ends all sessions.

    Consume the accepted TOTP or recovery code, clear account MFA failures, and
    return {"ok": True}. Raise HTTPException 401 for an unknown email, unavailable
    recovery wrapping, a recovery key that fails authentication, or an invalid or
    reused factor. A wrong recovery key does not spend a factor or failure attempt.
    Rejected factors share the login MFA budget; backoff or lockout raises 429 with
    Retry-After in seconds. Database and Redis errors propagate.
    """
    client_ip = request.client.host if request.client else None
    verify_turnstile(
        body.turnstile_token, client_ip=client_ip, request_obj=request, expected_action="password_reset"
    )
    email = body.email.lower()
    row = _get_recovery_user(db, email)

    user_id = str(row["user_id"])
    with keystore.mfa_guard(user_id):
        _check_mfa_lockout(user_id)
        private_key = _unwrap_recovery_key(body.recovery_key, bytes(row["recovery_wrapped_private_key"]), email)

        challenge = SecondFactorChallenge(
            user_id=user_id,
            mfa_secret=row["mfa_secret"],
            code=body.code,
            recovery_code=body.recovery_code,
        )
        _verify_second_factor_attempt(db, challenge)

        keystore.clear_mfa_failures(user_id)
        _commit_password_reset(
            db,
            PasswordResetCommit(
                user_id=row["user_id"],
                email=email,
                new_password=body.new_password,
                private_key=private_key,
            ),
        )
        return {"ok": True}


@router.post("/logout")
def logout(response: Response, cst_session: str | None = Cookie(default=None)):
    if cst_session:
        try:
            keystore.pop(decode(cst_session, "session")["jti"])
        except HTTPException:
            pass  # already invalid; nothing to wipe
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}


@router.post("/session/refresh")
def refresh_session(response: Response, user: dict = Depends(current_user)):
    """Sliding session refresh: extends the active session and private key lifetime
    in keystore while the user is actively working, renewing the session cookie.
    """
    jti = user["session_jti"]
    extended = keystore.touch(jti, SESSION_TTL.total_seconds(), owner=str(user["user_id"]))
    if not extended:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired, sign in again")

    new_token, _ = issue(user["user_id"], "session", SESSION_TTL, jti=jti)
    response.set_cookie(
        SESSION_COOKIE,
        new_token,
        max_age=int(SESSION_TTL.total_seconds()),
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )
    return {"ok": True, "expires_in": int(SESSION_TTL.total_seconds())}



@router.get("/me")
def me(user: dict = Depends(current_user)):
    return {
        "user_id": user["user_id"],
        "email": user["email"],
        "display_name": user.get("display_name"),
        "email_verified": user.get("email_verified", False),
        "is_admin": user.get("is_admin", False),
    }


AiUse = Literal["allowed", "notAllowed"]


class Profile(BaseModel):
    """Credit and AI/ML terms embedded in every copy you share (XMP/IPTC, EXIF, C2PA), and
    what the shareable (simple) trace report reveals. Empty strings clear a text field."""
    creator_name: str | None = Field(default=None, max_length=200)
    copyright_notice: str | None = Field(default=None, max_length=500)
    website: str | None = Field(default=None, max_length=300, pattern=r"^(https?://\S+)?$")
    # AI / ML use of delivered copies (C2PA vocabulary); everything reserved by default
    ai_training: AiUse = "notAllowed"
    ai_generative_training: AiUse = "notAllowed"
    ai_inference: AiUse = "notAllowed"
    data_mining: AiUse = "notAllowed"
    ai_policy_url: str | None = Field(default=None, max_length=300, pattern=r"^(https?://\S+)?$")
    # Simple trace report privacy
    report_recipient: Literal["full", "masked", "hidden"] = "masked"
    report_show_file_name: bool = True
    report_show_analyst: bool = False

    @field_validator("creator_name", "copyright_notice", "website", "ai_policy_url")
    @classmethod
    def _clean(cls, v):
        if v is None:
            return None
        v = v.strip()
        if any(ord(c) < 32 for c in v):
            raise ValueError("control characters are not allowed")
        return v or None


PROFILE_FIELDS = tuple(Profile.model_fields)  # column names match field names


@router.get("/profile", response_model=Profile)
def get_profile(user: dict = Depends(current_user), db: Session = Depends(get_db)):
    row = db.execute(
        text(f"SELECT {', '.join(PROFILE_FIELDS)} FROM users WHERE user_id = :id"),  # nosec B608
        {"id": user["user_id"]},
    ).mappings().first()
    return dict(row)


@router.put("/profile", response_model=Profile)
def put_profile(body: Profile, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    # Field names come from the Profile model, never from the request, so this is not injectable
    sets = ", ".join(f"{f} = :{f}" for f in PROFILE_FIELDS)
    db.execute(text(f"UPDATE users SET {sets} WHERE user_id = :id"), {**body.model_dump(), "id": user["user_id"]})  # nosec B608
    db.commit()
    return get_profile(user, db)
