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
    # Poll up to a generous deadline rather than sleep a fixed 200 ms past the TTL,
    # which flaked on a busy runner (bugs.md #28)
    deadline = time.monotonic() + 5
    while keystore._redis.exists("session:j1") and time.monotonic() < deadline:
        time.sleep(0.1)
    assert keystore.get("j1") is None
    assert not keystore._redis.exists("session:j1")


def test_keystore_unknown_jti():
    assert keystore.get("nope") is None


def test_keystore_is_healthy():
    assert keystore.is_healthy() is True


def test_keystore_touch_extends_ttl():
    keystore.put("j_touch", b"key", 30, owner="touch_user")
    assert keystore.touch("j_touch", 120, owner="touch_user") is True
    ttl = keystore._redis.ttl("session:j_touch")
    assert ttl > 30
    assert keystore.get("j_touch") == b"key"


def test_keystore_touch_returns_false_for_missing():
    assert keystore.touch("nonexistent_jti", 60) is False


def test_keystore_touch_if_expiring():
    keystore.put("j_expiring", b"key", 300, owner="exp_user")
    # If current_ttl (300) is >= min_ttl (100), it should NOT touch/extend
    assert keystore.touch_if_expiring("j_expiring", min_ttl=100, renew_ttl=600, owner="exp_user") is True
    assert keystore._redis.ttl("session:j_expiring") <= 300

    # If current_ttl (300) is < min_ttl (500), it SHOULD touch/extend to renew_ttl (600)
    assert keystore.touch_if_expiring("j_expiring", min_ttl=500, renew_ttl=600, owner="exp_user") is True
    assert keystore._redis.ttl("session:j_expiring") > 300



def test_short_lived_put_never_shortens_the_user_sessions_ttl():
    # A live 1 h session, then an abandoned MFA login parks a 300 s pending key
    keystore.put("live", b"k", 3600, owner="carol")
    keystore.put("mfa_pending", b"k", 300, owner="carol")
    assert keystore._redis.ttl("user_sessions:carol") > 300
    # Simulate the pending key's lifetime passing: the set must still list the live session
    keystore._redis.delete("session:mfa_pending")
    assert keystore.end_sessions("carol") == 1
    assert keystore.get("live") is None


def test_end_sessions_also_revokes_a_pending_mfa_key():
    keystore.put("live", b"k", 3600, owner="dave")
    keystore.put("mfa_pending", b"k", 300, owner="dave")
    assert keystore.end_sessions("dave") == 2
    assert keystore.get("mfa_pending") is None


def test_touch_never_shortens_the_set_and_restores_a_missing_set():
    keystore.put("s1", b"k", 3600, owner="erin")
    keystore.put("s2", b"k", 600, owner="erin")
    assert keystore.touch("s2", 600, owner="erin") is True
    assert keystore._redis.ttl("user_sessions:erin") > 600
    # A missing tracking set is rebuilt by the next touch of a live session
    keystore._redis.delete("user_sessions:erin")
    assert keystore.touch("s1", 3600, owner="erin") is True
    assert keystore._redis.ttl("user_sessions:erin") > 0
    assert keystore.end_sessions("erin") == 1
    assert keystore.get("s1") is None


def test_end_sessions_forgets_all_of_one_owner_except_kept():
    keystore.put("a1", b"k", 60, owner="alice")
    keystore.put("a2", b"k", 60, owner="alice")
    keystore.put("a3", b"k", 60, owner="alice")
    keystore.put("b1", b"k", 60, owner="bob")
    assert keystore.end_sessions("alice", keep="a3") == 2
    assert keystore.get("a1") is None and keystore.get("a2") is None
    assert keystore.get("a3") == b"k"
    assert keystore.get("b1") == b"k"
    # A subsequent end_sessions(owner) should successfully revoke the preserved session
    assert keystore.end_sessions("alice") == 1
    assert keystore.get("a3") is None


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


def test_mfa_guard_serializes_and_releases():
    uid = "user-guard-test"
    with keystore.mfa_guard(uid):
        # Nested or concurrent attempt for same user cannot acquire guard
        assert keystore.acquire_mfa_guard(uid) is None
        with pytest.raises(pytest.importorskip("fastapi").HTTPException) as exc:
            with keystore.mfa_guard(uid):
                pass
        assert exc.value.status_code == 429
        assert exc.value.headers.get("Retry-After") == "1"

    # Once released, new attempts can acquire the guard again
    assert keystore.acquire_mfa_guard(uid) is not None


def test_mfa_guard_release_only_with_matching_token():
    uid = "user-guard-token"
    token = keystore.acquire_mfa_guard(uid)
    assert token is not None

    # Releasing with wrong token does not delete the guard
    keystore.release_mfa_guard(uid, "wrong-token")
    assert keystore.acquire_mfa_guard(uid) is None

    # Releasing with correct token removes it
    keystore.release_mfa_guard(uid, token)
    assert keystore.acquire_mfa_guard(uid) is not None


def test_monotonic_lock_cannot_be_shortened():
    uid = "user-monotonic"
    # Set longer lock (e.g. 900s)
    keystore._redis.eval(keystore._SET_MONOTONIC_LOCK_LUA, 1, f"mfa_lock:{uid}", "900")
    initial_ttl = keystore._redis.ttl(f"mfa_lock:{uid}")
    assert initial_ttl > 800

    # Attempt to set shorter backoff (e.g. 5s)
    keystore._redis.eval(keystore._SET_MONOTONIC_LOCK_LUA, 1, f"mfa_lock:{uid}", "5")
    ttl_after_shorter = keystore._redis.ttl(f"mfa_lock:{uid}")

    # Monotonic update must preserve longer TTL, not shorten to 5s
    assert ttl_after_shorter > 800


# --- share otp security tests ------------------------------------------------

def test_share_guard_serializes_and_releases():
    sid = "share-guard-test"
    with keystore.share_guard(sid):
        assert keystore.acquire_share_guard(sid) is None
        with pytest.raises(pytest.importorskip("fastapi").HTTPException) as exc:
            with keystore.share_guard(sid):
                pass
        assert exc.value.status_code == 429
        assert exc.value.headers.get("Retry-After") == "1"

    # Once released, new verification attempt can acquire the guard
    assert keystore.acquire_share_guard(sid) is not None


def test_share_failure_budget_and_lockout():
    sid = "share-lockout-test"

    # Failures accumulate up to limit
    for i in range(1, keystore.SHARE_MAX_CUMULATIVE_ATTEMPTS):
        fails, is_locked = keystore.record_share_failure(sid)
        assert fails == i
        assert not is_locked

    # Threshold reached -> locked out
    fails, is_locked = keystore.record_share_failure(sid)
    assert fails == keystore.SHARE_MAX_CUMULATIVE_ATTEMPTS
    assert is_locked

    locked, remaining = keystore.is_share_locked(sid)
    assert locked and remaining > 0

    # Successful verification clears failures and lock
    keystore.clear_share_failures(sid)
    locked, remaining = keystore.is_share_locked(sid)
    assert not locked and remaining == 0


def test_share_resend_cooldown_and_allowance():
    sid = "share-resend-test"

    # First request: allowed
    limited, retry, reason = keystore.check_share_resend_cooldown(sid, is_exhausted=False)
    assert not limited and retry == 0 and reason is None

    # Immediate second request while active: cooldown triggered with reason="cooldown"
    limited, retry, reason = keystore.check_share_resend_cooldown(sid, is_exhausted=False)
    assert limited and retry > 0 and reason == "cooldown"

    # Exhausted code bypasses cooldown (request 2 admitted)
    limited, retry, reason = keystore.check_share_resend_cooldown(sid, is_exhausted=True)
    assert not limited and retry == 0 and reason is None

    # Admitting requests 3, 4, 5
    for _ in range(3):
        limited, retry, reason = keystore.check_share_resend_cooldown(sid, is_exhausted=True)
        assert not limited and retry == 0 and reason is None

    # 6th request hits cap limit with reason="cap"
    limited, retry, reason = keystore.check_share_resend_cooldown(sid, is_exhausted=True)
    assert limited and retry > 0 and reason == "cap"

    # Verify missing-TTL repair
    sid_ttl = "share-resend-ttl-repair"
    keystore._redis.set(f"share_resends:{sid_ttl}", "1")
    assert keystore._redis.ttl(f"share_resends:{sid_ttl}") == -1
    limited, retry, reason = keystore.check_share_resend_cooldown(sid_ttl, is_exhausted=True)
    assert keystore._redis.ttl(f"share_resends:{sid_ttl}") > 0





