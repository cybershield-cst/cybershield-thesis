import uuid
from datetime import UTC, datetime, timedelta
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
        "display_name": None,
        "email_verified": False,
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


def test_current_user_sliding_renewal_renews_cookie_and_redis():
    from fastapi import Response
    uid = uuid.uuid4()
    # Issue a token expiring in 10 minutes (< SESSION_TTL / 2 which is 30 mins)
    token, jti = tokens.issue(uid, "session", timedelta(minutes=10))
    keystore.put(jti, b"private", 600, owner=str(uid))
    db = db_returning({"user_id": uid, "email": "renew@b.c"})
    response = Response()

    user = tokens.current_user(token, None, db, response=response)
    assert user["user_id"] == uid
    assert user["session_jti"] == jti

    # Verify cookie was renewed
    assert "set-cookie" in response.headers
    cookie_header = response.headers["set-cookie"]
    assert "cst_session=" in cookie_header
    assert "Max-Age=3600" in cookie_header

    import re
    m = re.search(r"cst_session=([^;]+)", cookie_header)
    assert m is not None
    new_token = m.group(1)
    new_claims = tokens.decode(new_token, "session")
    assert new_claims["jti"] == jti
    assert new_claims["sub"] == str(uid)
    now_ts = datetime.now(UTC).timestamp()
    assert new_claims["exp"] > now_ts + 3500


def test_current_user_sliding_renewal_not_expiring_does_not_set_cookie():
    from fastapi import Response
    uid = uuid.uuid4()
    # Issue a token expiring in 50 minutes (>= SESSION_TTL / 2 which is 30 mins)
    token, jti = tokens.issue(uid, "session", timedelta(minutes=50))
    keystore.put(jti, b"private", 3000, owner=str(uid))
    db = db_returning({"user_id": uid, "email": "fresh@b.c"})
    response = Response()

    user = tokens.current_user(token, None, db, response=response)
    assert user["user_id"] == uid
    assert "set-cookie" not in response.headers


def test_current_user_sets_renewed_cookie_on_active_request_state():
    from starlette.requests import Request
    uid = uuid.uuid4()
    token, jti = tokens.issue(uid, "session", timedelta(minutes=10))
    keystore.put(jti, b"private", 600, owner=str(uid))
    db = db_returning({"user_id": uid, "email": "renew@b.c"})

    scope = {"type": "http", "state": {}}
    req = Request(scope)
    reset_tok = tokens.active_request.set(req)
    try:
        user = tokens.current_user(token, None, db)
        assert user["user_id"] == uid
        assert hasattr(req.state, "renewed_session_cookie")
        cookie_params = req.state.renewed_session_cookie
        assert cookie_params["key"] == "cst_session"
        assert cookie_params["max_age"] == 3600
    finally:
        tokens.active_request.reset(reset_tok)




def test_current_user_reports_a_verified_email():
    uid = uuid.uuid4()
    token, jti = tokens.issue(uid, "session", timedelta(minutes=5))
    keystore.put(jti, b"private", 60)
    db = db_returning({"user_id": uid, "email": "a@b.c", "email_verified_at": datetime.now(UTC)})
    assert tokens.current_user(token, None, db)["email_verified"] is True
