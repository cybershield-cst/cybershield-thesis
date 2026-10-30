import io

import cv2
import numpy as np
import pytest
from images import encoded, jpeg, photo, png
from PIL import Image

from app.security import delivery, metadata, provenance, registration, watermark
from app.security.provenance import Creator

KEY = b"test-key"
MARK = bytes.fromhex("0123456789abcdef")
ALL = ("ai_training", "ai_generative_training", "ai_inference", "data_mining")


# --- visible proof and preview --------------------------------------------------------

def test_render_proof_downscales_and_marks_visibly():
    img = photo(2000, 1500)
    proof = delivery.render_proof(img, "client@mail.com", 800)
    assert max(proof.size) == 800 and proof.mode == "RGB"
    small = img.resize(proof.size)
    assert np.abs(np.asarray(proof, dtype=int) - np.asarray(small, dtype=int)).mean() > 2


def test_render_proof_keeps_transparency():
    assert delivery.render_proof(photo(mode="RGBA"), "x", 400).mode == "RGBA"


def test_render_proof_does_not_upscale():
    assert delivery.render_proof(photo(300, 200), "x", 1200).size == (300, 200)


def test_render_preview_is_a_small_marked_jpeg():
    out = Image.open(io.BytesIO(delivery.render_preview(jpeg(1200, 900), "client")))
    assert out.format == "JPEG" and max(out.size) == delivery.PREVIEW_PX


def test_render_preview_only_decodes_jpeg():
    with pytest.raises(watermark.UnsupportedImage):
        delivery.render_preview(png(), "client")


# --- credit on re-shared files ----------------------------------------------------------

def marked_by(creator: Creator) -> Image.Image:
    data = watermark.encode(photo(), "JPEG", xmp=provenance.build_xmp(creator), exif=provenance.build_exif(creator))
    return Image.open(io.BytesIO(data))


def test_inherit_credit_without_embedded_credit_keeps_the_sharer():
    sharer = Creator(name="Bob")
    assert delivery.inherit_credit(sharer, photo()) is sharer


def test_inherit_credit_for_the_sharers_own_photo():
    sharer = Creator(name="Ana")
    assert delivery.inherit_credit(sharer, marked_by(Creator(name=" ana "))) is sharer


def test_inherit_credit_keeps_the_original_creator_and_reservation():
    img = marked_by(Creator(name="Ana", copyright_notice="© Ana 2026"))
    sharer = Creator(name="Bob", website="https://bob.com", ai_policy_url="https://bob.com/ai",
                     **{u: "allowed" for u in ALL})
    c = delivery.inherit_credit(sharer, img)
    assert c.name == "Ana"
    assert c.rights_override.startswith("© Ana 2026")
    assert c.publishers == ("Bob",)
    assert c.website is None and c.ai_policy_url is None
    assert set(c.ai_terms().values()) == {"notAllowed"}  # Bob can't grant rights he doesn't hold


def test_inherit_credit_without_a_reservation_uses_the_sharers_terms():
    img = marked_by(Creator(name="Ana", **{u: "allowed" for u in ALL}))
    c = delivery.inherit_credit(Creator(ai_inference="allowed"), img)
    assert c.name == "Ana" and c.publishers == ()
    assert c.ai_inference == "allowed" and c.ai_training == "notAllowed"


# --- the full recipient copy --------------------------------------------------------------

def test_original_copy_carries_mark_credit_and_c2pa():
    copy = delivery.recipient_copy(jpeg(), proof=False, recipient="c@mail.com", mark=MARK, key=KEY,
                                   file_name="bride.jpg", creator=Creator(name="Ana"))
    assert not copy.proof and copy.provenance
    assert (copy.width, copy.height) == (512, 384)
    assert watermark.extract(copy.data, KEY) == MARK
    img = Image.open(io.BytesIO(copy.data))
    assert metadata.read_xmp(img)["fields"]["Creator"] == "Ana"
    assert metadata.read_exif(img)["fields"]["Artist"] == "Ana"
    assert provenance.read(copy.data, "JPEG")["title"] == "bride.jpg"


def test_proof_copy_is_downscaled_and_still_traceable():
    copy = delivery.recipient_copy(png(1600, 1200), proof=True, recipient="c@mail.com", mark=MARK, key=KEY,
                                   file_name="bride.png", proof_px=800)
    assert copy.proof and (copy.width, copy.height) == (800, 600)
    assert Image.open(io.BytesIO(copy.data)).format == "PNG"
    assert watermark.extract(copy.data, KEY) == MARK
    actions = provenance.read(copy.data, "PNG")["actions"]
    assert actions[1]["description"] == "Proof: downscaled to 800px with visible watermark"


def test_signing_failure_still_delivers(monkeypatch):
    monkeypatch.setattr(provenance, "sign", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no keys")))
    copy = delivery.recipient_copy(jpeg(), proof=False, recipient="c", mark=MARK, key=KEY, file_name="f.jpg")
    assert not copy.provenance
    assert watermark.extract(copy.data, KEY) == MARK


def test_foreign_origin_copy_credits_the_embedded_owner():
    original = watermark.encode(photo(), "JPEG", xmp=provenance.build_xmp(Creator(name="Ana")))
    copy = delivery.recipient_copy(original, proof=False, recipient="c", mark=MARK, key=KEY, file_name="f.jpg",
                                   creator=Creator(name="Bob"), foreign_origin=True)
    xmp = metadata.read_xmp(Image.open(io.BytesIO(copy.data)))
    assert xmp["fields"]["Creator"] == "Ana"
    assert b"<rdf:li>Bob</rdf:li>" in Image.open(io.BytesIO(copy.data)).info["xmp"]


def test_non_images_are_refused():
    with pytest.raises(watermark.UnsupportedImage):
        delivery.recipient_copy(b"%PDF-1.7", proof=True, recipient="c", mark=MARK, key=KEY, file_name="a.pdf")


# --- geometric registration ----------------------------------------------------------------

def rgb(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("RGB"))


def test_describe_identity():
    d = registration.describe(np.eye(3), (800, 600), (800, 600))
    assert d == {"leak_scale": 1.0, "rotation_deg": 0.0, "mirrored": False, "perspective": False, "area_covered": 1.0}


def test_describe_crop_scale_rotation_mirror_perspective():
    # leak is half size: 1 leak px = 2 original px
    assert registration.describe(np.diag([2.0, 2.0, 1.0]), (400, 300), (800, 600))["leak_scale"] == 0.5
    # a 400x300 crop of an 800x600 original
    assert registration.describe(np.eye(3), (400, 300), (800, 600))["area_covered"] == 0.25
    t = np.deg2rad(10)
    rot = np.array([[np.cos(t), -np.sin(t), 0], [np.sin(t), np.cos(t), 0], [0, 0, 1]])
    assert registration.describe(rot, (800, 600), (800, 600))["rotation_deg"] == 10.0
    assert registration.describe(registration._mirror(800), (800, 600), (800, 600))["mirrored"] is True
    persp = np.eye(3)
    persp[2, 0] = 1e-4
    assert registration.describe(persp, (800, 600), (800, 600))["perspective"] is True


@pytest.fixture(scope="module")
def delivered():
    original = photo(1200, 900, seed=7)
    marked = watermark.embed_image(original, MARK, KEY, "strong")
    return original, marked


def leak_of(img: Image.Image) -> registration.Leak:
    return registration.Leak(rgb(Image.open(io.BytesIO(encoded(img, "JPEG", quality=90)))))


@pytest.mark.parametrize("edit", ["crop", "rotate", "mirror"])
def test_register_and_read_an_altered_leak(delivered, edit):
    original, marked = delivered
    if edit == "crop":
        altered = marked.crop((200, 150, 1000, 750))
    elif edit == "rotate":
        altered = marked.rotate(7, resample=Image.Resampling.BICUBIC, expand=True)
    else:
        altered = marked.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    # Blind reading fails after the edit...
    assert watermark.extract(encoded(altered, "JPEG", quality=90), KEY) is None
    # ...but aligning against the original recovers the mark
    leak = leak_of(altered)
    assert leak.screen(rgb(original)) >= registration.MIN_INLIERS_SCREEN
    H, inliers = leak.register(rgb(original))
    assert H is not None and inliers >= registration.MIN_INLIERS
    mark, layer = leak.read(H, original.size, marked.size, KEY)
    assert mark == MARK and layer
    d = registration.describe(H, altered.size, original.size)
    if edit == "mirror":
        assert d["mirrored"]
    if edit == "rotate":
        assert abs(abs(d["rotation_deg"]) - 7) < 1
    if edit == "crop":
        assert 0.4 < d["area_covered"] < 0.6


def test_register_rejects_an_unrelated_original(delivered):
    _, marked = delivered
    leak = leak_of(marked)
    H, _ = leak.register(rgb(photo(1200, 900, seed=99)))
    assert H is None


def test_match_needs_features():
    assert registration._match(([], None, 1.0), ([], None, 1.0), 3.0) == (None, 0)


def test_refine_falls_back_when_ecc_fails(delivered, monkeypatch):
    original, marked = delivered
    leak = leak_of(marked)

    def boom(*a, **k):
        raise cv2.error("no convergence")
    monkeypatch.setattr(registration.cv2, "findTransformECC", boom)
    H = np.eye(3)
    assert leak._refine(H, rgb(original)) is H


def test_match_falls_back_when_usac_magsac_unavailable(monkeypatch):
    monkeypatch.delattr(registration.cv2, "USAC_MAGSAC", raising=False)
    called_method = None

    def fake_findHomography(src, dst, method, ransacReprojThreshold):
        nonlocal called_method
        called_method = method
        return np.eye(3), np.ones((len(src), 1), dtype=np.uint8)

    monkeypatch.setattr(registration.cv2, "findHomography", fake_findHomography)

    class DummyMatch:
        def __init__(self, q, t):
            self.queryIdx = q
            self.trainIdx = t
            self.distance = 10.0

    class DummySecondMatch:
        distance = 100.0

    class DummyKP:
        pt = (10.0, 20.0)

    class DummyMatcher:
        def knnMatch(self, dl, do, k=2):
            return [(DummyMatch(i, i), DummySecondMatch()) for i in range(4)]

    monkeypatch.setattr(registration, "_matcher", DummyMatcher())

    kps = [DummyKP() for _ in range(4)]
    desc = np.ones((4, 128), dtype=np.float32)
    H, inl = registration._match((kps, desc, 1.0), (kps, desc, 1.0), 3.0)
    assert called_method == cv2.RANSAC
    assert H is not None and inl == 4
