"""Scalable keystore: unwrapped private keys are encrypted with KEYSTORE_KEK
using AES-256-GCM and stored in Redis with native TTL.
"""
import secrets
from contextlib import contextmanager

import redis
from fastapi import HTTPException, status

from app.config import settings
from app.security.kdf import decrypt, encrypt

# Load the 32-byte AES key
KEYSTORE_KEK = bytes.fromhex(settings.keystore_kek.get_secret_value())

# Connect to Redis
_redis = redis.from_url(settings.redis_url) if settings.redis_url else None

# Add a jti to the owner's session-tracking set and only ever RAISE the set's TTL.
# A short-lived key (e.g. a 300 s MFA-pending key) must never shorten the lifetime
# of the set, or end_sessions() would later find nothing to revoke while longer
# sessions are still live. A plain EXPIRE ... GT is not used because GT treats a
# freshly created set (no TTL) as infinite and would leave it without any expiry.
_TRACK_SESSION_LUA = """
redis.call('sadd', KEYS[1], ARGV[1])
local current_ttl = redis.call('ttl', KEYS[1])
local new_ttl = tonumber(ARGV[2])
if current_ttl < new_ttl then
    redis.call('expire', KEYS[1], new_ttl)
end
return 1
"""


def _track_session(client, owner: str, jti: str, ttl_seconds: int) -> None:
    """Queue (on a pipeline) or run the atomic add-and-raise-TTL for user_sessions."""
    client.eval(_TRACK_SESSION_LUA, 1, f"user_sessions:{owner}", jti, max(int(ttl_seconds), 1))


def is_healthy() -> bool:
    """Quick healthcheck ping to verify Redis connectivity."""
    if not _redis:
        return False
    try:
        return bool(_redis.ping())
    except Exception:
        return False


def put(jti: str, key: bytes, ttl_seconds: float, owner: str | None = None) -> None:
    if not _redis:
        return
    # 1. Encrypt the private key with KEYSTORE_KEK before it leaves process memory
    encrypted_blob = encrypt(KEYSTORE_KEK, key, aad=f"jti:{jti}".encode())

    # 2. Store in Redis with TTL via pipeline (1 network round-trip instead of 3)
    pipe = _redis.pipeline()
    pipe.set(f"session:{jti}", encrypted_blob, ex=int(ttl_seconds))
    if owner:
        # Track active user sessions (including MFA-pending keys) so end_sessions()
        # revokes them; the set's TTL is only ever raised, never lowered.
        _track_session(pipe, str(owner), jti, int(ttl_seconds))
    pipe.execute()


def touch(jti: str, ttl_seconds: float, owner: str | None = None) -> bool:
    """Extend the TTL of an active session in Redis (sliding session expiry).

    Returns True if the session was active and renewed, False if expired or missing.
    """
    if not _redis:
        return False
    current_ttl = _redis.ttl(f"session:{jti}")
    if current_ttl is None or current_ttl <= 0:
        return False

    pipe = _redis.pipeline()
    pipe.expire(f"session:{jti}", int(ttl_seconds))
    if owner:
        # Re-add the jti too, so a live session is never lost from the tracking
        # set (and thus from end_sessions()) if the set expired or was missing.
        _track_session(pipe, str(owner), jti, int(ttl_seconds))
    results = pipe.execute()
    return bool(results and results[0])


def touch_if_expiring(
    jti: str, min_ttl: float = 1800, renew_ttl: float = 3600, owner: str | None = None
) -> bool:
    """Sliding expiration: extend Redis TTL if remaining lifetime drops below min_ttl."""
    if not _redis:
        return False
    current_ttl = _redis.ttl(f"session:{jti}")
    if current_ttl is None or current_ttl <= 0:
        return False
    if current_ttl < min_ttl:
        return touch(jti, renew_ttl, owner=owner)
    return True


def get(jti: str) -> bytes | None:
    if not _redis:
        return None
    blob = _redis.get(f"session:{jti}")
    if not blob:
        return None
    # 3. Decrypt in ~2 microseconds directly back into RAM
    try:
        return decrypt(KEYSTORE_KEK, blob, aad=f"jti:{jti}".encode())
    except Exception:
        return None


def pop(jti: str) -> bytes | None:
    """Atomically retrieve and delete a one-time key using Redis GETDEL (or fallback)."""
    if not _redis:
        return None
    try:
        blob = _redis.getdel(f"session:{jti}")
    except Exception:
        pipe = _redis.pipeline()
        pipe.get(f"session:{jti}")
        pipe.delete(f"session:{jti}")
        blob, _ = pipe.execute()

    if not blob:
        return None
    try:
        return decrypt(KEYSTORE_KEK, blob, aad=f"jti:{jti}".encode())
    except Exception:
        return None


def _normalize_jti(jti: bytes | str) -> str:
    return jti.decode() if isinstance(jti, bytes) else jti


def _collect_revocation_keys(jtis: set, keep: str | None) -> list[str]:
    return [
        f"session:{_normalize_jti(jti)}"
        for jti in jtis
        if _normalize_jti(jti) != keep
    ]


def _restore_retained_session(owner: str, keep: str, jtis: set) -> None:
    if not any(_normalize_jti(j) == keep for j in jtis):
        return
    remaining_ttl = _redis.ttl(f"session:{keep}") if _redis else None
    if remaining_ttl and remaining_ttl > 0:
        _track_session(_redis, owner, keep, remaining_ttl)


def end_sessions(owner: str, keep: str | None = None) -> int:
    """Revoke all sessions for a user in a batch operation (password change / global logout)."""
    if not _redis:
        return 0
    owner = str(owner)
    jtis = _redis.smembers(f"user_sessions:{owner}")
    if not jtis:
        return 0

    to_delete = _collect_revocation_keys(jtis, keep)
    revoked = _redis.delete(*to_delete) if to_delete else 0
    _redis.delete(f"user_sessions:{owner}")

    if keep:
        _restore_retained_session(owner, keep, jtis)
    return revoked


def reset() -> None:
    """Flush all session keys from Redis (for tests / maintenance)."""
    if _redis:
        _redis.flushdb()



# --- MFA attempt budget and lockout -------------------------------------------

MFA_MAX_ACCOUNT_ATTEMPTS = 5
MFA_MAX_CHALLENGE_ATTEMPTS = 3
MFA_LOCKOUT_SECONDS = 900
MFA_ATTEMPT_WINDOW_SECONDS = 900

_SET_MONOTONIC_LOCK_LUA = """
local current_ttl = redis.call('ttl', KEYS[1])
local new_ttl = tonumber(ARGV[1])
if current_ttl < new_ttl then
    redis.call('set', KEYS[1], '1', 'ex', new_ttl)
    return 1
else
    return 0
end
"""

_RELEASE_GUARD_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    return redis.call('del', KEYS[1])
else
    return 0
end
"""


def acquire_mfa_guard(user_id: str | int, ttl_seconds: int = 5) -> str | None:
    """Acquire a per-account serialization guard in Redis.
    Returns ownership token on success, None if guard is currently held.
    """
    if not _redis:
        return ""
    token = secrets.token_hex(16)
    acquired = _redis.set(f"mfa_guard:{user_id}", token, nx=True, ex=ttl_seconds)
    return token if acquired else None


def release_mfa_guard(user_id: str | int, token: str) -> None:
    """Release per-account guard using atomic compare-and-delete."""
    if not _redis or not token:
        return
    try:
        _redis.eval(_RELEASE_GUARD_LUA, 1, f"mfa_guard:{user_id}", token)
    except Exception:  # nosec B110
        pass


@contextmanager
def mfa_guard(user_id: str | int, ttl_seconds: int = 5):
    """Serialize verification attempts per account, returning 429 if already in flight."""
    token = acquire_mfa_guard(user_id, ttl_seconds)
    if token is None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Verification attempt already in progress, please retry.",
            headers={"Retry-After": "1"},
        )
    try:
        yield
    finally:
        release_mfa_guard(user_id, token)


def get_mfa_backoff_seconds(attempt: int) -> int:
    """Increasing backoff for failed MFA attempts:
    Attempt 1-2: 0s
    Attempt 3: 5s
    Attempt 4: 30s
    Attempt 5+: 900s (15 min lockout)
    """
    if attempt >= 5:
        return MFA_LOCKOUT_SECONDS
    if attempt == 4:
        return 30
    if attempt == 3:
        return 5
    return 0


def is_mfa_locked(user_id: str | int) -> tuple[bool, int]:
    """Check if the account is currently locked out or in backoff.

    Return (is_locked, remaining_seconds), treating a missing lock, a lock without
    a positive TTL, or an unconfigured Redis client as (False, 0).
    Redis errors propagate.
    """
    if not _redis:
        return False, 0
    key = f"mfa_lock:{user_id}"
    ttl = _redis.ttl(key)
    if ttl and ttl > 0:
        return True, ttl
    return False, 0


def _should_consume_challenge(jti: str | None, jti_fails: int, acct_fails: int) -> bool:
    if not jti:
        return False
    return (
        jti_fails >= MFA_MAX_CHALLENGE_ATTEMPTS
        or acct_fails >= MFA_MAX_ACCOUNT_ATTEMPTS
    )


def record_mfa_failure(user_id: str | int, jti: str | None = None) -> tuple[int, int, bool]:
    """Record a failed MFA factor for an account and optional pending-token jti.

    Return (account_failures, challenge_failures, is_locked), where is_locked means
    this call set backoff. Account failures expire after 900 seconds without renewal;
    a supplied nonempty jti's failure count expires 600 seconds after its last failure.
    Apply the account's backoff schedule and attempt to consume the pending key at
    three challenge failures or five account failures. Key decryption errors are
    swallowed by pop(), leaving an undecryptable entry until it expires.

    Counter updates are transactional; account expiration, lockout, and challenge
    consumption happen separately. Redis errors propagate and may leave partial
    effects. Without a Redis client, return (1, 1, False) without recording anything;
    otherwise the challenge count is zero when jti is omitted or empty.
    """
    if not _redis:
        return 1, 1, False

    uid = str(user_id)
    pipe = _redis.pipeline()
    acct_key = f"mfa_attempts:{uid}"
    pipe.incr(acct_key)
    pipe.ttl(acct_key)
    if jti:
        jti_key = f"mfa_challenge_attempts:{jti}"
        pipe.incr(jti_key)
        pipe.expire(jti_key, 600)
    results = pipe.execute()

    acct_fails = int(results[0])
    acct_ttl = int(results[1])
    if acct_ttl < 0:
        _redis.expire(acct_key, MFA_ATTEMPT_WINDOW_SECONDS)

    jti_fails = int(results[2]) if jti else 0

    backoff = get_mfa_backoff_seconds(acct_fails)
    if backoff > 0:
        _redis.eval(_SET_MONOTONIC_LOCK_LUA, 1, f"mfa_lock:{uid}", str(backoff))
    is_locked = is_mfa_locked(uid)[0]

    if _should_consume_challenge(jti, jti_fails, acct_fails):
        pop(jti)

    return acct_fails, jti_fails, is_locked


def clear_mfa_failures(user_id: str | int, jti: str | None = None) -> None:
    """Reset the account failure budget and lockout after successful factor verification.

    Also clear challenge failures for a nonempty pending-token jti, leaving other
    challenges' counters intact. Without a Redis client, do nothing; Redis errors
    otherwise propagate.
    """
    if not _redis:
        return
    uid = str(user_id)
    keys = [f"mfa_attempts:{uid}", f"mfa_lock:{uid}"]
    if jti:
        keys.append(f"mfa_challenge_attempts:{jti}")
    _redis.delete(*keys)


# --- Share Claim OTP attempt budget, cooldown, and lockout -------------------

SHARE_MAX_CUMULATIVE_ATTEMPTS = 10
SHARE_LOCKOUT_SECONDS = 900
SHARE_ATTEMPT_WINDOW_SECONDS = 900
SHARE_RESEND_COOLDOWN_SECONDS = 30
SHARE_MAX_RESENDS = 5


def acquire_share_guard(share_id: str, ttl_seconds: int = 5) -> str | None:
    """Acquire a per-share serialization guard in Redis.
    Returns ownership token on success, None if guard is currently held.
    """
    if not _redis:
        return ""
    token = secrets.token_hex(16)
    acquired = _redis.set(f"share_guard:{share_id}", token, nx=True, ex=ttl_seconds)
    return token if acquired else None


def release_share_guard(share_id: str, token: str) -> None:
    """Release per-share guard using atomic compare-and-delete."""
    if not _redis or not token:
        return
    try:
        _redis.eval(_RELEASE_GUARD_LUA, 1, f"share_guard:{share_id}", token)
    except Exception:  # nosec B110
        pass


@contextmanager
def share_guard(share_id: str, ttl_seconds: int = 5):
    """Serialize verification attempts per share, returning 429 if already in flight."""
    token = acquire_share_guard(str(share_id), ttl_seconds)
    if token is None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Verification attempt already in progress, please retry.",
            headers={"Retry-After": "1"},
        )
    try:
        yield
    finally:
        release_share_guard(str(share_id), token)


def is_share_locked(share_id: str) -> tuple[bool, int]:
    """Check if the share is currently locked out due to excessive failed attempts.
    Returns (is_locked, remaining_seconds).
    """
    if not _redis:
        return False, 0
    key = f"share_lock:{share_id}"
    ttl = _redis.ttl(key)
    if ttl and ttl > 0:
        return True, ttl
    return False, 0


def record_share_failure(share_id: str) -> tuple[int, bool]:
    """Record a failed OTP verification guess for a share.
    Returns (cumulative_failures, is_locked).
    Cumulative failures persist across OTP code replacements within a 900s window.
    """
    if not _redis:
        return 1, False

    sid = str(share_id)
    key = f"share_attempts:{sid}"
    pipe = _redis.pipeline()
    pipe.incr(key)
    pipe.ttl(key)
    results = pipe.execute()

    fails = int(results[0])
    ttl = int(results[1])
    if ttl < 0:
        _redis.expire(key, SHARE_ATTEMPT_WINDOW_SECONDS)

    if fails >= SHARE_MAX_CUMULATIVE_ATTEMPTS:
        _redis.eval(_SET_MONOTONIC_LOCK_LUA, 1, f"share_lock:{sid}", str(SHARE_LOCKOUT_SECONDS))
        return fails, True
    return fails, False


def clear_share_failures(share_id: str) -> None:
    """Reset cumulative failure budget, cooldowns, and lockout after successful verification or owner link regen."""
    if not _redis:
        return
    sid = str(share_id)
    _redis.delete(f"share_attempts:{sid}", f"share_lock:{sid}", f"share_resends:{sid}", f"share_cooldown:{sid}",
                  f"share_prev_otp:{sid}")


# --- The code a resend replaced (sharing.claim / verify_claim) ------------------------
# Mail arrives late and out of order, and people type the first code they see. The code a
# resend replaced keeps working until it would have expired anyway, and is spent with the
# current one.

_TAKE_IF_EQUAL_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    redis.call('del', KEYS[1])
    return 1
end
return 0
"""


def keep_previous_otp(share_id: str, otp_hash: str | None, ttl_seconds: int) -> None:
    """Remember the replaced code's hash for its remaining lifetime (or forget it)."""
    if not _redis:
        return
    key = f"share_prev_otp:{share_id}"
    if otp_hash and ttl_seconds > 0:
        _redis.set(key, otp_hash, ex=int(ttl_seconds))
    else:
        _redis.delete(key)


def take_previous_otp(share_id: str, otp_hash: str) -> bool:
    """True, once, if otp_hash is the replaced code's hash."""
    if not _redis:
        return False
    return bool(_redis.eval(_TAKE_IF_EQUAL_LUA, 1, f"share_prev_otp:{share_id}", otp_hash))


# --- Repeat downloads within one verified session (sharing.download) -----------------
# A download that fails on the way (slow mobile link, tab closed, the browser blocking a
# second automatic download) used to cost the recipient one of their downloads. Within
# one download token (one code, 15 minutes) a file counts once, and a few repeats of the
# same file are free: they deliver the same cached copy, so nothing new leaves the vault.

SHARE_FREE_REPEATS = 3


def count_session_download(jti: str, package_id: str, ttl_seconds: int) -> bool:
    """True if this download should count against the quota: the session's first for this
    file, or a repeat beyond SHARE_FREE_REPEATS. Without Redis every download counts."""
    if not _redis:
        return True
    key = f"share_dl:{jti}:{package_id}"
    n = int(_redis.incr(key))
    if n == 1:
        _redis.expire(key, max(int(ttl_seconds), 1))
    return n == 1 or n > 1 + SHARE_FREE_REPEATS


def start_download_grace(share_id: str, ttl_seconds: int) -> None:
    """While set, the periodic cleanup leaves this share's used-up files alone, so a
    repeat within the open session still finds its key (maintenance.run_cleanup)."""
    if _redis:
        _redis.set(f"share_dl_grace:{share_id}", "1", ex=max(int(ttl_seconds), 1))


def shares_in_download_grace() -> list[str]:
    if not _redis:
        return []
    return [k.decode().rsplit(":", 1)[1] if isinstance(k, bytes) else k.rsplit(":", 1)[1]
            for k in _redis.scan_iter("share_dl_grace:*", count=500)]


def forget_session_download(jti: str, package_id: str) -> None:
    """Undo count_session_download after a refund, so the next attempt counts again."""
    if _redis:
        _redis.delete(f"share_dl:{jti}:{package_id}")


_CHECK_SHARE_RESEND_LUA = """
local resend_key = KEYS[1]
local cooldown_key = KEYS[2]

local max_resends = tonumber(ARGV[1])
local window_ttl = tonumber(ARGV[2])
local cooldown_ttl = tonumber(ARGV[3])
local is_exhausted = tonumber(ARGV[4])

-- Check current resend count and repair missing TTL if needed
local count = tonumber(redis.call('get', resend_key) or '0')
if count > 0 then
    local r_ttl = redis.call('ttl', resend_key)
    if r_ttl == -1 then
        redis.call('expire', resend_key, window_ttl)
    end
end

-- 1. Reject at the cap before acquiring cooldown
if count >= max_resends then
    local r_ttl = redis.call('ttl', resend_key)
    if r_ttl < 0 then
        redis.call('expire', resend_key, window_ttl)
        r_ttl = window_ttl
    end
    if r_ttl < 1 then
        r_ttl = 1
    end
    return {1, r_ttl, "cap"}
end

-- 2. Check and acquire cooldown for non-exhausted requests
if is_exhausted == 0 then
    -- Repair missing TTL on existing cooldown if present
    local c_ttl = redis.call('ttl', cooldown_key)
    if c_ttl == -1 then
        redis.call('expire', cooldown_key, cooldown_ttl)
    end

    local acquired = redis.call('set', cooldown_key, '1', 'EX', cooldown_ttl, 'NX')
    if not acquired then
        c_ttl = redis.call('ttl', cooldown_key)
        if c_ttl < 1 then
            c_ttl = 1
        end
        return {1, c_ttl, "cooldown"}
    end
end

-- 3. Admitted request: increment resend counter and set expiry if first request or missing TTL
local new_count = redis.call('incr', resend_key)
if new_count == 1 then
    redis.call('expire', resend_key, window_ttl)
else
    local r_ttl = redis.call('ttl', resend_key)
    if r_ttl == -1 then
        redis.call('expire', resend_key, window_ttl)
    end
end

return {0, 0, ""}
"""


def check_share_resend_cooldown(
    share_id: str, is_exhausted: bool = False
) -> tuple[bool, int, str | None]:
    """Check and record resend rate limits for a share atomically in Redis.
    If is_exhausted is True, allow immediate replacement unless total resend cap is exceeded.
    Returns (is_limited, retry_after, reason) where reason is 'cap', 'cooldown', or None.
    """
    if not _redis:
        return False, 0, None

    sid = str(share_id)
    resend_count_key = f"share_resends:{sid}"
    cooldown_key = f"share_cooldown:{sid}"

    res = _redis.eval(
        _CHECK_SHARE_RESEND_LUA,
        2,
        resend_count_key,
        cooldown_key,
        SHARE_MAX_RESENDS,
        SHARE_ATTEMPT_WINDOW_SECONDS,
        SHARE_RESEND_COOLDOWN_SECONDS,
        1 if is_exhausted else 0,
    )
    is_limited = bool(res[0])
    retry_after = int(res[1])
    reason_raw = res[2].decode() if isinstance(res[2], bytes) else str(res[2] or "")
    reason = reason_raw if is_limited and reason_raw else None
    return is_limited, retry_after, reason

# --- Email verification tokens and send limits (modules/auth/email_verification.py) ---

EMAIL_VERIFY_COOLDOWN_SECONDS = 60
EMAIL_VERIFY_DAILY_SENDS = 5
EMAIL_VERIFY_WINDOW_SECONDS = 86400

# Single use without losing idempotency: the verified token's digest is kept (prefixed
# "used:") until the token would have expired, so opening the same link twice succeeds
# again instead of reporting an error, while it can never verify anything new.
_MARK_EMAIL_LINK_USED_LUA = """
if redis.call('get', KEYS[1]) == ARGV[1] then
    redis.call('set', KEYS[1], 'used:' .. ARGV[1], 'KEEPTTL')
    return 1
end
return 0
"""

_CHECK_EMAIL_SEND_LUA = """
local count = tonumber(redis.call('get', KEYS[1]) or '0')
local cap = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local cooldown = tonumber(ARGV[3])
if count >= cap then
    local t = redis.call('ttl', KEYS[1])
    if t < 1 then
        redis.call('expire', KEYS[1], window)
        t = window
    end
    return {1, t}
end
if not redis.call('set', KEYS[2], '1', 'EX', cooldown, 'NX') then
    local t = redis.call('ttl', KEYS[2])
    if t < 1 then t = 1 end
    return {1, t}
end
if redis.call('incr', KEYS[1]) == 1 then
    redis.call('expire', KEYS[1], window)
end
return {0, 0}
"""


def put_email_token(user_id, digest: str, ttl_seconds: int) -> None:
    """Store the digest of a user's current verification token (replacing any earlier one)."""
    if _redis:
        _redis.set(f"email_verify:{user_id}", digest, ex=int(ttl_seconds))


def get_email_token(user_id) -> str | None:
    """The stored digest ("<hex>" or "used:<hex>"), or None if none or expired."""
    if not _redis:
        return None
    raw = _redis.get(f"email_verify:{user_id}")
    return raw.decode() if isinstance(raw, bytes) else raw


def mark_email_token_used(user_id, digest: str) -> bool:
    """Atomically consume the token whose digest is `digest`. False if it changed meanwhile."""
    if not _redis:
        return False
    return bool(_redis.eval(_MARK_EMAIL_LINK_USED_LUA, 1, f"email_verify:{user_id}", digest))


def check_email_send_allowed(user_id) -> tuple[bool, int]:
    """Count one verification email against the user's cooldown and daily cap.
    Returns (allowed, retry_after_seconds); nothing is counted when refused."""
    if not _redis:
        return True, 0
    uid = str(user_id)
    limited, retry_after = _redis.eval(
        _CHECK_EMAIL_SEND_LUA, 2, f"email_verify_sends:{uid}", f"email_verify_cooldown:{uid}",
        EMAIL_VERIFY_DAILY_SENDS, EMAIL_VERIFY_WINDOW_SECONDS, EMAIL_VERIFY_COOLDOWN_SECONDS,
    )
    return not bool(limited), int(retry_after)
