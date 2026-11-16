"""EXIF Orientation (H-07): an upload is turned upright once, right after decoding, so
working copies, thumbnails, proofs and released originals all show the picture the way
the camera meant it, report upright sizes, and never carry an Orientation tag that would
make a viewer rotate it a second time."""
import io
import time

import numpy as np
import pytest
from images import photo
from PIL import Image, ImageOps
from PIL.PngImagePlugin import PngInfo

from app.jobs import ingest
from app.security import delivery, metadata, watermark

KEY = b"test-key"
MARK = bytes.fromhex("0123456789abcdef")
ORIENTATION = 0x0112
ARTIST = 0x013B
ICC = b"fake-icc-profile-for-tests"
XMP = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
       b'<rdf:Description xmlns:tiff="http://ns.adobe.com/tiff/1.0/" tiff:Orientation="6"/>'
       b"</rdf:RDF></x:xmpmeta>")

# Stored pixel grid is landscape (W x H) with a red block in its top-left corner.
W, H = 512, 384
# Where that block must appear once the image is shown upright
EXPECTED_CORNER = {6: "top-right", 3: "bottom-right", 8: "bottom-left"}


def _oriented_jpeg(orientation: int, *, xmp: bytes | None = None) -> bytes:
    img = photo(W, H)
    img.paste((255, 0, 0), (0, 0, W // 4, H // 4))
    exif = Image.Exif()
    exif[ORIENTATION] = orientation
    exif[ARTIST] = "Jane Doe"
    kw = {"exif": exif.tobytes(), "icc_profile": ICC, "quality": 95}
    if xmp:
        kw["xmp"] = xmp
    buf = io.BytesIO()
    img.save(buf, "JPEG", **kw)
    return buf.getvalue()


def _corner_box(size: tuple[int, int], corner: str) -> tuple[int, int, int, int]:
    w, h = size
    cw, ch = w // 10, h // 10
    left = 0 if "left" in corner else w - cw
    top = 0 if "top" in corner else h - ch
    return left, top, left + cw, top + ch


def _red_corners(img: Image.Image) -> list[str]:
    """The corners whose patch is clearly red."""
    rgb = img.convert("RGB")
    found = []
    for corner in ("top-left", "top-right", "bottom-left", "bottom-right"):
        r, g, b = np.asarray(rgb.crop(_corner_box(rgb.size, corner)), dtype=float).reshape(-1, 3).mean(axis=0)
        if r - max(g, b) > 60:
            found.append(corner)
    return found


def _decoded(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data))
    img.load()
    return img


def _xmp_bytes(img: Image.Image) -> bytes:
    xmp = img.info.get("xmp") or getattr(img, "tag_v2", {}).get(700) or b""
    return xmp if isinstance(xmp, bytes) else str(xmp).encode()


def _assert_no_orientation(data: bytes) -> None:
    img = _decoded(data)
    assert img.getexif().get(ORIENTATION) is None
    assert ORIENTATION not in getattr(img, "tag_v2", {})
    assert b"tiff:Orientation" not in _xmp_bytes(img)


def _oriented_tiff(orientation: int | None, *, xmp: bytes | None = None) -> bytes:
    img = photo(W, H)
    img.paste((255, 0, 0), (0, 0, W // 4, H // 4))
    tags = {}
    if orientation is not None:
        tags.update({ORIENTATION: orientation, ARTIST: "Jane Doe"})
    if xmp:
        tags[700] = xmp
    buf = io.BytesIO()
    img.save(buf, "TIFF", tiffinfo=tags)
    return buf.getvalue()


# --- the helper ------------------------------------------------------------------------

@pytest.mark.parametrize("orientation", [6, 3, 8])
def test_upright_rotates_in_place_and_keeps_format_and_profile(orientation):
    img = watermark.load(_oriented_jpeg(orientation))
    out = watermark.upright(img)
    assert out is img and img.format == "JPEG" and img.info.get("icc_profile") == ICC
    assert img.size == ((H, W) if orientation in (6, 8) else (W, H))
    assert _red_corners(img) == [EXPECTED_CORNER[orientation]]
    assert img.getexif().get(ORIENTATION) is None


def test_upright_leaves_an_unrotated_image_alone():
    img = watermark.load(_oriented_jpeg(1))
    assert watermark.upright(img).size == (W, H)
    assert _red_corners(img) == ["top-left"]


def test_upright_survives_malformed_exif(monkeypatch):
    def broken(*_a, **_k):
        raise SyntaxError("corrupt EXIF")
    monkeypatch.setattr(ImageOps, "exif_transpose", broken)
    img = watermark.load(_oriented_jpeg(6))
    assert watermark.upright(img).size == (W, H)  # decoded grid kept, no exception


# --- every pipeline that derives output from an upload --------------------------------

@pytest.mark.parametrize("orientation", [6, 3, 8])
def test_working_copy_and_thumbnail_are_upright(orientation):
    data, img = delivery.working_copy(_oriented_jpeg(orientation, xmp=XMP))
    upright_size = (H, W) if orientation in (6, 8) else (W, H)
    assert img.size == upright_size
    stored = _decoded(data)
    assert stored.size == upright_size and _red_corners(stored) == [EXPECTED_CORNER[orientation]]
    assert stored.info.get("icc_profile") == ICC
    assert stored.getexif().get(ARTIST) == "Jane Doe"  # credit still kept
    _assert_no_orientation(data)

    thumb = _decoded(ingest._thumbnail(img))
    assert thumb.width < thumb.height if orientation in (6, 8) else thumb.width > thumb.height
    assert _red_corners(thumb) == [EXPECTED_CORNER[orientation]]
    assert thumb.getexif().get(ORIENTATION) is None


@pytest.mark.parametrize("orientation", [6, 8])
def test_released_original_is_upright_with_upright_logged_size(orientation):
    copy = delivery.recipient_copy(_oriented_jpeg(orientation), proof=False, recipient="c@mail.com",
                                   mark=MARK, key=KEY, file_name="portrait.jpg")
    out = _decoded(copy.data)
    assert (copy.width, copy.height) == out.size == (H, W)  # what watermark_log records
    assert _red_corners(out) == [EXPECTED_CORNER[orientation]]
    _assert_no_orientation(copy.data)
    assert watermark.extract(out, KEY) == MARK


def test_proof_from_the_working_copy_is_upright():
    base, _ = delivery.working_copy(_oriented_jpeg(6))
    copy = delivery.recipient_copy(base, proof=True, recipient="c@mail.com", mark=MARK, key=KEY,
                                   file_name="portrait.jpg", proof_px=300)
    out = _decoded(copy.data)
    assert (copy.width, copy.height) == out.size and out.width < out.height
    assert _red_corners(out) == ["top-right"]
    _assert_no_orientation(copy.data)


# --- TIFF: Pillow turns it while loading; the writer must not re-emit the source tags ----

def test_tiff_working_copy_and_proof_are_upright_without_orientation():
    data, img = delivery.working_copy(_oriented_tiff(6, xmp=XMP))
    stored = _decoded(data)
    assert img.size == stored.size == (H, W)
    assert _red_corners(stored) == ["top-right"]
    assert stored.tag_v2.get(ARTIST) == "Jane Doe"  # credit kept, now actually written
    _assert_no_orientation(data)

    copy = delivery.recipient_copy(data, proof=True, recipient="c@mail.com", mark=MARK, key=KEY,
                                   file_name="portrait.tif", proof_px=300)
    out = _decoded(copy.data)
    assert (copy.width, copy.height) == out.size and out.width < out.height
    assert _red_corners(out) == ["top-right"]
    _assert_no_orientation(copy.data)


def test_plain_tiff_without_xmp_or_exif_is_processed():
    data, img = delivery.working_copy(_oriented_tiff(None))
    assert img.size == _decoded(data).size == (W, H)
    _assert_no_orientation(data)


def test_credit_blocks_strip_xmp_orientation_in_both_forms():
    elem = XMP.replace(b' tiff:Orientation="6"/>', b"><tiff:Orientation>8</tiff:Orientation></rdf:Description>")
    for xmp in (XMP, elem):
        img = watermark.load(_oriented_jpeg(1, xmp=xmp))
        kept, _ = metadata.credit_blocks(img)
        assert kept and b"Orientation" not in kept and b"rdf:Description" in kept


def test_credit_blocks_strip_single_quoted_orientation_but_not_lookalikes():
    single = XMP.replace(b'tiff:Orientation="6"', b"tiff:Orientation='6'")
    img = watermark.load(_oriented_jpeg(1, xmp=single))
    kept, _ = metadata.credit_blocks(img)
    assert b"Orientation" not in kept
    lookalike = 'x mytiff:Orientation="6" <a:tiff:Orientation>3</a:tiff:Orientation>'
    assert metadata._strip_xmp_orientation(lookalike) == lookalike


@pytest.mark.parametrize("crafted", [
    " " * 200_000,                                         # long whitespace run
    " tiff:Orientation" + " " * 200_000,                   # attribute with no "=" or value
    ' tiff:Orientation="' + "6" * 200_000,                 # unterminated attribute value
    " tiff:Orientation='" * 10_000,                        # many unterminated attributes
    "<tiff:Orientation" + " " * 200_000,                   # unterminated element tag
    "<tiff:Orientation>" * 10_000,                         # many unterminated elements
], ids=["spaces", "no-value", "unterminated-attr", "many-attrs", "unterminated-tag", "many-elements"])
def test_xmp_orientation_strip_is_linear_on_crafted_packets(crafted):
    started = time.perf_counter()
    metadata._strip_xmp_orientation(crafted)
    assert time.perf_counter() - started < 1.0


def test_credit_blocks_drop_oversized_xmp_instead_of_processing_it():
    # Compressed iTXt: a small upload that inflates to a large XMP packet
    big = XMP.replace(b"</rdf:RDF>", b" " * (metadata.MAX_KEPT_XMP + 1) + b"</rdf:RDF>").decode()
    info = PngInfo()
    info.add_itxt("XML:com.adobe.xmp", big, zip=True)
    exif = Image.Exif()
    exif[ARTIST] = "Jane Doe"
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), "white").save(buf, "PNG", pnginfo=info, exif=exif.tobytes())
    assert len(buf.getvalue()) < metadata.MAX_KEPT_XMP
    img = watermark.load(buf.getvalue())
    kept, kept_exif = metadata.credit_blocks(img)
    assert kept is None and kept_exif is not None  # the EXIF credit is still kept


def test_tiff_working_copy_keeps_its_dpi():
    img = photo(W, H)
    buf = io.BytesIO()
    img.save(buf, "TIFF", dpi=(300, 300), tiffinfo={ORIENTATION: 6})
    data, _ = delivery.working_copy(buf.getvalue())
    dpi = _decoded(data).info.get("dpi")
    assert dpi and round(float(dpi[0])) == 300 and round(float(dpi[1])) == 300
    _assert_no_orientation(data)
