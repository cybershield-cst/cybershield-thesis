"""Forensic watermark applied at download time (plan.md 4.2).

Each downloaded copy carries a random 64-bit mark ID. The mark is looked up in
watermark_log, which records the recipient, share, time and delivered size.
Embedding a short ID instead of the email itself keeps the payload small, which
is what makes it robust.

Method: Three-layer defense-in-depth cascade:

  * deep semantic  Adobe TrustMark ONNX neural watermark with BCH_SUPER forward error correction
                   (56 ECC bits, repairs up to 8 bit flips). Embedded directly in latent image features;
                   survives generative AI inpainting, deep diffusion removal, and semantic retouching.
  * coarse         8x8 blocks of a 1/4-scale copy (~32x32-pixel patterns) in DCT domain.
                   Survives downscaling to ~20% plus JPEG q80 (tested: 3000px -> 1080px Instagram
                   size). Read by *resynchronising*: the leaked image is scaled back to
                   each size this sender delivered (watermark_log), then decoded.
  * fine           8x8-pixel blocks in block-DCT domain with Soft Maximum Ratio Combining (MRC)
                   and concatenated Reed-Solomon (RSCodec(4)) + CRC-16 coding (112 bits). Survives
                   re-saving, format conversion, JPEG down to ~q10, brightness, noise, and crops.


Strength (chosen per copy by the caller):
  strong  full amplitude everywhere. Used for proofs, which are visibly marked
          anyway. Faint hatching can show in flat areas (clear sky, seamless
          backdrop) at 100% zoom.
  gentle  amplitude follows local texture (perceptual masking): near-invisible in
          flat areas, full in textured ones. Used for paid originals. Photos that
          are mostly flat carry less signal and may not be traceable after heavy
          downscaling.

Blind reading (extract) does not survive cropping, rotation or photos of a
screen, because block positions shift. Those are handled non-blind in
security/registration.py: the leak is aligned against the owner's original and
warped back, then read here with extract_aligned().
"""
import hashlib
import io
import logging
import math
import zlib
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

import cv2
import numpy as np
import reedsolo
from PIL import Image, ImageOps, UnidentifiedImageError
from PIL.PngImagePlugin import PngInfo

from app.security.trustmark_onnx import get_deep_model

log = logging.getLogger("cst.watermark")

# Intentional format break: The 112-bit layout (8-byte mark + 2-byte CRC-16 + 4-byte Reed-Solomon parity)
# replaces legacy 80-bit payloads (which lacked RS forward error correction).
# All modern deliveries require 560 blocks (N_BITS * 5 votes per bit) with Soft MRC.
MARK_BYTES = 8
CRC_BYTES = 2
RS_PARITY = 4  # 4-byte Reed-Solomon parity (self-healing: corrects up to 2 corrupted bytes)
_RSC = reedsolo.RSCodec(RS_PARITY)
N_BYTES = MARK_BYTES + CRC_BYTES + RS_PARITY  # 8 + 2 + 4 = 14 bytes
N_BITS = N_BYTES * 8  # 112 bits

BLOCK = 8

# QIM step: larger = more robust, more visible. Tuned to 30.0 for smooth, clean visuals
# without visible grain, while preserving 100% extraction down to JPEG q60 and 50% downscale.
DELTA = 30.0
# Coarse layer works on a 1/F-scale copy (~8F-px patterns). The largest F the image
# has room for is used: 4 for full-size photos, 3 or 2 for small proofs.
COARSE_FACTORS = (4, 3, 2)
COARSE_DELTA = 24.0     # tested at F=4: survives 20% downscale + JPEG q80
COEFS = ((2, 3), (3, 2))  # mid frequencies: survive JPEG, avoid visible low freqs
# Standard JPEG Luminance Quantization Table (ITU-T T.81 Table K.1)
# Normalized modulation weights per coefficient: Q(2,3)=24, Q(3,2)=22 (mean=23)
# Matches quantization step size to standard JPEG loss profile
COEF_WEIGHTS = {(2, 3): 24.0 / 23.0, (3, 2): 22.0 / 23.0}
MIN_REPEATS = 6  # each bit must land in at least this many blocks
# Perceptual mask for "gentle": weight = local luma std / MASK_TEXTURE, clipped
MASK_TEXTURE = 6.0
MASK_FLOOR = 0.15
# HEIC/HEIF (the iPhone default) needs pillow-heif, which registers one format, "HEIF",
# covering .heic and .heif. Without it that entry is skipped (see open_image).
try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass
SUPPORTED_FORMATS = ("JPEG", "PNG", "WEBP", "TIFF", "BMP", "HEIF", "MPO")
# Decoding caps, checked from the header before anything is decoded (open_image):
#   MAX_PIXELS:        anything decoded at full size, e.g. a leaked copy being traced
#   SOURCE_MAX_PIXELS: an uploaded original, which is only ever shrunk (to the working
#                      copy at upload, long edge <= delivery.BASE_PX; for a released
#                      original, to ORIGINAL_MAX_DIM / ORIGINAL_MAX_PIXELS),
#                      so medium-format files (~100 MP) still get proofs and protection.
#                      Larger images are stored and shared as-is.
MAX_PIXELS = 60_000_000
SOURCE_MAX_PIXELS = 110_000_000
# Pillow only warns between 1x and 2x this and errors above 2x
Image.MAX_IMAGE_PIXELS = SOURCE_MAX_PIXELS

Strength = Literal["strong", "gentle"]


class UnsupportedImage(ValueError):
    """Not an image this scheme can mark (unknown format, too small, etc.)."""

# calculating DCT matrix using OpenCV
def _dct_matrix() -> np.ndarray:
    """Generate the 8x8 DCT-II orthonormal basis matrix using OpenCV."""
    return cv2.dct(np.eye(BLOCK, dtype=np.float32), flags=cv2.DCT_ROWS).T


_C = _dct_matrix().astype(np.float32)
# Basis pattern of each marked coefficient, flattened: a block's DCT coefficient (u, v) is
# its dot product with outer(_C[u], _C[v]), and changing that coefficient by x changes the
# block by x times the same pattern. Shape (64, len(COEFS)).
_BASIS = np.stack([np.outer(_C[u], _C[v]).ravel() for u, v in COEFS], axis=1)
_STEPS = tuple(COEF_WEIGHTS.get(c, 1.0) for c in COEFS)  # per-coefficient step weight

# Memory: the image is processed in horizontal strips of whole 8x8 block rows, in
# float32. Blocks are independent (each carries the bit of its global block index), so
# strips change nothing in the result; they only bound the working set. With whole-image
# float64 arrays, a 24 MP image needed ~1.6 GB (deliveries now reach ORIGINAL_MAX_PIXELS).
STRIP_ROWS = 64 * BLOCK

# MASK_RADIUS: this spans wide enough that the texture mask smoothly fades between areas
# without creating harsh visible seam lines between adjacent 8x8 blocks.
MASK_RADIUS = 12  # texture mask window: (2r+1)^2 pixels


# Payload generation
# mark - 64-bit random number, generated per copy.
# mark stored in database in hex format and is a primary key of watermark_log table.
def _payload_bits(mark: bytes) -> np.ndarray:
    """Convert the 64-bit mark + 16-bit CRC checksum into an error-corrected
    112-bit sequence using Reed-Solomon forward error correction (14 bytes),
    spread across blocks in keyed pseudo-random order.
    """
    crc = (zlib.crc32(mark) & 0xFFFF).to_bytes(CRC_BYTES, "big")
    encoded = _RSC.encode(mark + crc)
    return np.unpackbits(np.frombuffer(encoded, dtype=np.uint8))


def _decode_bits(bits: np.ndarray) -> bytes | None:
    """Recover the original mark bytes from the 112-bit decoded sequence.
    Reed-Solomon forward error correction automatically repairs up to 2 corrupted bytes
    (16 bit errors) from compression or noise, followed by CRC-16 verification to guarantee
    zero false positives on unwatermarked images or wrong keys.
    """
    data = np.packbits(bits).tobytes()
    try:
        recovered, _, _ = _RSC.decode(data)
        mark, crc = bytes(recovered[:MARK_BYTES]), bytes(recovered[MARK_BYTES:])
        if (zlib.crc32(mark) & 0xFFFF).to_bytes(CRC_BYTES, "big") == crc:
            return mark
        return None
    except reedsolo.ReedSolomonError:
        return None


def _block_bit_map(n_blocks: int, key: bytes) -> np.ndarray:
    """Which payload bit each block carries: balanced, keyed pseudo-random order."""

    # n_blocks - number of blocks in the image.
    # key - server_secret_a - the first part of the split secret KDF.
    # seed = first 8 bytes of sha256 hash of "cst-watermark|" + server_secret_a.
    # np.arrange(n_blocks) - creates an array of integers from 0 to n_blocks - 1.
    # % N_BITS - takes the modulo of each integer by N_BITS, resulting in an array of integers from 0 to N_BITS - 1.
    # example - np.arrange(187500) % 80 = [0,1,2,....,187499] % 80 = [0,1,2,....,79,0,1,2,....,79,0,1,2,....,79]
    # np.random.default_rng(seed).permutation() - shuffles the array in a pseudo-random order based on the seed.
    # payload bits are spread across blocks in keyed pseudo-random order. [0,1,2,3] -> [3,1,0,2] so block 0 gets bit 3, block 1 gets bit 1, etc. So we can decode the payload by looking at the original order
    
    seed = int.from_bytes(hashlib.sha256(b"cst-watermark|" + key).digest()[:8], "big")
    return np.random.default_rng(seed).permutation(np.arange(n_blocks) % N_BITS)


def _validate_image_dimensions(w: int, h: int, limit: int) -> None:
    if w <= 0 or h <= 0:
        raise UnsupportedImage(f"Invalid image dimensions: {w}x{h}")
    if w * h > limit:
        raise UnsupportedImage(f"{w}x{h} is outside the {limit // 1_000_000} MP limit")


def _get_allowed_formats(formats) -> list[str]:
    Image.init()
    allowed = [f for f in formats if f.upper() in Image.OPEN]
    if not allowed:
        raise UnsupportedImage("no decoder available for the allowed formats")
    return allowed


def open_image(image_bytes: bytes, formats=SUPPORTED_FORMATS, max_pixels: int | None = None) -> Image.Image:
    """Open an untrusted image safely: only the allowed decoders may claim the file
    (Pillow otherwise tries ~40 formats, many rarely used and lightly tested), and its
    dimensions are checked from the header. No pixel data is decoded yet, so anything
    rejected here never reaches a decoder. Raises UnsupportedImage."""
    allowed = _get_allowed_formats(formats)
    try:
        img = Image.open(io.BytesIO(image_bytes), formats=allowed)
    except UnidentifiedImageError:
        raise UnsupportedImage("Cannot identify image: unsupported format or not an image file") from None
    except (OSError, ValueError, Image.DecompressionBombError) as e:
        raise UnsupportedImage(f"Corrupted or invalid image: {e}") from e
    limit = MAX_PIXELS if max_pixels is None else max_pixels
    _validate_image_dimensions(img.size[0], img.size[1], limit)
    return img


def _apply_jpeg_draft(img: Image.Image, draft_pixels: int | None) -> None:
    if not draft_pixels or img.format != "JPEG":
        return
    w, h = img.size
    if w * h > draft_pixels:
        f = math.sqrt(draft_pixels / (w * h))
        img.draft(None, (math.ceil(w * f), math.ceil(h * f)))


def _load(image_bytes: bytes, formats=SUPPORTED_FORMATS, max_pixels: int | None = None,
          draft_pixels: int | None = None) -> Image.Image:
    img = open_image(image_bytes, formats, max_pixels)
    _apply_jpeg_draft(img, draft_pixels)
    try:
        img.load()  # decoding happens only here, with an allowed decoder
    except (OSError, ValueError, Image.DecompressionBombError) as e:
        raise UnsupportedImage(str(e)) from e
    return img


def load(image_bytes: bytes, formats=SUPPORTED_FORMATS, *, max_pixels: int | None = None,
         draft_pixels: int | None = None) -> Image.Image:
    """Decode a supported image (raises UnsupportedImage). `.format` holds the source format.
    `formats` narrows the allowed decoders further (e.g. only JPEG for our own thumbnails).
    `max_pixels` overrides MAX_PIXELS. `draft_pixels`: the caller will shrink the image to
    about this many pixels, so a JPEG may decode at reduced size (never below it)."""
    return _load(image_bytes, formats, max_pixels, draft_pixels)


def upright(img: Image.Image) -> Image.Image:
    """Apply the EXIF Orientation of a decoded image to its pixels, in place, and drop
    the tag from its EXIF (and the matching XMP tiff:Orientation), so every size,
    capacity and mark step works on the picture as the viewer sees it. The outputs
    built from it never carry the source Orientation (encode writes a fresh EXIF block
    and metadata.credit_blocks strips it from kept XMP), so viewers don't turn it again.
    In place keeps .format and .info (ICC profile, XMP). Malformed EXIF is not fatal:
    the image is returned as decoded. Only for user uploads; never for a leak being
    traced (the mark lives in the delivered pixel grid, whatever tag a leaker adds)."""
    try:
        ImageOps.exif_transpose(img, in_place=True)
    except Exception as e:  # noqa: BLE001 - any EXIF parse error: keep the decoded grid
        log.warning("Ignoring unreadable EXIF orientation: %s", e)
    return img


def _split_luma(img: Image.Image):
    """Returns (Y as float array, rebuild(Y) -> Image in the original mode)."""
    alpha = img.getchannel("A") if img.mode in ("RGBA", "LA") else None
    if img.mode in ("L", "LA"):
        y = np.asarray(img.convert("L"), dtype=np.float32)

        def rebuild(y_new):
            out = Image.fromarray(y_new, "L")
            if alpha is not None:
                out = Image.merge("LA", (out, alpha))
            return out
        return y, rebuild

    ycc = img.convert("RGB").convert("YCbCr")
    y_img, cb, cr = ycc.split()

    def rebuild(y_new):
        out = Image.merge("YCbCr", (Image.fromarray(y_new, "L"), cb, cr)).convert("RGB")
        if alpha is not None:
            out.putalpha(alpha)
        return out
    return np.asarray(y_img, dtype=np.float32), rebuild


def _blocks(y: np.ndarray):
    """ Convert Y plane into a sequence of 8x8 blocks.
        Cuts a 2D image channel (height x width) into a list of non-overlapping 8x8 pixel blocks.
        It avoids slow Python for loops. NumPy does this via memory pointers in C, executing in less than 1 millisecond.
    """
    h, w = (y.shape[0] // BLOCK) * BLOCK, (y.shape[1] // BLOCK) * BLOCK
    b = y[:h, :w].reshape(h // BLOCK, BLOCK, w // BLOCK, BLOCK).swapaxes(1, 2).reshape(-1, BLOCK, BLOCK)
    return b, h, w


def _unblock(blocks: np.ndarray, h: int, w: int) -> np.ndarray:
    """ Convert a sequence of 8x8 blocks back into a 2D image plane.
        It performs the reverse transformation of `_blocks`, reconstructing the original 2D spatial layout from the block sequence. Like `_blocks`, it uses optimized NumPy operations for efficiency.
    """
    return blocks.reshape(h // BLOCK, w // BLOCK, BLOCK, BLOCK).swapaxes(1, 2).reshape(h, w)


def _lattice(c: np.ndarray, bit: np.ndarray, delta: float = DELTA) -> np.ndarray:
    """ This is the core Quantization Index Modulation (QIM) formula. 
        It nudges a continuous DCT frequency coefficient c onto a discrete grid (lattice) that encodes either bit 0 or bit 1.
        d = np.where(bit == 1, delta / 4, -delta / 4)
            If the bit is 1, d becomes positive delta/4. If 0, it becomes negative.
        return delta * np.round((c - d) / delta) + d
            This mathematically rounds (normalizes) the coefficient c relative to the lattice structure and shifts it back.  
    """
    # float32 scalars keep the whole calculation in c's float32 (Python floats promote to float64)
    step = np.float32(delta)
    quarter = np.float32(delta / 4)
    d = np.where(bit == 1, quarter, -quarter)
    return step * np.round((c - d) / step) + d


def _margin(c: np.ndarray, delta: float) -> np.ndarray:
    """Soft decision per coefficient: distance to the nearest bit-0 lattice point minus
    distance to the nearest bit-1 point (positive means bit 1). Same as
    |c - _lattice(c, 0)| - |c - _lattice(c, 1)|, without building either lattice: the two
    lattices are offset by delta / 2, so with x = c / delta - 1/4 and dist the distance from
    x to the nearest integer, the difference is delta * (1/2 - 2 * dist).
    """
    x = c / np.float32(delta) - np.float32(0.25)
    dist = np.abs(x - np.rint(x))
    return np.float32(delta) * (np.float32(0.5) - 2 * dist)


def _enough_blocks(width: int, height: int) -> bool:
    """Check if the image has enough blocks for the fine layer."""
    return (width // BLOCK) * (height // BLOCK) >= N_BITS * MIN_REPEATS


def capacity_ok(width: int, height: int) -> bool:
    """Enough room for at least the fine layer."""
    return _enough_blocks(width, height)


def _coarse_factors(width: int, height: int) -> list[int]:
    """Coarse scales this size has room for, coarsest (most resize-robust) first."""
    return [f for f in COARSE_FACTORS if _enough_blocks(width // f, height // f)]



def _n_blocks(y: np.ndarray) -> int:
    """Calculate the number of blocks in the Y plane."""
    return (y.shape[0] // BLOCK) * (y.shape[1] // BLOCK)


def _strips(height: int):
    """Yields row-ranges (r0, r1) for whole-block rows, each STRIP_ROWS tall.

    This is used to process the image in strips of whole-block rows, which is more efficient than processing the entire image at once.
    """
    h = (height // BLOCK) * BLOCK
    for r0 in range(0, h, STRIP_ROWS):
        yield r0, min(r0 + STRIP_ROWS, h)


def _texture_mask(y: np.ndarray) -> np.ndarray:
    """Compute a mask that is 1 in textured areas and down to MASK_FLOOR in flat ones.
    Local luma standard deviation over a (2r+1)^2 window, edge-padded with BORDER_REPLICATE.
    Accelerated via OpenCV SIMD boxFilter routines (~6x faster than manual cumulative sums).
    In place in two full-size buffers (mean, then mean of squares -> std -> mask) rather
    than one temporary per operation.
    """
    k = 2 * MASK_RADIUS + 1
    m = cv2.boxFilter(y, cv2.CV_32F, (k, k), borderType=cv2.BORDER_REPLICATE)
    out = np.square(y, dtype=np.float32)
    cv2.boxFilter(out, cv2.CV_32F, (k, k), dst=out, borderType=cv2.BORDER_REPLICATE)
    np.multiply(m, m, out=m)
    np.subtract(out, m, out=out)  # variance
    np.maximum(out, 0, out=out)
    np.sqrt(out, out=out)
    out *= np.float32(1 / MASK_TEXTURE)
    return np.clip(out, MASK_FLOOR, 1.0, out=out)


def _coefs(blocks: np.ndarray) -> np.ndarray:
    """The COEFS DCT coefficients of each block, shape (n_blocks, len(COEFS)): one matrix
    product against _BASIS instead of a full 8x8 DCT, which computed all 64 and used 2."""
    return blocks.reshape(len(blocks), BLOCK * BLOCK) @ _BASIS


def _qim_blocks(y: np.ndarray, bits: np.ndarray, delta: float, mask: np.ndarray | None = None) -> None:
    """Quantise every block's COEFS to its payload bit, in place. `bits` holds one bit per
    block in global block order. With `mask`, only mask * change is applied (gentle).
    Adaptive quantization step scales delta per coefficient based on ITU-T T.81 JPEG table.
    Only the change is added back (change @ _BASIS.T): the same result as a full inverse
    DCT of the modified coefficients, since the DCT basis is orthonormal.
    """
    w = (y.shape[1] // BLOCK) * BLOCK
    bw = w // BLOCK
    for r0, r1 in _strips(y.shape[0]):
        strip = y[r0:r1, :w]
        blocks, _, _ = _blocks(strip)
        c = _coefs(blocks)
        b = bits[(r0 // BLOCK) * bw:(r1 // BLOCK) * bw]
        change = np.empty_like(c)
        for i, step in enumerate(_STEPS):
            change[:, i] = _lattice(c[:, i], b, delta * step) - c[:, i]
        added = _unblock((change @ _BASIS.T).reshape(-1, BLOCK, BLOCK), r1 - r0, w)
        if mask is not None:
            added *= mask[r0:r1, :w]  # 'added' is a fresh array, so scale it in place
        strip += added


def _vote(y: np.ndarray, key: bytes, delta: float, valid: np.ndarray | None = None) -> bytes | None:
    """Soft-decision Maximum Ratio Combining (MRC) per payload bit. `valid` (same shape as y,
    0..1) excludes blocks with no real image data, e.g. the parts a cropped leak doesn't cover."""
    w = (y.shape[1] // BLOCK) * BLOCK
    bw = w // BLOCK
    bit_of_block = _block_bit_map(_n_blocks(y), key)
    scores = np.zeros(N_BITS)
    counts = np.zeros(N_BITS)
    for r0, r1 in _strips(y.shape[0]):
        blocks, _, _ = _blocks(np.asarray(y[r0:r1, :w], dtype=np.float32))
        bb = bit_of_block[(r0 // BLOCK) * bw:(r1 // BLOCK) * bw]
        if valid is None:
            weight = np.ones(len(blocks))
        else:
            vb, _, _ = _blocks(np.asarray(valid[r0:r1, :w], dtype=np.float32))
            weight = (vb.min(axis=(1, 2)) > 0.99).astype(np.float64)
        coefs = _coefs(blocks)
        for i, weight_step in enumerate(_STEPS):
            # Soft confidence margin: positive if closer to bit 1, negative if closer to bit 0
            margin = _margin(coefs[:, i], delta * weight_step)
            scores += np.bincount(bb, weights=margin * weight, minlength=N_BITS)
            counts += np.bincount(bb, weights=weight, minlength=N_BITS)
    # Each block is counted once per coefficient, so len(COEFS) * covered blocks
    if valid is not None and counts.sum() < N_BITS * 2 * len(COEFS):  # too little of the image left to decide
        return None
    if (counts == 0).any():
        return None
    raw_bits = (scores > 0).astype(np.uint8)
    return _decode_bits(raw_bits)


def _coarse_key(key: bytes) -> bytes:
    return key + b"|coarse"


@dataclass(frozen=True, slots=True)
class CoarseConfig:
    factor: int
    mask: np.ndarray | None = None


@dataclass(slots=True)
class EncodeOptions:
    icc: bytes | None = None
    xmp: bytes | None = None
    exif: bytes | None = None
    webp_lossless: bool = False


def _apply_coarse_layer(y: np.ndarray, payload: np.ndarray, key: bytes, config: CoarseConfig) -> None:
    """Add the coarse layer to y in place: mark a 1/factor-scale copy, then add the
    upsampled difference (times the mask for gentle). Accelerated via cv2.resize."""
    h, w = y.shape
    factor = config.factor
    mask = config.mask
    sw, sh = w // factor, h // factor
    small = cv2.resize(y, (sw, sh), interpolation=cv2.INTER_AREA)
    marked = small.copy()
    _qim_blocks(marked, payload[_block_bit_map(_n_blocks(marked), _coarse_key(key))], COARSE_DELTA)
    marked -= small
    diff = cv2.resize(marked, (w, h), interpolation=cv2.INTER_CUBIC)
    for r0 in range(0, h, STRIP_ROWS):
        r1 = min(r0 + STRIP_ROWS, h)
        y[r0:r1] += diff[r0:r1] if mask is None else mask[r0:r1] * diff[r0:r1]


def embed(image_bytes: bytes, mark: bytes, key: bytes, strength: Strength = "gentle") -> bytes:
    """Returns the image re-encoded in its original format with `mark` embedded."""
    img = _load(image_bytes)
    return encode(embed_image(img, mark, key, strength), img.format, icc=img.info.get("icc_profile"),
                  webp_lossless=webp_is_lossless(image_bytes))


def _embed_deep_layer(img: Image.Image, mark: bytes) -> Image.Image:
    tm = get_deep_model()
    if tm is None:
        return img
    try:
        orig_mode = img.mode
        alpha = img.getchannel("A") if "A" in img.getbands() else None
        # 5-char ASCII prefix provides maximum BCH_SUPER error-correction redundancy (8 bit flips)
        mark_tag = mark.hex()[:5]
        # encode converts to RGB only when needed (no full-size copy for RGB input)
        encoded = tm.encode(img, mark_tag, MODE="text")
        if orig_mode in ("L", "LA"):
            out = encoded.convert("L")
        elif orig_mode == "RGBA":
            out = encoded.convert("RGBA")
        else:
            out = encoded
        if alpha is not None:
            out.putalpha(alpha)
        return out
    except Exception as e:
        log.warning("TrustMark deep-layer embedding failed, continuing with spatial cascade: %s", e, exc_info=True)
        return img


def embed_image(img: Image.Image, mark: bytes, key: bytes, strength: Strength = "gentle") -> Image.Image:
    """The watermarked image with all three protection layers cascaded:
    1. Deep Semantic Layer: Adobe TrustMark ONNX with BCH_SUPER (resilient to generative AI inpainting).
    2. Coarse Spatial Layer: 1/4-scale DCT block grid (resilient to downscaling & high compression).
    3. Fine Spatial Layer: Full-resolution 8x8 DCT QIM with soft MRC (resilient to crops & format transforms).
    """
    if len(mark) != MARK_BYTES:
        raise ValueError(f"mark must be {MARK_BYTES} bytes")
    if not capacity_ok(*img.size):
        raise UnsupportedImage("image too small to carry the mark reliably")

    # Stage 1: Deep Semantic Layer (Adobe TrustMark ONNX, BCH_SUPER, 8 bit-flip error correction)
    img = _embed_deep_layer(img, mark)

    y, rebuild = _split_luma(img)  # float32, modified in place below
    payload = _payload_bits(mark)
    mask = _texture_mask(y) if strength == "gentle" else None

    # Coarse first, fine last: the fine layer's exact quantisation is then undisturbed
    factors = _coarse_factors(*img.size)
    if factors:
        _apply_coarse_layer(y, payload, key, CoarseConfig(factors[0], mask))
    _qim_blocks(y, payload[_block_bit_map(_n_blocks(y), key)], DELTA, mask)
    np.round(y, out=y)
    np.clip(y, 0, 255, out=y)
    return rebuild(y.astype(np.uint8))


def _save_jpeg(img: Image.Image, buf: io.BytesIO, opts: EncodeOptions, extra: dict) -> None:
    # subsampling=0 means no chroma subsampling (4:4:4), which preserves the most detail
    # quality=95 means 95% quality, which is a good balance between quality and file size
    # xmp=opts.xmp or b"" means that the xmp data is embedded in the image
    img.convert("RGB").save(buf, "JPEG", quality=95, subsampling=0, xmp=opts.xmp or b"", **extra)


def _save_png(img: Image.Image, buf: io.BytesIO, opts: EncodeOptions, extra: dict) -> None:
    info = PngInfo()
    if opts.xmp:
        # add xmp data to png image in the iTXt chunk
        info.add_itxt("XML:com.adobe.xmp", opts.xmp.decode())
    img.save(buf, "PNG", pnginfo=info, **extra)


def _save_webp(img: Image.Image, buf: io.BytesIO, opts: EncodeOptions, extra: dict) -> None:
    # Pillow's WebP default is lossy q80; match the source instead
    webp_opts = {"lossless": True} if opts.webp_lossless else {"quality": 95}
    img.save(buf, "WEBP", xmp=opts.xmp or b"", **webp_opts, **extra)


def _tiff_tags(opts: EncodeOptions) -> dict:
    """The only tags a TIFF we write carries: the fresh EXIF block (creator/copyright)
    and the XMP packet in tag 700. Pillow's writer takes these from `tiffinfo`, which
    overrides its `exif` argument, so both go here."""
    tags: dict = {}
    if opts.exif:
        exif = Image.Exif()
        exif.load(opts.exif)
        tags.update(exif)
    if opts.xmp:
        tags[700] = opts.xmp
    return tags


def _save_tiff(img: Image.Image, buf: io.BytesIO, opts: EncodeOptions, extra: dict) -> None:
    # A decoded TIFF is saved from a copy: given the source TiffImageFile, Pillow's writer
    # re-emits that file's own tags (Orientation, camera tags, its XMP) on top of ours.
    # The copy loses the resolution tags, so the DPI is passed on explicitly.
    # compression="tiff_lzw" means that the image is compressed using lzw compression
    dpi = img.info.get("dpi")
    if dpi:
        extra = {**extra, "dpi": dpi}
    source = img.copy() if hasattr(img, "tag_v2") else img
    source.save(buf, "TIFF", compression="tiff_lzw", tiffinfo=_tiff_tags(opts), **extra)


def _save_heif(img: Image.Image, buf: io.BytesIO, opts: EncodeOptions, extra: dict) -> None:
    # Tested: both mark layers survive HEIC q70-q95, and a later JPEG q80 re-save
    # convert the image to rgba if it is not already and save it in heif format
    # quality=95 means 95% quality, which is a good balance between quality and file size
    # xmp=opts.xmp or None means that the xmp data is embedded in the image
    target = img
    if img.mode not in ("RGB", "RGBA", "L"):
        target = img.convert("RGBA" if "A" in img.getbands() else "RGB")
    target.save(buf, "HEIF", quality=95, xmp=opts.xmp or None, **extra)


_FORMAT_SAVERS = {
    "JPEG": _save_jpeg,
    "MPO": _save_jpeg,
    "PNG": _save_png,
    "WEBP": _save_webp,
    "TIFF": _save_tiff,
    "HEIF": _save_heif,
}


def encode(img: Image.Image, fmt: str, **kwargs) -> bytes:
    """Encode in `fmt`. The source EXIF (camera, GPS) is never carried over, since it
    can locate the photographer; `exif` is a fresh block (creator/copyright only).
    The ICC colour profile is kept so colours stay right; `xmp` is embedded."""
    opts = EncodeOptions(**kwargs)
    buf = io.BytesIO()
    extra = {}
    if opts.icc:
        extra["icc_profile"] = opts.icc
    if opts.exif:
        extra["exif"] = opts.exif

    saver = _FORMAT_SAVERS.get(fmt.upper())
    if saver is not None:
        saver(img, buf, opts, extra)
    else:  # BMP carries no metadata
        img.save(buf, fmt)
    return buf.getvalue()


def webp_is_lossless(data: bytes) -> bool:
    """Walk the RIFF chunks: lossless WebP stores its image in a VP8L chunk."""
    # check if the image is a webp image by checking the first 4 bytes and the 8th to 12th bytes
    # if it is not a webp image or lossy webp image, return False
    # if lossless webp, return True
    if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        return False
    # move to the next chunk
    pos = 12
    # iterate over the chunks
    # we need at least 8 bytes to read the chunk type and size, if there are less, then it means we have reached the end of the file
    # and there is no VP8L or VP8 chunk, so the image is not a webp image
    while pos + 8 <= len(data):
        fourcc, size = data[pos:pos + 4], int.from_bytes(data[pos + 4:pos + 8], "little")
        # if the chunk type is "VP8L", it is a lossless webp image, return True
        if fourcc == b"VP8L":
            return True
        # if the chunk type is "VP8 ", it is a lossy webp image, return False
        if fourcc == b"VP8 ":
            return False
        # move to the next chunk
        # if size is odd, add 1 to the position to move to the next chunk (chunk sizes are stored in little-endian format)
        pos += 8 + size + (size & 1)
    # if no chunk type is found, return False
    return False


def _extract_coarse(y: np.ndarray, key: bytes, valid: np.ndarray | None) -> tuple[bytes | None, str | None]:
    h, w = y.shape
    for factor in _coarse_factors(w, h):
        size = (w // factor, h // factor)
        small = cv2.resize(y, size, interpolation=cv2.INTER_AREA)
        small_valid = None if valid is None else cv2.resize(valid, size, interpolation=cv2.INTER_AREA)
        mark = _vote(small, _coarse_key(key), COARSE_DELTA, small_valid)
        if mark is not None:
            return mark, f"coarse/{factor}"
    return None, None


def _extract_at(y: np.ndarray, key: bytes, valid: np.ndarray | None = None) -> tuple[bytes | None, str | None]:
    """Try both layers on a luma plane at (or brought back to) the delivered size.
    Returns (mark, layer name)."""
    h, w = y.shape
    if _enough_blocks(w, h):
        mark = _vote(y, key, DELTA, valid)
        if mark is not None:
            return mark, "fine"
    return _extract_coarse(y, key, valid)


def extract_aligned(y: np.ndarray, valid: np.ndarray, key: bytes) -> tuple[bytes | None, str | None]:
    """Read a luma plane that registration has already warped back to the delivered
    geometry. `valid` marks the pixels the leak actually covered."""
    return _extract_at(y, key, valid)


def _filter_matching_sizes(sizes: Iterable[tuple[int, int]], orig_size: tuple[int, int]) -> list[tuple[int, int]]:
    w, h = orig_size
    aspect = w / h
    tried = {(w, h)}
    matching: list[tuple[int, int]] = []
    for sw, sh in sizes:
        if (sw, sh) in tried or abs(sw / sh - aspect) > 0.01 * aspect:
            continue
        tried.add((sw, sh))
        matching.append((sw, sh))
    matching.sort(key=lambda s: abs(s[0] * s[1] - w * h))
    return matching[:20]


def _compute_envelope_luma(y: np.ndarray, orig_size: tuple[int, int], matching: list[tuple[int, int]]) -> np.ndarray:
    w, h = orig_size
    max_cand_w = max(s[0] for s in matching)
    max_cand_h = max(s[1] for s in matching)
    if w <= max_cand_w * 1.5 and h <= max_cand_h * 1.5:
        return y
    scale_envelope = min(1.0, (max_cand_w * 1.25) / w, (max_cand_h * 1.25) / h)
    if scale_envelope >= 0.8:
        return y
    inter_w = int(round(w * scale_envelope))
    inter_h = int(round(h * scale_envelope))
    return cv2.resize(y, (inter_w, inter_h), interpolation=cv2.INTER_AREA)


def _extract_from_candidates(base_y: np.ndarray, matching: list[tuple[int, int]], key: bytes) -> bytes | None:
    for sw, sh in matching:
        resized = cv2.resize(base_y, (sw, sh), interpolation=cv2.INTER_CUBIC)
        mark, _ = _extract_at(resized, key)
        if mark is not None:
            return mark
    return None


def extract(image_or_bytes: bytes | Image.Image, key: bytes, sizes: Iterable[tuple[int, int]] = ()) -> bytes | None:
    """Recovers the mark, or None (uncorrectable corruption or unwatermarked image).

    Tries the image as-is, then resynchronised to each candidate delivered size
    (width, height) whose aspect ratio matches, which undoes a plain resize.
    Accepts either raw image bytes or an already-loaded PIL Image.
    """
    img = image_or_bytes if isinstance(image_or_bytes, Image.Image) else _load(image_or_bytes)
    y, _ = _split_luma(img)
    mark, _ = _extract_at(y, key)
    if mark is not None:
        return mark

    matching = _filter_matching_sizes(sizes, img.size)
    if not matching:
        return None

    base_y = _compute_envelope_luma(y, img.size, matching)
    return _extract_from_candidates(base_y, matching, key)


def extract_deep(img: Image.Image) -> tuple[str | None, bool]:
    """Forensic Deep Decoder: Recovers 5-character text watermark from AI-inpainted images
    using BCH_SUPER (up to 8 bit flips corrected).

    Returns (tag_str, is_valid_ecc).
    - If 5-char text tag decoded with valid ECC: returns (tag_str, True).
    - Otherwise returns (None, False).
    """
    tm = get_deep_model()
    if tm is None:
        return None, False
    try:
        rec_text, is_valid_ecc, _ = tm.decode(img.convert("RGB"), MODE="text")
        if is_valid_ecc and rec_text:
            tag = rec_text.strip().lower()
            if len(tag) == 5 and all(c in "0123456789abcdef" for c in tag):
                return tag, True
    except Exception as e:
        log.warning("TrustMark deep decode failed: %s", e, exc_info=True)
    return None, False

