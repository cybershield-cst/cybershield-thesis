"""The background worker: one process that runs every heavy job, fed by RabbitMQ.

    python -m app.worker

Consumes cst.ingest, cst.delivery, cst.prepare and cst.forensics (app/queue.py) and
runs the jobs in app/jobs/. Image decoding, watermarking and OpenCV alignment all happen here,
never in the API process, which holds every signed-in user's unlocked key.

How it stays well-behaved:
* Bounded concurrency: a pool of `worker_concurrency` threads, and RabbitMQ never
  hands this process more unacknowledged jobs than that (prefetch = pool size).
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
import time
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

import pika
from pika.exceptions import AMQPError
from sqlalchemy import text

from app import queue, storage
from app.config import settings
from app.db import SessionLocal
from app.jobs import delivery, forensics, ingest, is_transient

log = logging.getLogger("cst.worker")

# "prepare" is the same job as "delivery", queued in the background instead of awaited
HANDLERS = {"ingest": ingest.run, "delivery": delivery.run, "prepare": delivery.run, "forensics": forensics.run}

MAX_ATTEMPTS = 5
BACKOFF_BASE_S = 1.0
BACKOFF_MAX_S = 60.0
SHUTDOWN_GRACE_S = 120  # in-flight jobs still running after this are redelivered later


def backoff(attempt: int) -> float:
    """Delay before retry `attempt` (1-based): 1 s, 2 s, 4 s ... capped at 60 s, with
    jitter (half fixed, half random), so jobs that failed together during an outage
    don't all retry at the same instant."""
    delay = min(BACKOFF_MAX_S, BACKOFF_BASE_S * 2 ** (attempt - 1))
    return delay / 2 + random.uniform(0, delay / 2)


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


class Worker:
    def __init__(self, concurrency: int):
        self.concurrency = concurrency
        self.pool = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="job")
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
        self.pool.shutdown(wait=False, cancel_futures=True)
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

    def _consume(self):
        self.conn = queue.connect()
        self.unacked = 0
        try:
            ch = self.channel = self.conn.channel()
            queue.declare(ch)
            ch.confirm_delivery()  # retries and dead letters are confirmed stored before the ack
            # At most `concurrency` unacked jobs on this channel
            ch.basic_qos(prefetch_count=self.concurrency)
            for job in HANDLERS:
                ch.basic_consume(queue.queue_name(job), partial(self._on_message, job))
            log.info("Worker ready: %s, concurrency %d", ", ".join(queue.queue_name(j) for j in HANDLERS),
                     self.concurrency)
            if self.stopping:  # a signal arrived while connecting
                return
            ch.start_consuming()

            # Shutting down: no new jobs arrive; let running ones finish and ack
            deadline = time.monotonic() + SHUTDOWN_GRACE_S
            while self.unacked and time.monotonic() < deadline:
                self.conn.process_data_events(time_limit=1)
            if self.unacked:
                log.warning("%d job(s) still running at shutdown; RabbitMQ will redeliver them", self.unacked)
        finally:
            try:
                if self.conn.is_open:
                    self.conn.close()
            except AMQPError:
                pass

    # --- jobs ----------------------------------------------------------------------------

    def _on_message(self, job, ch, method, props, body):
        """Main thread: hand the job to the pool."""
        self.unacked += 1
        self.pool.submit(self._work, self.conn, ch, job, method.delivery_tag, props, body)

    def _work(self, conn, ch, job, tag, props, body):
        """Pool thread: run the job, then schedule the ack (and reply) on the main thread."""
        attempt = int((props.headers or {}).get("attempt", 1))
        payload_data = None
        try:
            payload_data = json.loads(body)
        except Exception:
            pass

        # Track forensics status only for asynchronous payloads that explicitly contain job_id,
        # not synchronous jobs using correlation_id.
        is_async = bool(isinstance(payload_data, dict) and payload_data.get("job_id"))
        job_id = payload_data.get("job_id") if is_async else (props.message_id or props.correlation_id)
        owner_id = str(payload_data.get("user_id")) if isinstance(payload_data, dict) and payload_data.get("user_id") else None

        if is_async and job == "forensics":
            try:
                queue.set_job_status(job_id, "PROCESSING", owner_id=owner_id)
            except Exception:
                log.warning("Failed to record PROCESSING status for %s", job_id, exc_info=True)

        ctx = {"job": job, "job_id": job_id, "attempt": attempt}
        started = time.monotonic()
        error, result = None, None
        try:
            result = execute(job, payload_data if payload_data is not None else json.loads(body))
        except Exception as e:  # noqa: BLE001  (any failure is reported, retried or dead-lettered)
            error = e
        action = decide(job, attempt, error)
        ctx["duration_ms"] = round((time.monotonic() - started) * 1000)

        if is_async and job == "forensics":
            status_name = "COMPLETED" if error is None else "FAILED"
            status_res = result if error is None else None
            status_err = str(error) if error is not None else None
            written = False
            for retry_i in range(3):
                try:
                    queue.set_job_status(job_id, status_name, result=status_res, error=status_err, owner_id=owner_id)
                    written = True
                    break
                except Exception:
                    time.sleep(0.5 * (retry_i + 1))
            if not written:
                log.error("Failed to record terminal status for %s after retries; preserving staged object and releasing delivery", job_id)
                try:
                    conn.add_callback_threadsafe(
                        partial(self._finish, ch, job, tag, props, body, None, attempt, None, nack=True))
                except AMQPError:
                    log.warning("Connection lost before nack; RabbitMQ will redeliver the job", extra=ctx)
                return

        if error is None:
            log.info("Job done", extra={**ctx, "outcome": "done"})
        elif action and action[0] == "retry":
            log.warning("Job failed (%s), will retry", error, extra={**ctx, "outcome": "retry",
                                                                    "retry_in_s": round(action[1], 1)})
        else:
            outcome = "dead-lettered" if action else "failed"
            log.error("Job failed", exc_info=error, extra={**ctx, "outcome": outcome})

        try:
            conn.add_callback_threadsafe(
                partial(self._finish, ch, job, tag, props, body, reply_for(error, result), attempt, action))
        except AMQPError:
            log.warning("Connection lost before the ack; RabbitMQ will redeliver the job", extra=ctx)

    def _finish(self, ch, job, tag, props, body, reply, attempt, action, nack: bool = False):
        """Main thread: retry or dead-letter if needed, reply to a waiting caller, ack."""
        self.unacked -= 1
        if not ch.is_open:
            return  # unacked messages of a closed channel are redelivered
        if nack:
            try:
                ch.basic_nack(tag, requeue=True)
            except AMQPError:
                pass
            return
        if action is not None:
            kind, delay = action
            headers = {**(props.headers or {}), "attempt": attempt + 1 if kind == "retry" else attempt}
            if kind == "dead":
                headers.update({"job": job, "error": reply["error"][:1000]})
            ch.basic_publish(
                "", queue.retry_queue_name(job) if kind == "retry" else queue.DEAD_LETTER, body,
                properties=pika.BasicProperties(
                    content_type="application/json", delivery_mode=pika.DeliveryMode.Persistent,
                    message_id=props.message_id, headers=headers,
                    expiration=str(int(delay * 1000)) if kind == "retry" else None),
            )
        if props.reply_to:
            try:
                ch.basic_publish("", props.reply_to, queue.dumps(reply),
                                 properties=pika.BasicProperties(content_type="application/json",
                                                                 correlation_id=props.correlation_id))
            except AMQPError:
                log.warning("Could not reply (the caller may have given up)", extra={"job": job})
        ch.basic_ack(tag)
        if job == "forensics" and (action is None or action[0] == "dead"):
            try:
                payload = json.loads(body)
                staging_key = payload.get("staging_key")
                if staging_key:
                    storage.delete_vault_object(staging_key)
            except Exception:
                pass


# --- startup ----------------------------------------------------------------------------------

def validate() -> None:
    """Fail fast with a clear message if the worker can't do its jobs."""
    problems = []
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
    except Exception as e:  # noqa: BLE001
        problems.append(f"database unreachable: {e}")
    try:
        storage.ensure_buckets()
    except Exception as e:  # noqa: BLE001
        problems.append(f"MinIO at {settings.minio_endpoint} unusable: {e}")
    has_b64 = bool(settings.c2pa_private_key_base64 and settings.c2pa_cert_base64)
    if not has_b64:
        for path in (settings.c2pa_key_path, settings.c2pa_cert_path):
            if not path or not Path(path).is_file():
                log.warning("C2PA file %s missing: deliveries will carry no provenance manifest", path)
    if problems:
        for p in problems:
            log.critical(p)
        sys.exit(1)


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
