import io
import time

import pytest
from images import encoded, jpeg, photo
from PIL import Image

from app.security import metadata, provenance, watermark
from app.security.provenance import Creator


def with_meta(creator: Creator, fmt: str = "JPEG") -> Image.Image:
    data = watermark.encode(photo(), fmt, xmp=provenance.build_xmp(creator), exif=provenance.build_exif(creator))
    return Image.open(io.BytesIO(data))


# --- Creator --------------------------------------------------------------------

ALL = ("ai_training", "ai_generative_training", "ai_inference", "data_mining")


@pytest.mark.parametrize("allowed, term", [
    ((), "DMI-PROHIBITED"),
    (ALL, "DMI-ALLOWED"),
    (("ai_inference", "data_mining"), "DMI-PROHIBITED-AIMLTRAINING"),
    (("ai_training",), "DMI-PROHIBITED-GENAIMLTRAINING"),
    (("ai_generative_training",), "DMI-PROHIBITED-SEECONSTRAINT"),
])
def test_plus_data_mining_term(allowed, term):
    c = Creator(**{u: "allowed" for u in allowed})
    assert c.plus_data_mining() == term


def test_everything_is_reserved_by_default():
    c = Creator()
    assert c.any_reserved()
    assert set(c.ai_terms().values()) == {"notAllowed"}
    assert not Creator(**{u: "allowed" for u in ALL}).any_reserved()


def test_rights_text_defaults():
    assert Creator().rights_text().startswith("All rights reserved. Licensed to the named recipient only.")
    assert "Article 4(3)" in Creator().rights_text()
    assert Creator(name="Ana").rights_text().startswith("© Ana. All rights reserved.")
    assert Creator(copyright_notice="© 2026 Studio").rights_text().startswith("© 2026 Studio")


def test_rights_text_lists_partial_reservations_and_policy():
    text = Creator(ai_inference="allowed", data_mining="allowed", ai_policy_url="https://a.com/ai").rights_text()
    assert "AI/ML training, generative AI training." in text
    assert "AI inference" not in text
    assert text.endswith("Licensing for AI/ML use: https://a.com/ai")


def test_rights_text_with_nothing_reserved():
    assert "Article 4(3)" not in Creator(**{u: "allowed" for u in ALL}).rights_text()


def test_rights_override_is_kept_verbatim_plus_reservation():
    assert Creator(rights_override="© Other").rights_text().startswith("© Other ")
    already = "© Other. Reserved under Article 4(3)."
    assert Creator(rights_override=already).rights_text() == already
    assert Creator(rights_override="© Other", **{u: "allowed" for u in ALL}).rights_text() == "© Other"


# --- XMP / EXIF writers and readers -----------------------------------------------

def test_xmp_roundtrip_through_a_jpeg():
    c = Creator(name="Ana Petrauskaitė", website="https://ana.lt", ai_policy_url="https://ana.lt/ai")
    xmp = metadata.read_xmp(with_meta(c))
    assert xmp["present"] and xmp["ai_opt_out"]
    f = xmp["fields"]
    assert f["Creator"] == "Ana Petrauskaitė"
    assert f["Credit"] == "Ana Petrauskaitė"
    assert f["Web statement"] == "https://ana.lt"
    assert f["Creator website"] == "https://ana.lt"
    assert f["Data mining"] == "DMI-PROHIBITED"
    assert f["TDM reservation"] == "1"
    assert f["Rights marked"] == "True"
    assert f["Rights"].startswith("© Ana Petrauskaitė.")


@pytest.mark.parametrize("fmt", ["PNG", "WEBP", "TIFF"])
def test_xmp_is_readable_from_other_formats(fmt):
    assert metadata.read_xmp(with_meta(Creator(name="Ana"), fmt))["fields"]["Creator"] == "Ana"


def test_xmp_escapes_user_text():
    c = Creator(name='Evil "<tag>" & co', website='https://x.com/"onload=')
    xml = provenance.build_xmp(c).decode()
    assert "<tag>" not in xml and '"onload=' not in xml
    assert metadata.read_xmp(with_meta(c))["fields"]["Creator"] == 'Evil "<tag>" & co'


def test_xmp_lists_publishers_and_no_opt_out_when_all_allowed():
    c = Creator(name="Ana", publishers=("Bob", "Cy"), **{u: "allowed" for u in ALL})
    xml = provenance.build_xmp(c).decode()
    assert "<dc:publisher><rdf:Bag><rdf:li>Bob</rdf:li><rdf:li>Cy</rdf:li>" in xml
    xmp = metadata.read_xmp(with_meta(c))
    assert not xmp["ai_opt_out"]
    assert xmp["fields"]["TDM reservation"] == "0"


def test_no_xmp():
    assert metadata.read_xmp(photo()) == {"present": False, "fields": {}, "ai_opt_out": False}


def test_xmp_values_are_length_capped():
    img = with_meta(Creator(name="A" * 1000))
    assert len(metadata.read_xmp(img)["fields"]["Creator"]) == metadata.MAX_VALUE + 1  # + "…"
    assert metadata.read_xmp(img, limit=2000)["fields"]["Creator"] == "A" * 1000


def test_exif_is_ascii_only():
    img = with_meta(Creator(name="Šarūnas", copyright_notice="© 2026 Šarūnas"))
    fields = metadata.read_exif(img)["fields"]
    assert fields["Artist"] == "Sarunas"
    assert fields["Copyright"] == "(c) 2026 Sarunas"


def test_build_exif_needs_something_to_say():
    assert provenance.build_exif(Creator()) is None
    assert provenance.build_exif(Creator(rights_override="© X")) is not None


def test_read_exif_reports_gps_and_other_tags():
    exif = Image.Exif()
    exif[0x010F] = "Canon"
    exif[0x0112] = 1  # Orientation (not a shown field)
    exif.get_ifd(0x8825)[2] = (54.0, 41.0, 0.0)  # GPSLatitude
    img = Image.open(io.BytesIO(encoded(photo(), "JPEG", exif=exif.tobytes())))
    info = metadata.read_exif(img)
    assert info["present"] and info["gps"]
    assert info["fields"]["Camera make"] == "Canon"
    assert "Orientation" in info["other_tags"]


def test_read_exif_on_a_clean_image():
    info = metadata.read_exif(photo())
    assert info == {"present": False, "fields": {}, "gps": False, "tag_count": 0, "other_tags": []}


def test_clip():
    assert metadata._clip(b"abc\x00 ") == "abc"
    assert metadata._clip("x" * 400) == "x" * 300 + "…"


# --- C2PA ---------------------------------------------------------------------

def test_c2pa_sign_and_read_roundtrip():
    original = jpeg()
    asset = watermark.encode(photo(), "JPEG")
    creator = Creator(name="Ana", ai_inference="allowed", ai_policy_url="https://a.com/ai")
    signed = provenance.sign(asset, "JPEG", original, title="bride.jpg", edits=["Watermark"], creator=creator)
    info = provenance.read(signed, "JPEG")
    assert info["generator"] == "CyberShield Transfer"
    assert info["title"] == "bride.jpg"
    assert [a["action"] for a in info["actions"]] == ["c2pa.opened", "c2pa.edited"]
    assert info["actions"][1]["description"] == "Watermark"
    assert info["training_mining"]["ai_inference"] == "allowed"
    assert info["training_mining"]["ai_training"] == "notAllowed"
    assert info["ingredients"] == [{"title": "original", "relationship": "parentOf"}]
    # Signed by a test CA that isn't on the C2PA trust list
    assert "signingCredential.untrusted" in info["issues"]


def test_c2pa_signed_file_is_valid_until_its_pixels_change():
    signed = provenance.sign(watermark.encode(photo(), "JPEG"), "JPEG", jpeg(), title="t", edits=[])
    assert provenance.read(signed, "JPEG")["state"] == "Valid"
    tampered = bytearray(signed)
    tampered[-200] ^= 0xFF  # a byte of image data, after the manifest
    info = provenance.read(bytes(tampered), "JPEG")
    assert info["state"] == "Invalid"
    assert "assertion.dataHash.mismatch" in info["issues"]


def test_c2pa_read_without_manifest_or_for_unknown_formats():
    assert provenance.read(jpeg(), "JPEG") is None
    assert provenance.read(b"BM...", "BMP") is None
    assert provenance.read(jpeg(), None) is None


def test_c2pa_sign_skips_formats_without_manifest_support():
    assert provenance.sign(b"x", "BMP", b"x", title="t", edits=[]) is None


def test_c2pa_missing_credentials(monkeypatch):
    from app.config import settings
    provenance._credentials.cache_clear()
    monkeypatch.setattr(settings, "c2pa_cert_base64", None)
    monkeypatch.setattr(settings, "c2pa_private_key_base64", None)
    monkeypatch.delenv("C2PA_CERT_BASE64", raising=False)
    monkeypatch.delenv("C2PA_PRIVATE_KEY_BASE64", raising=False)
    monkeypatch.delenv("C2PA_KEY_BASE64", raising=False)
    monkeypatch.setattr(settings, "c2pa_cert_path", "missing.pem")
    try:
        with pytest.raises(RuntimeError, match="not found"):
            provenance.sign(jpeg(), "JPEG", jpeg(), title="t", edits=[])
    finally:
        provenance._credentials.cache_clear()


# --- crafted XMP stays cheap (read on every trace and in inherit_credit) -----------------

def _with_raw_xmp(xmp: str) -> Image.Image:
    img = Image.new("RGB", (8, 8))
    img.info["xmp"] = xmp.encode()
    return img


def _filler(unit: str) -> str:
    """`unit` repeated to just under the read cap."""
    return unit * (metadata.MAX_KEPT_XMP // len(unit) - 1)


@pytest.mark.parametrize("crafted", [
    _filler("<dc:creator "),                    # repeated open tags that never close their ">"
    _filler("<dc:creator>x"),                   # repeated open tags with no close tag
    _filler('dc:creator="'),                    # repeated unterminated attribute values
    "<dc:creator>" + _filler("<rdf:li ") + "</dc:creator>",   # unclosed rdf:li inside a body
    "<dc:creator>" + _filler("<") + "</dc:creator>",          # stray "<" inside a body
    _filler(" "),                               # long whitespace run
], ids=["unclosed-open", "no-close", "unterminated-attr", "unclosed-li", "stray-lt", "spaces"])
def test_read_xmp_is_linear_on_crafted_packets(crafted):
    started = time.perf_counter()
    metadata.read_xmp(_with_raw_xmp(crafted))
    assert time.perf_counter() - started < 1.0


def test_read_xmp_finds_a_value_after_unclosed_and_self_closing_tags():
    xmp = ('<dc:creator <dc:creator/> <dc:creator>' + "x" * (metadata.MAX_ELEMENT_BODY + 1) + "</dc:creator>"
           '<dc:creator><rdf:Seq><rdf:li xml:lang="x">Ana &amp; Co</rdf:li></rdf:Seq></dc:creator>'
           "<dc:rights><rdf:Alt><b>All</b> rights</rdf:Alt></dc:rights>")
    fields = metadata.read_xmp(_with_raw_xmp(xmp))["fields"]
    assert fields["Creator"] == "Ana & Co" and fields["Rights"] == "All rights"


def test_read_xmp_reads_at_most_the_kept_size():
    xmp = " " * metadata.MAX_KEPT_XMP + '<x dc:creator="Late"/>'
    assert "Creator" not in metadata.read_xmp(_with_raw_xmp(xmp))["fields"]


def test_read_xmp_skips_an_open_tag_with_over_256_chars_of_attributes():
    long_attrs = 'x="' + "a" * 300 + '"'
    xmp = f"<dc:creator {long_attrs}>Hidden</dc:creator><dc:rights>Kept</dc:rights>"
    fields = metadata.read_xmp(_with_raw_xmp(xmp))["fields"]
    assert "Creator" not in fields and fields["Rights"] == "Kept"


def test_read_xmp_rdf_li_with_nested_markup_falls_back_to_stripping_the_body():
    xmp = "<dc:creator><rdf:Seq><rdf:li>Ana <b>Bold</b></rdf:li></rdf:Seq></dc:creator>"
    assert metadata.read_xmp(_with_raw_xmp(xmp))["fields"]["Creator"] == "Ana Bold"
