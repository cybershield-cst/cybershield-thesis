"""Test configuration shared by all backend tests.

Settings are read from the environment when `app.config` is first imported, so the
test values are set here, before any app module loads. Real environment values (and
backend/.env) are overridden: tests never touch a real database, MinIO, RabbitMQ or email.

Signing keys are generated fresh for the session (same recipe as
scripts/generate_c2pa.py), so the tests don't depend on the gitignored dev keys.
"""
import datetime as dt
import os

os.environ.setdefault("TESTCONTAINERS_RYUK_DISABLED", "true")
import sys
import tempfile
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

KEYS = Path(tempfile.mkdtemp(prefix="cst-test-keys-"))


def _write_c2pa_chain() -> tuple[Path, Path]:
    now = dt.datetime.now(dt.UTC)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CST Test CA")])
    ca = (
        x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    key = ec.generate_private_key(ec.SECP256R1())
    leaf = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "CST Test signer")]))
        .issuer_name(ca.subject).public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, False, False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    chain, signer = KEYS / "chain.pem", KEYS / "signer.key"
    chain.write_bytes(leaf.public_bytes(pem) + ca.public_bytes(pem))
    signer.write_bytes(key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return chain, signer


_chain, _signer = _write_c2pa_chain()

_redis_container = None
_redis_url = os.environ.get("CACHE_URL") or os.environ.get("TEST_REDIS_URL")
if not _redis_url:
    try:
        try:
            from testcontainers.community.redis import RedisContainer
        except ImportError:
            from testcontainers.redis import RedisContainer
        _redis_container = RedisContainer("redis:7-alpine")
        _redis_container.start()
        _host = _redis_container.get_container_host_ip()
        _port = _redis_container.get_exposed_port(_redis_container.port)
        _redis_url = f"redis://{_host}:{_port}/0"
    except Exception:
        _redis_url = "redis://localhost:6379/0"

os.environ.update({
    "DATABASE_URL": "sqlite://",
    "MINIO_ENDPOINT": "minio.invalid:9000",
    "MINIO_PUBLIC_ENDPOINT": "",
    "MINIO_ACCESS_KEY": "test",
    "MINIO_SECRET_KEY": "test-secret",
    "RABBITMQ_URL": "amqp://test:test@rabbitmq.invalid:5672/",
    "INGEST_BUCKET": "test-ingest",
    "VAULT_BUCKET": "test-vault",
    "SERVER_SECRET_A": "test-secret-a-0123456789abcdef",
    "JWT_SECRET": "test-jwt-secret-0123456789abcdef",
    "KEYSTORE_KEK": "a" * 64,
    "CACHE_URL": _redis_url,
    "FRONTEND_ORIGIN": "http://frontend.test",
    "RESEND_API_KEY": "",
    "EMAIL_FROM": "CST Test <test@example.com>",
    "C2PA_CERT_PATH": str(_chain),
    "C2PA_KEY_PATH": str(_signer),
})


def pytest_sessionfinish(session, exitstatus):
    if _redis_container:
        try:
            _redis_container.stop()
        except Exception:
            pass

