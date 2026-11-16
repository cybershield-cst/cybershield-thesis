"""Email address verification (bug H-01).

Registration accepts any address, and share emails go out from CyberShield's own
domain saying "<sender email> sent you ...". Until the owner proves the address is
theirs, CyberShield sends no email that presents it (sharing/router.py checks
`email_verified`).

The token follows the share link's design: a random secret in a URL fragment
(/verify-email/#<token>), so it never reaches a server log, of which only a hash is
stored. It lives in Redis (security/keystore.py) with a TTL instead of the database,
like the session keys and MFA counters:

  token   "<user_id>.<secret>"; secret = token_urlsafe(32)
  stored  email_verify:<user_id> = sha256("<user_id>:<email>:<secret>"), for 24 h. One
          token per user: sending a new one replaces the old. Binding the email means a
          token can only ever verify the address it was sent to.
  verify  constant-time compare, then an atomic consume (single use). Opening the same
          link again succeeds again (idempotent) but can never verify anything else.
  limits  one email per 60 s and 5 per day per user, registration's included.
"""
import hashlib
import logging
import secrets
from datetime import timedelta
from uuid import UUID

from fastapi import HTTPException, status

from app.config import settings
from app.modules.sharing import email_templates
from app.security import keystore

log = logging.getLogger("cst.auth.verify")

EMAIL_VERIFY_TTL = timedelta(hours=24)
MAX_SECRET_LENGTH = 128
USED_PREFIX = "used:"


def _digest(user_id, email: str, secret: str) -> str:
    return hashlib.sha256(f"{user_id}:{email.lower()}:{secret}".encode()).hexdigest()


def verification_link(token: str) -> str:
    return f"{settings.frontend_origin}/verify-email/#{token}"


def new_token(user_id, email: str) -> str:
    """Issue a token for the user's current address, replacing any earlier one."""
    secret = secrets.token_urlsafe(32)
    keystore.put_email_token(user_id, _digest(user_id, email, secret), int(EMAIL_VERIFY_TTL.total_seconds()))
    return f"{user_id}.{secret}"


def parse_token(token: str) -> tuple[UUID, str] | None:
    """(user_id, secret) from a token, or None if it isn't one of ours."""
    uid, _, secret = token.partition(".")
    if not secret or len(secret) > MAX_SECRET_LENGTH:
        return None
    try:
        return UUID(uid), secret
    except ValueError:
        return None


def consume_token(user_id: UUID, email: str, secret: str) -> bool:
    """True if `secret` is the user's current token (now used up) or the one they
    already used; False if wrong, replaced or expired."""
    want = _digest(user_id, email, secret)
    stored = keystore.get_email_token(user_id) or ""
    if secrets.compare_digest(stored, USED_PREFIX + want):
        return True  # the same link opened again
    if not secrets.compare_digest(stored, want):
        return False
    # A concurrent request may have consumed it a moment ago: that one verified the account
    return keystore.mark_email_token_used(user_id, want) or keystore.get_email_token(user_id) == USED_PREFIX + want


def check_send_allowed(user_id) -> None:
    """429 if the user asked for another verification email too soon or too often."""
    allowed, retry_after = keystore.check_email_send_allowed(user_id)
    if not allowed:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many verification emails. Please wait before requesting another.",
            headers={"Retry-After": str(max(retry_after, 1))},
        )


def send_verification(user_id, email: str) -> bool:
    """Email a fresh verification link. False (not an error) if sending failed."""
    from app.modules.sharing import router as sharing  # looked up at call time: tests swap _send_email

    link = verification_link(new_token(user_id, email))
    hours = int(EMAIL_VERIFY_TTL.total_seconds() // 3600)
    return sharing._send_email(
        email,
        "Confirm your CyberShield email address",
        "Confirm that this is your email address to finish setting up your CyberShield account.\n\n"
        f"Confirm it here: {link}\n\n"
        f"The link expires in {hours} hours. Until you confirm, CyberShield won't email share links "
        "on your behalf.\n\nIf you didn't create a CyberShield account, ignore this email.",
        email_templates.render(email_templates.Email(
            preheader="Confirm your email address to finish setting up CyberShield",
            eyebrow="Verify your email",
            heading="Confirm your email address",
            paragraphs=["Confirm that this is your email address to finish setting up your CyberShield "
                        "account. Until you do, CyberShield won't email share links on your behalf."],
            button=("Verify email address", link),
            details=[("Link expires", f"in {hours} hours")],
            note="If you didn't create a CyberShield account, ignore this email.",
        ), settings.frontend_origin),
        dev_log=f"email verification link for {email}: {link}",
    )
