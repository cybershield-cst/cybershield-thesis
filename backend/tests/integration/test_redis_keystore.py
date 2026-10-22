import pytest

from app.security import keystore
from app.security.kdf import decrypt

pytestmark = pytest.mark.integration


def test_keystore_stores_encrypted_blobs_in_redis(wire_redis):
    """Verify that private keys stored in Redis are AES-256-GCM encrypted under KEYSTORE_KEK."""
    jti = "test-jti-redis-1"
    raw_key = b"super-secret-user-private-key-32"
    
    keystore.put(jti, raw_key, ttl_seconds=60, owner="user-123")
    
    # Check what is physically inside Redis:
    raw_redis_val = wire_redis.get(f"session:{jti}")
    assert raw_redis_val is not None
    # Must NOT be stored in plaintext:
    assert raw_key not in raw_redis_val
    
    # Must be decryptable using KEYSTORE_KEK and the AAD
    decrypted = decrypt(keystore.KEYSTORE_KEK, raw_redis_val, aad=f"jti:{jti}".encode())
    assert decrypted == raw_key
    
    # keystore.get() should return the original key
    assert keystore.get(jti) == raw_key
    
    # keystore.pop() retrieves and removes it
    popped = keystore.pop(jti)
    assert popped == raw_key
    assert keystore.get(jti) is None
    assert wire_redis.get(f"session:{jti}") is None


def test_keystore_end_sessions_in_redis(wire_redis):
    """Verify end_sessions revokes all user sessions in Redis except the kept one."""
    owner = "user-multi-session"
    keystore.put("s1", b"key1", ttl_seconds=60, owner=owner)
    keystore.put("s2", b"key2", ttl_seconds=60, owner=owner)
    keystore.put("s3", b"key3", ttl_seconds=60, owner=owner)
    
    assert keystore.get("s1") == b"key1"
    assert keystore.get("s2") == b"key2"
    assert keystore.get("s3") == b"key3"
    
    revoked = keystore.end_sessions(owner, keep="s2")
    assert revoked == 2
    
    assert keystore.get("s1") is None
    assert keystore.get("s2") == b"key2"
    assert keystore.get("s3") is None
