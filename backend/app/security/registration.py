"""Geometric recovery for leak tracing: undo crops, rotations, flips, screenshots
and (to a degree) photos of a screen, by aligning the leak against the owner's
original, then reading the forensic mark at the delivered geometry.

Blind watermark reading fails after these, because block positions move. But the
platform holds a working copy of every original (made at upload, long edge <= BASE_PX), so the tracer
can register the leak against it (non-blind detection):

  1. screen:   cheap low-resolution feature match against each candidate original,
               keep the few with the most geometric inliers
  2. register: SIFT features + RANSAC homography, leak -> original coordinates
               (the leak is also tried mirrored, since SIFT is not flip-invariant)
  3. refine:   ECC alignment to sub-pixel accuracy (the fine layer needs <~0.5 px)
  4. read:     warp the leak to each size that original was delivered at and vote,
               counting only blocks the leak actually covers

Prototype results on a synthetic 3000x2000 photo, then JPEG q80, both strengths:
centre/corner crops, Instagram 4:5 and square crops with downscale, 90 deg and 7 deg
rotation, mirroring, screenshot with borders at 80%, and a perspective + blur + noise
"photo of a screen": all traced. Validate on real photos before relying on it.

A recovered mark only counts if it matches a 64-bit ID in the sender's own
watermark_log, so a wrong registration can't produce a false accusation.
"""
from __future__ import annotations

import math

import cv2
import numpy as np

from app.security import watermark

SCREEN_PX = 480        # stage 1: long edge for the quick candidate match
REGISTER_PX = 1200     # stage 2: long edge for the precise match
MIN_INLIERS_SCREEN = 8
MIN_INLIERS = 10
TOP_CANDIDATES = 3

_sift_small = cv2.SIFT_create(nfeatures=800)
_sift = cv2.SIFT_create(nfeatures=4000)
_matcher = cv2.BFMatcher(cv2.NORM_L2)

# Convert RGB image to grayscale
# opencv uses BGR color space by default, but here we are using RGB color space, used to ensure the weights are applied to the correct channels
# because pillow image is in RGB format, so we need to convert it to grayscale for feature detection and matching
def _gray(rgb: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)

# Convert RGB image to luma
# luma is used for watermarking
def _luma(rgb: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2YCrCb)[:, :, 0].astype(np.float32)

# Shrink image to the given long edge size
# s is the scaling factor
def _shrink(gray: np.ndarray, long_edge: int) -> tuple[np.ndarray, float]:
    # calculate the scaling factor, if the image is larger than the long edge, shrink it
    s = min(1.0, long_edge / max(gray.shape))
    # resize the image using the scaling factor
    # cv2.INTER_AREA algorithm is used for shrinking because it prevents jagged edges and moire patterns
    return (cv2.resize(gray, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else gray), s


def _features(gray: np.ndarray, long_edge: int, sift) -> tuple[list, np.ndarray | None, float]:
    small, s = _shrink(gray, long_edge)
    # CLAHE normalizes local dynamic range across 8x8 tiles (critical for dim screenshots / photos of screens)
    # Instantiate per-call so concurrent worker threads do not share mutable OpenCV CLAHE state
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(small)
    kp, desc = sift.detectAndCompute(enhanced, None)
    if desc is not None and len(desc) > 0:
        # RootSIFT: L1 normalization followed by square root transforms Euclidean distance into Hellinger divergence
        desc = np.sqrt(desc / (np.sum(desc, axis=1, keepdims=True) + 1e-7))
    return kp, desc, s


# Match features between two images
def _match(leak_f, orig_f, ransac_px: float) -> tuple[np.ndarray | None, int]:
    """Homography leak -> original (full-resolution coordinates) and inlier count."""
    # leak_f - keypoints and descriptors of the leak image
    # orig_f - keypoints and descriptors of the original image
    kl, dl, sl = leak_f
    ko, do, so = orig_f
    # if either image has no keypoints or descriptors or less than 4 keypoints, return None, 0
    # at least 4 keypoints are needed to compute a homography matrix
    if dl is None or do is None or len(kl) < 4 or len(ko) < 4:
        return None, 0
    pairs = _matcher.knnMatch(dl, do, k=2)
    # if the distance between the best match and the second best match is less than 0.75, the match is considered good
    # this is a heuristic to filter out bad matches
    # m - best match, n - second best match
    good = [m for m, n in (p for p in pairs if len(p) == 2) if m.distance < 0.75 * n.distance]
    if len(good) < 4:
        return None, 0
    # src - source points on full resolution image (leak image keypoints)
    # dst - destination points on full resolution image (original image keypoints)
    src = np.float32([kl[m.queryIdx].pt for m in good]) / sl
    dst = np.float32([ko[m.trainIdx].pt for m in good]) / so
    # USAC_MAGSAC uses modern progressive NAPSAC sampling and graph-cut local optimization in C++
    method = getattr(cv2, "USAC_MAGSAC", cv2.RANSAC)
    H, inl = cv2.findHomography(src, dst, method, ransac_px / so)
    if H is None:
        return None, 0
    return H, int(inl.sum())

# SIFT cannot detect horizontally flipped images, so we create a mirror of the image to match features
def _mirror(width: int) -> np.ndarray:
    # flip the image horizontally
    return np.array([[-1, 0, width - 1], [0, 1, 0], [0, 0, 1]], dtype=np.float64)


# Uploads have been turned upright by their EXIF Orientation (watermark.upright) since
# working copies started being made that way. A package ingested before that keeps a
# working copy (the alignment reference) on the raw stored grid, while its later
# deliveries are upright, so the reference must be turned before it is scaled to a
# delivered size. Each matrix maps reference pixels (w x h) onto the turned grid.
def _turn_cw(w: int, h: int) -> np.ndarray:
    # 90 deg clockwise (EXIF Orientation 6): (x, y) -> (h-1-y, x)
    return np.array([[0, -1, h - 1], [1, 0, 0], [0, 0, 1]], dtype=np.float64)


def _turn_ccw(w: int, h: int) -> np.ndarray:
    # 90 deg counter-clockwise (EXIF Orientation 8): (x, y) -> (y, w-1-x)
    return np.array([[0, 1, 0], [-1, 0, w - 1], [0, 0, 1]], dtype=np.float64)


def _turn_180(w: int, h: int) -> np.ndarray:
    # 180 deg (EXIF Orientation 3): (x, y) -> (w-1-x, h-1-y)
    return np.array([[-1, 0, w - 1], [0, -1, h - 1], [0, 0, 1]], dtype=np.float64)


def _same_aspect(a: tuple[int, int], b: tuple[int, int], tol: float = 0.02) -> bool:
    ra, rb = a[0] / a[1], b[0] / b[1]
    return abs(ra - rb) <= tol * rb


def reference_views(original_size: tuple[int, int], delivered_size: tuple[int, int],
                    legacy: bool = True) -> list[tuple[np.ndarray | None, tuple[int, int]]]:
    """(pre-transform, reference size after it) pairs to try, in order, when reading a
    delivered size against an alignment reference. Always as is first (the only view
    for a reference already made upright, legacy=False). For a `legacy` reference
    (raw grid, made before uploads were turned upright) also the turns that can match
    an upright delivery: 180 deg when the delivered size has the reference's aspect,
    both 90 deg turns when it has the transposed aspect. Each extra view is one more
    chance of a false read, so callers pass legacy=False whenever they know better."""
    wo, ho = original_size
    views: list[tuple[np.ndarray | None, tuple[int, int]]] = [(None, original_size)]
    if not legacy:
        return views
    if _same_aspect(delivered_size, original_size):
        views.append((_turn_180(wo, ho), original_size))
    if _same_aspect(delivered_size, (ho, wo)):
        views += [(_turn_cw(wo, ho), (ho, wo)), (_turn_ccw(wo, ho), (ho, wo))]
    return views


class Leak:
    """A leaked image, prepared once and matched against many candidate originals."""

    def __init__(self, rgb: np.ndarray):
        self.rgb = rgb
        self.luma = _luma(rgb)
        gray = self.luma.astype(np.uint8)
        flipped = np.ascontiguousarray(gray[:, ::-1])
        self.width = rgb.shape[1]
        self.small = [_features(g, SCREEN_PX, _sift_small) for g in (gray, flipped)]
        self._full = None
        self._grays = (gray, flipped)

    # computes full-resolution features for both original and flipped images for precise matching
    def full(self):
        # if full features are not computed yet, compute them
        if self._full is None:
            # compute full-resolution features for both original and flipped images
            self._full = [_features(g, REGISTER_PX, _sift) for g in self._grays]
        return self._full

    # Stage 1 - Feature detection and matching
    # checks how well does this original match? (inlier count, 0 = no)
    def screen(self, original_rgb: np.ndarray) -> int:
        # compute features for the original image
        orig_f = _features(_gray(original_rgb), SCREEN_PX, _sift_small)
        # return the maximum inlier count between the leak image and the original image
        # ransac_px = 4.0 , because Forgiving: Catch all potential candidate matches
        return max(_match(f, orig_f, 4.0)[1] for f in self.small)

    # Stage 2 - Homography refinement
    # computes refined homography leak -> original coordinates
    def register(self, original_rgb: np.ndarray) -> tuple[np.ndarray | None, int]:
        # compute features for the original image
        orig_gray = _gray(original_rgb)
        orig_f = _features(orig_gray, REGISTER_PX, _sift)
        best, best_n = None, 0
        for flipped, leak_f in enumerate(self.full()):
            # ransac_px = 3.0 , because Strict: High precision to calculate the exact alignment matrix
            H, n = _match(leak_f, orig_f, 3.0)
            if H is not None and n > best_n:
                best, best_n = (H @ _mirror(self.width) if flipped else H), n
        # if best is None or best_n < MIN_INLIERS, return None, best_n
        if best is None or best_n < MIN_INLIERS:
            return None, best_n
        # refine the homography matrix to improve accuracy
        return self._refine(best, original_rgb), best_n

    # Stage 3 - ECC Refinement
    def _refine(self, H: np.ndarray, original_rgb: np.ndarray) -> np.ndarray:
        ho, wo = original_rgb.shape[:2]
        in_orig = cv2.warpPerspective(self.luma, H, (wo, ho), flags=cv2.INTER_CUBIC)
        valid = cv2.warpPerspective(np.ones_like(self.luma), H, (wo, ho))
        # Scale to max 800px working dimension to avoid multi-second full-resolution gradient descent
        s = min(1.0, 800.0 / max(ho, wo))
        a = cv2.resize(_luma(original_rgb), None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1.0 else _luma(original_rgb)
        b = cv2.resize(in_orig, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1.0 else in_orig
        mask = (cv2.resize(valid, None, fx=s, fy=s) > 0.99).astype(np.uint8) if s < 1.0 else (valid > 0.99).astype(np.uint8)
        warp = np.eye(3, dtype=np.float32)
        try:
            _, warp = cv2.findTransformECC(
                a, b, warp, cv2.MOTION_HOMOGRAPHY,
                (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 30, 1e-5), mask, 5,
            )
        except cv2.error:
            return H  # ECC didn't converge; the feature homography may still be good enough
        S = np.diag([s, s, 1.0])
        return np.linalg.inv(np.linalg.inv(S) @ warp @ S) @ H

    # Stage 4 - Deliver and extract watermark
    @staticmethod
    def _to_delivered(H: np.ndarray, original_size: tuple[int, int], delivered_size: tuple[int, int],
                      pre: np.ndarray | None) -> np.ndarray:
        """leak -> delivered: H (leak -> reference), then the optional `pre` turn of the
        reference (reference_views), then scale the reference to the delivered size.
        `original_size` is the reference size after `pre`."""
        wo, ho = original_size
        wd, hd = delivered_size
        to_ref = H if pre is None else pre @ H
        return np.diag([wd / wo, hd / ho, 1.0]) @ to_ref

    def read(self, H: np.ndarray, original_size: tuple[int, int], delivered_size: tuple[int, int],
             key: bytes, pre: np.ndarray | None = None) -> tuple[bytes | None, str | None]:
        """Warp the leak to the delivered geometry and read the mark from covered blocks."""
        wd, hd = delivered_size
        to_delivered = self._to_delivered(H, original_size, delivered_size, pre)
        # Warp the leak to the delivered geometry
        y = cv2.warpPerspective(self.luma, to_delivered, (wd, hd), flags=cv2.INTER_CUBIC)
        # Create a mask for the warped image
        valid = cv2.warpPerspective(np.ones_like(self.luma), to_delivered, (wd, hd), flags=cv2.INTER_LINEAR)
        # erode the mask to drop edge pixels blended with the border
        valid = cv2.erode(valid, np.ones((5, 5), np.uint8))
        # Extract the watermark from the warped image
        return watermark.extract_aligned(y, valid, key)

    def unwarp_rgb(self, H: np.ndarray, original_size: tuple[int, int], delivered_size: tuple[int, int],
                   pre: np.ndarray | None = None) -> np.ndarray:
        """Warp the full-color leak back to the delivered geometry, undoing crops, rotations, skew and scaling."""
        to_delivered = self._to_delivered(H, original_size, delivered_size, pre)
        return cv2.warpPerspective(self.rgb, to_delivered, delivered_size, flags=cv2.INTER_CUBIC)


def describe(H: np.ndarray, leak_size: tuple[int, int], original_size: tuple[int, int]) -> dict:
    """Human-readable summary of how the leak differs from the original."""
    a, b, c, d = H[0, 0], H[0, 1], H[1, 0], H[1, 1]
    det = a * d - b * c
    mirrored = det < 0
    scale = math.sqrt(abs(det))  # original px per leak px
    angle = math.degrees(math.atan2(c, a)) if not mirrored else math.degrees(math.atan2(-c, -a))
    angle = (angle + 180) % 360 - 180
    wl, hl = leak_size
    corners = cv2.perspectiveTransform(np.float32([[[0, 0], [wl, 0], [wl, hl], [0, hl]]]), H)[0]
    wo, ho = original_size
    x0, y0 = np.clip(corners.min(0), 0, [wo, ho])
    x1, y1 = np.clip(corners.max(0), 0, [wo, ho])
    covered = float((x1 - x0) * (y1 - y0) / (wo * ho))
    perspective = float(abs(H[2, 0]) * wl + abs(H[2, 1]) * hl) > 0.02
    return {
        "leak_scale": round(1 / scale, 3) if scale else None,  # leak px per original px
        "rotation_deg": round(angle, 1),
        "mirrored": bool(mirrored),
        "perspective": perspective,
        "area_covered": round(min(covered, 1.0), 3),
    }
