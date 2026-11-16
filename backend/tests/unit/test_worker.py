"""app/worker.py: job dispatch, retry and dead-letter decisions, what the worker sends
back to RabbitMQ, and its log format."""
import json
import logging
from unittest.mock import MagicMock

import pytest
import urllib3.exceptions
from fake_minio import minio_error
from minio.error import ServerError
from sqlalchemy.exc import OperationalError

from app import queue, worker
from app.jobs import is_transient


@pytest.mark.parametrize("attempt, low, high", [(1, 0.5, 1), (2, 1, 2), (3, 2, 4), (7, 30, 60), (20, 30, 60)])
def test_backoff_is_exponential_jittered_and_capped(attempt, low, high):
    delays = [worker.backoff(attempt) for _ in range(200)]
    assert all(low <= d <= high for d in delays)
    assert len(set(delays)) > 1  # jittered


def test_transient_errors_are_told_apart_from_permanent_ones():
    assert is_transient(OperationalError("SELECT 1", {}, Exception("server closed the connection")))
    assert is_transient(urllib3.exceptions.MaxRetryError(None, "/", "connection refused"))
    assert is_transient(ConnectionError("reset"))
    assert is_transient(ServerError("bad gateway", 502))
    assert is_transient(minio_error("SlowDown"))
    assert not is_transient(minio_error("AccessDenied"))
    assert not is_transient(ValueError("size 3 != declared 5"))


def test_decide():
    transient = ConnectionError("minio down")
    assert worker.decide("ingest", 1, None) is None
    kind, delay = worker.decide("ingest", 1, transient)
    assert kind == "retry" and 0.5 <= delay <= 1
    assert worker.decide("ingest", worker.MAX_ATTEMPTS, transient) == ("dead", 0.0)
    assert worker.decide("ingest", 1, ValueError("bad payload")) == ("dead", 0.0)
    # Request/reply jobs: the error goes back to the waiting caller, never retried
    assert worker.decide("delivery", 1, transient) is None
    assert worker.decide("forensics", 1, transient) is None


def test_execute_dispatches_by_job(monkeypatch):
    monkeypatch.setitem(worker.HANDLERS, "ingest", lambda payload: {"got": payload})
    assert worker.execute("ingest", {"package_id": "p"}) == {"got": {"package_id": "p"}}
    with pytest.raises(ValueError, match="unknown job"):
        worker.execute("mystery", {})


def test_reply_for():
    assert worker.reply_for(None, {"a": 1}) == {"ok": True, "result": {"a": 1}}
    assert worker.reply_for(RuntimeError("boom")) == {"ok": False, "error": "RuntimeError: boom"}


# --- one message, end to end, against a stand-in channel ------------------------------------

@pytest.fixture
def ch():
    c = MagicMock()
    c.is_open = True
    return c


def run_one(monkeypatch, ch, job, body, handler, headers=None, reply_to=None):
    monkeypatch.setitem(worker.HANDLERS, job, handler)
    w = worker.Worker(concurrency=1)
    w.unacked = 1
    conn = MagicMock()
    conn.add_callback_threadsafe.side_effect = lambda cb: cb()  # run "on the main thread" at once
    props = MagicMock(headers=headers, message_id="m-1", correlation_id="c-1", reply_to=reply_to)
    w._work(conn, ch, job, 7, props, json.dumps(body).encode())
    assert w.unacked == 0
    ch.basic_ack.assert_called_once_with(7)
    return [(c.args[1], c.args[2], c.kwargs["properties"]) for c in ch.basic_publish.call_args_list]


def test_a_successful_job_is_acked(monkeypatch, ch):
    assert run_one(monkeypatch, ch, "ingest", {"package_id": "p"}, lambda p: {"status": "READY"}) == []


def test_a_request_reply_job_answers_its_caller(monkeypatch, ch):
    (key, body, props), = run_one(monkeypatch, ch, "delivery", {}, lambda p: {"status": "READY"},
                                  reply_to="amq.rabbitmq.reply-to.abc")
    assert key == "amq.rabbitmq.reply-to.abc" and props.correlation_id == "c-1"
    assert json.loads(body) == {"ok": True, "result": {"status": "READY"}}


def test_a_failing_request_reply_job_reports_the_error_and_is_not_retried(monkeypatch, ch):
    def boom(p):
        raise ConnectionError("db down")
    (key, body, _), = run_one(monkeypatch, ch, "forensics", {}, boom, reply_to="amq.rabbitmq.reply-to.abc")
    assert json.loads(body) == {"ok": False, "error": "ConnectionError: db down"}


def test_a_transient_failure_is_retried_later(monkeypatch, ch):
    def down(p):
        raise ConnectionError("minio down")
    (key, body, props), = run_one(monkeypatch, ch, "ingest", {"package_id": "p"}, down, headers={"attempt": 2})
    assert key == "cst.ingest.retry" and json.loads(body) == {"package_id": "p"}
    assert props.headers["attempt"] == 3 and props.message_id == "m-1"
    assert 1000 <= int(props.expiration) <= 2000  # backoff(2): 1-2 s
    assert props.delivery_mode == 2


def test_a_job_that_keeps_failing_is_dead_lettered(monkeypatch, ch):
    def down(p):
        raise ConnectionError("minio down")
    (key, _, props), = run_one(monkeypatch, ch, "ingest", {"package_id": "p"}, down,
                               headers={"attempt": worker.MAX_ATTEMPTS})
    assert key == queue.DEAD_LETTER and props.expiration is None
    assert props.headers["job"] == "ingest" and "minio down" in props.headers["error"]


def test_a_closed_channel_leaves_the_job_for_redelivery(monkeypatch, ch):
    ch.is_open = False
    monkeypatch.setitem(worker.HANDLERS, "ingest", lambda p: {})
    w = worker.Worker(concurrency=1)
    w.unacked = 1
    conn = MagicMock()
    conn.add_callback_threadsafe.side_effect = lambda cb: cb()
    w._work(conn, ch, "ingest", 7, MagicMock(headers=None, reply_to=None), b"{}")
    ch.basic_ack.assert_not_called()
    assert w.unacked == 0


def test_logs_are_json_with_job_context():
    record = logging.LogRecord("cst.worker", logging.INFO, __file__, 1, "Job done", None, None)
    record.job, record.job_id, record.attempt, record.outcome = "ingest", "m-1", 2, "done"
    out = json.loads(worker.JsonFormatter().format(record))
    assert out["msg"] == "Job done" and out["level"] == "INFO"
    assert (out["job"], out["job_id"], out["attempt"], out["outcome"]) == ("ingest", "m-1", 2, "done")


def test_forensics_terminal_write_failure_requeues_below_max_attempts(monkeypatch, ch):
    w = worker.Worker(concurrency=1)
    w.unacked = 1
    conn = MagicMock()
    conn.add_callback_threadsafe.side_effect = lambda cb: cb()
    monkeypatch.setattr(worker, "time", MagicMock(sleep=MagicMock(), monotonic=worker.time.monotonic))
    monkeypatch.setitem(worker.HANDLERS, "forensics", lambda p: {"matched": True})
    monkeypatch.setattr(worker, "_record_forensics_terminal", lambda *args: False)

    body = json.dumps({"job_id": "test-job-1", "user_id": "u-1", "staging_key": "stg-1"}).encode()
    props = MagicMock(headers={"attempt": 1}, reply_to=None, message_id="test-job-1", correlation_id=None)

    w._work(conn, ch, "forensics", 1, props, body)

    ch.basic_nack.assert_called_once_with(1, requeue=True)
    ch.basic_ack.assert_not_called()
    assert worker._terminal_write_attempts.get("test-job-1") == 1


def test_forensics_terminal_write_failure_at_max_attempts_recovers_to_vault(monkeypatch, ch):
    w = worker.Worker(concurrency=1)
    w.unacked = 1
    conn = MagicMock()
    conn.add_callback_threadsafe.side_effect = lambda cb: cb()
    monkeypatch.setattr(worker, "time", MagicMock(sleep=MagicMock(), monotonic=worker.time.monotonic))
    monkeypatch.setitem(worker.HANDLERS, "forensics", lambda p: {"matched": True})
    monkeypatch.setattr(worker, "_record_forensics_terminal", lambda *args: False)

    vault_writes = {}
    deleted_objects = []
    monkeypatch.setattr(worker.storage, "write_vault_object", lambda k, d, metadata=None: vault_writes.setdefault(k, d))
    monkeypatch.setattr(worker.storage, "delete_vault_object", lambda k: deleted_objects.append(k))

    worker._terminal_write_attempts["test-job-recovery"] = worker.MAX_ATTEMPTS - 1

    body = json.dumps({"job_id": "test-job-recovery", "user_id": "u-1", "staging_key": "stg-rec"}).encode()
    props = MagicMock(headers={"attempt": 1}, reply_to=None, message_id="test-job-recovery", correlation_id=None)

    w._work(conn, ch, "forensics", 2, props, body)

    # Recovery record written to vault
    assert "forensics-results/test-job-recovery.json" in vault_writes
    rec_data = json.loads(vault_writes["forensics-results/test-job-recovery.json"].decode("utf-8"))
    assert rec_data["status"] == "COMPLETED"
    assert rec_data["result"] == {"matched": True}
    assert rec_data["owner_id"] == "u-1"

    # Message dead-lettered and acked, staged object deleted
    ch.basic_publish.assert_called()
    target_queue = ch.basic_publish.call_args[0][1]
    assert target_queue == queue.DEAD_LETTER
    ch.basic_ack.assert_called_once_with(2)
    assert "stg-rec" in deleted_objects
    assert "test-job-recovery" not in worker._terminal_write_attempts

    # queue.get_job_status can retrieve it even when Redis returns stale PROCESSING
    monkeypatch.setattr(worker.storage, "read_vault_object_if_exists", lambda k: vault_writes.get(k))
    stale_blob = json.dumps({"status": "PROCESSING", "job_id": "test-job-recovery"}).encode("utf-8")
    monkeypatch.setattr(queue, "_redis", MagicMock(get=MagicMock(return_value=stale_blob)))
    info = queue.get_job_status("test-job-recovery")
    assert info is not None
    assert info["status"] == "COMPLETED"

    # Also works when Redis key is missing
    monkeypatch.setattr(queue, "_redis", MagicMock(get=MagicMock(return_value=None)))
    info_none = queue.get_job_status("test-job-recovery")
    assert info_none is not None
    assert info_none["status"] == "COMPLETED"


def test_forensics_dead_letter_never_carries_key_material(monkeypatch, ch):
    w = worker.Worker(concurrency=1)
    w.unacked = 1
    conn = MagicMock()
    conn.add_callback_threadsafe.side_effect = lambda cb: cb()
    monkeypatch.setattr(worker, "time", MagicMock(sleep=MagicMock(), monotonic=worker.time.monotonic))
    monkeypatch.setitem(worker.HANDLERS, "forensics", lambda p: {"matched": True})
    monkeypatch.setattr(worker, "_record_forensics_terminal", lambda *args: False)
    monkeypatch.setattr(worker.storage, "write_vault_object", lambda k, d, metadata=None: None)
    deleted = []
    monkeypatch.setattr(worker.storage, "delete_vault_object", lambda k: deleted.append(k))
    worker._terminal_write_attempts["job-dek"] = worker.MAX_ATTEMPTS - 1

    secret = "ab" * 32
    body = json.dumps({
        "job_id": "job-dek", "user_id": "u-1", "user_email": "owner@example.com",
        "staging_key": "stg-dek", "candidates": [{"package_id": "p1", "dek_hex": secret}],
    }).encode()
    props = MagicMock(headers={"attempt": 1}, reply_to=None, message_id="job-dek", correlation_id=None)
    w._work(conn, ch, "forensics", 3, props, body)

    (_, key, sent), = [c.args for c in ch.basic_publish.call_args_list]
    assert key == queue.DEAD_LETTER
    record = json.loads(sent)
    assert set(record) == {"job_id", "user_id", "kind", "error", "redacted"}
    assert record["job_id"] == "job-dek" and record["kind"] == "forensics"
    for leaked in (secret, "dek_hex", "candidates", "owner@example.com", "stg-dek"):
        assert leaked not in sent.decode()
    ch.basic_ack.assert_called_once_with(3)
    assert deleted == ["stg-dek"]


def test_a_non_retryable_job_is_never_republished_for_retry(ch):
    props = MagicMock(headers={"attempt": 1}, message_id="m-1")
    msg = worker.MessageContext(ch=ch, job="prepare", tag=1, props=props,
                                body=json.dumps({"dek": "ab" * 32}).encode())
    worker._publish_action(msg, worker.FinishResult(reply=None, attempt=1, action=("retry", 1.0)))
    ch.basic_publish.assert_not_called()


# --- bulk and interactive pools ------------------------------------------------------------

def test_pool_sizes_leave_room_for_interactive_jobs():
    assert worker.pool_sizes(2) == {"bulk": 1, "interactive": 1}  # production: same 2 jobs at most as before
    assert worker.pool_sizes(4) == {"bulk": 3, "interactive": 1}
    assert worker.pool_sizes(1) == {"bulk": 1, "interactive": 1}


def test_jobs_run_on_their_own_pool(monkeypatch):
    w = worker.Worker(concurrency=4)
    w.pools = {"bulk": MagicMock(), "interactive": MagicMock()}
    method = MagicMock(delivery_tag=1)
    for job in ("ingest", "prepare", "delivery", "forensics"):
        w._on_message(job, MagicMock(), method, MagicMock(), b"{}")
    bulk = [c.args[3].job for c in w.pools["bulk"].submit.call_args_list]  # submit(_work, conn, ch, msg)
    interactive = [c.args[3].job for c in w.pools["interactive"].submit.call_args_list]
    # An upload burst can't queue in front of a download or a trace
    assert bulk == ["ingest", "prepare"] and interactive == ["delivery", "forensics"]


def test_each_queue_prefetches_its_own_pools_size(monkeypatch):
    ch = MagicMock()
    conn = MagicMock(channel=MagicMock(return_value=ch))
    monkeypatch.setattr(queue, "connect", lambda: conn)
    monkeypatch.setattr(queue, "declare", lambda channel: None)
    calls = []
    ch.basic_qos.side_effect = lambda prefetch_count: calls.append(("qos", prefetch_count))
    ch.basic_consume.side_effect = lambda name, cb: calls.append(("consume", name))
    w = worker.Worker(concurrency=4)
    w._consume()
    # basic_qos (per consumer) is set right before each consumer it applies to
    assert calls == [("qos", 3), ("consume", "cst.ingest"), ("qos", 1), ("consume", "cst.delivery"),
                     ("qos", 3), ("consume", "cst.prepare"), ("qos", 1), ("consume", "cst.forensics")]


# --- startup --------------------------------------------------------------------------------

def _healthy_startup(monkeypatch):
    monkeypatch.setattr(worker, "_check_database", lambda: None)
    monkeypatch.setattr(worker, "_check_minio", lambda: None)
    monkeypatch.setattr(worker, "_check_c2pa_files", lambda: None)
    monkeypatch.setattr(worker, "_warmup_security_runtime", lambda: None)


def test_worker_applies_migrations_before_taking_jobs(monkeypatch):
    _healthy_startup(monkeypatch)
    calls = []
    monkeypatch.setattr(worker, "run_migrations", lambda: calls.append("migrate"))
    worker.validate()
    assert calls == ["migrate"]


def test_worker_refuses_to_start_when_migrations_fail(monkeypatch):
    _healthy_startup(monkeypatch)

    def broken():
        raise RuntimeError("db gone")
    monkeypatch.setattr(worker, "run_migrations", broken)
    with pytest.raises(SystemExit):
        worker.validate()


def test_worker_does_not_migrate_an_unreachable_database(monkeypatch):
    _healthy_startup(monkeypatch)
    monkeypatch.setattr(worker, "_check_database", lambda: "database down")
    calls = []
    monkeypatch.setattr(worker, "run_migrations", lambda: calls.append("migrate"))
    with pytest.raises(SystemExit):
        worker.validate()
    assert calls == []
