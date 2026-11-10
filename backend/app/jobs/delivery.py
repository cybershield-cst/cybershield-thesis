"""Recipient delivery & watermarking job.

Payload: {"share_id": "<uuid>", "package_id": "<uuid>", "dek_hex": "<the file's DEK>"}

Builds one recipient's copy of one file and writes it, encrypted with the file's DEK and
bound to this share (share_item_aad), to vault:cache/{share_id}/{package_id}. The API
opens the DEK for the job: from the owner's session when a share is created or released,
or from the recipient's link when they download. Idempotent: an existing copy is reused.

  proof     made from the working copy stored at upload (long edge <= BASE_PX; built on
            request). At BASE_PX this is about as costly as an original, not a light job.
  original  made from the stored original, at most delivery.ORIGINAL_MAX_PIXELS
            (prepared in the background when originals are shared or released)
  non-image delivered unchanged
"""
import logging
import secrets
from dataclasses import replace
from uuid import UUID

from sqlalchemy import text

from app.db import SessionLocal
from app.security import custody, delivery, watermark
from app.security.kdf import (
    base_aad,
    base_key_for,
    decrypt,
    encrypt,
    package_aad,
    server_secret_a,
    share_item_aad,
)
from app.security.provenance import Creator
from app.storage import (
    cache_key_for,
    read_vault_object,
    read_vault_object_if_exists,
    vault_object_exists,
    write_vault_object,
)

log = logging.getLogger("cst.jobs.delivery")


def _profile(db, user_id) -> Creator | None:
    """The account's credit profile, or None if the account no longer exists."""
    row = db.execute(
        text("SELECT creator_name, copyright_notice, website, ai_training, ai_generative_training, "
             "ai_inference, data_mining, ai_policy_url FROM users WHERE user_id = :u"),
        {"u": user_id},
    ).mappings().first()
    if not row:
        return None
    return Creator(
        name=row["creator_name"], copyright_notice=row["copyright_notice"], website=row["website"],
        ai_training=row["ai_training"], ai_generative_training=row["ai_generative_training"],
        ai_inference=row["ai_inference"], data_mining=row["data_mining"], ai_policy_url=row["ai_policy_url"],
    )


def _account_label(db, user_id) -> str | None:
    """How a distributor is named in the credit: their public credit name, else display name."""
    row = db.execute(text("SELECT creator_name, display_name FROM users WHERE user_id = :u"), {"u": user_id}).first()
    return (row[0] or row[1]) if row else None


def _mark_row(db, mark_hex: str) -> dict | None:
    row = db.execute(text("SELECT sender_id, parent_mark_id FROM watermark_log WHERE mark_id = :m"),
                     {"m": mark_hex}).mappings().first()
    return dict(row) if row else None


def _credit(db, item) -> tuple[Creator, bool]:
    """(creator to embed, whether to fall back to the file's own metadata).

    Own files credit the sharer. Re-shared files credit the original owner found by
    walking the custody chain, with every later sharer listed as distributor, so the
    credit holds even if the file's metadata was stripped. If the chain is gone (the
    owner deleted their account), fall back to the credit embedded in the file."""
    sharer = item["sender_id"]
    own = _profile(db, sharer) or Creator()
    if not item["foreign_origin"]:
        return own, False
    rows = custody.chain(lambda m: _mark_row(db, m), item["origin_mark_id"])
    root = custody.root_sender(rows)
    if root is None:
        return own, True
    if str(root) == str(sharer):
        return own, False  # their own delivery, come back to them
    owner = _profile(db, root)
    if owner is None:
        return own, True
    labels = [_account_label(db, d) for d in custody.distributors(rows, sharer)]
    return replace(owner, publishers=tuple(label for label in labels if label)), False


def _source(item, proof: bool, dek: bytes) -> bytes | None:
    """What the copy is made from: the working copy for a proof (None if the file has
    none, i.e. isn't a supported image), else the stored original."""
    path, pid = item["storage_uuid_path"], item["package_id"]
    if proof:
        blob = read_vault_object_if_exists(base_key_for(path))
        return decrypt(dek, blob, aad=base_aad(pid)) if blob is not None else None
    return decrypt(dek, read_vault_object(path), aad=package_aad(pid))


def process_delivery_item(share_id: UUID, package_id: UUID, dek: bytes) -> dict:
    with SessionLocal() as db:
        share = db.execute(
            text("SELECT share_id, recipient_email, mode, proof_px FROM transfer_shares WHERE share_id = :sid"),
            {"sid": share_id},
        ).mappings().first()
        if not share:
            return {"status": "SHARE_NOT_FOUND", "error": "Share not found"}
        cache_key = cache_key_for(share_id, package_id, share["mode"])
        if vault_object_exists(cache_key):
            return {"status": "CACHED", "cache_key": cache_key}

        item = db.execute(
            text(
                "SELECT i.package_id, p.storage_uuid_path, p.file_name, "
                "  p.sender_id, p.foreign_origin, p.origin_mark_id, p.watermark_enabled "
                "FROM share_items i JOIN transfer_packages p ON p.package_id = i.package_id "
                "WHERE i.share_id = :sid AND i.package_id = :pid AND i.wrapped_dek IS NOT NULL"
            ),
            {"sid": share_id, "pid": package_id},
        ).mappings().first()
        if not item:
            return {"status": "ITEM_NOT_FOUND", "error": "File not in this share"}

        proof = share["mode"] == "proof"
        plaintext = _source(item, proof, dek)
        if plaintext is None:
            return {"status": "PROOF_UNSUPPORTED", "error": "This file can't be made into a proof"}

        # Apply delivery watermark / proof
        mark = secrets.token_bytes(watermark.MARK_BYTES)
        size = (None, None)
        marked = signed = False
        creator, credit_from_file = _credit(db, item)

        if not item.get("watermark_enabled", True):
            # Watermarking toggled off for this file: like normal files, proofs are unsupported
            if proof:
                return {"status": "PROOF_UNSUPPORTED", "error": "This file can't be made into a proof"}
            data = plaintext
        else:
            try:
                copy = delivery.recipient_copy(
                    plaintext, proof=proof, recipient=share["recipient_email"], mark=mark,
                    key=server_secret_a(), file_name=item["file_name"], creator=creator,
                    proof_px=share["proof_px"], foreign_origin=credit_from_file,
                )
                data, marked, signed, size = copy.data, True, copy.provenance, (copy.width, copy.height)
            except watermark.UnsupportedImage:
                if proof:
                    return {"status": "PROOF_UNSUPPORTED", "error": "This file can't be made into a proof"}
                data = plaintext

        # The mark is recorded before the copy exists, so no copy can go out untraceable
        if marked:
            db.execute(
                text(
                    "INSERT INTO watermark_log (mark_id, sender_id, package_id, share_id, recipient_email, file_name, "
                    "  mode, width, height, parent_mark_id) "
                    "VALUES (:m, :snd, :pid, :sid, :email, :name, :mode, :w, :h, :parent)"
                ),
                {"m": mark.hex(), "snd": item["sender_id"], "pid": item["package_id"], "sid": share["share_id"],
                 "email": share["recipient_email"], "name": item["file_name"], "mode": share["mode"],
                 "w": size[0], "h": size[1],
                 # Custody chain: this delivery descends from the one the file was re-uploaded from
                 "parent": item["origin_mark_id"]},
            )
            db.commit()

        # Write to the delivery cache, encrypted with the file's DEK and bound to this share:
        # only the owner's key or this share's link opens it, so a breached bucket or
        # server at rest can't read delivered copies either
        write_vault_object(
            cache_key, encrypt(dek, data, aad=share_item_aad(share_id, package_id)),
            metadata={"watermarked": "1" if marked else "0", "provenance": "1" if signed else "0"},
        )
        del data, plaintext

        return {
            "status": "READY",
            "cache_key": cache_key,
            "watermarked": marked,
            "provenance": signed,
        }


def run(payload: dict) -> dict:
    if "dek_hex" in payload:
        dek = bytes.fromhex(payload["dek_hex"])
    elif "token" in payload:
        with SessionLocal() as db:
            row = db.execute(
                text("SELECT wrapped_dek FROM share_items WHERE share_id = :sid AND package_id = :pid"),
                {"sid": payload["share_id"], "pid": payload["package_id"]},
            ).mappings().first()
            if not row or row["wrapped_dek"] is None:
                return {"status": "ITEM_NOT_FOUND", "error": "File not in this share"}
            from app.modules.sharing.router import _share_kek
            dek = decrypt(_share_kek(payload["token"]), bytes(row["wrapped_dek"]),
                          aad=share_item_aad(UUID(payload["share_id"]), UUID(payload["package_id"])))
    else:
        raise KeyError("dek_hex or token required")
    return process_delivery_item(UUID(payload["share_id"]), UUID(payload["package_id"]), dek)
