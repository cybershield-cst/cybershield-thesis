"""Trace results waiting for "Save report", kept for an hour.

They used to live in a dict in the API process, so a restart or deploy (every merge to
staging) lost them and "Save report" said the trace had expired (bugs.md #35). They are
now in Redis, encrypted with KEYSTORE_KEK like the session keys next to them, bound to
their owner and report id, and listed per owner so an account deletion can erase them.
"""
import json

from app.security import keystore
from app.security.kdf import decrypt, encrypt

RECENT_TTL_S = 3600


def _key(owner_id, report_id) -> str:
    return f"recent_trace:{owner_id}:{report_id}"


def _index(owner_id) -> str:
    return f"recent_traces:{owner_id}"


def _aad(owner_id, report_id) -> bytes:
    return f"trace:{owner_id}:{report_id}".encode()


def remember(owner_id, result: dict) -> None:
    r = keystore._redis
    if not r:
        return
    owner, report_id = str(owner_id), str(result["analysis"]["report_id"])
    blob = encrypt(keystore.KEYSTORE_KEK, json.dumps(result).encode(), aad=_aad(owner, report_id))
    pipe = r.pipeline()
    pipe.set(_key(owner, report_id), blob, ex=RECENT_TTL_S)
    pipe.sadd(_index(owner), report_id)
    pipe.expire(_index(owner), RECENT_TTL_S)
    pipe.execute()


def recall(owner_id, report_id) -> dict | None:
    """The owner's trace result, or None once it has expired (or was never theirs)."""
    r = keystore._redis
    blob = r.get(_key(owner_id, report_id)) if r else None
    if not blob:
        return None
    try:
        return json.loads(decrypt(keystore.KEYSTORE_KEK, blob, aad=_aad(owner_id, report_id)))
    except Exception:  # noqa: BLE001 - a damaged entry is treated as expired
        return None


def forget(owner_id) -> None:
    """Erase every result the owner hasn't saved (account deletion)."""
    r = keystore._redis
    if not r:
        return
    owner = str(owner_id)
    ids = [i.decode() if isinstance(i, bytes) else i for i in r.smembers(_index(owner))]
    r.delete(_index(owner), *(_key(owner, i) for i in ids))
