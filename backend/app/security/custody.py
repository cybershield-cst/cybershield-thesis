"""Chain of custody for re-shared deliveries (watermark_log.parent_mark_id, 001_init.sql).

A delivers a photo to B; B uploads it and shares it with C; C may do the same. All
accounts share one watermark key, so each re-share's mark overwrites the previous one
in the pixels. The links are kept in the database instead:

  transfer_packages.origin_mark_id   mark found in an upload = the delivery it came from
  watermark_log.parent_mark_id       that package's origin, copied onto each new delivery

Walking parent_mark_id upwards from any mark gives the deliveries it descends from,
newest first, ending at the original owner's delivery.

  * Credit:  the root sender (original owner) is credited; every later sharer is
             listed as a distributor.
  * Tracing: an account finds a leak of any delivery that descends from one of its
             own, and learns which accounts re-shared it (not their recipients).

Pure functions over a `fetch(mark_hex) -> row | None` callable, so the same code runs
with SQLAlchemy (delivery worker) and psycopg (forensics worker). Rows need at least
`sender_id` and `parent_mark_id`.
"""
from collections.abc import Callable

MAX_DEPTH = 6  # the original delivery plus five re-shares; guards against cycles and abuse


def chain(fetch: Callable[[str], dict | None], mark_hex: str | None) -> list[dict]:
    """Delivery rows from `mark_hex` upwards: [that delivery, its parent, ..., the original]."""
    rows, seen = [], set()
    while mark_hex and mark_hex not in seen and len(rows) < MAX_DEPTH:
        seen.add(mark_hex)
        row = fetch(mark_hex)
        if not row:
            break  # a row lost before migration 008; rows are now kept (anonymised) for good
        rows.append(dict(row))
        mark_hex = row.get("parent_mark_id")
    return rows


def root_sender(rows: list[dict]):
    """The original owner: sender of the oldest delivery in the chain."""
    return rows[-1]["sender_id"] if rows else None


def distributors(rows: list[dict], sharer_id) -> list:
    """Accounts that passed the file on after the original owner, oldest first, ending
    with the current sharer. `rows` is the chain of the package being shared."""
    root = str(root_sender(rows))
    out = []
    for sender in [r["sender_id"] for r in reversed(rows[:-1])] + [sharer_id]:
        if str(sender) != root and str(sender) not in map(str, out):
            out.append(sender)
    return out


def upstream_index(rows: list[dict], user_id) -> int | None:
    """Index of the first delivery in the chain made by `user_id`, or None if the leak
    doesn't descend from any of their deliveries. 0 = their own delivery leaked."""
    for i, r in enumerate(rows):
        if str(r["sender_id"]) == str(user_id):
            return i
    return None
