import numpy as np
import pytest
from PIL import Image, ImageDraw

from app.security import tamper


def _synthetic_image(w=400, h=300, seed=42) -> np.ndarray:
    rng = np.random.default_rng(seed)
    # Generate smooth gradient image with some texture
    x = np.linspace(0, 255, w)
    y = np.linspace(0, 255, h)
    xx, yy = np.meshgrid(x, y)
    base = (xx * 0.5 + yy * 0.5).astype(np.uint8)
    noise = rng.integers(-5, 5, size=(h, w), dtype=np.int16)
    arr = np.clip(base.astype(np.int16) + noise, 0, 255).astype(np.uint8)
    return np.stack([arr, arr, arr], axis=-1)


def test_untampered_image_has_no_outliers():
    orig = _synthetic_image(w=400, h=300)
    # Re-encoding simulation (slight uniform noise)
    leak = np.clip(orig.astype(int) + 2, 0, 255).astype(np.uint8)

    res = tamper.audit_tamper(orig, leak, tile_size=32)
    assert res["performed"] is True
    assert res["tampered"] is False
    assert res["tampered_tile_count"] == 0
    assert res["tampered_pct"] == 0.0
    assert res["overlay_base64"] is None


def test_inpainted_image_is_detected_with_bounding_boxes():
    orig = _synthetic_image(w=400, h=300)
    # Apply localized inpainting/tamper box at [100, 100] to [200, 200]
    leak_pil = Image.fromarray(orig)
    draw = ImageDraw.Draw(leak_pil)
    draw.rectangle([100, 100, 200, 200], fill=(20, 20, 20))
    leak = np.asarray(leak_pil)

    res = tamper.audit_tamper(orig, leak, tile_size=32)
    assert res["performed"] is True
    assert res["tampered"] is True
    assert res["tampered_tile_count"] > 0
    assert res["tampered_pct"] > 0
    assert res["overlay_base64"] is not None
    assert res["overlay_base64"].startswith("data:image/jpeg;base64,")

    # Verify at least one detected region overlaps with [100, 100, 200, 200]
    overlap = False
    for r in res["regions"]:
        x0, y0, x1, y1 = r["bbox"]
        if not (x1 <= 100 or x0 >= 200 or y1 <= 100 or y0 >= 200):
            overlap = True
            break
    assert overlap is True
