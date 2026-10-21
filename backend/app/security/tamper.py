"""Localized image integrity, tamper and AI-inpainting audit.

Compares a suspect/leaked image against its authentic vault original (or 1600 px working copy).
Uses exposure/drift calibration, multi-scale tile discrepancies (pixel intensity + spatial gradient),
warp boundary masking, and robust Median Absolute Deviation (MAD) outlier detection to pinpoint
locally modified regions while remaining immune to global compression, re-encoding, color shifts,
optical parallax, and handshake margin warp artifacts.
"""
from __future__ import annotations

import base64
import io
import math
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

DEFAULT_TILE_SIZE = 16  # Balanced 16x16 grid for precise, compact square detection boxes
DEFAULT_SENSITIVITY = 3.5  # Modified Z-score cutoff above noise floor
MIN_SCORE_THRESHOLD = 8.0  # Absolute minimum discrepancy score to avoid flat quantization
MAX_PARALLAX_NOISE_FLOOR = 22.0  # Noise floor ceiling above which global 3D parallax dominates
MIN_TAMPER_TILES = 5  # Minimum contiguous/aggregate tiles required to declare intentional tampering
MIN_TAMPER_PCT = 0.15  # Minimum altered area percentage to differentiate from sensor/handshake micro-noise


def audit_tamper(
    orig_rgb: np.ndarray,
    leak_rgb: np.ndarray,
    H: np.ndarray | None = None,
    tile_size: int = DEFAULT_TILE_SIZE,
    sensitivity: float = DEFAULT_SENSITIVITY,
    max_overlay_px: int = 1000,
) -> dict[str, Any]:
    """Audit whether `leak_rgb` has localized tampering/inpainting relative to `orig_rgb`.

    Args:
        orig_rgb: (H, W, 3) uint8 reference image (authentic original).
        leak_rgb: (H', W', 3) uint8 suspect/leaked image.
        H: Optional 3x3 homography matrix from geometric registration mapping leak -> orig coords.
        tile_size: Spatial tile grid size in pixels (default 16x16).
        sensitivity: Statistical threshold (MAD modified Z-score multiplier, default 3.5).
        max_overlay_px: Max long-edge dimension for the generated PNG overlay preview.

    Returns:
        Structured dict with tamper verdict, altered percentage, bounding boxes, and base64 overlay.
    """
    orig_h, orig_w = orig_rgb.shape[:2]

    # 1. Alignment & Warp Validity Masking
    # When homography warping aligns images with slight camera shift/handshake, unmapped border
    # pixels are filled with pure black (0,0,0). We compute an eroded validity mask so border clamp
    # artifacts are strictly excluded from the tamper audit.
    leak_pil = Image.fromarray(leak_rgb)
    orig_pil = Image.fromarray(orig_rgb)

    if H is not None:
        try:
            import cv2
            src_mask = np.ones((leak_rgb.shape[0], leak_rgb.shape[1]), dtype=np.uint8) * 255
            valid_mask = cv2.warpPerspective(src_mask, H, (orig_w, orig_h), flags=cv2.INTER_NEAREST)
            kernel = np.ones((tile_size + 1, tile_size + 1), np.uint8)
            valid_mask = cv2.erode(valid_mask, kernel)
            leak_aligned = cv2.warpPerspective(leak_rgb, H, (orig_w, orig_h), flags=cv2.INTER_LINEAR)
        except Exception:
            valid_mask = np.ones((orig_h, orig_w), dtype=np.uint8) * 255
            leak_aligned = np.asarray(leak_pil.resize((orig_w, orig_h), Image.Resampling.BICUBIC))
    elif leak_rgb.shape[:2] != (orig_h, orig_w):
        valid_mask = np.ones((orig_h, orig_w), dtype=np.uint8) * 255
        leak_aligned = np.asarray(leak_pil.resize((orig_w, orig_h), Image.Resampling.BICUBIC))
    else:
        valid_mask = np.ones((orig_h, orig_w), dtype=np.uint8) * 255
        leak_aligned = leak_rgb.copy()

    # Convert to grayscale float64 (0.0 - 255.0) via PIL
    orig_gray = np.asarray(orig_pil.convert("L"), dtype=np.float64)
    leak_gray = np.asarray(Image.fromarray(leak_aligned).convert("L"), dtype=np.float64)

    # 2. Global Exposure / Gamma Calibration
    # Normalizes global tone curves computed over valid overlapping pixels
    val_pts = valid_mask > 0
    if np.any(val_pts):
        orig_mean, orig_std = float(np.mean(orig_gray[val_pts])), float(np.std(orig_gray[val_pts]))
        leak_mean, leak_std = float(np.mean(leak_gray[val_pts])), float(np.std(leak_gray[val_pts]))
    else:
        orig_mean, orig_std = float(np.mean(orig_gray)), float(np.std(orig_gray))
        leak_mean, leak_std = float(np.mean(leak_gray)), float(np.std(leak_gray))

    leak_calibrated = (leak_gray - leak_mean) / (leak_std + 1e-6) * orig_std + orig_mean
    leak_calibrated = np.clip(leak_calibrated, 0, 255)

    # 3. Spatial Grid Tiling
    cols = math.ceil(orig_w / tile_size)
    rows = math.ceil(orig_h / tile_size)
    total_tiles = rows * cols

    tile_scores = []
    tile_meta = []
    tile_idx = 0

    for r in range(rows):
        for c in range(cols):
            x0 = c * tile_size
            y0 = r * tile_size
            x1 = min(x0 + tile_size, orig_w)
            y1 = min(y0 + tile_size, orig_h)

            # Skip tiles that fall outside or predominantly along the warped unmapped boundary
            t_mask = valid_mask[y0:y1, x0:x1]
            if np.mean(t_mask) < 200:
                tile_idx += 1
                continue

            t_orig = orig_gray[y0:y1, x0:x1]
            t_leak = leak_calibrated[y0:y1, x0:x1]

            # Structural discrepancy: pixel intensity difference + gradient (edge/texture) diff
            diff = np.abs(t_orig - t_leak)
            grad_orig = np.gradient(t_orig)
            grad_leak = np.gradient(t_leak)
            grad_diff = np.abs(grad_orig[0] - grad_leak[0]) + np.abs(grad_orig[1] - grad_leak[1])

            score = float(np.mean(diff) + 0.5 * np.mean(grad_diff))
            tile_scores.append(score)
            tile_meta.append({
                "id": tile_idx,
                "grid": (r, c),
                "bbox": [x0, y0, x1, y1],
                "score": score,
            })
            tile_idx += 1

    if not tile_scores:
        return {
            "performed": True,
            "tampered": False,
            "parallax_detected": False,
            "tampered_pct": 0.0,
            "tampered_tile_count": 0,
            "total_tile_count": total_tiles,
            "noise_floor": 0.0,
            "sensitivity": sensitivity,
            "regions": [],
            "overlay_base64": None,
            "reason": "Insufficient overlapping area between suspect image and reference original.",
        }

    tile_scores_arr = np.array(tile_scores, dtype=np.float64)

    # 4. Outlier / Tamper Detection via Median Absolute Deviation (MAD)
    median_score = float(np.median(tile_scores_arr))

    # Multi-view 3D Parallax Guard:
    # If the global noise floor exceeds MAX_PARALLAX_NOISE_FLOOR, the discrepancy is caused by
    # 3D optical parallax between two distinct camera shots, not AI inpainting.
    if median_score > MAX_PARALLAX_NOISE_FLOOR:
        return {
            "performed": True,
            "tampered": False,
            "parallax_detected": True,
            "tampered_pct": 0.0,
            "tampered_tile_count": 0,
            "total_tile_count": len(tile_scores),
            "noise_floor": round(median_score, 2),
            "sensitivity": sensitivity,
            "regions": [],
            "overlay_base64": None,
            "reason": (
                f"Global parallax discrepancy detected (noise floor {median_score:.2f} > {MAX_PARALLAX_NOISE_FLOOR:.2f}). "
                "The images appear to be multi-view photographs of the same physical scene taken from different "
                "camera angles, not a localized inpainting edit on a derivative copy."
            ),
        }

    mad = float(np.median(np.abs(tile_scores_arr - median_score))) + 1e-6
    robust_z_scores = 0.6745 * (tile_scores_arr - median_score) / mad

    tampered_tiles = []
    for meta, z, score in zip(tile_meta, robust_z_scores, tile_scores, strict=True):
        if z > sensitivity and score > MIN_SCORE_THRESHOLD:
            tampered_tiles.append({
                "id": meta["id"],
                "grid": meta["grid"],
                "bbox": meta["bbox"],
                "score": round(float(score), 2),
                "z_score": round(float(z), 2),
            })

    # Cluster & significance threshold:
    # True generative inpainting covers a localized contiguous patch (at least MIN_TAMPER_TILES and MIN_TAMPER_PCT).
    # Isolated 1-2 micro-tiles are camera sensor noise or slight sub-pixel registration shifts from handshake.
    audited_count = len(tile_scores)
    tampered_pct = round((len(tampered_tiles) / max(1, audited_count)) * 100, 2)
    tampered = len(tampered_tiles) >= MIN_TAMPER_TILES and tampered_pct >= MIN_TAMPER_PCT

    # 5. Generate Annotated Overlay Image (Compact Square Detection Boxes)
    overlay_base64 = None
    if tampered:
        overlay_pil = Image.fromarray(leak_aligned).convert("RGBA")
        draw = ImageDraw.Draw(overlay_pil, "RGBA")
        for t in tampered_tiles:
            x0, y0, x1, y1 = t["bbox"]
            # Small square boxes with translucent crimson fill and crisp 1px outline
            draw.rectangle([x0, y0, x1, y1], fill=(255, 30, 30, 95), outline=(255, 0, 0, 220), width=1)

        # Scale down overlay to save bandwidth if image is large
        if max(overlay_pil.size) > max_overlay_px:
            scale = max_overlay_px / max(overlay_pil.size)
            new_size = (int(overlay_pil.width * scale), int(overlay_pil.height * scale))
            overlay_pil = overlay_pil.resize(new_size, Image.Resampling.BILINEAR)

        buf = io.BytesIO()
        overlay_pil.convert("RGB").save(buf, format="JPEG", quality=85)
        overlay_base64 = f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode('ascii')}"

    return {
        "performed": True,
        "tampered": tampered,
        "parallax_detected": False,
        "tampered_pct": tampered_pct if tampered else 0.0,
        "tampered_tile_count": len(tampered_tiles) if tampered else 0,
        "total_tile_count": audited_count,
        "noise_floor": round(median_score, 2),
        "sensitivity": sensitivity,
        "regions": tampered_tiles[:80] if tampered else [],
        "overlay_base64": overlay_base64,
    }
