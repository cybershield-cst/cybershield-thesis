"""Forensic analysis & leak tracing job.

Reads the forensic mark of a leaked copy and traces it back to a delivery in the
watermark log. If the blind read fails, aligns the leak against the owner's own
images (OpenCV SIFT + homography, security/registration.py) to undo crops,
rotations, flips and screenshots, then reads again. Alignment uses each image's working
copy (long edge <= delivery.BASE_PX), never the full original.

Payload: {"staging_key", "user_id", "user_email", "filename", "sizes", "candidates"},
where each candidate carries the per-file DEK the API opened for this trace; the
owner's private key never reaches the worker.
"""
import hashlib
import logging
import time
import uuid
from dataclasses import dataclass
from uuid import UUID

import numpy as np
from PIL import Image
from sqlalchemy import text

from app.db import SessionLocal
from app.security import custody, kdf, metadata, provenance, registration, watermark
from app.security.kdf import base_aad, decrypt, server_secret_a
from app.storage import delete_vault_object, read_vault_object, read_vault_object_if_exists, vault_object_size

log = logging.getLogger("cst.jobs.forensics")

MAX_TRACE_BYTES = 50 * 1024 * 1024
MAX_CANDIDATES = 100
REGISTRATION_BUDGET_S = 60
NOT_FOUND = "No readable watermark: not one of your deliveries, or too little of the image remains"
HEX_CHARS = frozenset("0123456789abcdefABCDEF")


@dataclass(slots=True)
class TraceRequest:
    user_id: UUID
    user_email: str
    filename: str
    sizes: list[tuple[int, int]]
    candidates: list[dict]
    staging_key: str


@dataclass(slots=True)
class LoadedImage:
    data: bytes
    img: Image.Image
    fmt: str


@dataclass(slots=True)
class TraceOutcome:
    row: dict | None
    mark: bytes | None
    registration: dict
    deep_recovery: dict | None


@dataclass(slots=True)
class SiftDecodeContext:
    leak_obj: registration.Leak
    H: np.ndarray
    orig_size: tuple[int, int]
    legacy: bool = True


def _legacy_reference(c: dict) -> bool:
    """True unless the candidate's working copy is known to be upright (made after uploads
    were turned upright, transfer_packages.upright_reference). Only a legacy reference
    is also read under turned views (registration.reference_views)."""
    return not c.get("upright_reference", False)


def _rgb(image) -> np.ndarray:
    return np.asarray(image.convert("RGB"))


def _reference_ciphertext(c: dict) -> tuple[bytes | None, bytes, bool]:
    """(ciphertext, AAD, is_raw_original) of the candidate's alignment reference: its
    working copy, or the stored original when it has none."""
    base_key = c.get("base_key") or (kdf.base_key_for(c["storage_key"]) if "storage_key" in c else None)
    ciphertext = read_vault_object_if_exists(base_key) if base_key else None
    if ciphertext is not None or "storage_key" not in c:
        return ciphertext, base_aad(c["package_id"]), False
    return read_vault_object_if_exists(c["storage_key"]), kdf.package_aad(c["package_id"]), True


def _original_rgb(c: dict) -> np.ndarray | None:
    """One candidate's working copy (made at upload, long edge <= BASE_PX), decrypted with the DEK the
    API opened for this trace. None if it has none (not a supported image). A stored original
    used as fallback is turned upright like every delivery made from it; a working copy is
    used as stored (upright, or on the raw grid if made before uploads were turned upright,
    which registration.reference_views accounts for)."""
    ciphertext, aad, is_raw_original = _reference_ciphertext(c)
    if ciphertext is None:
        return None
    try:
        img = watermark.load(decrypt(bytes.fromhex(c["dek_hex"]), ciphertext, aad=aad))
        return _rgb(watermark.upright(img) if is_raw_original else img)
    except Exception:
        return None


def _mark_row(db, mark_hex: str) -> dict | None:
    row = db.execute(
        text("SELECT mark_id, sender_id, parent_mark_id, recipient_email, share_id, package_id, file_name, mode, "
             "  width, height, created_at AS downloaded_at FROM watermark_log WHERE mark_id = :m"),
        {"m": mark_hex},
    ).mappings().first()
    return dict(row) if row else None


def _account_email(db, user_id) -> str:
    email = db.execute(text("SELECT email FROM users WHERE user_id = :u"), {"u": user_id}).scalar()
    return email or "a deleted account"


def _jsonable(v):
    return v.isoformat() if hasattr(v, "isoformat") else str(v) if isinstance(v, UUID) else v


def _resolve_prefix_mark(db, mark_prefix: str, user_id: UUID) -> str | None:
    """Resolve a 5-character TrustMark prefix to its unique mark_id."""
    if any(c not in HEX_CHARS for c in mark_prefix):
        return None
    prefix = mark_prefix.lower()
    sender_ids = db.execute(
        text("SELECT mark_id FROM watermark_log WHERE mark_id LIKE :p || '%' AND sender_id = :uid "
             "ORDER BY created_at DESC LIMIT 2"),
        {"p": prefix, "uid": user_id},
    ).scalars().all()
    return sender_ids[0] if len(sender_ids) == 1 else None


def _lookup(db, mark: bytes | str, user_id: UUID) -> dict | None:
    """The tracing account's delivery this leak descends from, or None."""
    mark_hex = mark if isinstance(mark, str) else mark.hex()
    if len(mark_hex) == 5:
        mark_hex = _resolve_prefix_mark(db, mark_hex, user_id)
        if not mark_hex:
            return None

    rows = custody.chain(lambda m: _mark_row(db, m), mark_hex)
    k = custody.upstream_index(rows, user_id)
    if k is None:
        return None

    own = rows[k]
    out = {key: _jsonable(own[key]) for key in
           ("mark_id", "recipient_email", "share_id", "package_id", "file_name", "mode", "downloaded_at")}
    if k > 0:
        leaked = rows[0]
        out["redistribution"] = {
            "via": [_account_email(db, r["sender_id"]) for r in reversed(rows[:k])],
            "leaked_mark_id": leaked["mark_id"],
            "leaked_delivered_at": _jsonable(leaked["downloaded_at"]),
        }
    return out


def _retain_top_candidate_rgb(scored: list[tuple[int, dict]], score: int, c: dict, orig: np.ndarray) -> None:
    scored.append((score, c))
    scored.sort(key=lambda s: s[0], reverse=True)
    top_candidates = {id(cand) for _, cand in scored[: registration.TOP_CANDIDATES]}
    if id(c) in top_candidates:
        c["_orig_rgb"] = orig
    if len(scored) > registration.TOP_CANDIDATES:
        demoted = scored[registration.TOP_CANDIDATES][1]
        demoted.pop("_orig_rgb", None)


def _screen_candidates(leak: registration.Leak, candidates: list[dict], deadline: float) -> tuple[list[tuple[int, dict]], int]:
    scored: list[tuple[int, dict]] = []
    checked = 0
    for c in candidates:
        if time.monotonic() > deadline:
            break
        checked += 1
        orig = _original_rgb(c)
        if orig is None:
            continue
        score = leak.screen(orig)
        if score >= registration.MIN_INLIERS_SCREEN:
            _retain_top_candidate_rgb(scored, score, c, orig)
    return scored, checked


def _probe_sizes(db, leak: registration.Leak, reg_meta: dict, user_id: UUID):
    H = reg_meta["H"]
    orig_size = reg_meta["original_size"]
    cand = reg_meta["candidate"]
    sizes = [tuple(map(int, s.split("x"))) for s in (cand.get("sizes") or [])] or [orig_size]
    legacy = _legacy_reference(cand)
    for size in sizes:
        for pre, ref_size in registration.reference_views(orig_size, size, legacy):
            match = _read_and_lookup(db, leak, (H, pre), (ref_size, size), user_id)
            if match:
                return match
    return None, None, None


def _read_and_lookup(db, leak: registration.Leak, transform: tuple, sizes: tuple, user_id: UUID):
    """Read one view; (mark, layer, row) only if the mark is in the sender's log, so a
    lookup miss moves on to the next view or size."""
    (H, pre), (ref_size, size) = transform, sizes
    mark, layer = leak.read(H, ref_size, size, server_secret_a(), pre)
    row = _lookup(db, mark, user_id) if mark is not None else None
    return (mark, layer, row) if row else None


def _align_candidate(leak: registration.Leak, c: dict, leak_shape: tuple[int, int]) -> dict | None:
    orig = c.pop("_orig_rgb", None)
    if orig is None:
        orig = _original_rgb(c)
    if orig is None:
        return None
    H, inliers = leak.register(orig)
    if H is None:
        return None
    orig_size = (orig.shape[1], orig.shape[0])
    return {
        "candidate": c,
        "inliers": inliers,
        "H": H,
        "original_size": orig_size,
        "transform": registration.describe(H, leak_shape, orig_size),
    }


def _update_best_visual(current: dict | None, candidate_meta: dict) -> dict:
    if current is None or candidate_meta["inliers"] > current["inliers"]:
        return candidate_meta
    return current


def _evaluate_candidate(db, leak: registration.Leak, aligned: dict, user_id: UUID):
    mark, layer, row = _probe_sizes(db, leak, aligned, user_id)
    return (mark, layer, row) if row else None


def _evaluate_top_candidates(db, leak: registration.Leak, scored: list[tuple[int, dict]],
                             leak_shape: tuple[int, int], overall_deadline: float, user_id: UUID):
    best_visual = None
    for _, c in scored[: registration.TOP_CANDIDATES]:
        if time.monotonic() > overall_deadline:
            break
        aligned = _align_candidate(leak, c, leak_shape)
        if not aligned:
            continue
        best_visual = _update_best_visual(best_visual, aligned)
        match = _evaluate_candidate(db, leak, aligned, user_id)
        if match:
            return match, aligned, best_visual
    return None, None, best_visual


def _register(db, leak_rgb: np.ndarray, user_id: UUID, candidates: list[dict]) -> dict:
    started = time.monotonic()
    result = {"attempted": True, "candidates_checked": 0, "matched": False}
    if not candidates:
        return result

    leak = registration.Leak(leak_rgb)
    scored, checked = _screen_candidates(leak, candidates, started + (REGISTRATION_BUDGET_S / 2))
    result["candidates_checked"] = checked

    leak_shape = (leak_rgb.shape[1], leak_rgb.shape[0])
    try:
        match, aligned, best_visual = _evaluate_top_candidates(
            db, leak, scored, leak_shape, started + REGISTRATION_BUDGET_S, user_id
        )
        if match and aligned:
            mark, layer, row = match
            result.update({
                "matched": True, "mark": mark, "row": row, "layer": layer,
                "inliers": aligned["inliers"], "transform": aligned["transform"],
                "_H": aligned["H"], "original_size": aligned["original_size"], "candidate": aligned["candidate"],
            })
            return result

        if best_visual and best_visual["inliers"] >= registration.MIN_INLIERS:
            result.update({
                "matched": True, "visual_only": True,
                "inliers": best_visual["inliers"], "transform": best_visual["transform"],
                "_H": best_visual["H"], "original_size": best_visual["original_size"],
                "candidate": best_visual["candidate"],
            })
        return result
    finally:
        for _, c in scored:
            c.pop("_orig_rgb", None)


def _fetch_bounded_staged_data(staging_key: str) -> bytes:
    """Fetch staged file bytes from vault storage, verifying size bounds."""
    sz = vault_object_size(staging_key)
    if sz is None:
        raise ValueError(f"Staged file {staging_key} not found")
    if sz > MAX_TRACE_BYTES:
        delete_vault_object(staging_key)
        raise ValueError(f"Staged file exceeds {MAX_TRACE_BYTES} bytes")
    data = read_vault_object(staging_key, MAX_TRACE_BYTES + 1)
    if len(data) > MAX_TRACE_BYTES:
        delete_vault_object(staging_key)
        raise ValueError(f"Staged file exceeds {MAX_TRACE_BYTES} bytes")
    return data


def _load_staged_image(staging_key: str) -> LoadedImage:
    """Load and validate staged suspect image, translating unsupported errors cleanly."""
    data = _fetch_bounded_staged_data(staging_key)
    try:
        img = watermark.load(data)
    except watermark.UnsupportedImage as e:
        delete_vault_object(staging_key)
        raise ValueError(f"Cannot trace file: {e}") from e
    return LoadedImage(data=data, img=img, fmt=img.format)


def _try_deep_blind(db, img: Image.Image, user_id: UUID):
    try:
        deep_mark, is_valid_ecc = watermark.extract_deep(img)
        if not is_valid_ecc or deep_mark is None:
            return None, None, None
        deep_row = _lookup(db, deep_mark, user_id)
        if not deep_row:
            return None, None, None
        full_hex = deep_row["mark_id"]
        mark = bytes.fromhex(full_hex) if isinstance(full_hex, str) else full_hex
        recovery = {
            "tier": "Tier 4: Adobe TrustMark Deep Decoder (Blind)",
            "mark_id": str(full_hex),
            "ecc_valid": True,
        }
        return deep_row, mark, recovery
    except Exception:
        log.exception("Tier 4 deep blind extraction error")
        return None, None, None


def _decode_view(ctx: SiftDecodeContext, target_size: tuple[int, int], view: tuple, db, user_id: UUID):
    pre, ref_size = view
    unwarped_rgb = ctx.leak_obj.unwarp_rgb(ctx.H, ref_size, target_size, pre)
    deep_mark, is_valid = watermark.extract_deep(Image.fromarray(unwarped_rgb))
    if not is_valid or deep_mark is None:
        return None, None
    return _lookup(db, deep_mark, user_id), deep_mark


def _decode_target_size(ctx: SiftDecodeContext, target_size: tuple[int, int], db, user_id: UUID):
    """(row, mark, turned): `turned` is True when only a turned view of a legacy reference
    produced the match."""
    try:
        for view in registration.reference_views(ctx.orig_size, target_size, ctx.legacy):
            deep_row, deep_mark = _decode_view(ctx, target_size, view, db, user_id)
            if deep_row:
                return deep_row, deep_mark, view[0] is not None
        return None, None, False
    except Exception:
        log.exception("Tier 4 target size decoding error")
        return None, None, False


def _resolve_candidate_orig_size(reg: dict, cand: dict) -> tuple[int, int] | None:
    orig_size = reg.get("original_size")
    if orig_size:
        return orig_size
    orig_rgb = _original_rgb(cand)
    return (orig_rgb.shape[1], orig_rgb.shape[0]) if orig_rgb is not None else None


def _candidate_target_sizes(cand: dict, orig_size: tuple[int, int]) -> list[tuple[int, int]]:
    raw_sizes = cand.get("sizes") or []
    return [tuple(map(int, s.split("x"))) for s in raw_sizes] or [orig_size]


def _try_deep_sift(db, img: Image.Image, reg: dict, user_id: UUID):
    H = reg.get("_H")
    cand = reg.get("candidate")
    if H is None or not cand:
        return None, None, None

    orig_size = _resolve_candidate_orig_size(reg, cand)
    if not orig_size:
        return None, None, None

    ctx = SiftDecodeContext(leak_obj=registration.Leak(_rgb(img)), H=H, orig_size=orig_size,
                            legacy=_legacy_reference(cand))
    cand_sizes = _candidate_target_sizes(cand, orig_size)

    for target_size in cand_sizes:
        deep_row, _, turned = _decode_target_size(ctx, target_size, db, user_id)
        if deep_row:
            reg.pop("visual_only", None)
            mark, recovery = _sift_recovery(deep_row, turned)
            return deep_row, mark, recovery
    return None, None, None


def _sift_recovery(deep_row: dict, turned: bool) -> tuple[bytes, dict]:
    """The tier 4 (SIFT-aligned) result. A match found only under a turned view of a
    legacy reference is not definitive: TrustMark's short ID prefix plus the extra views
    leave a real chance of naming the wrong recipient, so it is flagged low confidence."""
    full_hex = deep_row["mark_id"]
    mark = bytes.fromhex(full_hex) if isinstance(full_hex, str) else full_hex
    recovery = {
        "tier": "Tier 4: Adobe TrustMark Deep Decoder (SIFT-Aligned)",
        "mark_id": str(full_hex),
        "ecc_valid": True,
    }
    if turned:
        recovery.update({
            "tier": "Tier 4: Adobe TrustMark Deep Decoder (SIFT-Aligned, legacy reference turned)",
            "low_confidence": True,
        })
    return mark, recovery


def _execute_deep_recovery(db, img: Image.Image, reg: dict, user_id: UUID):
    deep_row, deep_mark, recovery = _try_deep_blind(db, img, user_id)
    if deep_row:
        return deep_row, deep_mark, recovery
    if reg.get("matched"):
        return _try_deep_sift(db, img, reg, user_id)
    return None, None, None


def _try_registration(db, img: Image.Image, req: TraceRequest):
    try:
        reg = _register(db, _rgb(img), req.user_id, req.candidates)
    except Exception:
        log.exception("Registration failed")
        reg = {"attempted": True, "matched": False, "error": True}

    if reg.get("matched") and not reg.get("visual_only"):
        mark = reg.pop("mark", None)
        row = reg.pop("row", None)
        return row, mark, reg
    return None, None, reg


def _run_trace_pipeline(db, img: Image.Image, req: TraceRequest) -> TraceOutcome:
    mark = watermark.extract(img, server_secret_a(), sizes=req.sizes)
    row = _lookup(db, mark, req.user_id) if mark is not None else None
    reg = {"attempted": False}
    deep_recovery = None

    if not row:
        row, mark, reg = _try_registration(db, img, req)

    if not row:
        d_row, d_mark, d_rec = _execute_deep_recovery(db, img, reg, req.user_id)
        if d_row:
            row, mark, deep_recovery = d_row, d_mark, d_rec

    return TraceOutcome(row=row, mark=mark, registration=reg, deep_recovery=deep_recovery)


def _build_trace_report(req: TraceRequest, loaded: LoadedImage, outcome: TraceOutcome) -> dict:
    clean_reg = dict(outcome.registration)
    clean_reg.pop("_H", None)
    clean_reg.pop("candidate", None)
    clean_reg.pop("original_size", None)

    return {
        "analysis": {
            "report_id": str(uuid.uuid4()),
            "analysed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "analysed_by": req.user_email,
            "file_name": req.filename[:255],
            "sha256": hashlib.sha256(loaded.data).hexdigest(),
            "resync_sizes_checked": len(req.sizes),
            "tier4_deep_recovery": outcome.deep_recovery,
        },
        "file": {"format": loaded.fmt, "width": loaded.img.width, "height": loaded.img.height, "bytes": len(loaded.data)},
        "exif": metadata.read_exif(loaded.img),
        "xmp": metadata.read_xmp(loaded.img),
        "provenance": provenance.read(loaded.data, loaded.fmt),
        "registration": clean_reg,
    }


def _parse_trace_request(payload: dict) -> TraceRequest:
    return TraceRequest(
        user_id=UUID(payload["user_id"]),
        user_email=payload["user_email"],
        filename=payload.get("filename", "unknown"),
        sizes=[(w, h) for w, h in payload.get("sizes", [])],
        candidates=payload.get("candidates", [])[:MAX_CANDIDATES],
        staging_key=payload["staging_key"],
    )


def _find_matched_candidate(outcome: TraceOutcome, candidates: list[dict]) -> dict | None:
    if outcome.row and candidates:
        pkg_id = str(outcome.row.get("package_id"))
        return next((c for c in candidates if str(c.get("package_id")) == pkg_id), None)
    if outcome.registration.get("visual_only"):
        return outcome.registration.get("candidate")
    return None


def run(payload: dict) -> dict:
    req = _parse_trace_request(payload)
    loaded = _load_staged_image(req.staging_key)

    with SessionLocal() as db:
        outcome = _run_trace_pipeline(db, loaded.img, req)

    matched_cand = _find_matched_candidate(outcome, req.candidates)
    details = _build_trace_report(req, loaded, outcome)

    if not outcome.row:
        if outcome.registration.get("visual_only") and matched_cand:
            return {
                "found": True,
                "visual_only": True,
                "mark_id": None,
                "recipient_email": "None (unwatermarked vault original)",
                "file_name": matched_cand.get("file_name", "Vault Original"),
                "package_id": matched_cand.get("package_id"),
                "share_id": None,
                "mode": "vault_original",
                "downloaded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                **details,
            }
        return {"found": False, "reason": NOT_FOUND, **details}

    return {"found": True, **outcome.row, **details}
