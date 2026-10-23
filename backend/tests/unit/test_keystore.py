import pytest

from app.security import keystore


@pytest.fixture(autouse=True)
def clean():
    keystore.reset()
    yield
    keystore.reset()


# --- keystore -----------------------------------------------------------------

def test_keystore_put_get_pop():
    keystore.put("j1", b"key", 60)
    assert keystore.get("j1") == b"key"
    assert keystore.pop("j1") == b"key"
    assert keystore.get("j1") is None
    assert keystore.pop("j1") is None


def test_keystore_entries_expire():
    import time
    keystore.put("j1", b"key", 1)
    assert keystore._redis.ttl("session:j1") > 0
    assert keystore.get("j1") == b"key"
    time.sleep(1.2)
    assert keystore.get("j1") is None
    assert not keystore._redis.exists("session:j1")


def test_keystore_unknown_jti():
    assert keystore.get("nope") is None


def test_end_sessions_forgets_all_of_one_owner_except_kept():
    keystore.put("a1", b"k", 60, owner="alice")
    keystore.put("a2", b"k", 60, owner="alice")
    keystore.put("a3", b"k", 60, owner="alice")
    keystore.put("b1", b"k", 60, owner="bob")
    assert keystore.end_sessions("alice", keep="a3") == 2
    assert keystore.get("a1") is None and keystore.get("a2") is None
    assert keystore.get("a3") == b"k"
    assert keystore.get("b1") == b"k"


def test_end_sessions_matches_owner_as_string():
    import uuid
    uid = uuid.uuid4()
    keystore.put("j", b"k", 60, owner=str(uid))
    assert keystore.end_sessions(uid) == 1


def test_mfa_failure_budget_challenge_consumption_and_lockout():
    uid = "user-123"
    jti = "jti-1"
    keystore.put(jti, b"pending-key", 300, owner=uid)

    # Attempt 1 & 2: under limit, no lockout, challenge remains
    acct, challenge, locked = keystore.record_mfa_failure(uid, jti)
    assert (acct, challenge, locked) == (1, 1, False)
    assert keystore.get(jti) == b"pending-key"

    acct, challenge, locked = keystore.record_mfa_failure(uid, jti)
    assert (acct, challenge, locked) == (2, 2, False)
    assert keystore.get(jti) == b"pending-key"

    # Attempt 3: challenge threshold reached -> challenge key consumed/popped and backoff active
    acct, challenge, locked = keystore.record_mfa_failure(uid, jti)
    assert (acct, challenge, locked) == (3, 3, True)
    assert keystore.get(jti) is None  # challenge consumed!
    is_locked, remaining = keystore.is_mfa_locked(uid)
    assert is_locked and remaining > 0

    # Reset failure budget on success
    keystore.clear_mfa_failures(uid, jti)
    is_locked, remaining = keystore.is_mfa_locked(uid)
    assert not is_locked and remaining == 0


