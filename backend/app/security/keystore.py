"""Scalable keystore: unwrapped private keys are encrypted with KEYSTORE_KEK
using AES-256-GCM and stored in Redis with native TTL.
"""
import redis

from app.config import settings
from app.security.kdf import decrypt, encrypt

# Load the 32-byte AES key
KEYSTORE_KEK = bytes.fromhex(settings.keystore_kek.get_secret_value())

# Connect to Redis
_redis = redis.from_url(settings.redis_url) if settings.redis_url else None


def put(jti: str, key: bytes, ttl_seconds: float, owner: str | None = None) -> None:
    # 1. Encrypt the private key with KEYSTORE_KEK before it leaves process memory
    encrypted_blob = encrypt(KEYSTORE_KEK, key, aad=f"jti:{jti}".encode())
    
    # 2. Store in Redis with TTL
    _redis.set(f"session:{jti}", encrypted_blob, ex=int(ttl_seconds))
    if owner:
        # Track active user sessions so end_sessions() works
        _redis.sadd(f"user_sessions:{owner}", jti)
        _redis.expire(f"user_sessions:{owner}", int(ttl_seconds))


def get(jti: str) -> bytes | None:
    blob = _redis.get(f"session:{jti}")
    if not blob:
        return None
    # 3. Decrypt in ~2 microseconds directly back into RAM
    try:
        return decrypt(KEYSTORE_KEK, blob, aad=f"jti:{jti}".encode())
    except Exception:
        return None


def pop(jti: str) -> bytes | None:
    key = get(jti)
    if key:
        _redis.delete(f"session:{jti}")
    return key


def end_sessions(owner: str, keep: str | None = None) -> int:
    """Revoke all sessions for a user (password change / global logout)."""
    owner = str(owner)
    jtis = _redis.smembers(f"user_sessions:{owner}")
    revoked = 0
    for jti in jtis:
        jti_str = jti.decode() if isinstance(jti, bytes) else jti
        if jti_str != keep:
            if _redis.delete(f"session:{jti_str}"):
                revoked += 1
    _redis.delete(f"user_sessions:{owner}")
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
    is_locked = False
    if backoff > 0:
        is_locked = True
        _redis.set(f"mfa_lock:{uid}", "1", ex=backoff)

    if jti and (jti_fails >= MFA_MAX_CHALLENGE_ATTEMPTS or acct_fails >= MFA_MAX_ACCOUNT_ATTEMPTS):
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

