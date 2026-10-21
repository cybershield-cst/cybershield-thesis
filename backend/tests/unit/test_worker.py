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
