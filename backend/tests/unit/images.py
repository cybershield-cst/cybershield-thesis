"""Synthetic test photos: textured (so the watermark and SIFT have something to work
with) and deterministic (so results don't change between runs)."""
import io

import numpy as np
from PIL import Image, ImageFilter


def photo(width: int = 512, height: int = 384, seed: int = 1, mode: str = "RGB") -> Image.Image:
    rng = np.random.default_rng(seed)
    noise = rng.integers(0, 256, (height // 8 + 1, width // 8 + 1, 3), dtype=np.uint8)
    img = Image.fromarray(noise, "RGB").resize((width, height), Image.Resampling.BICUBIC)
    # Shapes give SIFT stable corners; blur keeps it photo-like, not pure noise
    arr = np.array(img.filter(ImageFilter.GaussianBlur(1)))
    for _ in range(12):
        x, y = rng.integers(0, width - 40), rng.integers(0, height - 40)
        arr[y:y + 30, x:x + 30] = rng.integers(0, 256, 3)
    img = Image.fromarray(arr, "RGB")
    return img.convert(mode) if mode != "RGB" else img


def encoded(img: Image.Image, fmt: str = "PNG", **kw) -> bytes:
    buf = io.BytesIO()
    img.save(buf, fmt, **kw)
    return buf.getvalue()


def png(width: int = 512, height: int = 384, seed: int = 1, mode: str = "RGB") -> bytes:
    return encoded(photo(width, height, seed, mode), "PNG")


def jpeg(width: int = 512, height: int = 384, seed: int = 1, quality: int = 95) -> bytes:
    return encoded(photo(width, height, seed), "JPEG", quality=quality)
