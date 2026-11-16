"""Job queue: RabbitMQ. The API publishes, the background worker (app/worker.py) consumes.

One durable queue per job:
  cst.ingest      fire-and-forget: encrypt a finished upload. The payload is only a
                  package id; persistent, so it survives a broker restart, and retried
                  with backoff on transient errors (cst.ingest.retry), then dead-lettered.
  cst.delivery    request/reply: build a recipient's proof (the download waits; made
                  from the stored working copy, long edge <= BASE_PX)
  cst.prepare     fire-and-forget: build a recipient's full-resolution original in the
                  background, queued when originals are shared or released
  cst.forensics   request/reply: trace a leaked image (the trace request waits)

Delivery, prepare and forensics jobs carry per-file DEKs, so they are sent
non-persistent (never written to the broker's disk) and are never retried. Their
bodies are never dead-lettered either: if one must be (an async forensics job whose
status could not be recorded), the worker writes only a redacted record (job_id,
user_id, kind, error) to cst.dead, never the DEKs. A lost prepare job costs
nothing: the download that finds the copy missing queues it again. Request/reply
jobs also expire with the caller's timeout; replies come back on RabbitMQ's direct
reply-to pseudo-queue, matched by correlation id.

Every queue is bounded (x-max-length, reject-publish): when the worker falls behind,
publishing fails with QueueFull and the API answers 503, instead of the backlog
growing without limit.

pika's BlockingConnection isn't thread-safe and FastAPI runs sync endpoints on a
thread pool, so each publish or call opens its own short-lived connection.
"""
import json
import logging
import time
import uuid
from typing import Any

import pika
import redis
from pika.exceptions import AMQPError, NackError, UnroutableError

from app.config import settings

log = logging.getLogger("cst.queue")

_redis = redis.from_url(settings.redis_url) if getattr(settings, "redis_url", None) else None

FORENSICS_PENDING_ZSET = "forensics:queue:pending"
FORENSICS_ACTIVE_ZSET = "forensics:queue:active"
FORENSICS_DURATIONS_LIST = "forensics:history:durations"
DEFAULT_JOB_DURATION_S = 8.0
FORENSICS_TIMEOUT_S = 180
FORENSICS_ACTIVE_PRUNE_S = 1800
FORENSICS_PENDING_PRUNE_S = 3600


def _prune_stale_forensics_queue(now: float) -> None:
    if not _redis:
        return
    try:
        _redis.zremrangebyscore(FORENSICS_ACTIVE_ZSET, "-inf", now - FORENSICS_ACTIVE_PRUNE_S)
        _redis.zremrangebyscore(FORENSICS_PENDING_ZSET, "-inf", now - FORENSICS_PENDING_PRUNE_S)
    except Exception as e:
        log.warning("Failed to prune stale forensics queue: %s", e)


def _calculate_forensics_eta(queue_pos: int) -> int:
    now = time.time()
    _prune_stale_forensics_queue(now)
    durations = _redis.lrange(FORENSICS_DURATIONS_LIST, 0, 19) if _redis else []
    if durations:
        avg_dur = sum(float(d) for d in durations) / len(durations)
    else:
        avg_dur = DEFAULT_JOB_DURATION_S
    active_count = (_redis.zcard(FORENSICS_ACTIVE_ZSET) if _redis else 0) or 1
    return max(5, int((queue_pos * avg_dur) / max(1, active_count)))


def get_forensics_eta_and_position(job_id: str) -> tuple[int | None, int | None]:
    """Calculate 1-based queue position and estimated remaining wait seconds."""
    if not _redis:
        return None, None
    try:
        now = time.time()
        _prune_stale_forensics_queue(now)
        rank = _redis.zrank(FORENSICS_PENDING_ZSET, job_id)
        if rank is not None:
            queue_pos = rank + 1
            return queue_pos, _calculate_forensics_eta(queue_pos)
        if _redis.zscore(FORENSICS_ACTIVE_ZSET, job_id) is not None:
            return 0, 5
    except Exception as e:
        log.warning("Failed to compute ETA/position for %s: %s", job_id, e)
    return None, None


def mark_forensics_processing(job_id: str, owner_id: str | None = None) -> None:
    set_job_status(job_id, "PROCESSING", owner_id=owner_id)
    if not _redis:
        return
    try:
        pipe = _redis.pipeline()
        pipe.zrem(FORENSICS_PENDING_ZSET, job_id)
        pipe.zadd(FORENSICS_ACTIVE_ZSET, {job_id: time.time()})
        pipe.execute()
    except Exception as e:
        log.warning("Failed to update active forensics queue for %s: %s", job_id, e)


def mark_forensics_finished(
    job_id: str,
    status: str,
    result: Any = None,
    error: str | None = None,
    owner_id: str | None = None,
    elapsed_s: float | None = None,
) -> None:
    set_job_status(job_id, status, result=result, error=error, owner_id=owner_id)
    if not _redis:
        return
    try:
        pipe = _redis.pipeline()
        pipe.zrem(FORENSICS_PENDING_ZSET, job_id)
        pipe.zrem(FORENSICS_ACTIVE_ZSET, job_id)
        if elapsed_s is not None and elapsed_s > 0:
            pipe.lpush(FORENSICS_DURATIONS_LIST, elapsed_s)
            pipe.ltrim(FORENSICS_DURATIONS_LIST, 0, 49)
        pipe.execute()
    except Exception as e:
        log.warning("Failed to finalize forensics queue state for %s: %s", job_id, e)


def set_job_status(
    job_id: str,
    status: str,
    result: Any = None,
    error: str | None = None,
    ttl: int = 3600,
    owner_id: str | None = None,
) -> None:
    """Store job status strictly in Redis with TTL (no in-memory fallback)."""
    if not _redis:
        raise RuntimeError("Redis is required for job tracking but is not configured")
    if owner_id is None:
        existing = get_job_status(job_id)
        if existing:
            owner_id = existing.get("owner_id")
    data = {
        "job_id": job_id,
        "owner_id": str(owner_id) if owner_id else None,
        "status": status,
        "result": result,
        "error": error,
        "updated_at": time.time(),
    }
    _redis.set(f"job:{job_id}", json.dumps(data, default=str), ex=ttl)


def _read_vault_job_status(job_id: str) -> dict | None:
    try:
        from app import storage
        data = storage.read_vault_object_if_exists(f"forensics-results/{job_id}.json")
        if data:
            return json.loads(data.decode("utf-8"))
    except Exception as e:
        log.warning("Vault job status read failed for %s: %s", job_id, e)
    return None


def _read_redis_job_blob(job_id: str) -> dict | None:
    try:
        blob = _redis.get(f"job:{job_id}")
        if blob:
            return json.loads(blob)
    except Exception as e:
        log.warning("Redis get_job_status failed for %s: %s", job_id, e)
    return None


def _attach_forensics_queue_telemetry(info: dict, job_id: str) -> None:
    if info.get("status") in ("QUEUED", "PROCESSING"):
        pos, eta = get_forensics_eta_and_position(job_id)
        if pos is None and info.get("status") == "PROCESSING":
            pos, eta = 0, 5
        info["queue_position"] = pos
        info["estimated_wait_s"] = eta


def get_job_status(job_id: str) -> dict | None:
    """Retrieve job status from Redis with vault recovery fallback."""
    if not _redis:
        raise RuntimeError("Redis is required for job tracking but is not configured")
    info = _read_redis_job_blob(job_id)
    if info is None or info.get("status") not in ("COMPLETED", "FAILED"):
        recovered = _read_vault_job_status(job_id)
        if recovered:
            return recovered

    if info:
        _attach_forensics_queue_telemetry(info, job_id)

    return info

# Backlog limits; publishing beyond them is refused (QueueFull -> 503)
MAX_QUEUED = {"ingest": 10_000, "delivery": 200, "prepare": 5_000, "forensics": 200}
RETRYABLE = ("ingest",)
DEAD_LETTER = "cst.dead"
REPLY_TO = "amq.rabbitmq.reply-to"

# How long a waiting request lets its job run (nginx allows ~180 s for these routes)
DELIVERY_TIMEOUT_S = 180
FORENSICS_TIMEOUT_S = 180


class JobError(RuntimeError):
    """The job failed, timed out, or couldn't be queued."""


class QueueFull(JobError):
    """The job's queue is at its limit: the worker is behind, try again later."""


def queue_name(job: str) -> str:
    return f"cst.{job}"


def retry_queue_name(job: str) -> str:
    return f"cst.{job}.retry"


def connect() -> pika.BlockingConnection:
    return pika.BlockingConnection(pika.URLParameters(settings.rabbitmq_url.get_secret_value()))


def declare(channel) -> None:
    """Declare every queue (idempotent). The API and the worker both call this, so
    either can start first; the arguments must stay identical in both."""
    for job, limit in MAX_QUEUED.items():
        channel.queue_declare(queue=queue_name(job), durable=True,
                              arguments={"x-max-length": limit, "x-overflow": "reject-publish"})
    for job in RETRYABLE:
        # Waiting room: a message sits here until its per-message TTL (the backoff
        # delay) runs out, then RabbitMQ dead-letters it back onto the job's queue
        channel.queue_declare(queue=retry_queue_name(job), durable=True, arguments={
            "x-dead-letter-exchange": "", "x-dead-letter-routing-key": queue_name(job)})
    # Jobs that kept failing, kept for inspection (RabbitMQ management UI)
    channel.queue_declare(queue=DEAD_LETTER, durable=True)


def dumps(obj: Any) -> bytes:
    return json.dumps(obj, default=str).encode()


def unwrap(job: str, envelope: dict) -> Any:
    """The result inside a worker reply ({"ok": True, "result": ...}), or JobError."""
    if isinstance(envelope, dict) and envelope.get("ok"):
        return envelope.get("result")
    error = envelope.get("error") if isinstance(envelope, dict) else None
    raise JobError(f"{job} job failed: {error or 'no result'}")


def _channel(conn):
    ch = conn.channel()
    declare(ch)
    ch.confirm_delivery()  # publish raises NackError when a full queue rejects the message
    return ch


def publish(job: str, *payloads: dict, persistent: bool = True) -> None:
    """Queue fire-and-forget jobs, over one connection. Returns once RabbitMQ has
    accepted them all. `persistent=False` for payloads holding keys: kept in memory only."""
    mode = pika.DeliveryMode.Persistent if persistent else pika.DeliveryMode.Transient
    try:
        with connect() as conn:
            ch = _channel(conn)
            for payload in payloads:
                ch.basic_publish(
                    "", queue_name(job), dumps(payload), mandatory=True,
                    properties=pika.BasicProperties(
                        content_type="application/json", delivery_mode=mode,
                        message_id=str(uuid.uuid4()), headers={"attempt": 1}),
                )
    except NackError as e:
        raise QueueFull(f"{job} queue is full") from e
    except (AMQPError, UnroutableError, OSError) as e:
        raise JobError(f"could not queue {job} job: {e}") from e


def call(job: str, payload: dict, timeout: float) -> Any:
    """Run a job on the worker and wait for its result (RPC over direct reply-to)."""
    correlation_id = str(uuid.uuid4())
    reply: dict[str, bytes] = {}

    def on_reply(_ch, _method, props, body):
        if props.correlation_id == correlation_id:
            reply["body"] = body

    try:
        with connect() as conn:
            ch = _channel(conn)
            # Must consume from the pseudo-queue before publishing with reply_to set to it
            ch.basic_consume(REPLY_TO, on_reply, auto_ack=True)
            ch.basic_publish(
                "", queue_name(job), dumps(payload), mandatory=True,
                properties=pika.BasicProperties(
                    content_type="application/json", delivery_mode=pika.DeliveryMode.Transient,
                    correlation_id=correlation_id, reply_to=REPLY_TO,
                    # Nobody waits for the answer after the timeout, so don't run it then
                    expiration=str(int(timeout * 1000))),
            )
            deadline = time.monotonic() + timeout
            while "body" not in reply:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise JobError(f"{job} job timed out after {timeout:.0f} s")
                conn.process_data_events(time_limit=min(left, 1.0))
    except NackError as e:
        raise QueueFull(f"{job} queue is full") from e
    except (AMQPError, UnroutableError, OSError) as e:
        raise JobError(f"could not run {job} job: {e}") from e
    return unwrap(job, json.loads(reply["body"]))


# --- the jobs the API runs -------------------------------------------------------------------

def enqueue_ingest(package_id) -> None:
    """Encrypt and vault a finished upload (jobs/ingest.py)."""
    publish("ingest", {"package_id": str(package_id)})


def _delivery_job(share_id, package_id, dek: bytes) -> dict:
    return {"share_id": str(share_id), "package_id": str(package_id), "dek_hex": dek.hex()}


def run_delivery(share_id, package_id, dek: bytes) -> dict:
    """Build and cache one recipient copy (jobs/delivery.py); waits for it."""
    return call("delivery", _delivery_job(share_id, package_id, dek), DELIVERY_TIMEOUT_S)


def prepare_copies(share_id, items: list[tuple]) -> None:
    """Queue the background build of a share's originals: (package_id, dek) per file."""
    if items:
        publish("prepare", *(_delivery_job(share_id, pid, dek) for pid, dek in items), persistent=False)


def run_forensics(payload: dict) -> dict:
    """Analyse a staged leak (jobs/forensics.py); waits for the report."""
    return call("forensics", payload, FORENSICS_TIMEOUT_S)


def _register_pending_forensics(job_id: str) -> None:
    if not _redis:
        return
    try:
        _redis.zadd(FORENSICS_PENDING_ZSET, {job_id: time.time()})
    except Exception as e:
        log.warning("Failed to add forensics job %s to pending queue: %s", job_id, e)


def _rollback_pending_forensics(job_id: str) -> None:
    if not _redis:
        return
    try:
        _redis.zrem(FORENSICS_PENDING_ZSET, job_id)
    except Exception as e:
        log.warning("Failed to roll back pending entry for %s: %s", job_id, e)


def enqueue_forensics(payload: dict) -> str:
    """Queue an asynchronous forensics job and return its job_id."""
    job_id = payload.get("job_id") or str(uuid.uuid4())
    payload["job_id"] = job_id
    set_job_status(job_id, "QUEUED", owner_id=payload.get("user_id"))
    _register_pending_forensics(job_id)
    try:
        publish("forensics", payload, persistent=False)
    except Exception:
        _rollback_pending_forensics(job_id)
        raise
    return job_id
