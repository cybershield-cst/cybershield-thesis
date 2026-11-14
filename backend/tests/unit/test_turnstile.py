import http.client
import io
import json
from unittest.mock import MagicMock
from urllib import error

import pytest
from fastapi import HTTPException
from pydantic import SecretStr, ValidationError

from app.config import Settings, settings
from app.security import turnstile
from app.security.turnstile import MAX_TOKEN_LENGTH, verify_turnstile

PUBLIC_ORIGIN = "https://web.example.org"


@pytest.fixture
def configured(monkeypatch):
    """A secret key on a public (HTTPS) deployment, no DAST bypass."""
    monkeypatch.setattr(settings, "turnstile_secret_key", SecretStr("secret"))
    monkeypatch.setattr(settings, "frontend_origin", PUBLIC_ORIGIN)
    monkeypatch.setattr(settings, "dast_bypass_token", None)


def cloudflare_says(monkeypatch, payload: bytes | Exception):
    """Make urlopen return payload (raw bytes) or raise it."""
    calls = []

    def fake_urlopen(req, timeout):
        calls.append(req)
        if isinstance(payload, Exception):
            raise payload
        return io.BytesIO(payload)

    monkeypatch.setattr(turnstile.request, "urlopen", fake_urlopen)
    return calls


def ok_body(**extra) -> bytes:
    return json.dumps({"success": True, "hostname": "web.example.org", **extra}).encode()


def request_with(headers: dict) -> MagicMock:
    req = MagicMock()
    req.headers = headers
    return req


def status_of(**kwargs) -> int:
    with pytest.raises(HTTPException) as exc:
        verify_turnstile(**kwargs)
    return exc.value.status_code


# --- Missing secret ---------------------------------------------------------------------


def test_missing_secret_passes_in_local_dev(monkeypatch):
    monkeypatch.setattr(settings, "turnstile_secret_key", None)
    monkeypatch.setattr(settings, "frontend_origin", "http://localhost:3000")
    assert verify_turnstile(None) is True


def test_missing_secret_fails_closed_on_https(monkeypatch):
    monkeypatch.setattr(settings, "turnstile_secret_key", None)
    monkeypatch.setattr(settings, "frontend_origin", PUBLIC_ORIGIN)
    assert status_of(token="t") == 503


# --- Token checks -----------------------------------------------------------------------


def test_missing_token_is_400(configured):
    assert status_of(token="  ") == 400


def test_oversized_token_is_400_without_calling_cloudflare(configured, monkeypatch):
    calls = cloudflare_says(monkeypatch, ok_body())
    assert status_of(token="x" * (MAX_TOKEN_LENGTH + 1)) == 400
    assert calls == []


def test_token_read_from_header(configured, monkeypatch):
    calls = cloudflare_says(monkeypatch, ok_body())
    assert verify_turnstile(request_obj=request_with({"cf-turnstile-response": "hdr"})) is True
    assert b"response=hdr" in calls[0].data


# --- Cloudflare answers -----------------------------------------------------------------


def test_success_with_matching_hostname_and_action(configured, monkeypatch):
    cloudflare_says(monkeypatch, ok_body(action="login"))
    assert verify_turnstile("t", expected_action="login") is True


def test_rejected_challenge_is_403(configured, monkeypatch):
    cloudflare_says(monkeypatch, b'{"success": false, "error-codes": ["timeout-or-duplicate"]}')
    assert status_of(token="t") == 403


def test_wrong_hostname_is_403(configured, monkeypatch):
    cloudflare_says(monkeypatch, json.dumps({"success": True, "hostname": "evil.example"}).encode())
    assert status_of(token="t") == 403


def test_wrong_action_is_403(configured, monkeypatch):
    cloudflare_says(monkeypatch, ok_body(action="register"))
    assert status_of(token="t", expected_action="login") == 403


def test_missing_action_is_accepted(configured, monkeypatch):
    # Pages loaded before actions were sent (open tabs, cached bundles) have none
    cloudflare_says(monkeypatch, ok_body(action=""))
    assert verify_turnstile("t", expected_action="login") is True


def test_claims_checked_with_real_keys_on_plain_http(configured, monkeypatch):
    monkeypatch.setattr(settings, "frontend_origin", "http://web.example.org")
    cloudflare_says(monkeypatch, json.dumps({"success": True, "hostname": "evil.example"}).encode())
    assert status_of(token="t") == 403


def test_claims_not_checked_with_cloudflare_test_keys_on_local_https(configured, monkeypatch):
    # The dummy keys answer with hostname "example.com" and no action
    monkeypatch.setattr(settings, "frontend_origin", "https://localhost:8080")
    monkeypatch.setattr(settings, "turnstile_secret_key", SecretStr("1x0000000000000000000000000000000AA"))
    cloudflare_says(monkeypatch, b'{"success": true, "hostname": "example.com"}')
    assert verify_turnstile("t", expected_action="login") is True


def test_test_key_on_public_deployment_fails_closed(configured, monkeypatch):
    # A test key makes siteverify accept every token, so it's treated as no key at all
    monkeypatch.setattr(settings, "turnstile_secret_key", SecretStr("1x0000000000000000000000000000000AA"))
    calls = cloudflare_says(monkeypatch, ok_body())
    assert status_of(token="t") == 503
    assert calls == []


def test_no_expected_action_accepts_any_action(configured, monkeypatch):
    cloudflare_says(monkeypatch, ok_body(action="login"))
    assert verify_turnstile("t") is True


def test_missing_action_rejected_when_required(configured, monkeypatch):
    monkeypatch.setattr(settings, "turnstile_require_action", True)
    cloudflare_says(monkeypatch, ok_body(action=""))
    assert status_of(token="t", expected_action="login") == 403


@pytest.mark.parametrize(
    "failure",
    [
        error.URLError("down"),
        TimeoutError(),
        ConnectionResetError(),
        http.client.RemoteDisconnected("closed"),
        http.client.IncompleteRead(b"par"),
    ],
)
def test_transport_errors_are_502(configured, monkeypatch, failure):
    cloudflare_says(monkeypatch, failure)
    assert status_of(token="t") == 502


@pytest.mark.parametrize("payload", [b"not json", b"\xff\xfe", b"[1, 2]", b'"ok"'])
def test_malformed_bodies_are_502(configured, monkeypatch, payload):
    cloudflare_says(monkeypatch, payload)
    assert status_of(token="t") == 502


# --- DAST bypass ------------------------------------------------------------------------


def test_dast_bypass_header_skips_cloudflare(configured, monkeypatch):
    monkeypatch.setattr(settings, "dast_bypass_token", SecretStr("scan-key"))
    calls = cloudflare_says(monkeypatch, ok_body())
    assert verify_turnstile(request_obj=request_with({"x-dast-bypass": "scan-key"})) is True
    assert calls == []


def test_dast_bypass_not_accepted_as_turnstile_token(configured, monkeypatch):
    monkeypatch.setattr(settings, "dast_bypass_token", SecretStr("scan-key"))
    cloudflare_says(monkeypatch, b'{"success": false}')
    req = request_with({"cf-turnstile-response": "scan-key"})
    assert status_of(token="scan-key", request_obj=req) == 403


def test_wrong_dast_bypass_falls_through_to_cloudflare(configured, monkeypatch):
    monkeypatch.setattr(settings, "dast_bypass_token", SecretStr("scan-key"))
    cloudflare_says(monkeypatch, b'{"success": false}')
    req = request_with({"x-dast-bypass": "guess", "cf-turnstile-response": "t"})
    assert status_of(request_obj=req) == 403


# --- Config -----------------------------------------------------------------------------


def test_blank_secrets_are_treated_as_unset():
    # docker compose turns a missing ${TURNSTILE_SECRET_KEY} into ""
    s = Settings(turnstile_secret_key="  ", dast_bypass_token="")
    assert s.turnstile_secret_key is None
    assert s.dast_bypass_token is None
    assert Settings(turnstile_secret_key=" key ").turnstile_secret_key.get_secret_value() == "key"


def test_public_deployment_is_case_insensitive_and_shared_with_cookies(monkeypatch):
    monkeypatch.setattr(settings, "frontend_origin", "HTTPS://web.example.org")
    assert settings.is_public_deployment is True
    assert settings.cookie_secure is True


@pytest.mark.parametrize("origin", ["http://web.example.org", "https://localhost:8080", "https://127.0.0.1"])
def test_local_or_plain_http_origins_are_not_public(monkeypatch, origin):
    monkeypatch.setattr(settings, "frontend_origin", origin)
    assert settings.is_public_deployment is False


def test_non_https_verify_url_rejected_at_startup():
    with pytest.raises(ValidationError):
        Settings(turnstile_verify_url="http://challenges.cloudflare.com/siteverify")
