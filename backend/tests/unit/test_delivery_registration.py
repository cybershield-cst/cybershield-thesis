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



# Packages ingested before uploads were turned upright keep a working copy (the alignment
# reference) on the raw stored grid, while their released originals are now upright.
def legacy_release(turn=Image.Transpose.ROTATE_270):
    legacy_reference = photo(1200, 900, seed=7)
    released = watermark.embed_image(legacy_reference.transpose(turn), MARK, KEY, "strong")
    return legacy_reference, released


def read_views(leak, H, reference_size, delivered_size, legacy=True):
    for pre, ref_size in registration.reference_views(reference_size, delivered_size, legacy):
        mark, layer = leak.read(H, ref_size, delivered_size, KEY, pre)
        if mark is not None:
            return mark, layer
    return None, None


@pytest.mark.parametrize("turn", [Image.Transpose.ROTATE_270, Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_180])
def test_trace_an_upright_release_against_a_legacy_sideways_reference(turn):
    legacy_reference, released = legacy_release(turn)
    w, h = released.size
    leak = leak_of(released.crop((w // 8, h // 8, w - w // 8, h - h // 8)))
    H, inliers = leak.register(rgb(legacy_reference))
    assert H is not None and inliers >= registration.MIN_INLIERS
    # Read as before (reference scaled straight to the delivered size): the mark is lost
    assert leak.read(H, legacy_reference.size, released.size, KEY)[0] is None
    # A reference known to be upright gets no turned views, so it stays unread
    assert read_views(leak, H, legacy_reference.size, released.size, legacy=False) == (None, None)
    # Turning the legacy reference onto the upright delivery first recovers it
    mark, layer = read_views(leak, H, legacy_reference.size, released.size)
    assert mark == MARK and layer


def test_reference_views_turns_only_legacy_references_and_only_when_the_aspect_calls_for_it():
    def sizes(views):
        return [size for _, size in views]
    assert sizes(registration.reference_views((1200, 900), (600, 450))) == [(1200, 900), (1200, 900)]
    assert sizes(registration.reference_views((1200, 900), (450, 600))) == [(1200, 900), (900, 1200), (900, 1200)]
    assert sizes(registration.reference_views((1200, 900), (500, 100))) == [(1200, 900)]
    for delivered in ((600, 450), (450, 600), (900, 900)):
        assert sizes(registration.reference_views((1200, 900), delivered, legacy=False)) == [(1200, 900)]
    assert registration.reference_views((1200, 900), (600, 450))[0][0] is None


def test_unwarp_rgb_with_a_turn_restores_the_upright_delivery():
    legacy_reference, released = legacy_release()
    leak = leak_of(released)
    H, _ = leak.register(rgb(legacy_reference))
    pre, ref_size = registration.reference_views(legacy_reference.size, released.size)[1]
    out = leak.unwarp_rgb(H, ref_size, released.size, pre)
    assert out.shape[:2] == (released.height, released.width)
    assert np.abs(out.astype(int) - rgb(released).astype(int))[50:-50, 50:-50].mean() < 12


@pytest.fixture(scope="module")
def legacy_leak():
    legacy_reference, released = legacy_release()
    leak = leak_of(released.crop((100, 150, 800, 1050)))
    H, _ = leak.register(rgb(legacy_reference))
    return leak, H, legacy_reference.size


def probe(monkeypatch, legacy_leak, candidate, known=(MARK,)):
    from app.jobs import forensics
    leak, H, reference_size = legacy_leak
    looked_up = []

    def lookup(db, mark, uid):
        looked_up.append(mark)
        return {"mark_id": mark.hex()} if mark in known else None
    monkeypatch.setattr(forensics, "server_secret_a", lambda: KEY)
    monkeypatch.setattr(forensics, "_lookup", lookup)
    reg_meta = {"H": H, "original_size": reference_size, "candidate": candidate}
    return forensics._probe_sizes(None, leak, reg_meta, None), looked_up


def test_forensics_probe_traces_an_upright_release_against_a_legacy_reference(monkeypatch, legacy_leak):
    (mark, _, row), _ = probe(monkeypatch, legacy_leak, {"sizes": ["900x1200"]})
    assert mark == MARK and row == {"mark_id": MARK.hex()}


def test_forensics_probe_reads_an_upright_reference_only_as_is(monkeypatch, legacy_leak):
    (mark, _, row), _ = probe(monkeypatch, legacy_leak, {"sizes": ["900x1200"], "upright_reference": True})
    assert mark is None and row is None


def test_forensics_probe_moves_on_after_a_lookup_miss(monkeypatch, legacy_leak):
    real_read = registration.Leak.read
    decoy = bytes(8)

    def read(self, H, ref_size, size, key, pre=None):
        # The first (as-is) view decodes a mark that is not in the sender's log
        return (decoy, "fine") if pre is None else real_read(self, H, ref_size, size, key, pre)
    monkeypatch.setattr(registration.Leak, "read", read)
    (mark, _, row), looked_up = probe(monkeypatch, legacy_leak, {"sizes": ["900x1200"]})
    assert looked_up[0] == decoy and mark == MARK and row


def test_tier4_match_through_a_turned_view_is_low_confidence(monkeypatch, legacy_leak):
    from app.jobs import forensics
    leak, H, reference_size = legacy_leak
    views = []

    def extract_deep(img):
        views.append(img.size)
        return ("ab" * 8, True) if len(views) == 2 else (None, False)  # only a turned view decodes
    monkeypatch.setattr(forensics.watermark, "extract_deep", extract_deep)
    monkeypatch.setattr(forensics, "_lookup", lambda db, mark, uid: {"mark_id": "ab" * 8})
    ctx = forensics.SiftDecodeContext(leak_obj=leak, H=H, orig_size=reference_size, legacy=True)
    row, _, turned = forensics._decode_target_size(ctx, (900, 1200), None, None)
    assert row and turned
    _, recovery = forensics._sift_recovery(row, turned)
    assert recovery["low_confidence"] is True and "turned" in recovery["tier"]
    assert "low_confidence" not in forensics._sift_recovery(row, False)[1]
    # An upright reference is decoded as is only: no turned view, no match here
    views.clear()
    ctx.legacy = False
    assert forensics._decode_target_size(ctx, (900, 1200), None, None) == (None, None, False)
    assert len(views) == 1


def test_forensics_reference_from_a_stored_original_is_upright(monkeypatch):
    from app.jobs import forensics
    stored = photo(600, 400, seed=3)
    stored.paste((255, 0, 0), (0, 0, 150, 100))
    exif = Image.Exif()
    exif[0x0112] = 6
    raw = encoded(stored, "JPEG", quality=95, exif=exif.tobytes())
    monkeypatch.setattr(forensics, "read_vault_object_if_exists", lambda k: b"ct" if k == "orig" else None)
    monkeypatch.setattr(forensics, "decrypt", lambda dek, ct, aad: raw)
    ref = forensics._original_rgb({"package_id": "p", "storage_key": "orig", "base_key": "none", "dek_hex": "00"})
    assert ref.shape[:2] == (600, 400)  # upright: portrait
    assert ref[:50, -50:, 0].mean() > 200 and ref[:50, -50:, 1].mean() < 80  # red block now top-right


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
