"""How a recipient's copy of an image is built. Layered, none of it defeated by
perturbation-removal tools like LightShed, because none of it is adversarial noise:

  1. access control  (sharing/router.py: link token, emailed code, caps, expiry)
  2. proof           downscaled + dense visible watermark naming the recipient
  3. forensic mark   invisible per-copy ID, two layers (security/watermark.py):
                     strong across all delivered copies (proofs and originals)
  4. metadata        creator + copyright, "no TDM / AI training" notice (XMP, EXIF),
                     and a signed C2PA manifest

Sources: the original is decoded once, at upload, to make a working copy with its long
edge at most BASE_PX (working_copy). Proofs, previews and leak tracing only ever use
that copy. The full original is read again only for a released original, delivered
at most ORIGINAL_MAX_DIM on the long edge and ORIGINAL_MAX_PIXELS in total.

The owner's own downloads skip all of this and get the exact original bytes.
"""
import io
import logging
import math
from dataclasses import dataclass, replace

from PIL import Image, ImageDraw, ImageFont

from app.security import metadata, provenance, watermark
from app.security.provenance import Creator

log = logging.getLogger("cst.delivery")

DEFAULT_PROOF_PX = 1200
PREVIEW_PX = 480
BASE_PX = 5000  # long edge of the working copy made at upload (enterprise delivery standard)
ORIGINAL_MAX_DIM = 5000
# Released originals: still print quality (~16.7 - 25 MP), bounded to 5000 px max dimension
# to stay safely within third-party cloud processing thresholds
ORIGINAL_MAX_PIXELS = 25_000_000


@dataclass
class RecipientCopy:
    data: bytes
    proof: bool
    provenance: bool
    width: int
    height: int


def _tile_text(img: Image.Image, text: str, *, density: float, alpha: int) -> Image.Image:
    """Tile `text` diagonally across the whole image."""
    has_alpha = img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info
    base = img.convert("RGBA")
    w, h = base.size
    font_px = max(12, int(min(w, h) / (22 * density)))
    font = ImageFont.load_default(size=font_px)
    # Draw on a square that covers the image at any rotation, then rotate and crop
    side = int((w ** 2 + h ** 2) ** 0.5) + font_px * 4
    layer = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    step_x = int(draw.textlength(text, font=font) + font_px * 2 / density)
    step_y = int(font_px * 3.4 / density)
    for row, y in enumerate(range(0, side, step_y)):
        offset = (row % 2) * step_x // 2
        for x in range(-step_x + offset, side, step_x):
            draw.text((x, y), text, font=font, fill=(255, 255, 255, alpha),
                      stroke_width=max(1, font_px // 12), stroke_fill=(0, 0, 0, int(alpha * 0.8)))
    layer = layer.rotate(30, resample=Image.Resampling.BICUBIC)
    left, top = (side - w) // 2, (side - h) // 2
    base.alpha_composite(layer.crop((left, top, left + w, top + h)))
    return base if has_alpha else base.convert("RGB")


def render_proof(img: Image.Image, label: str, max_px: int = DEFAULT_PROOF_PX) -> Image.Image:
    """Downscale and tile a dense "PROOF · <recipient>" watermark over the image.
    Dense enough that no large clean area is left to crop or clone from."""
    has_alpha = img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info
    img = img.convert("RGBA" if has_alpha else "RGB")
    img.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
    return _tile_text(img, f"PROOF  ·  {label}", density=0.8, alpha=100)


def render_preview(thumbnail: bytes, label: str) -> bytes:
    """Small gallery thumbnail for recipients: always visibly marked, never the original.
    Made from the stored thumbnail (a JPEG the ingest worker wrote), so only the JPEG
    decoder is allowed and the uploader's own bytes are never decoded in the API."""
    img = watermark.load(thumbnail, formats=("JPEG",))
    img = img.convert("RGB")
    img.thumbnail((PREVIEW_PX, PREVIEW_PX), Image.Resampling.LANCZOS)
    marked = _tile_text(img, f"PREVIEW  ·  {label}", density=0.8, alpha=100)
    out = io.BytesIO()
    marked.save(out, "JPEG", quality=80)
    return out.getvalue()


def working_copy(original: bytes) -> tuple[bytes, Image.Image]:
    """The upload's working copy, long edge <= BASE_PX: (encoded bytes, decoded image). Same format and
    colour profile as the original, plus its embedded credit (XMP, and only the Artist
    and Copyright EXIF tags), turned upright by its EXIF Orientation (the tag itself is
    dropped), so a proof made from it is credited exactly like one made
    from the original. A large JPEG is decoded straight at reduced size.
    Raises UnsupportedImage for files this pipeline can't process."""
    img = watermark.load(original, max_pixels=watermark.SOURCE_MAX_PIXELS, draft_pixels=BASE_PX * BASE_PX)
    img = watermark.upright(img)  # before any size logic; the tag is not carried over
    fmt = "JPEG" if img.format == "MPO" else img.format
    icc = img.info.get("icc_profile")
    xmp, exif = metadata.credit_blocks(img)
    if img.mode not in ("RGB", "RGBA", "L"):
        has_alpha = "A" in img.getbands() or "transparency" in img.info
        img = img.convert("RGBA" if has_alpha else "RGB")
    img.thumbnail((BASE_PX, BASE_PX), Image.Resampling.LANCZOS)
    data = watermark.encode(img, fmt, icc=icc, xmp=xmp, exif=exif,
                            webp_lossless=fmt == "WEBP" and watermark.webp_is_lossless(original))
    return data, img


def _cap_pixels(img: Image.Image, max_pixels: int) -> Image.Image:
    w, h = img.size
    if w * h <= max_pixels:
        return img
    s = math.sqrt(max_pixels / (w * h))
    return img.resize((max(1, int(w * s)), max(1, int(h * s))), Image.Resampling.LANCZOS)


def inherit_credit(creator: Creator, img: Image.Image) -> Creator:
    """Fallback for a re-shared delivery whose custody chain is gone (security/custody.py
    normally credits the original owner's profile): keep the credit and rights embedded
    in the file verbatim and record the sharer only as the distributor. A sharer can't
    grant rights they don't hold, so an existing AI reservation also stays."""
    xmp = metadata.read_xmp(img, limit=2000)
    exif = metadata.read_exif(img)["fields"]
    orig_name = xmp["fields"].get("Creator") or exif.get("Artist")
    orig_rights = xmp["fields"].get("Rights") or exif.get("Copyright")
    if not (orig_name or orig_rights):
        return creator
    if orig_name and creator.name and orig_name.strip().casefold() == creator.name.strip().casefold():
        return creator  # the sharer's own credit: their current profile applies
    terms = {use: "notAllowed" for use in provenance.AI_USES} if xmp["ai_opt_out"] else creator.ai_terms()
    return replace(
        creator,
        name=orig_name,
        rights_override=orig_rights,
        copyright_notice=None,
        website=None,          # the sharer's site would misattribute the creator's work
        ai_policy_url=None if xmp["ai_opt_out"] else creator.ai_policy_url,
        publishers=(creator.name,) if creator.name else (),
        **terms,
    )


def recipient_copy(original: bytes, *, proof: bool, recipient: str, mark: bytes, key: bytes,
                   file_name: str, creator: Creator = Creator(), proof_px: int = DEFAULT_PROOF_PX,
                   foreign_origin: bool = False, max_pixels: int = ORIGINAL_MAX_PIXELS) -> RecipientCopy:
    """`original`: the source image, i.e. the working copy for a proof, the stored
    original for a released original. An original larger than `max_pixels` is scaled down
    to it. `foreign_origin`: the file is a re-shared delivery whose custody chain is gone,
    so the credit embedded in the file is kept (inherit_credit). When the chain exists the
    caller passes the original owner's credit as `creator` and leaves this False. Raises
    UnsupportedImage if the file isn't an image this pipeline can process; callers must
    then refuse proof shares rather than fall back to the original."""
    img = watermark.load(original, max_pixels=watermark.SOURCE_MAX_PIXELS,
                         draft_pixels=None if proof else max_pixels)
    img = watermark.upright(img)  # released originals come from the raw upload
    fmt = "JPEG" if img.format == "MPO" else img.format
    icc = img.info.get("icc_profile")
    if foreign_origin:
        creator = inherit_credit(creator, img)
    edits = ["Per-recipient forensic watermark"]

    if proof:
        img = render_proof(img, recipient, proof_px)
        edits.insert(0, f"Proof: downscaled to {proof_px}px with visible watermark")
    else:
        if max(img.width, img.height) > ORIGINAL_MAX_DIM:
            scale = ORIGINAL_MAX_DIM / max(img.width, img.height)
            new_w = max(1, int(round(img.width * scale)))
            new_h = max(1, int(round(img.height * scale)))
            img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
            edits.insert(0, f"Downscaled to {ORIGINAL_MAX_DIM}px max dimension")
        elif img.width * img.height > max_pixels:
            img = _cap_pixels(img, max_pixels)
            edits.insert(0, f"Downscaled to {max_pixels // 1_000_000} MP")

    # Proofs get full strength; released originals use gentle perceptual masking
    # to preserve pristine visual fidelity in flat areas.
    strength: watermark.Strength = "strong" if proof else "gentle"
    img = watermark.embed_image(img, mark, key, strength)
    data = watermark.encode(img, fmt, icc=icc, xmp=provenance.build_xmp(creator), exif=provenance.build_exif(creator),
                            webp_lossless=watermark.webp_is_lossless(original))

    signed = None
    try:
        signed = provenance.sign(data, fmt, original, title=file_name, edits=edits, creator=creator)
    except Exception:
        # Provenance is additive: a signing failure must not block delivery
        log.exception("C2PA signing failed for %s", file_name)
    return RecipientCopy(data=signed or data, proof=proof, provenance=signed is not None,
                         width=img.width, height=img.height)
