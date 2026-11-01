"""JWT issuing/checking and the current-user dependency used by other modules."""
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

import jwt
from fastapi import Cookie, Depends, Header, HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.security import keystore

ALGORITHM = "HS256"
MFA_PENDING_TTL = timedelta(minutes=5)
SESSION_TTL = timedelta(hours=1)
SESSION_COOKIE = "cst_session"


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


def current_user(
    cst_session: str | None = Cookie(default=None),
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> dict:
    token = cst_session
    if not token and authorization and authorization.startswith("Bearer "):
        token = authorization.removeprefix("Bearer ")
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")

    claims = decode(token, "session")
    # A session lives exactly as long as its unwrapped key in RAM. After a restart,
    # logout or expiry the JWT alone is not enough, so there is no half-signed-in
    # state where files list but cannot be opened. This also makes logout and restarts
    # revoke sessions server-side, not just by deleting the cookie.
    if keystore.get(claims["jti"]) is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session ended, sign in again")

    # Sliding session renewal: if less than half the session remains, renew back to SESSION_TTL
    keystore.touch_if_expiring(
        claims["jti"],
        min_ttl=SESSION_TTL.total_seconds() / 2,
        renew_ttl=SESSION_TTL.total_seconds(),
        owner=claims["sub"],
    )
    row = db.execute(
        text("SELECT user_id, email, is_admin, suspended_by_admin FROM users WHERE user_id = :id"),
        {"id": claims["sub"]},
    ).mappings().first()

    if not row:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "User no longer exists")
    if row["suspended_by_admin"]:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account suspended by administrator")
    return {
        "user_id": row["user_id"],
        "email": row["email"],
        "is_admin": bool(row["is_admin"]),
        "session_jti": claims["jti"],
    }


def current_private_key(user: dict = Depends(current_user)) -> bytes:
    """The sender's unwrapped private key, held in RAM for this session only."""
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
    token = cst_session
    if not token and authorization and authorization.startswith("Bearer "):
        token = authorization.removeprefix("Bearer ")
    if not token:
        return None

    try:
        claims = decode(token, "session")
        if keystore.get(claims["jti"]) is None:
            return None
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

