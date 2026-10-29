import uuid
from datetime import timedelta
from unittest.mock import MagicMock

import jwt
import pytest
from fastapi import HTTPException

from app.modules.auth import tokens
from app.security import keystore


@pytest.fixture(autouse=True)
def clean_keystore():
    keystore.reset()
    yield
    keystore.reset()


def db_returning(row):
    if isinstance(row, dict):
        full_row = {"is_admin": False, "suspended_by_admin": False, **row}
    else:
        full_row = row
    db = MagicMock()
    db.execute.return_value.mappings.return_value.first.return_value = full_row
    return db


def test_issue_and_decode():
    uid = uuid.uuid4()
    token, jti = tokens.issue(uid, "session", timedelta(minutes=5))
    claims = tokens.decode(token, "session")
    assert claims["sub"] == str(uid)
    assert claims["jti"] == jti
    assert claims["typ"] == "session"


def test_each_token_gets_its_own_jti():
    uid = uuid.uuid4()
    assert tokens.issue(uid, "session", timedelta(minutes=1))[1] != tokens.issue(uid, "session", timedelta(minutes=1))[1]


def test_decode_rejects_the_wrong_token_type():
    token, _ = tokens.issue(uuid.uuid4(), "mfa_pending", timedelta(minutes=5))
    with pytest.raises(HTTPException) as e:
        tokens.decode(token, "session")
    assert e.value.status_code == 401 and e.value.detail == "Wrong token type"


def test_decode_rejects_expired_tokens():
    token, _ = tokens.issue(uuid.uuid4(), "session", timedelta(seconds=-1))
    with pytest.raises(HTTPException) as e:
        tokens.decode(token, "session")
    assert e.value.detail == "Invalid or expired token"


def test_decode_rejects_a_forged_signature():
    forged = jwt.encode({"sub": "x", "typ": "session", "jti": "j"}, "another-secret-that-is-long-enough-32b", algorithm="HS256")
    with pytest.raises(HTTPException):
        tokens.decode(forged, "session")


def test_decode_rejects_the_none_algorithm():
    unsigned = jwt.encode({"sub": "x", "typ": "session", "jti": "j"}, None, algorithm="none")
    with pytest.raises(HTTPException):
        tokens.decode(unsigned, "session")


def test_current_user_needs_a_token():
    with pytest.raises(HTTPException) as e:
        tokens.current_user(None, None, db_returning(None))
    assert e.value.detail == "Not authenticated"


def test_current_user_from_cookie_needs_the_key_in_ram():
    uid = uuid.uuid4()
    token, jti = tokens.issue(uid, "session", timedelta(minutes=5))
    db = db_returning({"user_id": uid, "email": "a@b.c"})
    with pytest.raises(HTTPException) as e:
        tokens.current_user(token, None, db)
    assert e.value.detail == "Session ended, sign in again"

    keystore.put(jti, b"private", 60)
    assert tokens.current_user(token, None, db) == {
        "user_id": uid,
        "email": "a@b.c",
        "is_admin": False,
        "session_jti": jti,
    }


def test_current_user_accepts_a_bearer_header():
    uid = uuid.uuid4()
    token, jti = tokens.issue(uid, "session", timedelta(minutes=5))
    keystore.put(jti, b"private", 60)
    user = tokens.current_user(None, f"Bearer {token}", db_returning({"user_id": uid, "email": "a@b.c"}))
    assert user["user_id"] == uid


def test_current_user_ignores_non_bearer_headers():
    with pytest.raises(HTTPException) as e:
        tokens.current_user(None, "Basic abc", db_returning(None))
    assert e.value.detail == "Not authenticated"


def test_current_user_for_a_deleted_account():
    token, jti = tokens.issue(uuid.uuid4(), "session", timedelta(minutes=5))
    keystore.put(jti, b"private", 60)
    with pytest.raises(HTTPException) as e:
        tokens.current_user(token, None, db_returning(None))
    assert e.value.detail == "User no longer exists"


def test_current_private_key():
    keystore.put("j", b"private", 60)
    assert tokens.current_private_key({"session_jti": "j"}) == b"private"
    with pytest.raises(HTTPException):
        tokens.current_private_key({"session_jti": "gone"})


def test_current_user_for_an_admin():
    uid = uuid.uuid4()
    token, jti = tokens.issue(uid, "session", timedelta(minutes=5))
    keystore.put(jti, b"private", 60)
    db = db_returning({"user_id": uid, "email": "admin@b.c", "is_admin": True})
    user = tokens.current_user(token, None, db)
    assert user["is_admin"] is True


def test_current_user_for_a_suspended_account():
    uid = uuid.uuid4()
    token, jti = tokens.issue(uid, "session", timedelta(minutes=5))
    keystore.put(jti, b"private", 60)
    db = db_returning({"user_id": uid, "email": "suspended@b.c", "suspended_by_admin": True})
    with pytest.raises(HTTPException) as e:
        tokens.current_user(token, None, db)
    assert e.value.detail == "Account suspended by administrator"
    assert e.value.status_code == 401


def test_require_admin():
    from app.modules.admin.dependencies import require_admin
    with pytest.raises(HTTPException) as e:
        require_admin({"user_id": "u-1", "is_admin": False})
    assert e.value.status_code == 403
    assert e.value.detail == "Admin privileges required to access this resource"

    admin_user = {"user_id": "u-admin", "is_admin": True}
    assert require_admin(admin_user) == admin_user


def test_issue_with_preserved_jti():
    uid = uuid.uuid4()
    custom_jti = "preserved-session-jti"
    token, jti = tokens.issue(uid, "session", timedelta(minutes=10), jti=custom_jti)
    assert jti == custom_jti
    claims = tokens.decode(token, "session")
    assert claims["jti"] == custom_jti
    assert claims["sub"] == str(uid)

