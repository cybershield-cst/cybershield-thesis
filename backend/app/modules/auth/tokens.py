"""JWT issuing/checking and the current-user dependency used by other modules."""
import contextvars
import secrets
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from fastapi import Cookie, Depends, Header, HTTPException, Request, Response, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.security import keystore

ALGORITHM = "HS256"
MFA_PENDING_TTL = timedelta(minutes=5)
SESSION_TTL = timedelta(hours=1)
SESSION_COOKIE = "cst_session"
active_request: contextvars.ContextVar[Request | None] = contextvars.ContextVar(
    "active_request", default=None
)


def _secret() -> str:
    return settings.jwt_secret.get_secret_value()


def issue(user_id: UUID, kind: str, ttl: timedelta, jti: str | None = None) -> tuple[str, str]:
    """Returns (token, jti). The jti keys this token's entry in security.keystore."""
    now = datetime.now(UTC)
    if jti is None:
        jti = secrets.token_urlsafe(16)
    claims = {
        "sub": str(user_id),
        "typ": kind,
        "iat": now,
        "exp": now + ttl,
        "jti": jti,
    }
    return jwt.encode(claims, _secret(), algorithm=ALGORITHM), jti


def decode(token: str, kind: str) -> dict:
    try:
        claims = jwt.decode(token, _secret(), algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from None
    # Stops an MFA-pending token being used as a full session
    if claims.get("typ") != kind:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong token type")
    return claims


def _extract_token(session_cookie: str | None, auth_header: str | None) -> str | None:
    if session_cookie:
        return session_cookie
    if auth_header and auth_header.startswith("Bearer "):
        return auth_header.removeprefix("Bearer ")
    return None


def _validate_session_claim(token: str) -> dict:
    claims = decode(token, "session")
    if keystore.get(claims["jti"]) is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session ended, sign in again")
    return claims


def _load_user_account(db: Session, user_id: Any) -> Mapping:
    row = db.execute(
        text("SELECT user_id, email, display_name, email_verified_at, is_admin, suspended_by_admin "
             "FROM users WHERE user_id = :id"),
        {"id": user_id},
    ).mappings().first()

    if not row:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User no longer exists")
    if row["suspended_by_admin"]:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account suspended by administrator")
    return row


def _renew_session_if_expiring(
    response: Response | None,
    claims: dict,
    cst_session: str | None,
) -> None:
    min_ttl = SESSION_TTL.total_seconds() / 2
    renew_ttl = SESSION_TTL.total_seconds()
    keystore.touch_if_expiring(
        claims["jti"],
        min_ttl=min_ttl,
        renew_ttl=renew_ttl,
        owner=claims["sub"],
    )
    if not cst_session:
        return
    exp = claims.get("exp", 0)
    now = datetime.now(UTC).timestamp()
    if (exp - now) < min_ttl:
        new_token, _ = issue(UUID(claims["sub"]), "session", SESSION_TTL, jti=claims["jti"])
        cookie_params = {
            "key": SESSION_COOKIE,
            "value": new_token,
            "max_age": int(renew_ttl),
            "httponly": True,
            "secure": settings.cookie_secure,
            "samesite": "lax",
        }
        if response is not None:
            response.set_cookie(**cookie_params)
        req = active_request.get(None)
        if req is not None and hasattr(req, "state"):
            req.state.renewed_session_cookie = cookie_params


def current_user(
    cst_session: str | None = Cookie(default=None),
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
    response: Response = None,
) -> dict:
    token = _extract_token(cst_session, authorization)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")

    claims = _validate_session_claim(token)
    _renew_session_if_expiring(response, claims, cst_session)
    row = _load_user_account(db, claims["sub"])
    return {
        "user_id": row["user_id"],
        "email": row["email"],
        "display_name": row.get("display_name"),
        # Verified addresses only may appear in email CyberShield sends (bug H-01)
        "email_verified": row.get("email_verified_at") is not None,
        "is_admin": bool(row["is_admin"]),
        "session_jti": claims["jti"],
    }


def current_private_key(user: dict = Depends(current_user)) -> bytes:
    """The sender's unwrapped private key, from the session keystore (Redis, encrypted
    with KEYSTORE_KEK, expires with the session; see security/keystore.py)."""
    key = keystore.get(user["session_jti"])
    if key is None:
        # Expired between current_user's check and here
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session ended, sign in again")
    return key


def optional_user(
    cst_session: str | None = Cookie(default=None),
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict | None:
    token = _extract_token(cst_session, authorization)
    if not token:
        return None

    try:
        claims = _validate_session_claim(token)
        row = db.execute(
            text("SELECT user_id, email FROM users WHERE user_id = :id"),
            {"id": claims["sub"]},
        ).mappings().first()
        if not row:
            return None
        return {"user_id": row["user_id"], "email": row["email"], "session_jti": claims["jti"]}
    except Exception:
        return None


def optional_private_key(user: dict | None = Depends(optional_user)) -> bytes | None:
    if not user:
        return None
    return keystore.get(user["session_jti"])

