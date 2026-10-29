"""Forensic analysis & leak tracing job.

Reads the forensic mark of a leaked copy and traces it back to a delivery in the
watermark log. If the blind read fails, aligns the leak against the owner's own
images (OpenCV SIFT + homography, security/registration.py) to undo crops,
rotations, flips and screenshots, then reads again. Alignment uses each image's 1600 px
working copy, never the full original.

Payload: {"staging_key", "user_id", "user_email", "filename", "sizes", "candidates"},
where each candidate carries the per-file DEK the API opened for this trace; the
owner's private key never reaches the worker.
"""
import hashlib
import logging
import time
import uuid
from uuid import UUID

import numpy as np
from PIL import Image
from sqlalchemy import text

from app.db import SessionLocal
from app.security import custody, kdf, metadata, provenance, registration, watermark
from app.security.kdf import base_aad, decrypt, server_secret_a
from app.storage import read_vault_object, read_vault_object_if_exists

log = logging.getLogger("cst.jobs.forensics")

MAX_CANDIDATES = 40
REGISTRATION_BUDGET_S = 60
NOT_FOUND = "No readable watermark: not one of your deliveries, or too little of the image remains"


def _rgb(image) -> np.ndarray:
    return np.asarray(image.convert("RGB"))


def _original_rgb(c: dict) -> np.ndarray | None:
    """One candidate's 1600 px working copy (made at upload), decrypted with the DEK the
    API opened for this trace. None if it has none (not a supported image)."""
    base_key = c.get("base_key") or (kdf.base_key_for(c["storage_key"]) if "storage_key" in c else None)
    ciphertext = read_vault_object_if_exists(base_key) if base_key else None
    aad = base_aad(c["package_id"])
    if ciphertext is None and "storage_key" in c:
        ciphertext = read_vault_object_if_exists(c["storage_key"])
        aad = kdf.package_aad(c["package_id"])
    if ciphertext is None:
        return None
    try:
        raw = decrypt(bytes.fromhex(c["dek_hex"]), ciphertext, aad=aad)
        return _rgb(watermark.load(raw))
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


def _lookup(db, mark: bytes | str, user_id: UUID) -> dict | None:
    """The tracing account's delivery this leak descends from, or None.

    Usually the leaked mark is one of the user's own deliveries. If it belongs to a
    later re-share (A -> B -> C ...), the custody chain leads back to the user's own
    delivery, and `redistribution` names the accounts that re-shared it, but not their
    recipients (other accounts' clients' personal data)."""
    mark_hex = mark if isinstance(mark, str) else mark.hex()
    if len(mark_hex) == 5:
        # Validate that the 5-character prefix is strictly hexadecimal
        # Reject invalid prefixes to prevent SQL LIKE wildcard characters (%, _) from broadening results
        if not all(c in "0123456789abcdefABCDEF" for c in mark_hex):
            return None
        mark_hex = mark_hex.lower()
        # Prefix lookup in watermark_log for 5-char BCH_SUPER TrustMark text mode:
        # Check every candidate and select the one whose custody chain contains the tracing user
        sender_ids = db.execute(
            text("SELECT mark_id FROM watermark_log WHERE mark_id LIKE :p || '%' AND sender_id = :uid ORDER BY created_at DESC"),
            {"p": mark_hex, "uid": user_id},
        ).scalars().all()
        qualifying = []
        for cand_id in sender_ids:
            cand_rows = custody.chain(lambda m: _mark_row(db, m), cand_id)
            if custody.upstream_index(cand_rows, user_id) is not None:
                qualifying.append(cand_id)
        if len(qualifying) == 1:
            mark_hex = qualifying[0]
        elif len(qualifying) > 1:
            # Multiple deliveries match this shared tag; ambiguous result
            return None
        else:
            global_ids = db.execute(
                text("SELECT mark_id FROM watermark_log WHERE mark_id LIKE :p || '%' ORDER BY created_at DESC"),
                {"p": mark_hex},
            ).scalars().all()
            qualifying = []
            for cand_id in global_ids:
                cand_rows = custody.chain(lambda m: _mark_row(db, m), cand_id)
                if custody.upstream_index(cand_rows, user_id) is not None:
                    qualifying.append(cand_id)
            if len(qualifying) == 1:
                mark_hex = qualifying[0]
            else:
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


def _register(db, leak_rgb: np.ndarray, user_id: UUID, candidates: list[dict]) -> dict:
    started = time.monotonic()
    result = {"attempted": True, "candidates_checked": 0, "matched": False}
    if not candidates:
        return result

    leak = registration.Leak(leak_rgb)
    scored = []
    for c in candidates:
        if time.monotonic() - started > REGISTRATION_BUDGET_S / 2:
            break
        orig = _original_rgb(c)
        result["candidates_checked"] += 1
        if orig is None:
            continue
        score = leak.screen(orig)
        if score >= registration.MIN_INLIERS_SCREEN:
            scored.append((score, c))
    scored.sort(key=lambda s: s[0], reverse=True)

    best_visual = None
    for _, c in scored[: registration.TOP_CANDIDATES]:
        if time.monotonic() - started > REGISTRATION_BUDGET_S:
            break
        orig = _original_rgb(c)
        if orig is None:
            continue
        H, inliers = leak.register(orig)
        if H is None:
            continue
        original_size = (orig.shape[1], orig.shape[0])
        if best_visual is None or inliers > best_visual["inliers"]:
            best_visual = {
                "candidate": c,
                "inliers": inliers,
                "H": H,
                "original_size": original_size,
                "transform": registration.describe(H, (leak_rgb.shape[1], leak_rgb.shape[0]), original_size),
            }

        sizes = [tuple(map(int, s.split("x"))) for s in (c["sizes"] or [])] or [original_size]
        for size in sizes:
            mark, layer = leak.read(H, original_size, size, server_secret_a())
            if mark is None:
                continue
            row = _lookup(db, mark, user_id)
            if row:
                result.update({
                    "matched": True, "mark": mark, "row": row, "layer": layer, "inliers": inliers,
                    "transform": registration.describe(H, (leak_rgb.shape[1], leak_rgb.shape[0]), original_size),
                    "_H": H,
                    "original_size": original_size,
                    "candidate": c,
                })
                return result

    if best_visual and best_visual["inliers"] >= registration.MIN_INLIERS:
        result.update({
            "matched": True,
            "visual_only": True,
            "inliers": best_visual["inliers"],
            "transform": best_visual["transform"],
            "_H": best_visual["H"],
            "original_size": best_visual["original_size"],
            "candidate": best_visual["candidate"],
        })
        return result
    return result


def run(payload: dict) -> dict:
    user_id = UUID(payload["user_id"])
    candidates = payload.get("candidates", [])[:MAX_CANDIDATES]
    filename = payload.get("filename", "unknown")
    sizes = [(w, h) for w, h in payload.get("sizes", [])]

    # The leak, staged in the vault bucket by the API (deleted by it after the trace)
    data = read_vault_object(payload["staging_key"])
    img = watermark.load(data)
    fmt = img.format

    with SessionLocal() as db:
        mark = watermark.extract(data, server_secret_a(), sizes=sizes)
        row = _lookup(db, mark, user_id) if mark is not None else None
        reg = {"attempted": False}

        deep_recovery = None
        if not row:
            try:
                reg = _register(db, _rgb(img), user_id, candidates)
            except Exception:
                log.exception("Registration failed")
                reg = {"attempted": True, "matched": False, "error": True}
            if reg.get("matched") and not reg.get("visual_only"):
                mark = reg.pop("mark")
                row = reg.pop("row")

        # Tier 4 Escalation: Deep Semantic Neural Decoder (Adobe TrustMark)
        # Recovers 64-bit watermark if generative AI inpainting or diffusion collapsed the classical lattice
        if not row:
            try:
                # 1. Blind extraction on raw leak image
                deep_mark, is_valid_ecc = watermark.extract_deep(img)
                if is_valid_ecc and deep_mark is not None:
                    deep_row = _lookup(db, deep_mark, user_id)
                    if deep_row:
                        full_hex = deep_row["mark_id"]
                        mark = bytes.fromhex(full_hex) if isinstance(full_hex, str) else full_hex
                        row = deep_row
                        deep_recovery = {
                            "tier": "Tier 4: Adobe TrustMark Deep Decoder (Blind)",
                            "mark_id": str(full_hex),
                            "ecc_valid": True,
                        }
            except Exception:
                log.exception("Tier 4 deep blind extraction error")

        # 2. Geometric SIFT Pre-Alignment for TrustMark
        # If blind extraction failed because the leak was cropped, rotated, perspective-warped or rescaled,
        # unwarp the full-color canvas back to original delivery geometry using SIFT homography H before decoding.
        if not row and isinstance(reg, dict) and reg.get("matched"):
            H = reg.get("_H")
            cand = reg.get("candidate")
            if H is not None and cand:
                try:
                    orig_size = reg.get("original_size")
                    if orig_size is None:
                        orig_rgb = _original_rgb(cand)
                        orig_size = (orig_rgb.shape[1], orig_rgb.shape[0]) if orig_rgb is not None else None
                    if orig_size:
                        cand_sizes = [tuple(map(int, s.split("x"))) for s in (cand.get("sizes") or [])] or [orig_size]
                        leak_obj = registration.Leak(_rgb(img))
                        for target_size in cand_sizes:
                            unwarped_rgb = leak_obj.unwarp_rgb(H, orig_size, target_size)
                            unwarped_pil = Image.fromarray(unwarped_rgb)
                            deep_mark, is_valid_ecc = watermark.extract_deep(unwarped_pil)
                            if is_valid_ecc and deep_mark is not None:
                                deep_row = _lookup(db, deep_mark, user_id)
                                if deep_row:
                                    full_hex = deep_row["mark_id"]
                                    mark = bytes.fromhex(full_hex) if isinstance(full_hex, str) else full_hex
                                    row = deep_row
                                    deep_recovery = {
                                        "tier": "Tier 4: Adobe TrustMark Deep Decoder (SIFT-Aligned)",
                                        "mark_id": str(full_hex),
                                        "ecc_valid": True,
                                    }
                                    reg.pop("visual_only", None)
                                    break
                except Exception:
                    log.exception("Tier 4 SIFT-aligned deep extraction error")

    matched_cand = None
    if row and candidates:
        matched_cand = next((c for c in candidates if str(c.get("package_id")) == str(row.get("package_id"))), None)
    elif isinstance(reg, dict) and reg.get("visual_only"):
        matched_cand = reg.get("candidate")

    if isinstance(reg, dict):
        reg.pop("_H", None)
        reg.pop("candidate", None)
        reg.pop("original_size", None)

    details = {
        "analysis": {
            "report_id": str(uuid.uuid4()),
            "analysed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "analysed_by": payload["user_email"],
            "file_name": filename[:255],
            "sha256": hashlib.sha256(data).hexdigest(),
            "resync_sizes_checked": len(sizes),
            "tier4_deep_recovery": deep_recovery,
        },
        "file": {"format": fmt, "width": img.width, "height": img.height, "bytes": len(data)},
        "exif": metadata.read_exif(img),
        "xmp": metadata.read_xmp(img),
        "provenance": provenance.read(data, fmt),
        "registration": reg,
    }

    if not row:
        if reg.get("visual_only") and matched_cand:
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
    # row["mark_id"] is the user's own delivery; for a re-share it differs from the
    # mark read from the file (row["redistribution"]["leaked_mark_id"])
    return {"found": True, **row, **details}
