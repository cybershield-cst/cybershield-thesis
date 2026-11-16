"""The background worker: one process that runs every heavy job, fed by RabbitMQ.

    python -m app.worker

Consumes cst.ingest, cst.delivery, cst.prepare and cst.forensics (app/queue.py) and
runs the jobs in app/jobs/. Image decoding, watermarking and OpenCV alignment all happen here,
never in the API process, which holds every signed-in user's unlocked key.

How it stays well-behaved:
* Bounded concurrency, split by who is waiting: bulk jobs (ingest, prepare) and
  interactive ones (delivery, forensics: a download or trace someone is waiting on)
  run on separate thread pools (pool_sizes). An upload of hundreds of photos then
  can't queue in front of a download: with one shared pool, a trace sent during an
  8-photo burst waited behind the uploads and took ~7 s (1.2 s idle); with separate
  pools ~4 s, the rest being CPU the two still share. The pools share
  `worker_concurrency` between them, so memory use is bounded as before. Each
  consumer's prefetch equals
  its pool's size, so RabbitMQ hands this process no more unacknowledged jobs than
  it can start.
* Acknowledged after the job, not before: if the worker dies mid-job, RabbitMQ
  redelivers it. Every job is idempotent, so running one twice is safe.
* Retries: a fire-and-forget job that hits a transient error (database or MinIO
  briefly unreachable) is retried with exponential backoff and jitter, up to
  MAX_ATTEMPTS; a job that keeps failing, or fails permanently, goes to the dead-
  letter queue. Request/reply jobs are not retried: their error goes straight back
  to the waiting API request, and the user can try again.
* Graceful shutdown: on SIGTERM/SIGINT it stops taking jobs, gives running ones
  SHUTDOWN_GRACE_S to finish and acknowledge, and leaves the rest to be redelivered.
* Startup validation: refuses to start without its database and MinIO.
* Structured logs: one JSON object per line, with job, job_id and attempt.

The pool's threads run the jobs; all RabbitMQ I/O stays on the main thread (pika is
not thread-safe), which the jobs reach through add_callback_threadsafe.
"""
import json
import logging
import random
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

import pika
from pika.exceptions import AMQPError
from sqlalchemy import text

from app import queue, storage
from app.config import settings
from app.db import SessionLocal
from app.jobs import delivery, forensics, ingest, is_transient
from app.migrations import run_migrations

log = logging.getLogger("cst.worker")

# "prepare" is the same job as "delivery", queued in the background instead of awaited
HANDLERS = {"ingest": ingest.run, "delivery": delivery.run, "prepare": delivery.run, "forensics": forensics.run}
# Nobody waits on bulk jobs; someone is waiting on every interactive one
BULK_JOBS = frozenset({"ingest", "prepare"})


def pool_of(job: str) -> str:
    return "bulk" if job in BULK_JOBS else "interactive"


def pool_sizes(concurrency: int) -> dict[str, int]:
    """Threads per pool: one reserved for interactive jobs, the rest for bulk, so at
    most `concurrency` jobs run at once, as before the split. That bound is what keeps
    memory safe on the production VM (2 vCPUs, 4 GB shared with Postgres, RabbitMQ,
    RustFS and the API; one job on a large image can need 1-3 GB). Giving interactive
    jobs extra threads on top raised dev upload throughput (~42 -> ~49 files/min on 4
    CPUs) but means 1.5x the jobs, and memory. With concurrency 1 there is no spare
    thread to reserve, so both pools get one (2 jobs at most)."""
    return {"bulk": max(1, concurrency - 1), "interactive": 1}


MAX_ATTEMPTS = 5
BACKOFF_BASE_S = 1.0
BACKOFF_MAX_S = 60.0
SHUTDOWN_GRACE_S = 120  # in-flight jobs still running after this are redelivered later


def backoff(attempt: int) -> float:
    """Delay before retry `attempt` (1-based): 1 s, 2 s, 4 s ... capped at 60 s, with
    jitter (half fixed, half random), so jobs that failed together during an outage
    don't all retry at the same instant."""
    delay = min(BACKOFF_MAX_S, BACKOFF_BASE_S * 2 ** (attempt - 1))
    return delay / 2 + random.uniform(0, delay / 2)  # nosec B311


def execute(job: str, payload: dict):
    handler = HANDLERS.get(job)
    if handler is None:
        raise ValueError(f"unknown job {job!r}")
    return handler(payload)


def reply_for(error: BaseException | None, result=None) -> dict:
    """The envelope a request/reply job sends back (queue.unwrap reads it)."""
    if error is None:
        return {"ok": True, "result": result}
    return {"ok": False, "error": f"{type(error).__name__}: {error}"}


def decide(job: str, attempt: int, error: BaseException | None) -> tuple[str, float] | None:
    """What to do with a finished message besides acking it: ("retry", delay),
    ("dead", 0) or None."""
    if error is None or job not in queue.RETRYABLE:
        return None
    if is_transient(error) and attempt < MAX_ATTEMPTS:
        return "retry", backoff(attempt)
    return "dead", 0.0


@dataclass(slots=True)
class MessageContext:
    ch: Any
    job: str
    tag: int
    props: Any
    body: bytes


@dataclass(slots=True)
class FinishResult:
    reply: dict | None
    attempt: int
    action: tuple[str, float] | None
    nack: bool = False


def _extract_job_metadata(props: Any, body: bytes) -> tuple[dict | None, bool, str, str | None]:
    payload = None
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        log.debug("Unparseable message payload: %s", e)

    is_async = bool(isinstance(payload, dict) and payload.get("job_id"))
    job_id = payload.get("job_id") if is_async else (props.message_id or props.correlation_id)
    owner_id = str(payload.get("user_id")) if isinstance(payload, dict) and payload.get("user_id") else None
    return payload, is_async, job_id, owner_id


def _record_forensics_processing(is_async: bool, job: str, job_id: str, owner_id: str | None) -> None:
    if not (is_async and job == "forensics"):
        return
    try:
        queue.mark_forensics_processing(job_id, owner_id=owner_id)
    except Exception:
        log.warning("Failed to record PROCESSING status for %s", job_id, exc_info=True)


_terminal_write_attempts: dict[str, int] = {}
_terminal_write_lock = threading.Lock()


def _record_forensics_terminal(
    job_id: str,
    owner_id: str | None,
    error: BaseException | None,
    result: Any,
    elapsed_s: float | None = None,
) -> bool:
    status_name = "COMPLETED" if error is None else "FAILED"
    status_res = result if error is None else None
    status_err = str(error) if error is not None else None
    for retry_i in range(3):
        try:
            queue.mark_forensics_finished(
                job_id,
                status_name,
                result=status_res,
                error=status_err,
                owner_id=owner_id,
                elapsed_s=elapsed_s,
            )
            return True
        except Exception:
            time.sleep(0.5 * (retry_i + 1))
    return False


def _persist_forensics_terminal_recovery(
    job_id: str, owner_id: str | None, error: BaseException | None, result: Any
) -> bool:
    status_name = "COMPLETED" if error is None else "FAILED"
    data = {
        "job_id": job_id,
        "owner_id": str(owner_id) if owner_id else None,
        "status": status_name,
        "result": result if error is None else None,
        "error": str(error) if error is not None else None,
        "updated_at": time.time(),
    }
    try:
        storage.write_vault_object(
            f"forensics-results/{job_id}.json",
            json.dumps(data, default=str).encode("utf-8"),
        )
        return True
    except Exception as e:
        log.error("Failed to persist terminal recovery record for %s: %s", job_id, e)
        return False


def _log_job_outcome(ctx: dict, error: BaseException | None, action: tuple[str, float] | None) -> None:
    if error is None:
        log.info("Job done", extra={**ctx, "outcome": "done"})
        return
    if action and action[0] == "retry":
        log.warning("Job failed (%s), will retry", error,
                    extra={**ctx, "outcome": "retry", "retry_in_s": round(action[1], 1)})
        return
    outcome = "dead-lettered" if action else "failed"
    log.error("Job failed", exc_info=error, extra={**ctx, "outcome": outcome})


# Fields a dead-lettered non-retryable job keeps; everything else (per-file DEKs,
# emails, staging keys) is dropped before anything touches a persistent queue
_DEAD_LETTER_SAFE_FIELDS = ("job_id", "user_id")


def _redacted_dead_letter_body(msg: MessageContext, error: str | None) -> bytes:
    """A minimal, key-free record of a failed job for the dead-letter queue."""
    try:
        payload = json.loads(msg.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        payload = None
    source = payload if isinstance(payload, dict) else {}
    record = {field: source.get(field) for field in _DEAD_LETTER_SAFE_FIELDS}
    record.update({"kind": msg.job, "error": error, "redacted": True})
    return queue.dumps(record)


def _outgoing_body(msg: MessageContext, kind: str, error: str | None) -> bytes | None:
    """The body to republish for a retry/dead action, or None to drop it.

    Only retryable jobs (ingest: the payload is just a package id) are republished
    verbatim. Every other job may carry per-file DEKs and is sent non-persistent on
    purpose, so its body must never reach a persistent queue: it is never retried,
    and a dead letter keeps only a redacted record (job_id, user_id, kind, error).
    """
    if msg.job in queue.RETRYABLE:
        return msg.body
    if kind != "dead":
        log.error("Refusing to republish a non-retryable job", extra={"job": msg.job})
        return None
    return _redacted_dead_letter_body(msg, error)


def _dead_letter_error(kind: str, reply: dict | None) -> str | None:
    """The (truncated) error recorded on a dead letter, or None for other actions."""
    if kind != "dead" or not reply:
        return None
    error = reply.get("error")
    return error[:1000] if error else None


def _publish_action(msg: MessageContext, res: FinishResult) -> None:
    if res.action is None:
        return
    kind, delay = res.action
    error = _dead_letter_error(kind, res.reply)
    body = _outgoing_body(msg, kind, error)
    if body is None:
        return
    headers = {**(msg.props.headers or {}), "attempt": res.attempt + 1 if kind == "retry" else res.attempt}
    if error is not None:
        headers.update({"job": msg.job, "error": error})
    target_queue = queue.retry_queue_name(msg.job) if kind == "retry" else queue.DEAD_LETTER
    expiration = str(int(delay * 1000)) if kind == "retry" else None
    msg.ch.basic_publish(
        "", target_queue, body,
        properties=pika.BasicProperties(
            content_type="application/json",
            delivery_mode=pika.DeliveryMode.Persistent,
            message_id=msg.props.message_id,
            headers=headers,
            expiration=expiration,
        ),
    )


def _send_reply_if_needed(msg: MessageContext, res: FinishResult) -> None:
    if not msg.props.reply_to or res.reply is None:
        return
    try:
        msg.ch.basic_publish(
            "", msg.props.reply_to, queue.dumps(res.reply),
            properties=pika.BasicProperties(content_type="application/json", correlation_id=msg.props.correlation_id),
        )
    except AMQPError:
        log.warning("Could not reply (the caller may have given up)", extra={"job": msg.job})


def _cleanup_forensics_staging(msg: MessageContext, res: FinishResult) -> None:
    if msg.job != "forensics":
        return
    if res.action is not None and res.action[0] != "dead":
        return
    try:
        payload = json.loads(msg.body)
        staging_key = payload.get("staging_key")
        if staging_key:
            storage.delete_vault_object(staging_key)
    except Exception as e:
        log.warning("Failed to cleanup forensics staging object: %s", e)


class Worker:
    def __init__(self, concurrency: int):
        self.concurrency = concurrency
        self.sizes = pool_sizes(concurrency)
        self.pools = {name: ThreadPoolExecutor(max_workers=size, thread_name_prefix=f"{name}-job")
                      for name, size in self.sizes.items()}
        self.unacked = 0  # main thread only
        self.stopping = False
        self.conn: pika.BlockingConnection | None = None
        self.channel = None

    # --- lifecycle -----------------------------------------------------------------------

    def run(self) -> None:
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGINT, self.stop)
        failures = 0
        while not self.stopping:
            try:
                self._consume()
            except (AMQPError, OSError) as e:
                if self.stopping:
                    break
                failures += 1
                delay = backoff(failures)
                log.warning("RabbitMQ unavailable (%s); reconnecting", e or type(e).__name__,
                            extra={"retry_in_s": round(delay, 1)})
                self._sleep(delay)
            else:
                failures = 0
        for pool in self.pools.values():
            pool.shutdown(wait=False, cancel_futures=True)
        log.info("Worker stopped")

    def stop(self, *_):
        if self.stopping:
            return
        self.stopping = True
        log.info("Shutdown requested: finishing running jobs (up to %d s)", SHUTDOWN_GRACE_S)
        if self.conn is not None and self.conn.is_open:
            self.conn.add_callback_threadsafe(self._stop_consuming)

    def _stop_consuming(self):
        if self.channel is not None and self.channel.is_open:
            self.channel.stop_consuming()  # cancels the consumers; start_consuming returns

    def _sleep(self, seconds: float):
        end = time.monotonic() + seconds
        while not self.stopping and time.monotonic() < end:
            time.sleep(min(0.5, end - time.monotonic()))

    def _drain_unacked(self, deadline: float) -> None:
        while self.unacked and time.monotonic() < deadline:
            self.conn.process_data_events(time_limit=1)
        if self.unacked:
            log.warning("%d job(s) still running at shutdown; RabbitMQ will redeliver them", self.unacked)

    def _close_conn_safe(self) -> None:
        try:
            if self.conn and self.conn.is_open:
                self.conn.close()
        except AMQPError:
            pass

    def _consume(self):
        self.conn = queue.connect()
        self.unacked = 0
        try:
            ch = self.channel = self.conn.channel()
            queue.declare(ch)
            ch.confirm_delivery()  # retries and dead letters are confirmed stored before the ack
            # basic_qos without global_qos sets the limit for each consumer created after it
            # (RabbitMQ's per-consumer prefetch), so each queue gets its own pool's size
            for job in HANDLERS:
                ch.basic_qos(prefetch_count=self.sizes[pool_of(job)])
                ch.basic_consume(queue.queue_name(job), partial(self._on_message, job))
            log.info("Worker ready: %s, threads %s", ", ".join(queue.queue_name(j) for j in HANDLERS),
                     self.sizes)
            if self.stopping:  # a signal arrived while connecting
                return
            ch.start_consuming()
            self._drain_unacked(time.monotonic() + SHUTDOWN_GRACE_S)
        finally:
            self._close_conn_safe()

    # --- jobs ----------------------------------------------------------------------------

    def _on_message(self, job: str, ch: Any, *args) -> None:
        """Main thread: hand the job to the pool."""
        method, props, body = args
        self.unacked += 1
        msg = MessageContext(ch=ch, job=job, tag=method.delivery_tag, props=props, body=body)
        self.pools[pool_of(job)].submit(self._work, self.conn, ch, msg)

    def _execute_work(self, msg: MessageContext) -> tuple[dict, BaseException | None, Any, tuple[str, float] | None]:
        attempt = int((msg.props.headers or {}).get("attempt", 1))
        payload, is_async, job_id, owner_id = _extract_job_metadata(msg.props, msg.body)
        _record_forensics_processing(is_async, msg.job, job_id, owner_id)

        ctx = {"job": msg.job, "job_id": job_id, "attempt": attempt, "is_async": is_async, "owner_id": owner_id}
        started = time.monotonic()
        error, result = None, None
        try:
            result = execute(msg.job, payload if payload is not None else json.loads(msg.body))
        except Exception as e:  # noqa: BLE001
            error = e
        action = decide(msg.job, attempt, error)
        ctx["duration_ms"] = round((time.monotonic() - started) * 1000)
        return ctx, error, result, action

    def _dispatch_finish(self, conn: Any, msg: MessageContext, res: FinishResult, ctx: dict) -> None:
        try:
            conn.add_callback_threadsafe(partial(self._finish, msg, res))
        except AMQPError:
            log.warning("Connection lost before finish dispatch; RabbitMQ will redeliver", extra=ctx)

    def _handle_terminal_write_failure(
        self,
        conn: Any,
        msg: MessageContext,
        ctx: dict,
        outcome: tuple[BaseException | None, Any],
    ) -> None:
        log.error("Failed to record terminal status for %s after retries", ctx["job_id"])
        error, result = outcome
        job_key = ctx["job_id"] or str(msg.tag)
        with _terminal_write_lock:
            attempts = _terminal_write_attempts.get(job_key, 0) + 1
            _terminal_write_attempts[job_key] = attempts

        if attempts < MAX_ATTEMPTS:
            time.sleep(backoff(attempts))
            nack_res = FinishResult(reply=None, attempt=attempts, action=None, nack=True)
            self._dispatch_finish(conn, msg, nack_res, ctx)
            return

        # Recovery path at MAX_ATTEMPTS: persist terminal status and result independently of Redis
        recovery_persisted = _persist_forensics_terminal_recovery(
            ctx["job_id"], ctx["owner_id"], error, result
        )
        if not recovery_persisted:
            log.critical(
                "Could not persist terminal recovery for %s; retaining staged input and requeuing",
                ctx["job_id"],
            )
            time.sleep(backoff(attempts))
            nack_res = FinishResult(reply=None, attempt=attempts, action=None, nack=True)
            self._dispatch_finish(conn, msg, nack_res, ctx)
            return

        with _terminal_write_lock:
            _terminal_write_attempts.pop(job_key, None)
        err = RuntimeError("terminal job status could not be recorded in Redis; recovered to vault")
        dead_res = FinishResult(reply=reply_for(err), attempt=attempts, action=("dead", 0.0))
        self._dispatch_finish(conn, msg, dead_res, ctx)

    def _handle_async_forensics_completion(
        self,
        conn: Any,
        msg: MessageContext,
        ctx: dict,
        error: str | None,
        result: dict | None,
    ) -> bool:
        if not (ctx["is_async"] and msg.job == "forensics"):
            return True
        dur = ctx.get("duration_ms")
        elapsed_s = dur / 1000.0 if dur else None
        if not _record_forensics_terminal(ctx["job_id"], ctx["owner_id"], error, result, elapsed_s):
            self._handle_terminal_write_failure(conn, msg, ctx, (error, result))
            return False
        job_key = ctx["job_id"] or str(msg.tag)
        with _terminal_write_lock:
            _terminal_write_attempts.pop(job_key, None)
        return True

    def _work(self, conn: Any, ch: Any, *args) -> None:
        """Pool thread: run the job, then schedule the ack (and reply) on the main thread."""
        if len(args) == 1 and isinstance(args[0], MessageContext):
            msg = args[0]
        else:
            job, tag, props, body = args
            msg = MessageContext(ch=ch, job=job, tag=tag, props=props, body=body)

        ctx, error, result, action = self._execute_work(msg)
        if not self._handle_async_forensics_completion(conn, msg, ctx, error, result):
            return

        _log_job_outcome(ctx, error, action)
        finish_res = FinishResult(reply=reply_for(error, result), attempt=ctx["attempt"], action=action)
        self._dispatch_finish(conn, msg, finish_res, ctx)

    def _finish(self, msg: MessageContext, res: FinishResult) -> None:
        """Main thread: retry or dead-letter if needed, reply to a waiting caller, ack."""
        self.unacked -= 1
        if not msg.ch.is_open:
            return  # unacked messages of a closed channel are redelivered
        if res.nack:
            try:
                msg.ch.basic_nack(msg.tag, requeue=True)
            except AMQPError:
                pass
            return
        _publish_action(msg, res)
        _send_reply_if_needed(msg, res)
        msg.ch.basic_ack(msg.tag)
        _cleanup_forensics_staging(msg, res)


# --- startup ----------------------------------------------------------------------------------

def _check_database() -> str | None:
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        return None
    except Exception as e:  # noqa: BLE001
        return f"database unreachable: {e}"


def _check_minio() -> str | None:
    try:
        storage.ensure_buckets()
        return None
    except Exception as e:  # noqa: BLE001
        return f"MinIO at {settings.minio_endpoint} unusable: {e}"


def _check_c2pa_files() -> None:
    if settings.c2pa_private_key_base64 and settings.c2pa_cert_base64:
        return
    for path in (settings.c2pa_key_path, settings.c2pa_cert_path):
        if not path or not Path(path).is_file():
            log.warning("C2PA file %s missing: deliveries will carry no provenance manifest", path)


def _warmup_security_runtime() -> None:
    try:
        from app.security.trustmark_bch.bchecc import get_bch
        for t in (3, 4, 5, 8):
            get_bch(t, 137)
        from app.security.trustmark_onnx import get_deep_model
        get_deep_model()
    except Exception as e:
        log.warning("Security runtime warmup skipped: %s", e)


def _apply_migrations() -> None:
    """Bring the schema up to date before taking jobs, so a worker that starts before the
    API never writes to a column that doesn't exist yet (an upload would then fail for
    good). run_migrations holds a Postgres advisory lock, so the API and workers starting
    together apply each migration once; the others wait, then find nothing to do."""
    try:
        run_migrations()
    except Exception as e:  # noqa: BLE001 - any failure: refuse to start, Docker restarts us
        log.critical("Database migrations failed: %s", e)
        sys.exit(1)


def validate() -> None:
    """Fail fast with a clear message if the worker can't do its jobs."""
    problems = [p for p in (_check_database(), _check_minio()) if p is not None]
    _check_c2pa_files()
    if problems:
        for p in problems:
            log.critical(p)
        sys.exit(1)
    _apply_migrations()
    _warmup_security_runtime()


class JsonFormatter(logging.Formatter):
    FIELDS = ("job", "job_id", "attempt", "outcome", "duration_ms", "retry_in_s")

    def format(self, record: logging.LogRecord) -> str:
        out = {"ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"), "level": record.levelname,
               "logger": record.name, "msg": record.getMessage()}
        out.update({k: getattr(record, k) for k in self.FIELDS if hasattr(record, k)})
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str)


def main() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    logging.getLogger("pika").setLevel(logging.WARNING)
    from app.db import engine
    from app.telemetry import init_telemetry
    init_telemetry("cst-worker", engine=engine)
    validate()
    Worker(settings.worker_concurrency).run()


if __name__ == "__main__":
    main()
