"""Email verification tokens and send limits (bug H-01), against the real Redis keystore."""
import time
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from app.modules.auth import email_verification as ev
from app.modules.sharing import router as sharing
from app.security import keystore


@pytest.fixture(autouse=True)
def clean():
    keystore.reset()
    yield
    keystore.reset()


def issue(email="ana@studio.com"):
    uid = uuid.uuid4()
    token = ev.new_token(uid, email)
    parsed = ev.parse_token(token)
    assert parsed is not None and parsed[0] == uid
    return uid, parsed[1], token


# --- token lifecycle ---------------------------------------------------------------------

def test_a_token_verifies_once_and_replaying_it_is_idempotent():
    uid, secret, _ = issue()
    assert keystore.get_email_token(uid) and not keystore.get_email_token(uid).startswith("used:")
    assert ev.consume_token(uid, "ana@studio.com", secret) is True
    assert keystore.get_email_token(uid).startswith("used:")  # consumed: single use
    assert ev.consume_token(uid, "ana@studio.com", secret) is True  # same link again: still fine


def test_only_the_hash_is_stored():
    uid, secret, token = issue()
    stored = keystore.get_email_token(uid)
    assert secret not in stored and token not in stored and len(stored) == 64


def test_wrong_secret_other_user_or_other_email_fail():
    uid, secret, _ = issue()
    assert ev.consume_token(uid, "ana@studio.com", secret + "x") is False
    assert ev.consume_token(uuid.uuid4(), "ana@studio.com", secret) is False
    assert ev.consume_token(uid, "mallory@evil.com", secret) is False  # bound to the address
    assert ev.consume_token(uid, "ANA@studio.com", secret) is True  # case-insensitive address


def test_a_new_token_replaces_the_old_one():
    uid, old, _ = issue()
    new = ev.parse_token(ev.new_token(uid, "ana@studio.com"))[1]
    assert ev.consume_token(uid, "ana@studio.com", old) is False
    assert ev.consume_token(uid, "ana@studio.com", new) is True


def test_a_used_token_cannot_verify_after_a_replacement():
    uid, secret, _ = issue()
    assert ev.consume_token(uid, "ana@studio.com", secret)
    ev.new_token(uid, "ana@studio.com")
    assert ev.consume_token(uid, "ana@studio.com", secret) is False


def test_tokens_expire():
    uid = uuid.uuid4()
    keystore.put_email_token(uid, ev._digest(uid, "ana@studio.com", "s3cret"), 1)
    time.sleep(1.2)
    assert ev.consume_token(uid, "ana@studio.com", "s3cret") is False


@pytest.mark.parametrize("bad", ["", "no-dot", "not-a-uuid.secret", f"{uuid.uuid4()}.", f"{uuid.uuid4()}." + "a" * 200])
def test_malformed_tokens_are_rejected(bad):
    assert ev.parse_token(bad) is None


# --- send limits ---------------------------------------------------------------------------

def test_resend_has_a_cooldown():
    uid = uuid.uuid4()
    ev.check_send_allowed(uid)
    with pytest.raises(HTTPException) as e:
        ev.check_send_allowed(uid)
    assert e.value.status_code == 429 and 0 < int(e.value.headers["Retry-After"]) <= 60


def test_resend_has_a_daily_cap():
    uid = uuid.uuid4()
    for _ in range(keystore.EMAIL_VERIFY_DAILY_SENDS):
        keystore._redis.delete(f"email_verify_cooldown:{uid}")
        ev.check_send_allowed(uid)
    keystore._redis.delete(f"email_verify_cooldown:{uid}")
    with pytest.raises(HTTPException) as e:
        ev.check_send_allowed(uid)
    assert e.value.status_code == 429 and int(e.value.headers["Retry-After"]) > 60


def test_send_verification_emails_a_fragment_link_that_works(monkeypatch):
    sent = []
    monkeypatch.setattr(sharing, "_send_email", lambda *a, **k: sent.append(a) or True)
    uid = uuid.uuid4()
    assert ev.send_verification(uid, "ana@studio.com") is True
    (to, subject, text_body, html_body), = sent
    assert to == "ana@studio.com" and "Confirm" in subject
    token = text_body.split("/verify-email/#", 1)[1].split()[0]
    assert token in html_body
    parsed = ev.parse_token(token)
    assert parsed[0] == uid and ev.consume_token(uid, "ana@studio.com", parsed[1])


# --- sharing enforcement -------------------------------------------------------------------

def _share_body(email_link: bool):
    return sharing.ShareCreate(package_id=uuid.uuid4(), recipient_email="client@mail.com",
                               expires_at=datetime.now(UTC) + timedelta(days=7), email_link=email_link)


def test_an_unverified_sender_cannot_have_a_share_emailed():
    db = MagicMock()
    user = {"user_id": uuid.uuid4(), "email": "ceo@victim.com", "email_verified": False}
    with pytest.raises(HTTPException) as e:
        sharing.create_share(_share_body(True), (user, b"key"), db)
    assert e.value.status_code == 403 and e.value.detail == sharing.VERIFY_TO_EMAIL
    db.execute.assert_not_called()  # refused before anything is created


def test_a_verified_sender_passes_the_check():
    sharing._require_verified_sender({"email_verified": True})
