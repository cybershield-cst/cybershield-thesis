"""Generate C2PA development certificate chain (chain.pem) and private key (signer.key)."""
import datetime as dt
from pathlib import Path
# pyrefly: ignore[missing-import]
from cryptography import x509
# pyrefly: ignore[missing-import]
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
# pyrefly: ignore[missing-import]
from cryptography.hazmat.primitives import hashes, serialization
# pyrefly: ignore[missing-import]
from cryptography.hazmat.primitives.asymmetric import ec


def main():
    root = Path(__file__).resolve().parents[1]
    out = root / "backend" / ".c2pa"
    out.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc)

    # 1. Dev CA
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "CyberShield Dev C2PA CA"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "CyberShield Transfer"),
    ])
    ca = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )

    # 2. Leaf Signer
    signer_key = ec.generate_private_key(ec.SECP256R1())
    leaf_name = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "CyberShield Transfer content signer"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "CyberShield Transfer"),
    ])
    leaf = (
        x509.CertificateBuilder()
        .subject_name(leaf_name)
        .issuer_name(ca.subject)
        .public_key(signer_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=365))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.KeyUsage(True, False, False, False, False, False, False, False, False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.EMAIL_PROTECTION]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(signer_key.public_key()), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )

    # 3. Write chain.pem (leaf + CA) and signer.key
    pem = serialization.Encoding.PEM
    chain_path = out / "chain.pem"
    key_path = out / "signer.key"
    chain_path.write_bytes(leaf.public_bytes(pem) + ca.public_bytes(pem))
    key_path.write_bytes(signer_key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    print(f"Successfully generated:\n  - {chain_path}\n  - {key_path}")


if __name__ == "__main__":
    main()
