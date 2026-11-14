"""Cloudflare Turnstile bot verification service."""

from __future__ import annotations

import functools
import hmac
import http.client
import json
import logging
from typing import Any
from urllib import parse, request
from urllib.parse import urlparse

from fastapi import HTTPException, Request, status

from app.config import settings

log = logging.getLogger("cst.security.turnstile")

# Cloudflare's documented maximum token length
MAX_TOKEN_LENGTH = 2048

_GATEWAY_ERROR = "Could not verify bot challenge. Please try again."
_CHALLENGE_FAILED = "Bot verification challenge failed."


def _is_public_deployment() -> bool:
    """A site served over HTTPS (prod, staged) must never skip or loosen verification.

    Local dev and the test suite run on plain-HTTP origins.
    """
    return settings.frontend_origin.lower().startswith("https://")


def _header(request_obj: Request | None, name: str) -> str:
    """A request header's stripped value, or "" when absent (or there's no request)."""
    headers = request_obj.headers if request_obj is not None else {}
    return (headers.get(name) or "").strip()


def _handle_missing_secret() -> None:
    """Fail closed on a public deployment, fail open (with a warning) in local dev."""
    if _is_public_deployment():
        log.error("TURNSTILE_SECRET_KEY is not set on an HTTPS deployment; refusing requests")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Bot verification is not configured.")
    _warn_verification_skipped()


@functools.cache
def _warn_verification_skipped() -> None:
    """Logged once per process, not on every request."""
    log.warning("TURNSTILE_SECRET_KEY is not set; skipping bot verification (local dev only)")


def _dast_bypass_matches(request_obj: Request | None) -> bool:
    """CI security scans skip Turnstile with a dedicated header, never via the token field."""
    expected = settings.dast_bypass_token  # blank values are None (config.Settings)
    provided = _header(request_obj, "x-dast-bypass")
    if expected is None or not provided:
        return False
    matched = hmac.compare_digest(provided.encode("utf-8"), expected.get_secret_value().encode("utf-8"))
    if matched:
        log.warning("Turnstile skipped via DAST bypass header")
    return matched


def _resolve_token(token: str | None, request_obj: Request | None) -> str:
    """The token from the body, else the cf-turnstile-response header; 400 if missing or oversized."""
    token = (token or "").strip() or _header(request_obj, "cf-turnstile-response")
    if not 0 < len(token) <= MAX_TOKEN_LENGTH:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Missing or invalid bot verification token (Turnstile).")
    return token


def _siteverify(secret: str, token: str, client_ip: str | None) -> dict[str, Any]:
    """POST the token to Cloudflare. Any transport or parsing failure becomes a 502."""
    form_data = {"secret": secret, "response": token}
    if client_ip:
        form_data["remoteip"] = client_ip
    req = request.Request(
        settings.turnstile_verify_url,
        data=parse.urlencode(form_data).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        # The URL is validated as HTTPS in config.Settings
        with request.urlopen(req, timeout=5) as resp:  # nosec B310
            body = json.loads(resp.read().decode("utf-8"))
    # OSError covers URLError, timeouts and resets; ValueError covers bad JSON and UTF-8
    except (OSError, http.client.HTTPException, ValueError) as exc:
        log.error("Turnstile verification endpoint error: %s", exc)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, _GATEWAY_ERROR) from exc
    if not isinstance(body, dict):
        log.error("Turnstile verification endpoint returned a non-object body")
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, _GATEWAY_ERROR)
    return body


def _check_claims(body: dict[str, Any], expected_action: str | None) -> None:
    """On a public deployment the token must come from our own site and the right form.

    Skipped in local dev: Cloudflare's dummy test keys report hostname "example.com" and no action.
    """
    expected = {"hostname": urlparse(settings.frontend_origin).hostname, "action": expected_action}
    wrong = [claim for claim, value in expected.items() if value and body.get(claim) != value]
    if wrong and _is_public_deployment():
        log.warning("Turnstile claim mismatch on %s: got %r", wrong, {c: body.get(c) for c in wrong})
        raise HTTPException(status.HTTP_403_FORBIDDEN, _CHALLENGE_FAILED)


def verify_turnstile(
    token: str | None = None,
    client_ip: str | None = None,
    request_obj: Request | None = None,
    expected_action: str | None = None,
) -> bool:
    """Verify a Cloudflare Turnstile token against Cloudflare's /siteverify API.

    Without a secret key, verification is skipped in local dev (plain-HTTP origin)
    and refused with 503 on an HTTPS deployment. Raises 400 for a missing or
    oversized token, 403 for a rejected challenge, wrong hostname or wrong action,
    and 502 when Cloudflare can't be reached or answers garbage.
    """
    secret = settings.turnstile_secret_key  # blank values are None (config.Settings)
    if secret is None:
        _handle_missing_secret()
        return True
    if _dast_bypass_matches(request_obj):
        return True

    body = _siteverify(secret.get_secret_value(), _resolve_token(token, request_obj), client_ip)
    if not body.get("success", False):
        log.warning("Turnstile challenge verification failed: %s", body.get("error-codes", []))
        raise HTTPException(status.HTTP_403_FORBIDDEN, _CHALLENGE_FAILED)
    _check_claims(body, expected_action)
    return True
