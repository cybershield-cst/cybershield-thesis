"""Cloudflare Turnstile bot verification service."""

from __future__ import annotations

import hmac
import json
import logging
from urllib import error, parse, request

from fastapi import HTTPException, Request, status

from app.config import settings

log = logging.getLogger("cst.security.turnstile")


def verify_turnstile(
    token: str | None = None,
    client_ip: str | None = None,
    request_obj: Request | None = None,
) -> bool:
    """Verifies a Cloudflare Turnstile token against Cloudflare's /siteverify API.

    If turnstile_secret_key is unset or empty, verification passes automatically
    to allow local testing and automated unit tests to function without external dependencies.
    """
    secret = settings.turnstile_secret_key
    if not secret or not secret.get_secret_value():
        return True

    # Check header if token was not explicitly supplied
    if not token and request_obj is not None:
        token = (
            request_obj.headers.get("cf-turnstile-response")
            or request_obj.headers.get("x-turnstile-token")
        )

    # Optional internal bypass for automated security scanning (DAST) in CI/CD
    dast_bypass = settings.dast_bypass_token
    if dast_bypass and dast_bypass.get_secret_value():
        expected = dast_bypass.get_secret_value().strip()
        provided = token or (
            request_obj.headers.get("x-dast-bypass") if request_obj else None
        )
        if provided and hmac.compare_digest(
            provided.strip().encode("utf-8"), expected.encode("utf-8")
        ):
            return True

    if not token or not token.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing bot verification token (Turnstile).",
        )

    form_data = {
        "secret": secret.get_secret_value(),
        "response": token.strip(),
    }
    if client_ip:
        form_data["remoteip"] = client_ip

    if not settings.turnstile_verify_url.lower().startswith("https://"):
        raise ValueError("Turnstile verify URL must use HTTPS")

    data = parse.urlencode(form_data).encode("utf-8")
    req = request.Request(
        settings.turnstile_verify_url,
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )

    try:
        with request.urlopen(req, timeout=5) as resp:  # nosec B310
            body = json.loads(resp.read().decode("utf-8"))
    except (error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        log.error("Turnstile verification endpoint error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not verify bot challenge. Please try again.",
        ) from exc

    if not body.get("success", False):
        err_codes = body.get("error-codes", [])
        log.warning("Turnstile challenge verification failed: %s", err_codes)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bot verification challenge failed.",
        )

    return True
