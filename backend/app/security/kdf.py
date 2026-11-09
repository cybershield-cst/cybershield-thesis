"""Split-secret envelope encryption (plan.md 4.3).

Every stored key is wrapped by KEK = HKDF(salt=Secret A, ikm=Secret B), where
Secret A is the server env var and Secret B is something only a real user holds:

  * Sender:    Secret B = Argon2id(password). Unwraps the sender's X25519 private
               key at login; for the session it is kept in Redis, encrypted with
               KEYSTORE_KEK (security.keystore). It stays off disk only because the
               compose files run Redis with --save "" --appendonly no; a Redis with
               RDB/AOF enabled would write the encrypted blob to disk.
  * Recipient: Secret B = the share link token. The server stores only its hash.

Package flow:
  1. Upload worker makes a random DEK, encrypts the file, and seals the DEK to the
     sender's *public* key, so it needs no user secret while running.
  2. Creating a share (sender logged in): open the DEK with the session private key,
     wrap it with KEK(A, share token) and store that on the share row.
  3. Download: the recipient presents the token -> KEK -> DEK -> decrypt.

A breached server at rest holds Secret A, public keys and wrapped blobs, but no
passwords or share tokens, so it cannot derive any KEK.
"""
import hashlib
import hmac
import os

from argon2.low_level import Type, hash_secret_raw
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

NONCE_LEN = 12
TAG_LEN = 16
X25519_LEN = 32
MIN_CIPHERTEXT_LEN = NONCE_LEN + TAG_LEN
MIN_SEALED_LEN = X25519_LEN + MIN_CIPHERTEXT_LEN

# Argon2id parameters (RFC 9106 recommended profile)
ARGON2_TIME_COST = 3
ARGON2_MEMORY_COST = 64 * 1024  # 64 MiB
ARGON2_PARALLELISM = 4
ARGON2_HASH_LEN = 32



def server_secret_a() -> bytes:
    val = os.environ.get("SERVER_SECRET_A")
    if val:
        return val.encode()
    from app.config import settings  # lazy, so the primitives below work without env config
    return settings.server_secret_a.get_secret_value().encode()


# --- Secret B sources -------------------------------------------------------

def new_salt() -> bytes:
    return os.urandom(16)


def password_secret_b(password: str, salt: bytes) -> bytes:
    """Slow on purpose: stretches a guessable password into 32 key bytes."""
    return hash_secret_raw(
        password.encode(), salt,
        time_cost=ARGON2_TIME_COST,
        memory_cost=ARGON2_MEMORY_COST,
        parallelism=ARGON2_PARALLELISM,
        hash_len=ARGON2_HASH_LEN,
        type=Type.ID,
    )


SHARE_KEY_CONTEXT = b"share-dek"


def package_aad(package_id: str | int) -> bytes:
    """AAD for the vault file and its sealed DEK. The upload worker must use the same."""
    return f"package:{package_id}".encode()


def thumb_aad(package_id: str | int) -> bytes:
    """AAD for a file's stored thumbnail. Encrypted with the file's own DEK, so it is
    crypto-shredded with the file; the distinct AAD stops it being swapped for the file."""
    return f"package-thumb:{package_id}".encode()


def thumb_key_for(storage_path: str) -> str:
    """Vault object key of a file's encrypted thumbnail (next to the file itself)."""
    return f"{storage_path}.thumb"


def base_aad(package_id: str | int) -> bytes:
    """AAD for a file's stored working copy (long edge <= delivery.BASE_PX, made at upload),
    encrypted with the file's own DEK like the thumbnail."""
    return f"package-base:{package_id}".encode()


def base_key_for(storage_path: str) -> str:
    """Vault object key of a file's encrypted working copy."""
    return f"{storage_path}.base"


def report_aad(report_id: str | int) -> bytes:
    """Binds a saved trace report's ciphertext and sealed DEK to that report."""
    return f"report:{report_id}".encode()


def share_item_aad(share_id: str | int, package_id: str | int) -> bytes:
    """Binds a wrapped DEK, and the recipient copy prepared from that file (encrypted with
    the file's DEK), to one file within one share, so items can't be swapped."""
    return f"share:{share_id}|package:{package_id}".encode()


def hash_share_token(token: str) -> str:
    """What the DB stores for lookups. The token has 256 bits of entropy, so plain SHA-256 is enough."""
    return hashlib.sha256(token.encode()).hexdigest()


def verify_share_token(token: str, stored_hash: str) -> bool:
    """Constant-time token hash verification to prevent timing side-channel leaks."""
    computed = hash_share_token(token)
    return hmac.compare_digest(computed, stored_hash)


# --- Key derivation and symmetric encryption --------------------------------

def derive_kek(secret_a: bytes, secret_b: bytes, context: bytes) -> bytes:
    """Neither secret alone determines the output. `context` binds it to one purpose."""
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=secret_a, info=b"cst-kek|" + context,
    ).derive(secret_b)


def new_dek() -> bytes:
    return AESGCM.generate_key(bit_length=256)


def encrypt(key: bytes, plaintext: bytes, aad: bytes = b"") -> bytes:
    """AES-256-GCM. Output is nonce || ciphertext+tag. `aad` ties the blob to its row."""
    nonce = os.urandom(NONCE_LEN)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def decrypt(key: bytes, blob: bytes, aad: bytes = b"") -> bytes:
    """Raises cryptography.exceptions.InvalidTag on wrong key, tampering, mismatched aad, or truncated input."""
    if len(blob) < MIN_CIPHERTEXT_LEN:
        raise InvalidTag("Ciphertext blob is truncated")
    mv = memoryview(blob)
    return AESGCM(key).decrypt(bytes(mv[:NONCE_LEN]), mv[NONCE_LEN:], aad)


# --- Sender key pair (lets the upload worker encrypt without the sender present) ---

def generate_keypair() -> tuple[bytes, bytes]:
    """Returns (private_raw, public_raw)."""
    priv = X25519PrivateKey.generate()
    raw = serialization.Encoding.Raw
    return (
        priv.private_bytes(raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()),
        priv.public_key().public_bytes(raw, serialization.PublicFormat.Raw),
    )


def _seal_key(shared: bytes, eph_pub: bytes, recipient_pub: bytes) -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=b"cst-seal|" + eph_pub + recipient_pub,
    ).derive(shared)


def seal(public_raw: bytes, plaintext: bytes, aad: bytes = b"") -> bytes:
    """Anyone can seal to a public key; only the private key holder can open it."""
    eph = X25519PrivateKey.generate()
    eph_pub = eph.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    shared = eph.exchange(X25519PublicKey.from_public_bytes(public_raw))
    return eph_pub + encrypt(_seal_key(shared, eph_pub, public_raw), plaintext, aad)


def open_sealed(private_raw: bytes, blob: bytes, aad: bytes = b"") -> bytes:
    """Raises cryptography.exceptions.InvalidTag on wrong key, tampering, mismatched aad, or truncated input."""
    if len(blob) < MIN_SEALED_LEN:
        raise InvalidTag("Sealed ciphertext blob is truncated")
    priv = X25519PrivateKey.from_private_bytes(private_raw)
    pub = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    eph_pub = blob[:X25519_LEN]
    try:
        shared = priv.exchange(X25519PublicKey.from_public_bytes(eph_pub))
    except ValueError as e:
        raise InvalidTag("Invalid ephemeral public key") from e
    return decrypt(_seal_key(shared, eph_pub, pub), blob[X25519_LEN:], aad)

