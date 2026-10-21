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
