"""app/queue.py against a stand-in pika connection: what goes on the wire, and how
replies, full queues and timeouts come back to the API."""
import json
import time
from unittest.mock import MagicMock

import pytest
from pika.exceptions import AMQPConnectionError, NackError

from app import queue


@pytest.fixture
def conn(monkeypatch):
    c = MagicMock()
    c.__enter__.return_value = c
    monkeypatch.setattr(queue, "connect", lambda: c)
    return c


def published(conn):
    """(routing key, payload, properties) of the one publish."""
    args, kwargs = conn.channel.return_value.basic_publish.call_args
    return args[1], json.loads(args[2]), kwargs["properties"]


def test_every_queue_is_declared_durable_and_bounded():
    ch = MagicMock()
    queue.declare(ch)
    declared = {c.kwargs["queue"]: c.kwargs.get("arguments") for c in ch.queue_declare.call_args_list}
    assert declared["cst.ingest"] == {"x-max-length": 10_000, "x-overflow": "reject-publish"}
    assert declared["cst.forensics"]["x-max-length"] == 200
    assert declared["cst.ingest.retry"] == {"x-dead-letter-exchange": "", "x-dead-letter-routing-key": "cst.ingest"}
    assert "cst.dead" in declared
    assert all(c.kwargs["durable"] for c in ch.queue_declare.call_args_list)


def test_ingest_jobs_are_persistent(conn):
    queue.enqueue_ingest("pkg-1")
    key, payload, props = published(conn)
    assert (key, payload) == ("cst.ingest", {"package_id": "pkg-1"})
    assert props.delivery_mode == 2 and props.headers == {"attempt": 1} and props.message_id
    conn.channel.return_value.confirm_delivery.assert_called_once()


def test_originals_are_prepared_in_one_batch_and_kept_off_disk(conn):
    queue.prepare_copies("s", [("p1", b"\x01"), ("p2", b"\x02")])
    calls = conn.channel.return_value.basic_publish.call_args_list
    assert [(c.args[1], json.loads(c.args[2])) for c in calls] == [
        ("cst.prepare", {"share_id": "s", "package_id": "p1", "dek_hex": "01"}),
        ("cst.prepare", {"share_id": "s", "package_id": "p2", "dek_hex": "02"}),
    ]
    assert all(c.kwargs["properties"].delivery_mode == 1 for c in calls)  # DEKs: memory only
    queue.prepare_copies("s", [])  # nothing to queue: no connection
    assert len(conn.channel.return_value.basic_publish.call_args_list) == 2


def test_a_full_queue_is_queue_full(conn):
    conn.channel.return_value.basic_publish.side_effect = NackError([])
    with pytest.raises(queue.QueueFull):
        queue.enqueue_ingest("pkg-1")


def test_an_unreachable_broker_is_a_job_error(monkeypatch):
    def down():
        raise AMQPConnectionError("refused")
    monkeypatch.setattr(queue, "connect", down)
    with pytest.raises(queue.JobError, match="could not queue ingest"):
        queue.enqueue_ingest("pkg-1")


def reply_with(conn, envelope, correlation_id=None):
    """Make the broker answer the call with `envelope` (on the first wait)."""
    ch = conn.channel.return_value

    def answer(time_limit):
        on_reply = ch.basic_consume.call_args.args[1]
        props = ch.basic_publish.call_args.kwargs["properties"]
        on_reply(ch, None, MagicMock(correlation_id=correlation_id or props.correlation_id), json.dumps(envelope).encode())
    conn.process_data_events.side_effect = answer


def test_delivery_waits_for_the_workers_reply(conn):
    reply_with(conn, {"ok": True, "result": {"status": "READY"}})
    assert queue.run_delivery("s", "p", b"\x01\x02") == {"status": "READY"}
    key, payload, props = published(conn)
    assert (key, payload) == ("cst.delivery", {"share_id": "s", "package_id": "p", "dek_hex": "0102"})
    # Carries a file's DEK: never written to the broker's disk, gone after the timeout
    assert props.delivery_mode == 1 and props.expiration == "180000"
    assert props.reply_to == "amq.rabbitmq.reply-to" and props.correlation_id
    conn.channel.return_value.basic_consume.assert_called_once()
    assert conn.channel.return_value.basic_consume.call_args.kwargs["auto_ack"] is True


def test_a_failed_job_is_a_job_error(conn):
    reply_with(conn, {"ok": False, "error": "RuntimeError: out of memory"})
    with pytest.raises(queue.JobError, match="out of memory"):
        queue.run_forensics({"staging_key": "k"})


def test_replies_for_other_calls_are_ignored_until_the_timeout(conn, monkeypatch):
    reply_with(conn, {"ok": True, "result": 1}, correlation_id="someone-else")
    with pytest.raises(queue.JobError, match="timed out"):
        queue.call("delivery", {}, timeout=0.01)


def test_unwrap():
    assert queue.unwrap("x", {"ok": True, "result": [1]}) == [1]
    with pytest.raises(queue.JobError, match="no result"):
        queue.unwrap("x", {"ok": False})
    with pytest.raises(queue.JobError):
        queue.unwrap("x", "not an envelope")


class _FakeRedisForForensics:
    def __init__(self):
        self.fake_zset = {}
        self.fake_active_zset = {}
        self.fake_list = [5.0, 7.0]
        self.fake_kv = {}

    def _target(self, key):
        return self.fake_zset if key == queue.FORENSICS_PENDING_ZSET else self.fake_active_zset

    def set(self, key, value, ex=None):
        self.fake_kv[key] = value

    def get(self, key):
        return self.fake_kv.get(key)

    def zadd(self, key, mapping):
        self._target(key).update(mapping)

    def zrank(self, key, member):
        t = self._target(key)
        if member in t:
            sorted_keys = sorted(t.keys(), key=lambda k: t[k])
            return sorted_keys.index(member)
        return None

    def zcard(self, key):
        return len(self._target(key))

    def zscore(self, key, member):
        return self._target(key).get(member)

    def zrem(self, key, *members):
        t = self._target(key)
        for m in members:
            t.pop(m, None)

    def zremrangebyscore(self, key, min_score, max_score):
        t = self._target(key)
        max_val = float(max_score)
        for k in [k for k, v in t.items() if v <= max_val]:
            t.pop(k, None)

    def lrange(self, key, start, stop):
        return self.fake_list

    def lpush(self, key, *values):
        for v in values:
            self.fake_list.insert(0, float(v))

    def ltrim(self, key, start, stop):
        del self.fake_list[stop + 1:]

    def pipeline(self):
        outer = self
        class Pipe:
            def zrem(self, k, m):
                outer.zrem(k, m)
                return self

            def zadd(self, k, m):
                outer.zadd(k, m)
                return self

            def lpush(self, k, v):
                outer.lpush(k, v)
                return self

            def ltrim(self, k, a, b):
                outer.ltrim(k, a, b)
                return self

            def execute(self):
                return True

        return Pipe()


def test_forensics_queue_position_and_eta(monkeypatch):
    r = _FakeRedisForForensics()
    monkeypatch.setattr(queue, "_redis", r)
    now = time.time()
    r.fake_zset["job-1"] = now
    r.fake_zset["job-2"] = now + 1.0

    pos, eta = queue.get_forensics_eta_and_position("job-1")
    assert pos == 1 and eta == 6
    pos2, eta2 = queue.get_forensics_eta_and_position("job-2")
    assert pos2 == 2 and eta2 == 12


def test_forensics_lifecycle_tracking(monkeypatch):
    r = _FakeRedisForForensics()
    monkeypatch.setattr(queue, "_redis", r)
    r.fake_zset["job-1"] = time.time()

    queue.mark_forensics_processing("job-1", owner_id="user-1")
    assert "job-1" not in r.fake_zset and "job-1" in r.fake_active_zset

    pos_proc, eta_proc = queue.get_forensics_eta_and_position("job-1")
    assert pos_proc == 0 and eta_proc == 5

    queue.mark_forensics_finished("job-1", "COMPLETED", elapsed_s=4.5)
    assert "job-1" not in r.fake_active_zset
    assert r.fake_list[0] == 4.5


def test_enqueue_forensics_rollback_on_publish_failure(monkeypatch):
    r = _FakeRedisForForensics()
    monkeypatch.setattr(queue, "_redis", r)
    monkeypatch.setattr(queue, "publish", MagicMock(side_effect=RuntimeError("queue broker down")))

    with pytest.raises(RuntimeError, match="queue broker down"):
        queue.enqueue_forensics({"user_id": "u1", "job_id": "failed-job"})

    assert "failed-job" not in r.fake_zset



