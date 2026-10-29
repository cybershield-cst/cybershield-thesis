import os

import pytest
from cryptography.exceptions import InvalidTag

from app.security import kdf


def test_encrypt_decrypt_roundtrip():
    key = kdf.new_dek()
    assert len(key) == 32
    assert kdf.decrypt(key, kdf.encrypt(key, b"secret photo", b"aad"), b"aad") == b"secret photo"


def test_each_encryption_uses_a_fresh_nonce():
    key = kdf.new_dek()
    a, b = kdf.encrypt(key, b"same"), kdf.encrypt(key, b"same")
    assert a != b
    assert a[:kdf.NONCE_LEN] != b[:kdf.NONCE_LEN]


@pytest.mark.parametrize("change", ["key", "aad", "tamper"])
def test_decrypt_rejects_wrong_key_aad_or_tampering(change):
    key = kdf.new_dek()
    blob = kdf.encrypt(key, b"secret", b"row-1")
    if change == "key":
        args = (kdf.new_dek(), blob, b"row-1")
    elif change == "aad":
        args = (key, blob, b"row-2")
    else:
        args = (key, blob[:-1] + bytes([blob[-1] ^ 1]), b"row-1")
    with pytest.raises(InvalidTag):
        kdf.decrypt(*args)


def test_derive_kek_is_deterministic_and_needs_every_input():
    base = kdf.derive_kek(b"A", b"B", b"ctx")
    assert base == kdf.derive_kek(b"A", b"B", b"ctx")
    assert len(base) == 32
    assert base != kdf.derive_kek(b"A2", b"B", b"ctx")
    assert base != kdf.derive_kek(b"A", b"B2", b"ctx")
    assert base != kdf.derive_kek(b"A", b"B", b"ctx2")


def test_seal_and_open_with_keypair():
    priv, pub = kdf.generate_keypair()
    assert len(priv) == len(pub) == 32
    blob = kdf.seal(pub, b"dek", b"package:1")
    assert kdf.open_sealed(priv, blob, b"package:1") == b"dek"


def test_sealed_blob_needs_the_right_private_key_and_aad():
    priv, pub = kdf.generate_keypair()
    other, _ = kdf.generate_keypair()
    blob = kdf.seal(pub, b"dek", b"package:1")
    with pytest.raises(InvalidTag):
        kdf.open_sealed(other, blob, b"package:1")
    with pytest.raises(InvalidTag):
        kdf.open_sealed(priv, blob, b"package:2")


def test_password_secret_b_is_stable_per_salt():
    salt = kdf.new_salt()
    assert len(salt) == 16
    a = kdf.password_secret_b("correct horse", salt)
    assert a == kdf.password_secret_b("correct horse", salt)
    assert len(a) == 32
    assert a != kdf.password_secret_b("correct horse", kdf.new_salt())
    assert a != kdf.password_secret_b("wrong horse", salt)


def test_aad_helpers_are_distinct_per_purpose():
    values = {
        kdf.package_aad(1), kdf.thumb_aad(1), kdf.base_aad(1), kdf.report_aad(1),
        kdf.share_item_aad(1, 1), kdf.share_item_aad(1, 2), kdf.share_item_aad(2, 1),
    }
    assert len(values) == 7
    assert kdf.package_aad("p") == b"package:p"
    assert kdf.share_item_aad("s", "p") == b"share:s|package:p"
    assert kdf.thumb_key_for("user/pkg") == "user/pkg.thumb"


def test_hash_share_token_is_sha256_hex():
    h = kdf.hash_share_token("token")
    assert h == kdf.hash_share_token("token")
    assert len(h) == 64 and h != "token"
    assert h != kdf.hash_share_token("token2")


def test_server_secret_a_prefers_env(monkeypatch):
    monkeypatch.setenv("SERVER_SECRET_A", "from-env")
    assert kdf.server_secret_a() == b"from-env"


def test_server_secret_a_falls_back_to_settings(monkeypatch):
    monkeypatch.delenv("SERVER_SECRET_A")
    from app.config import settings
    assert kdf.server_secret_a() == settings.server_secret_a.get_secret_value().encode()
    os.environ["SERVER_SECRET_A"] = settings.server_secret_a.get_secret_value()


def test_verify_share_token_constant_time():
    token = "secret-token-123"
    token_hash = kdf.hash_share_token(token)
    assert kdf.verify_share_token(token, token_hash) is True
    assert kdf.verify_share_token("wrong-token", token_hash) is False
    assert kdf.verify_share_token(token, "0" * 64) is False


def test_decrypt_rejects_truncated_blob():
    key = kdf.new_dek()
    # Shorter than MIN_CIPHERTEXT_LEN (12 nonce + 16 tag = 28 bytes)
    for length in (0, 1, 11, 12, 27):
        with pytest.raises(InvalidTag):
            kdf.decrypt(key, b"x" * length)


def test_open_sealed_rejects_truncated_blob():
    priv, pub = kdf.generate_keypair()
    # Shorter than MIN_SEALED_LEN (32 eph_pub + 12 nonce + 16 tag = 60 bytes)
    for length in (0, 1, 31, 32, 59):
        with pytest.raises(InvalidTag):
            kdf.open_sealed(priv, b"x" * length)


def test_open_sealed_rejects_invalid_public_key(monkeypatch):
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey

    priv, pub = kdf.generate_keypair()
    sealed = kdf.seal(pub, b"secret message")

    # Monkeypatch from_public_bytes to raise ValueError (simulating corrupted public key)
    def raise_value_error(b):
        raise ValueError("Invalid public key bytes")

    monkeypatch.setattr(X25519PublicKey, "from_public_bytes", raise_value_error)
    with pytest.raises(InvalidTag, match="Invalid ephemeral public key") as excinfo:
        kdf.open_sealed(priv, sealed)
    assert isinstance(excinfo.value.__cause__, ValueError)

