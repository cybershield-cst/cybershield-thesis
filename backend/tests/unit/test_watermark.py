import io

import cv2
import numpy as np
import pytest
from images import encoded, jpeg, photo, png
from PIL import Image

from app.security import watermark as wm

KEY = b"test-key"
MARK = bytes.fromhex("0123456789abcdef")


# --- payload --------------------------------------------------------------------

def test_payload_is_mark_plus_rs_and_decodes_back():
    bits = wm._payload_bits(MARK)
    assert len(bits) == wm.N_BITS == 112
    assert wm._decode_bits(bits) == MARK


def test_payload_reed_solomon_self_heals_corrupted_bits():
    bits = wm._payload_bits(MARK).copy()
    # Flip bits across 2 corrupted bytes (within Reed-Solomon 4-parity / 2-byte correction capacity)
    bits[3] ^= 1
    bits[42] ^= 1
    assert wm._decode_bits(bits) == MARK


def test_payload_fails_when_corruption_exceeds_rs_capacity():
    bits = wm._payload_bits(MARK).copy()
    # Flip bits across 3 distinct bytes (exceeds 2-byte error correction capacity)
    bits[2] ^= 1
    bits[18] ^= 1
    bits[34] ^= 1
    assert wm._decode_bits(bits) is None


def test_block_map_is_keyed_and_balanced():
    a = wm._block_bit_map(1120, KEY)
    assert np.array_equal(a, wm._block_bit_map(1120, KEY))
    assert not np.array_equal(a, wm._block_bit_map(1120, b"other"))
    assert np.bincount(a, minlength=wm.N_BITS).min() == 10  # every bit repeated equally


def test_capacity():
    assert not wm.capacity_ok(64, 64)
    assert wm.capacity_ok(256, 256)
    assert wm._coarse_factors(2048, 1536) == [4, 3, 2]
    assert wm._coarse_factors(256, 256) == []


# --- opening untrusted files ----------------------------------------------------

def test_open_image_rejects_non_images():
    with pytest.raises(wm.UnsupportedImage) as exc_info:
        wm.open_image(b"this is not an image")
    assert "Cannot identify image" in str(exc_info.value)
    assert "BytesIO" not in str(exc_info.value)


def test_open_image_only_uses_allowed_decoders():
    with pytest.raises(wm.UnsupportedImage):
        wm.open_image(png(), formats=("JPEG",))


def test_open_image_rejects_unknown_format_names():
    with pytest.raises(wm.UnsupportedImage, match="no decoder"):
        wm.open_image(png(), formats=("NOPE",))


def test_open_image_rejects_huge_images_from_the_header(monkeypatch):
    monkeypatch.setattr(wm, "MAX_PIXELS", 100 * 100)
    with pytest.raises(wm.UnsupportedImage, match="MP limit"):
        wm.open_image(png(200, 200))


def test_load_rejects_truncated_files():
    data = jpeg()
    with pytest.raises(wm.UnsupportedImage):
        wm.load(data[: len(data) // 3])


def test_load_keeps_the_source_format():
    assert wm.load(jpeg()).format == "JPEG"
    assert wm.load(png()).format == "PNG"


# --- embed / extract ------------------------------------------------------------

@pytest.mark.parametrize("strength", ["strong", "gentle"])
def test_embed_then_extract_png(strength):
    marked = wm.embed(png(), MARK, KEY, strength)
    assert wm.load(marked).format == "PNG"
    assert wm.extract(marked, KEY) == MARK


def test_mark_survives_jpeg_recompression():
    marked = wm.load(wm.embed(png(), MARK, KEY))
    assert wm.extract(encoded(marked, "JPEG", quality=80), KEY) == MARK


def test_wrong_key_reads_nothing():
    assert wm.extract(wm.embed(png(), MARK, KEY), b"another-key") is None


def test_unmarked_image_reads_nothing():
    assert wm.extract(png(), KEY) is None


def test_downscaled_copy_is_found_by_resync_to_the_delivered_size():
    marked = wm.load(wm.embed(png(1024, 768), MARK, KEY))
    small = encoded(marked.resize((512, 384), Image.Resampling.LANCZOS), "JPEG", quality=90)
    assert wm.extract(small, KEY, sizes=[(1024, 768)]) == MARK


def test_resync_only_tries_sizes_with_the_same_aspect_ratio(monkeypatch):
    tried = []
    real = wm._extract_at
    monkeypatch.setattr(wm, "_extract_at", lambda y, key, valid=None: (tried.append(y.shape), real(y, key, valid))[1])
    wm.extract(png(512, 384), KEY, sizes=[(1000, 1000), (1024, 768), (1024, 768), (512, 384)])
    # as-is, then 1024x768 once; the square size and the duplicates are skipped
    assert tried == [(384, 512), (768, 1024)]


def test_embedding_barely_changes_the_picture():
    original = np.asarray(photo(), dtype=np.float64)
    marked = np.asarray(wm.embed_image(photo(), MARK, KEY, "gentle"), dtype=np.float64)
    psnr = 10 * np.log10(255 ** 2 / np.mean((original - marked) ** 2))
    assert psnr > 30


def test_gentle_changes_flat_areas_less_than_strong():
    flat = Image.new("RGB", (512, 384), (120, 140, 160))
    base = np.asarray(flat, dtype=np.float64)
    strong = np.abs(np.asarray(wm.embed_image(flat, MARK, KEY, "strong"), dtype=np.float64) - base).mean()
    gentle = np.abs(np.asarray(wm.embed_image(flat, MARK, KEY, "gentle"), dtype=np.float64) - base).mean()
    assert gentle < strong


def test_mark_must_be_8_bytes():
    with pytest.raises(ValueError):
        wm.embed_image(photo(), b"short", KEY)


def test_too_small_images_are_refused():
    with pytest.raises(wm.UnsupportedImage, match="too small"):
        wm.embed_image(photo(64, 64), MARK, KEY)


@pytest.mark.parametrize("mode", ["L", "RGBA", "LA"])
def test_other_colour_modes_keep_their_mode_and_alpha(mode):
    img = photo(mode=mode)
    if "A" in mode:
        alpha = Image.linear_gradient("L").resize(img.size)
        img.putalpha(alpha)
    out = wm.embed_image(img, MARK, KEY)
    assert out.mode == mode
    if "A" in mode:
        assert np.array_equal(np.asarray(out.getchannel("A")), np.asarray(img.getchannel("A")))
    assert wm.extract(encoded(out, "PNG"), KEY) == MARK


def test_texture_mask_matches_reference_local_std():
    y = np.asarray(photo(120, 90).convert("L"), dtype=np.float32)
    mask = wm._texture_mask(y)
    assert mask.shape == y.shape
    assert mask.min() >= wm.MASK_FLOOR and mask.max() <= 1.0
    # Independent reference: std over each (2r+1)^2 window of the edge-padded plane
    r = wm.MASK_RADIUS
    windows = np.lib.stride_tricks.sliding_window_view(np.pad(y.astype(np.float64), r, mode="edge"), (2 * r + 1,) * 2)
    expected = np.clip(windows.std(axis=(-2, -1)) / wm.MASK_TEXTURE, wm.MASK_FLOOR, 1.0)
    assert np.allclose(mask, expected, atol=1e-3)


def test_coefs_match_full_2d_dct():
    blocks = np.random.default_rng(0).uniform(0, 255, (50, wm.BLOCK, wm.BLOCK)).astype(np.float32)
    full = wm._C @ blocks @ wm._C.T  # full 8x8 DCT of every block
    coefs = wm._coefs(blocks)
    for i, (u, v) in enumerate(wm.COEFS):
        assert np.allclose(coefs[:, i], full[:, u, v], atol=1e-3)
        assert np.allclose(full[:, u, v], [cv2.dct(b)[u, v] for b in blocks], atol=1e-3)


def test_margin_matches_lattice_distances():
    c = np.random.default_rng(0).uniform(-500, 500, 10_000).astype(np.float32)
    for step in (7.3, 20.0):
        d0 = np.abs(c - wm._lattice(c, np.zeros_like(c), step))
        d1 = np.abs(c - wm._lattice(c, np.ones_like(c), step))
        assert np.allclose(wm._margin(c, step), d0 - d1, atol=1e-3)


# --- encoding -------------------------------------------------------------------

@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP", "TIFF", "BMP"])
def test_encode_each_format(fmt):
    out = wm.encode(photo(), fmt, xmp=b"<x:xmpmeta/>")
    assert Image.open(io.BytesIO(out)).format == fmt


def test_encode_never_copies_the_source_exif():
    src = photo()
    exif = Image.Exif()
    exif[0x010F] = "Camera make"
    data = encoded(src, "JPEG", exif=exif.tobytes())
    out = wm.encode(wm.load(data), "JPEG")
    assert 0x010F not in Image.open(io.BytesIO(out)).getexif()


def test_encode_writes_the_given_exif_and_xmp():
    exif = Image.Exif()
    exif[0x013B] = "Ana"
    out = Image.open(io.BytesIO(wm.encode(photo(), "JPEG", exif=exif.tobytes(), xmp=b"<x:xmpmeta>hi</x:xmpmeta>")))
    assert out.getexif()[0x013B] == "Ana"
    assert b"hi" in out.info["xmp"]


def test_webp_lossless_detection_and_embed_keeps_it():
    lossless = encoded(photo(), "WEBP", lossless=True)
    lossy = encoded(photo(), "WEBP", quality=80)
    assert wm.webp_is_lossless(lossless)
    assert not wm.webp_is_lossless(lossy)
    assert not wm.webp_is_lossless(png())
    assert not wm.webp_is_lossless(b"RIFF\x00\x00\x00\x00WEBP")
    assert wm.webp_is_lossless(wm.embed(lossless, MARK, KEY))
    assert wm.extract(wm.embed(lossless, MARK, KEY), KEY) == MARK


def test_datalayer_rejects_unsupported_packet_lengths():
    from app.security.trustmark_bch import DataLayer

    dl_invalid = DataLayer(96, verbose=False, encoding_mode=0)
    with pytest.raises(ValueError, match="raw_payload_split requires 100-bit packets"):
        dl_invalid.encode_text(["12345"])

    dl_valid = DataLayer(100, verbose=False, encoding_mode=0)
    packet = dl_valid.encode_text(["12345"])
    assert packet.shape == (1, 100)
    assert dl_valid.raw_payload_split(np.zeros(96))[0] == -1


def test_get_deep_model_thread_safe(monkeypatch):
    import concurrent.futures

    from app.security import trustmark_onnx

    monkeypatch.setattr(trustmark_onnx, "_GLOBAL_DEEP_MODEL", None)
    monkeypatch.setattr(trustmark_onnx, "_GLOBAL_DEEP_MODEL_TRIED", False)

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        futures = [executor.submit(trustmark_onnx.get_deep_model) for _ in range(4)]
        results = [f.result() for f in futures]

    assert len(set(id(r) for r in results)) == 1


class _StubEncoder:
    """Stands in for the ONNX encoder: returns the cover plus small zero-mean noise."""

    def run(self, _outputs, feeds):
        cover = feeds["onnx::Concat_0"]
        noise = np.random.default_rng(0).normal(0, 1.5 / 127.5, cover.shape).astype(np.float32)
        return [cover + noise]


def _stub_trustmark():
    from app.security import trustmark_onnx
    from app.security.trustmark_bch import DataLayer

    tm = trustmark_onnx.TrustMarkONNX.__new__(trustmark_onnx.TrustMarkONNX)
    tm.ecc = DataLayer(100, verbose=False, encoding_mode=0)
    tm.enc_session = _StubEncoder()
    tm.model_resolution_enc = 256
    tm.aspect_ratio_lim = trustmark_onnx.ASPECT_RATIO_LIM
    tm.concentrate_wm_region = trustmark_onnx.CONCENTRATE_WM_REGION
    return tm


def test_trustmark_encode_rounds_instead_of_truncating():
    cover = Image.new("RGB", (400, 300), (128, 128, 128))
    out = np.asarray(_stub_trustmark().encode(cover, "abcde"), dtype=np.float64)
    # Zero-mean residual: rounding keeps the mean, truncation would darken it by ~0.5
    assert abs(out.mean() - 128) < 0.1
    assert out.std() > 0  # the residual did change pixels


@pytest.mark.parametrize("mode", ["L", "RGBA", "I;16"])
def test_trustmark_encode_accepts_non_rgb(mode):
    cover = Image.new("RGB", (400, 300), (128, 128, 128)).convert(mode)
    out = _stub_trustmark().encode(cover, "abcde")
    assert out.mode == "RGB" and out.size == cover.size
