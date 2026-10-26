"""Content provenance: C2PA manifests on recipient copies, plus a machine-readable
"no text-and-data-mining / AI training" notice in XMP.

C2PA: each delivered image is signed with a manifest saying it was *opened* from the
owner's original (bound by hash only) and *edited* by CyberShield (watermark, and
resize for proofs). Any C2PA verifier (e.g. contentcredentials.org/verify) can check
it, and any later pixel edit breaks the signature.

Signing credentials: C2PA_CERT_PATH / C2PA_KEY_PATH are required (use a certificate
from a CA on the C2PA trust list in production). For development, generate a local
dev CA and signing certificate with scripts/generate_c2pa.py (writes backend/.c2pa/).
Verifiers then report the manifest as valid but "signingCredential.untrusted", which
is expected for dev. Missing credentials make sign() raise; delivery then goes out
unsigned and logs the error.
"""
import io
import logging
import os
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape

import c2pa
from PIL import Image

log = logging.getLogger("cst.provenance")

MIME = {"PNG": "image/png", "JPEG": "image/jpeg", "MPO": "image/jpeg", "WEBP": "image/webp", "TIFF": "image/tiff",
        "HEIF": "image/heic"}  # pillow-heif reports .heic/.heif as "HEIF"; C2PA signs it as HEIC
GENERATOR = {"name": "CyberShield Transfer", "version": "1.0"}


TDM_RESERVATION = (
    "The rights holder expressly reserves text and data mining, including use to train "
    "AI or machine-learning models, under Article 4(3) of Directive (EU) 2019/790."
)


AI_USES = ("ai_training", "ai_generative_training", "ai_inference", "data_mining")
PLUS_VOCAB = "http://ns.useplus.org/ldf/vocab/"
IPTC_MINING_VOCAB = "http://cv.iptc.org/newscodes/datamining/"

@dataclass(frozen=True)
class Creator:
    """The photographer's details and AI/ML terms embedded in every delivered copy (users profile).
    Each AI use is 'allowed' or 'notAllowed' (C2PA vocabulary); everything is reserved by default."""
    name: str | None = None
    copyright_notice: str | None = None
    website: str | None = None
    ai_training: str = "notAllowed"
    ai_generative_training: str = "notAllowed"
    ai_inference: str = "notAllowed"
    data_mining: str = "notAllowed"
    ai_policy_url: str | None = None
    # Set when the delivered file already credited someone (a re-shared photo): their
    # rights text is kept verbatim (only when falling back to the file's own metadata)
    rights_override: str | None = None
    # Accounts that passed a re-shared photo on after its owner, oldest first (dc:publisher)
    publishers: tuple[str, ...] = ()

    def ai_terms(self) -> dict[str, str]:
        return {use: getattr(self, use) for use in AI_USES}

    def any_reserved(self) -> bool:
        return "notAllowed" in self.ai_terms().values()

    def plus_data_mining(self) -> str:
        """The single IPTC PLUS "Data Mining" term that best matches the choices.
        PLUS can't express every combination; C2PA carries the exact per-use terms."""
        t = self.ai_terms()
        if all(v == "notAllowed" for v in t.values()):
            return "DMI-PROHIBITED"
        if all(v == "allowed" for v in t.values()):
            return "DMI-ALLOWED"
        if t["ai_training"] == "notAllowed" and t["ai_generative_training"] == "notAllowed":
            return "DMI-PROHIBITED-AIMLTRAINING"   # other mining allowed, AI/ML training not
        if t["ai_generative_training"] == "notAllowed":
            return "DMI-PROHIBITED-GENAIMLTRAINING"
        return "DMI-PROHIBITED-SEECONSTRAINT"      # mixed: see the rights text / C2PA

    def rights_text(self) -> str:
        if self.rights_override:
            text = self.rights_override
            if self.any_reserved() and "Article 4(3)" not in text:
                text += f" {TDM_RESERVATION}"
            return text
        notice = self.copyright_notice or (f"© {self.name}. All rights reserved." if self.name else "All rights reserved.")
        text = f"{notice} Licensed to the named recipient only."
        reserved = [label for use, label in (
            ("ai_training", "AI/ML training"), ("ai_generative_training", "generative AI training"),
            ("ai_inference", "AI inference"), ("data_mining", "other text and data mining"),
        ) if getattr(self, use) == "notAllowed"]
        if len(reserved) == len(AI_USES):
            text += f" {TDM_RESERVATION}"
        elif reserved:
            text += (" The rights holder expressly reserves the following uses under Article 4(3) of "
                     f"Directive (EU) 2019/790: {', '.join(reserved)}.")
        if self.ai_policy_url:
            text += f" Licensing for AI/ML use: {self.ai_policy_url}"
        return text

def _xml_escape(s: str) -> str:
    return escape(s, {'"': "&quot;"})


def build_xmp(creator: Creator) -> bytes:
    """Canonical IPTC Photo Metadata (Core + Extension) + PLUS + W3C TDMRep reservation.
    All user text is XML-escaped."""
    creator_xml = (f"<dc:creator><rdf:Seq><rdf:li>{_xml_escape(creator.name)}</rdf:li></rdf:Seq></dc:creator>"
                   if creator.name else "")
    if creator.publishers:
        items = "".join(f"<rdf:li>{_xml_escape(p)}</rdf:li>" for p in creator.publishers)
        creator_xml += f"<dc:publisher><rdf:Bag>{items}</rdf:Bag></dc:publisher>"

    web = f"<xmpRights:WebStatement>{_xml_escape(creator.website)}</xmpRights:WebStatement>" if creator.website else ""
    credit = f"<photoshop:Credit>{_xml_escape(creator.name)}</photoshop:Credit>" if creator.name else ""
    contact = (f'<Iptc4xmpCore:CreatorContactInfo rdf:parseType="Resource">'
               f'<Iptc4xmpCore:CiUrlWork>{_xml_escape(creator.website)}</Iptc4xmpCore:CiUrlWork>'
               f'</Iptc4xmpCore:CreatorContactInfo>' if creator.website else "")

    reservation = "1" if creator.any_reserved() else "0"
    iptc_mining = f"{IPTC_MINING_VOCAB}{'prohibited' if creator.any_reserved() else 'allowed'}"
    plus_mining = f"{PLUS_VOCAB}{creator.plus_data_mining()}"
    policy = f"<tdm:policy>{_xml_escape(creator.ai_policy_url)}</tdm:policy>" if (creator.ai_policy_url and creator.any_reserved()) else ""

    xml = f"""<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about=""
    xmlns:dc="http://purl.org/dc/elements/1.1/"
    xmlns:photoshop="http://ns.adobe.com/photoshop/1.0/"
    xmlns:xmpRights="http://ns.adobe.com/xap/1.0/rights/"
    xmlns:Iptc4xmpCore="http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/"
    xmlns:iptcExt="http://iptc.org/std/iptc-extension/2008-02-29/"
    xmlns:plus="http://ns.useplus.org/ldf/xmp/1.0/"
    xmlns:tdm="https://www.w3.org/ns/tdmrep#">

    <xmpRights:Marked>True</xmpRights:Marked>
    {web}
    {credit}

    {creator_xml}

    <dc:rights>
      <rdf:Alt>
        <rdf:li xml:lang="x-default">{_xml_escape(creator.rights_text())}</rdf:li>
      </rdf:Alt>
    </dc:rights>

    <iptcExt:DataMining>{iptc_mining}</iptcExt:DataMining>
    <plus:DataMining>{plus_mining}</plus:DataMining>
    <tdm:reservation>{reservation}</tdm:reservation>
    {policy}

    {contact}
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
<?xpacket end="w"?>"""
    return xml.encode("utf-8")


def _exif_ascii(s: str) -> str:
    """EXIF text tags are ASCII by spec: '©' -> '(c)', 'Šarūnas' -> 'Sarunas'.
    The XMP copy keeps the exact Unicode text."""
    s = s.replace("©", "(c)").replace("℗", "(p)").replace("®", "(R)")
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c)).encode("ascii", "replace").decode()


def build_exif(creator: Creator) -> bytes | None:
    """A fresh EXIF block with only Artist and Copyright (what Windows/macOS show).
    Nothing from the source EXIF (camera, GPS) is carried over."""
    if not (creator.name or creator.copyright_notice or creator.rights_override):
        return None
    exif = Image.Exif()
    if creator.name:
        exif[0x013B] = _exif_ascii(creator.name)  # Artist
    exif[0x8298] = _exif_ascii(creator.rights_override or creator.copyright_notice
                               or f"© {creator.name}. All rights reserved.")  # Copyright
    return exif.tobytes()


def _generate_dev_credentials() -> tuple[bytes, bytes]:
    """Generate ephemeral C2PA development certificate chain and private key."""
    import datetime as dt
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    now = dt.datetime.now(dt.timezone.utc)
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

    pem = serialization.Encoding.PEM
    chain_bytes = leaf.public_bytes(pem) + ca.public_bytes(pem)
    key_bytes = signer_key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return chain_bytes, key_bytes


@lru_cache
def _credentials() -> tuple[bytes, bytes]:
    cert_b64 = None
    key_b64 = None
    cert_path = None
    key_path = None

    try:
        from app.config import settings
        cert_b64 = settings.c2pa_cert_base64 or os.environ.get("C2PA_CERT_BASE64")
        key_b64 = (settings.c2pa_private_key_base64.get_secret_value() if settings.c2pa_private_key_base64 else None) or os.environ.get("C2PA_PRIVATE_KEY_BASE64") or os.environ.get("C2PA_KEY_BASE64")
        cert_path = settings.c2pa_cert_path or os.environ.get("C2PA_CERT_PATH")
        key_path = settings.c2pa_key_path or os.environ.get("C2PA_KEY_PATH")
    except ImportError:
        cert_b64 = os.environ.get("C2PA_CERT_BASE64")
        key_b64 = os.environ.get("C2PA_PRIVATE_KEY_BASE64") or os.environ.get("C2PA_KEY_BASE64")
        cert_path = os.environ.get("C2PA_CERT_PATH")
        key_path = os.environ.get("C2PA_KEY_PATH")

    # 1. Base64 environment variables (ideal for Dokploy/cloud deployment)
    if cert_b64 and key_b64:
        import base64
        return base64.b64decode(cert_b64.strip()), base64.b64decode(key_b64.strip())

    # 2. File-based credentials
    if cert_path and key_path:
        cp = Path(cert_path)
        kp = Path(key_path)
        if not cp.is_file():
            alt_cp = Path(__file__).resolve().parents[2] / cp
            if alt_cp.is_file():
                cp = alt_cp
        if not kp.is_file():
            alt_kp = Path(__file__).resolve().parents[2] / kp
            if alt_kp.is_file():
                kp = alt_kp
        if cp.is_file() and kp.is_file():
            return cp.read_bytes(), kp.read_bytes()

    # 3. Fallback: auto-generate dev credentials so Dokploy deploys work out-of-the-box
    log.warning("C2PA credentials not found in env or disk. Auto-generating development signing credentials.")
    return _generate_dev_credentials()


def sign(asset: bytes, fmt: str, original: bytes, *, title: str, edits: list[str],
         creator: Creator = Creator()) -> bytes | None:
    """Embed a signed C2PA manifest. Returns None if the format can't carry one."""
    mime = MIME.get(fmt)
    if mime is None:
        return None
    chain, key = _credentials()
    manifest = {
        "claim_generator_info": [GENERATOR],
        "title": title,
        "assertions": [
            {"label": "c2pa.actions", "data": {"actions": [
                {"action": "c2pa.opened", "parameters": {"ingredientIds": ["original"]}},
                *({"action": "c2pa.edited", "description": e} for e in edits),
            ]}},
            # C2PA's own training/mining assertion, mirroring the XMP notice
            # C2PA's training/mining assertion, with the owner's exact per-use choices
            {"label": "c2pa.training-mining", "data": {"entries": {
                f"c2pa.{use}": {"use": value, **({"constraint_info": creator.ai_policy_url}
                                                 if creator.ai_policy_url and value == "notAllowed" else {})}
                for use, value in creator.ai_terms().items()
            }}},
        ],
    }
    # Thumbnails OFF: an ingredient thumbnail would embed a copy of the owner's unwatermarked original in metadata
    # This would allow users to extract the original and bypass watermarking
    settings = c2pa.Settings.from_dict({"builder": {"thumbnail": {"enabled": False}}})
    context = c2pa.ContextBuilder().with_settings(settings).build()
    signer = c2pa.Signer.from_info(c2pa.C2paSignerInfo(b"es256", chain, key, None))
    try:
        builder = c2pa.Builder(manifest, context)
        builder.add_ingredient(
            {"title": "original", "relationship": "parentOf", "label": "original", "instance_id": "original"},
            mime, io.BytesIO(original),
        )
        out = io.BytesIO()
        builder.sign(signer, mime, io.BytesIO(asset), out)
        return out.getvalue()
    finally:
        signer.close()


def _parents(reader, manifest: dict, depth: int = 0) -> list[dict]:
    """Walk parent ingredients' manifests (bounded), newest to oldest."""
    out = []
    if depth > 5:
        return out
    for ing in manifest.get("ingredients", []):
        label = ing.get("active_manifest")
        if ing.get("relationship") != "parentOf" or not label:
            continue
        parent = reader.get_manifest(label) or {}
        sig = parent.get("signature_info") or {}
        assertions = {a.get("label", ""): a.get("data") or {} for a in parent.get("assertions", [])}
        actions = next((d.get("actions", []) for lbl, d in assertions.items() if lbl.startswith("c2pa.actions")), [])
        out.append({
            "generator": (parent.get("claim_generator_info") or [{}])[0].get("name"),
            "title": parent.get("title"),
            "signed_by": sig.get("common_name") or sig.get("issuer"),
            "signed_at": sig.get("time"),
            "actions": [a.get("description") or a.get("action") for a in actions],
        })
        out.extend(_parents(reader, parent, depth + 1))
    return out


def read(asset: bytes, fmt: str | None) -> dict | None:
    """Summary of an embedded C2PA manifest, or None if there isn't one."""
    mime = MIME.get(fmt or "")
    if mime is None:
        return None
    try:
        reader = c2pa.Reader.try_create(mime, io.BytesIO(asset))
    except c2pa.C2paError:
        return None
    if reader is None:
        return None
    try:
        manifest = reader.get_active_manifest() or {}
        results = (reader.get_validation_results() or {}).get("activeManifest", {})
        sig = manifest.get("signature_info") or {}
        generator = (manifest.get("claim_generator_info") or [{}])[0]
        assertions = {a.get("label", ""): a.get("data") or {} for a in manifest.get("assertions", [])}
        actions = next((d.get("actions", []) for label, d in assertions.items() if label.startswith("c2pa.actions")), [])
        mining = assertions.get("c2pa.training-mining", {}).get("entries", {})
        return {
            "state": reader.get_validation_state(),
            # "untrusted" alone means valid but signed by a CA not on the C2PA trust list
            "issues": [f.get("code") for f in results.get("failure", [])],
            "checks_passed": [f.get("code") for f in results.get("success", [])],
            "generator": generator.get("name"),
            "generator_version": generator.get("version"),
            "title": manifest.get("title"),
            "signed_by": sig.get("issuer"),
            "signer_name": sig.get("common_name"),
            "algorithm": sig.get("alg"),
            "signed_at": sig.get("time"),
            "actions": [{"action": a.get("action"), "description": a.get("description")} for a in actions],
            "training_mining": {k.removeprefix("c2pa."): (v or {}).get("use") for k, v in mining.items()},
            "ingredients": [{"title": i.get("title"), "relationship": i.get("relationship")}
                            for i in manifest.get("ingredients", [])],
            # Earlier manifests this one builds on, oldest last: e.g. the original owner's
            # delivery, when someone re-shared a copy they received
            "history": _parents(reader, manifest),
        }
    finally:
        reader.close()
