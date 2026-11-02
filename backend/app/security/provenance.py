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
import base64
import io
import logging
import os
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from xml.sax.saxutils import escape  # nosec B406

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

    def _reserved_labels(self) -> list[str]:
        labels = (
            ("ai_training", "AI/ML training"),
            ("ai_generative_training", "generative AI training"),
            ("ai_inference", "AI inference"),
            ("data_mining", "other text and data mining"),
        )
        return [label for use, label in labels if getattr(self, use) == "notAllowed"]

    def _default_notice(self) -> str:
        if self.copyright_notice:
            return self.copyright_notice
        if self.name:
            return f"© {self.name}. All rights reserved."
        return "All rights reserved."

    def _build_standard_rights(self) -> str:
        text = f"{self._default_notice()} Licensed to the named recipient only."
        reserved = self._reserved_labels()
        if len(reserved) == len(AI_USES):
            text += f" {TDM_RESERVATION}"
        elif reserved:
            text += (" The rights holder expressly reserves the following uses under Article 4(3) of "
                     f"Directive (EU) 2019/790: {', '.join(reserved)}.")
        if self.ai_policy_url:
            text += f" Licensing for AI/ML use: {self.ai_policy_url}"
        return text

    def rights_text(self) -> str:
        if self.rights_override:
            override = self.rights_override
            if self.any_reserved() and "Article 4(3)" not in override:
                return f"{override} {TDM_RESERVATION}"
            return override
        return self._build_standard_rights()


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


def _has_exif_metadata(creator: Creator) -> bool:
    if creator.name:
        return True
    if creator.copyright_notice:
        return True
    return bool(creator.rights_override)


def build_exif(creator: Creator) -> bytes | None:
    """A fresh EXIF block with only Artist and Copyright (what Windows/macOS show).
    Nothing from the source EXIF (camera, GPS) is carried over."""
    if not _has_exif_metadata(creator):
        return None
    exif = Image.Exif()
    if creator.name:
        exif[0x013B] = _exif_ascii(creator.name)  # Artist
    copyright_text = (
        creator.rights_override
        or creator.copyright_notice
        or f"© {creator.name}. All rights reserved."
    )
    exif[0x8298] = _exif_ascii(copyright_text)  # Copyright
    return exif.tobytes()


def _load_c2pa_config() -> tuple[str | None, str | None, str | None, str | None]:
    cert_b64 = os.environ.get("C2PA_CERT_BASE64")
    key_b64 = os.environ.get("C2PA_PRIVATE_KEY_BASE64") or os.environ.get("C2PA_KEY_BASE64")
    cert_path = os.environ.get("C2PA_CERT_PATH")
    key_path = os.environ.get("C2PA_KEY_PATH")
    try:
        from app.config import settings
        cert_b64 = settings.c2pa_cert_base64 or cert_b64
        if settings.c2pa_private_key_base64:
            key_b64 = settings.c2pa_private_key_base64.get_secret_value()
        cert_path = settings.c2pa_cert_path or cert_path
        key_path = settings.c2pa_key_path or key_path
    except ImportError:
        pass
    return cert_b64, key_b64, cert_path, key_path


def _resolve_c2pa_file(path_str: str) -> Path | None:
    p = Path(path_str)
    if p.is_file():
        return p
    alt = Path(__file__).resolve().parents[2] / p
    return alt if alt.is_file() else None


def _load_file_credentials(cert_path: str | None, key_path: str | None) -> tuple[bytes, bytes]:
    if not cert_path or not key_path:
        raise RuntimeError(
            "Missing C2PA configuration: C2PA_CERT_BASE64/C2PA_PRIVATE_KEY_BASE64 "
            "or C2PA_CERT_PATH/C2PA_KEY_PATH must be set in .env"
        )
    cp = _resolve_c2pa_file(cert_path)
    kp = _resolve_c2pa_file(key_path)
    if not cp or not kp:
        raise RuntimeError(f"C2PA key/cert file not found: cert='{cert_path}' key='{key_path}'")
    return cp.read_bytes(), kp.read_bytes()


@lru_cache
def _credentials() -> tuple[bytes, bytes]:
    cert_b64, key_b64, cert_path, key_path = _load_c2pa_config()
    # 1. Base64 environment variables (for Dokploy and cloud environments)
    if cert_b64 and key_b64:
        return base64.b64decode(cert_b64.strip()), base64.b64decode(key_b64.strip())
    # 2. File-based credentials (for local development)
    return _load_file_credentials(cert_path, key_path)


def _extract_sign_args(args: tuple, kwargs: dict):
    asset = args[0] if args else kwargs.get("asset", b"")
    fmt = args[1] if len(args) > 1 else kwargs.get("fmt", "")
    original = args[2] if len(args) > 2 else kwargs.get("original", b"")
    title = kwargs.get("title", "")
    edits = kwargs.get("edits") or []
    creator = kwargs.get("creator") or Creator()
    return asset, fmt, original, title, edits, creator


def _build_manifest(title: str, edits: list[str], creator: Creator) -> dict:
    entries = {
        f"c2pa.{use}": {
            "use": value,
            **({"constraint_info": creator.ai_policy_url}
               if creator.ai_policy_url and value == "notAllowed" else {})
        }
        for use, value in creator.ai_terms().items()
    }
    actions = [
        {"action": "c2pa.opened", "parameters": {"ingredientIds": ["original"]}},
        *({"action": "c2pa.edited", "description": e} for e in edits),
    ]
    return {
        "claim_generator_info": [GENERATOR],
        "title": title,
        "assertions": [
            {"label": "c2pa.actions", "data": {"actions": actions}},
            {"label": "c2pa.training-mining", "data": {"entries": entries}},
        ],
    }


@dataclass(frozen=True)
class SignAssets:
    asset: bytes
    original: bytes


def _embed_c2pa(signer, mime: str, manifest: dict, assets: SignAssets) -> bytes:
    # Thumbnails OFF: an ingredient thumbnail would embed a copy of the owner's unwatermarked original in metadata
    settings = c2pa.Settings.from_dict({"builder": {"thumbnail": {"enabled": False}}})
    context = c2pa.ContextBuilder().with_settings(settings).build()
    builder = c2pa.Builder(manifest, context)
    builder.add_ingredient(
        {"title": "original", "relationship": "parentOf", "label": "original", "instance_id": "original"},
        mime, io.BytesIO(assets.original),
    )
    out = io.BytesIO()
    builder.sign(signer, mime, io.BytesIO(assets.asset), out)
    return out.getvalue()


def sign(*args, **kwargs) -> bytes | None:
    """Embed a signed C2PA manifest. Returns None if the format can't carry one."""
    asset, fmt, original, title, edits, creator = _extract_sign_args(args, kwargs)
    mime = MIME.get(fmt)
    if mime is None:
        return None
    chain, key = _credentials()
    manifest = _build_manifest(title, edits, creator)
    signer = c2pa.Signer.from_info(c2pa.C2paSignerInfo(b"es256", chain, key, None))
    assets = SignAssets(asset=asset, original=original)
    try:
        return _embed_c2pa(signer, mime, manifest, assets)
    finally:
        signer.close()


def _extract_parent_actions(parent: dict) -> list[str]:
    assertions = {a.get("label", ""): a.get("data") or {} for a in parent.get("assertions", [])}
    actions = next((d.get("actions", []) for lbl, d in assertions.items() if lbl.startswith("c2pa.actions")), [])
    return [a.get("description") or a.get("action") for a in actions]


def _format_parent_summary(parent: dict) -> dict:
    sig = parent.get("signature_info") or {}
    generator_info = parent.get("claim_generator_info") or [{}]
    return {
        "generator": generator_info[0].get("name"),
        "title": parent.get("title"),
        "signed_by": sig.get("common_name") or sig.get("issuer"),
        "signed_at": sig.get("time"),
        "actions": _extract_parent_actions(parent),
    }


def _is_parent_ingredient(ing: dict) -> bool:
    if ing.get("relationship") != "parentOf":
        return False
    return bool(ing.get("active_manifest"))


def _parents(reader, manifest: dict, depth: int = 0) -> list[dict]:
    """Walk parent ingredients' manifests (bounded), newest to oldest."""
    if depth > 5:
        return []
    out = []
    for ing in manifest.get("ingredients", []):
        if not _is_parent_ingredient(ing):
            continue
        label = ing.get("active_manifest")
        parent = reader.get_manifest(label) or {}
        out.append(_format_parent_summary(parent))
        out.extend(_parents(reader, parent, depth + 1))
    return out


def _build_reader(asset: bytes, fmt: str | None):
    mime = MIME.get(fmt or "")
    if mime is None:
        return None
    try:
        return c2pa.Reader.try_create(mime, io.BytesIO(asset))
    except c2pa.C2paError:
        return None


def _extract_claim_actions(assertions: dict) -> list[dict]:
    actions = next((d.get("actions", []) for label, d in assertions.items() if label.startswith("c2pa.actions")), [])
    return [{"action": a.get("action"), "description": a.get("description")} for a in actions]


def _extract_mining_terms(assertions: dict) -> dict[str, str]:
    mining = assertions.get("c2pa.training-mining", {}).get("entries", {})
    return {k.removeprefix("c2pa."): (v or {}).get("use") for k, v in mining.items()}


def _extract_ingredients(manifest: dict) -> list[dict]:
    return [{"title": i.get("title"), "relationship": i.get("relationship")}
            for i in manifest.get("ingredients", [])]


def _extract_manifest_summary(reader, manifest: dict, results: dict) -> dict:
    sig = manifest.get("signature_info") or {}
    generator = (manifest.get("claim_generator_info") or [{}])[0]
    assertions = {a.get("label", ""): a.get("data") or {} for a in manifest.get("assertions", [])}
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
        "actions": _extract_claim_actions(assertions),
        "training_mining": _extract_mining_terms(assertions),
        "ingredients": _extract_ingredients(manifest),
        "history": _parents(reader, manifest),
    }


def read(asset: bytes, fmt: str | None) -> dict | None:
    """Summary of an embedded C2PA manifest, or None if there isn't one."""
    reader = _build_reader(asset, fmt)
    if reader is None:
        return None
    try:
        manifest = reader.get_active_manifest() or {}
        results = (reader.get_validation_results() or {}).get("activeManifest", {})
        return _extract_manifest_summary(reader, manifest, results)
    finally:
        reader.close()
