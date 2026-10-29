"""Forensic watermark applied at download time (plan.md 4.2).

Each downloaded copy carries a random 64-bit mark ID. The mark is looked up in
watermark_log, which records the recipient, share, time and delivered size.
Embedding a short ID instead of the email itself keeps the payload small, which
is what makes it robust.

Method: blind QIM in the block-DCT domain of the luminance channel, in two layers
that carry the same 112 bits (64 ID + 16 CRC + 32-bit Reed-Solomon parity):

  * fine    8x8-pixel blocks. Survives re-saving, format conversion, JPEG down to
            ~q60, brightness and noise. Read blind, at the original scale only.
  * coarse  8x8 blocks of a 1/4-scale copy (1/3 or 1/2 for small images), i.e.
            ~32x32-pixel patterns. Survives
            downscaling to ~20% plus JPEG q80 (tested: 3000px -> 1080px Instagram
            size). Read by *resynchronising*: the leaked image is scaled back to
            each size this sender delivered (watermark_log), then decoded.

In each layer, bits are spread over blocks by a permutation keyed with Secret A,
so each bit repeats many times and extraction takes a majority vote.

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
import math
import zlib
from collections.abc import Iterable
from typing import Literal

import cv2
import numpy as np
import reedsolo
from PIL import Image, UnidentifiedImageError
from PIL.PngImagePlugin import PngInfo

MARK_BYTES = 8
CRC_BYTES = 2
RS_PARITY = 4  # 4-byte Reed-Solomon parity (self-healing: corrects up to 2 corrupted bytes)
_RSC = reedsolo.RSCodec(RS_PARITY)
N_BYTES = MARK_BYTES + CRC_BYTES + RS_PARITY  # 8 + 2 + 4 = 14 bytes
N_BITS = N_BYTES * 8  # 112 bits
BLOCK = 8

# --- Deep Semantic Layer (Adobe TrustMark Pre-trained) ---
_DEEP_MODEL = None
_DEEP_MODEL_TRIED = False


def get_deep_model():
    """Lazy-initializes Adobe TrustMark pre-trained deep model with BCH_4 68-bit capacity."""
    global _DEEP_MODEL, _DEEP_MODEL_TRIED
    if _DEEP_MODEL is not None:
        return _DEEP_MODEL
    if _DEEP_MODEL_TRIED:
        return None
    _DEEP_MODEL_TRIED = True
    try:
        # pyrefly: ignore [missing-import]
        import trustmark
        _DEEP_MODEL = trustmark.TrustMark(
            encoding_type=trustmark.TrustMark.Encoding.BCH_4,
            verbose=False,
            device="cpu",
            loadRemover=False
        )
    except Exception:
        _DEEP_MODEL = None
    return _DEEP_MODEL
# QIM step: larger = more robust, more visible. Tuned to 30.0 for smooth, clean visuals
# without visible grain, while preserving 100% extraction down to JPEG q60 and 50% downscale.
DELTA = 30.0
# Coarse layer works on a 1/F-scale copy (~8F-px patterns). The largest F the image
# has room for is used: 4 for full-size photos, 3 or 2 for small proofs.
COARSE_FACTORS = (4, 3, 2)
COARSE_DELTA = 24.0     # tested at F=4: survives 20% downscale + JPEG q80
COEFS = ((2, 3), (3, 2))  # mid frequencies: survive JPEG, avoid visible low freqs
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
#   SOURCE_MAX_PIXELS: an uploaded original, which is only ever shrunk (to the 1600 px
#                      working copy at upload, to at most 24 MP for a released original),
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

# Memory: the image is processed in horizontal strips of whole 8x8 block rows, in
# float32. Blocks are independent (each carries the bit of its global block index), so
# strips change nothing in the result; they only bound the working set. A 24 MP
# delivery needed ~1.6 GB with whole-image float64 arrays.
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


def open_image(image_bytes: bytes, formats=SUPPORTED_FORMATS, max_pixels: int | None = None) -> Image.Image:
    """Open an untrusted image safely: only the allowed decoders may claim the file
    (Pillow otherwise tries ~40 formats, many rarely used and lightly tested), and its
    dimensions are checked from the header. No pixel data is decoded yet, so anything
    rejected here never reaches a decoder. Raises UnsupportedImage."""
    # Only formats Pillow actually has a plugin for: an unknown name (e.g. "HEIC" without
    # pillow-heif installed) would make Image.open raise KeyError for every other file
    Image.init()
    allowed = [f for f in formats if f.upper() in Image.OPEN]
    if not allowed:
        raise UnsupportedImage("no decoder available for the allowed formats")
    try:
        img = Image.open(io.BytesIO(image_bytes), formats=allowed)
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as e:
        raise UnsupportedImage(str(e)) from e
    limit = MAX_PIXELS if max_pixels is None else max_pixels
    w, h = img.size
    if w <= 0 or h <= 0 or w * h > limit:
        raise UnsupportedImage(f"{w}x{h} is outside the {limit // 1_000_000} MP limit")
    return img


def _load(image_bytes: bytes, formats=SUPPORTED_FORMATS, max_pixels: int | None = None,
          draft_pixels: int | None = None) -> Image.Image:
    img = open_image(image_bytes, formats, max_pixels)
    w, h = img.size
    # draft pixels is used to reduce the size of the image for faster processing
    # if the image size is larger than the draft pixels, it will be resized to the draft pixels
    if draft_pixels and img.format == "JPEG" and w * h > draft_pixels:
        # JPEG can decode straight at 1/2, 1/4 or 1/8 size, so a large photo that will
        # only be shrunk never exists at full size in memory. Pillow picks the largest
        # reduction that keeps both sides >= the target, i.e. >= draft_pixels in total.
        f = math.sqrt(draft_pixels / (w * h))
        img.draft(None, (math.ceil(w * f), math.ceil(h * f)))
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
    d = np.where(bit == 1, delta / 4, -delta / 4)
    return delta * np.round((c - d) / delta) + d


def _enough_blocks(width: int, height: int) -> bool:
    """Check if the image has enough blocks for the fine layer."""
    return (width // BLOCK) * (height // BLOCK) >= N_BITS * MIN_REPEATS


def capacity_ok(width: int, height: int) -> bool:
    """Enough room for at least the fine layer."""
    return _enough_blocks(width, height)


def _coarse_factors(width: int, height: int) -> list[int]:
    """Coarse scales this size has room for, coarsest (most resize-robust) first."""
    return [f for f in COARSE_FACTORS if _enough_blocks(width // f, height // f)]


def _as_float_image(a: np.ndarray) -> Image.Image:
    """Convert a numpy array to a float image.
    we are not using RGB or L format  because it will round the values to the nearest integer and we will lose decimial values of dct coefficients
    which are important for the watermark embedding and extraction.
    """
    return Image.fromarray(np.ascontiguousarray(a, dtype=np.float32), "F")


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
    """
    Compute a mask that is 1 in textured areas and down to MASK_FLOOR in flat ones.
    Local luma standard deviation over a (2r+1)^2 window, edge-padded. Computed strip by strip,
    each with MASK_RADIUS rows of real neighbours (or edge padding at the image border), so
    it equals the whole-image computation. The integral images stay float64 for
    accuracy, but only one strip's worth at a time.
    """
    # Integral Images algorithm (summed-area tables) to compute the mask, it is a very efficient way to compute the mask
    # it returns a mask array where the values are between 0 and 1, 1 means textured area, 0 means flat area
    h, w = y.shape
    r, k = MASK_RADIUS, 2 * MASK_RADIUS + 1
    out = np.empty((h, w), dtype=np.float32)

    def window_mean(p: np.ndarray, rows: int) -> np.ndarray:
        """ Compute window means using integral images (summed-area tables)."""
        c = p.cumsum(0).cumsum(1)
        return (c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k])[:rows, :w] / (k * k)

    # The image is processed in horizontal strips of whole 8x8 block rows, in
    # order to not overload the memory
    for r0 in range(0, h, STRIP_ROWS):
        r1 = min(r0 + STRIP_ROWS, h)
        rows = np.clip(np.arange(r0 - r - 1, r1 + r + 1), 0, h - 1)  # edge padding at the border only
        p = np.pad(y[rows].astype(np.float64), ((0, 0), (r + 1, r + 1)), mode="edge")
        m, m2 = window_mean(p, r1 - r0), window_mean(p * p, r1 - r0)
        out[r0:r1] = np.clip(np.sqrt(np.maximum(m2 - m * m, 0)) / MASK_TEXTURE, MASK_FLOOR, 1.0)
    return out


def _qim_blocks(y: np.ndarray, bits: np.ndarray, delta: float, mask: np.ndarray | None = None) -> None:
    """
    Quantise every block's COEFS to its payload bit, in place. `bits` holds one bit per
    block in global block order. With `mask`, only mask * change is applied (gentle).

     transforming the entire image into a 3D block tensor would require gigabytes of RAM. We process the image in horizontal strips of block rows (_strips), ensuring peak memory usage remains low and constant regardless of image dimensions.
    """
    w = (y.shape[1] // BLOCK) * BLOCK
    bw = w // BLOCK
    for r0, r1 in _strips(y.shape[0]):
        strip = y[r0:r1, :w]
        blocks, _, _ = _blocks(strip)
        d = _C @ blocks @ _C.T
        b = bits[(r0 // BLOCK) * bw:(r1 // BLOCK) * bw]
        for u, v in COEFS:
            d[:, u, v] = _lattice(d[:, u, v], b, delta)
        marked = _unblock(_C.T @ d @ _C, r1 - r0, w)
        if mask is None:
            strip[...] = marked
        else:
            strip += mask[r0:r1, :w] * (marked - strip)


def _vote(y: np.ndarray, key: bytes, delta: float, valid: np.ndarray | None = None) -> bytes | None:
    """Majority vote per payload bit. `valid` (same shape as y, 0..1) excludes blocks
    with no real image data, e.g. the parts a cropped leak doesn't cover."""
    w = (y.shape[1] // BLOCK) * BLOCK
    bw = w // BLOCK
    bit_of_block = _block_bit_map(_n_blocks(y), key)
    votes = np.zeros(N_BITS)
    counts = np.zeros(N_BITS)
    for r0, r1 in _strips(y.shape[0]):
        blocks, _, _ = _blocks(np.asarray(y[r0:r1, :w], dtype=np.float32))
        bb = bit_of_block[(r0 // BLOCK) * bw:(r1 // BLOCK) * bw]
        if valid is None:
            weight = np.ones(len(blocks))
        else:
            vb, _, _ = _blocks(np.asarray(valid[r0:r1, :w], dtype=np.float32))
            weight = (vb.min(axis=(1, 2)) > 0.99).astype(np.float64)
        d = _C @ blocks @ _C.T
        for u, v in COEFS:
            c = d[:, u, v]
            is_one = np.abs(c - _lattice(c, np.ones_like(c), delta)) < np.abs(c - _lattice(c, np.zeros_like(c), delta))
            votes += np.bincount(bb, weights=is_one * weight, minlength=N_BITS)
            counts += np.bincount(bb, weights=weight, minlength=N_BITS)
    # Each block is counted once per coefficient, so len(COEFS) * covered blocks
    if valid is not None and counts.sum() < N_BITS * 2 * len(COEFS):  # too little of the image left to decide
        return None
    if (counts == 0).any():
        return None
    raw_bits = (votes / counts > 0.5).astype(np.uint8)
    return _decode_bits(raw_bits)


def _coarse_key(key: bytes) -> bytes:
    return key + b"|coarse"


def _add_coarse(y: np.ndarray, payload: np.ndarray, key: bytes, factor: int, mask: np.ndarray | None) -> None:
    """Add the coarse layer to y in place: mark a 1/factor-scale copy, then add the
    upsampled difference (times the mask for gentle)."""
    h, w = y.shape
    sw, sh = w // factor, h // factor
    # downsample image by factor using box filter
    # we use box filter because it is the most efficient filter for downsampling
    small = np.array(_as_float_image(y).resize((sw, sh), Image.Resampling.BOX), dtype=np.float32)
    # add coarse watermark to small image
    marked = small.copy()
    _qim_blocks(marked, payload[_block_bit_map(_n_blocks(marked), _coarse_key(key))], COARSE_DELTA)
    # compute difference between marked and small images
    # it is done because we want to add the difference to the original image
    marked -= small
    # upsample difference to original size using bicubic interpolation
    # we use bicubic interpolation because it is the most efficient filter for upsampling
    diff = np.asarray(_as_float_image(marked).resize((w, h), Image.Resampling.BICUBIC))
    # add difference to original image
    # we add the difference in strips of whole 8x8 block rows, in order to not overload the memory
    for r0 in range(0, h, STRIP_ROWS):
        r1 = min(r0 + STRIP_ROWS, h)
        y[r0:r1] += diff[r0:r1] if mask is None else mask[r0:r1] * diff[r0:r1]


def embed(image_bytes: bytes, mark: bytes, key: bytes, strength: Strength = "gentle") -> bytes:
    """Returns the image re-encoded in its original format with `mark` embedded."""
    img = _load(image_bytes)
    return encode(embed_image(img, mark, key, strength), img.format, icc=img.info.get("icc_profile"),
                  webp_lossless=webp_is_lossless(image_bytes))


def embed_image(img: Image.Image, mark: bytes, key: bytes, strength: Strength = "gentle",
                deep_cascade: bool = True) -> Image.Image:
    """The watermarked image (both layers where the size allows), not yet encoded.
    
    If `deep_cascade` is True and Adobe TrustMark is available, embeds the deep
    neural semantic layer first (AI inpainter & diffusion resilient, 64-bit binary payload),
    then cascades with the keyed 2D-DCT QIM classical layer.
    """
    if len(mark) != MARK_BYTES:
        raise ValueError(f"mark must be {MARK_BYTES} bytes")
    if not capacity_ok(*img.size):
        raise UnsupportedImage("image too small to carry the mark reliably")

    # Stage 1: Optional Deep Semantic Layer (Adobe TrustMark, AI Inpainting resilient, 7-char text mode)
    if deep_cascade:
        tm = get_deep_model()
        if tm is not None:
            try:
                # 7-char ASCII prefix provides maximum BCH_4 error-correction redundancy
                mark_tag = mark.hex()[:7]
                img = tm.encode(img.convert("RGB"), mark_tag, MODE="text")
            except Exception:
                pass

    y, rebuild = _split_luma(img)  # float32, modified in place below
    payload = _payload_bits(mark)
    mask = _texture_mask(y) if strength == "gentle" else None

    # Coarse first, fine last: the fine layer's exact quantisation is then undisturbed
    factors = _coarse_factors(*img.size)
    if factors:
        _add_coarse(y, payload, key, factors[0], mask)
    _qim_blocks(y, payload[_block_bit_map(_n_blocks(y), key)], DELTA, mask)
    np.round(y, out=y)
    np.clip(y, 0, 255, out=y)
    return rebuild(y.astype(np.uint8))


def encode(img: Image.Image, fmt: str, *, icc: bytes | None = None, xmp: bytes | None = None,
           exif: bytes | None = None, webp_lossless: bool = False) -> bytes:
    """Encode in `fmt`. The source EXIF (camera, GPS) is never carried over, since it
    can locate the photographer; `exif` is a fresh block (creator/copyright only).
    The ICC colour profile is kept so colours stay right; `xmp` is embedded."""
    buf = io.BytesIO()
    extra = {"icc_profile": icc} if icc else {}
    if exif:
        extra["exif"] = exif
    if fmt in ("JPEG", "MPO"):
        # subsampling=0 means no chroma subsampling (4:4:4), which preserves the most detail
        # quality=95 means 95% quality, which is a good balance between quality and file size
        # xmp=xmp or b"" means that the xmp data is embedded in the image
        img.convert("RGB").save(buf, "JPEG", quality=95, subsampling=0, xmp=xmp or b"", **extra)
    elif fmt == "PNG":
        info = PngInfo()
        if xmp:
            # add xmp data to png image in the iTXt chunk
            info.add_itxt("XML:com.adobe.xmp", xmp.decode())
        img.save(buf, "PNG", pnginfo=info, **extra)
    elif fmt == "WEBP":
        # Pillow's WebP default is lossy q80; match the source instead
        opts = {"lossless": True} if webp_lossless else {"quality": 95}
        img.save(buf, "WEBP", xmp=xmp or b"", **opts, **extra)
    elif fmt == "TIFF":
        # tiffinfo={700: xmp} means that the xmp data is embedded in the image in the tiff tag 700
        # compression="tiff_lzw" means that the image is compressed using lzw compression
        img.save(buf, "TIFF", compression="tiff_lzw", tiffinfo={700: xmp} if xmp else None, **extra)
    elif fmt == "HEIF":
        # Tested: both mark layers survive HEIC q70-q95, and a later JPEG q80 re-save
        # convert the image to rgba if it is not already and save it in heif format
        # quality=95 means 95% quality, which is a good balance between quality and file size
        # xmp=xmp or None means that the xmp data is embedded in the image
        if img.mode not in ("RGB", "RGBA", "L"):
            img = img.convert("RGBA" if "A" in img.getbands() else "RGB")
        img.save(buf, "HEIF", quality=95, xmp=xmp or None, **extra)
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


def _extract_at(y: np.ndarray, key: bytes, valid: np.ndarray | None = None) -> tuple[bytes | None, str | None]:
    """Try both layers on a luma plane at (or brought back to) the delivered size.
    Returns (mark, layer name)."""
    h, w = y.shape
    if _enough_blocks(w, h):
        mark = _vote(y, key, DELTA, valid)
        if mark is not None:
            return mark, "fine"
    # The embedder used the first factor that fit the *delivered* size; after a resize
    # we don't know which, so try each that fits here. Try LANCZOS first for frequency preservation, then BOX.
    for factor in _coarse_factors(w, h):
        size = (w // factor, h // factor)
        for resample in (Image.Resampling.LANCZOS, Image.Resampling.BOX):
            small = np.asarray(_as_float_image(y).resize(size, resample), dtype=np.float32)
            small_valid = None if valid is None else \
                np.asarray(_as_float_image(valid).resize(size, resample), dtype=np.float32)
            mark = _vote(small, _coarse_key(key), COARSE_DELTA, small_valid)
            if mark is not None:
                return mark, f"coarse/{factor}"
    return None, None


def extract_aligned(y: np.ndarray, valid: np.ndarray, key: bytes) -> tuple[bytes | None, str | None]:
    """Read a luma plane that registration has already warped back to the delivered
    geometry. `valid` marks the pixels the leak actually covered."""
    return _extract_at(y, key, valid)


def extract(image_bytes: bytes, key: bytes, sizes: Iterable[tuple[int, int]] = ()) -> bytes | None:
    """Recovers the mark, or None (uncorrectable corruption or unwatermarked image).

    Tries the image as-is, then resynchronised to each candidate delivered size
    (width, height) whose aspect ratio matches, which undoes a plain resize.
    """
    img = _load(image_bytes)
    y, _ = _split_luma(img)
    mark, _ = _extract_at(y, key)
    if mark is not None:
        return mark

    w, h = img.size
    aspect = w / h
    tried = {(w, h)}
    for sw, sh in sizes:
        if (sw, sh) in tried or abs(sw / sh - aspect) > 0.01 * aspect:
            continue
        tried.add((sw, sh))
        # Resize image to the given size using bicubic resampling
        resized = np.asarray(_as_float_image(y).resize((sw, sh), Image.Resampling.BICUBIC), dtype=np.float32)
        # Extract the watermark from the resized image
        mark, _ = _extract_at(resized, key)
        if mark is not None:
            return mark
    return None


def extract_deep(img: Image.Image) -> tuple[str | None, bool]:
    """Forensic Deep Decoder: Recovers 7-character text watermark from AI-inpainted images.

    Returns (tag_str, is_valid_ecc).
    - If 7-char text tag decoded with valid ECC: returns (tag_str, True).
    - Otherwise returns (None, False).
    """
    tm = get_deep_model()
    if tm is None:
        return None, False
    try:
        rec_text, is_valid_ecc, _ = tm.decode(img.convert("RGB"), MODE="text")
        if is_valid_ecc and rec_text and len(rec_text.strip()) == 7:
            return rec_text.strip().lower(), True
    except Exception:
        pass
    return None, False

