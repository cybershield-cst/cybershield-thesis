"""Integration test harness: the real API, the real worker jobs and a real Postgres
with the project's migrations. Only MinIO, RabbitMQ and email are replaced, by
in-memory fakes.

Postgres: by default a throwaway `postgres:18.6` container is started with
Testcontainers and removed afterwards (needs Docker). Set TEST_DATABASE_URL to use an
existing, empty database instead. Without either, these tests are skipped.
"""
import json
import logging
import os
import re
from pathlib import Path

import psycopg
import pytest

# pyrefly: ignore[missing-import]
from fake_minio import FakeMinio
from sqlalchemy import create_engine, text

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
MIGRATIONS = REPO / "database" / "migrations"
PG_IMAGE = "postgres:18.6"


# --- Postgres -----------------------------------------------------------------------

def _migrate(url: str) -> None:
    with psycopg.connect(url, autocommit=True) as c:
        for f in sorted(MIGRATIONS.glob("*.sql")):
            c.execute(f.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def pg_url():
    url = os.environ.get("TEST_DATABASE_URL")
    if url:
        url = url.replace("postgresql+psycopg://", "postgresql://")
        _migrate(url)
        yield url
        return

    # Testcontainers starts Postgres on a free port, waits until it accepts connections,
    # and removes it afterwards (its Ryuk sidecar also cleans up if the run is killed)
    try:
        try:
            from testcontainers.community.postgres import PostgresContainer
        except ImportError:
            from testcontainers.postgres import PostgresContainer
        container = PostgresContainer(PG_IMAGE, username="cst", password="cst", dbname="cst", driver=None)
        container.start()
    except Exception as e:  # noqa: BLE001  (no Docker daemon surfaces as several different errors)
        pytest.skip(f"Integration tests need Docker (or TEST_DATABASE_URL): {e}")
    try:
        url = container.get_connection_url()
        _migrate(url)
        yield url
    finally:
        container.stop()


@pytest.fixture(scope="session")
def redis_url():
    url = os.environ.get("TEST_REDIS_URL")
    if url:
        yield url
        return

    try:
        try:
            from testcontainers.community.redis import RedisContainer
        except ImportError:
            from testcontainers.redis import RedisContainer
        container = RedisContainer("redis:7-alpine")
        container.start()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"Integration tests need Docker (or TEST_REDIS_URL): {e}")
    try:
        host = container.get_container_host_ip()
        port = container.get_exposed_port(container.port)
        url = f"redis://{host}:{port}/0"
        yield url
    finally:
        container.stop()


@pytest.fixture(scope="session", autouse=True)
def wire_redis(redis_url):
    import redis

    from app.security import keystore
    r = redis.from_url(redis_url)
    keystore._redis = r
    yield r
    keystore._redis = None


@pytest.fixture(scope="session")
def engine(pg_url):
    import app.db
    eng = create_engine(pg_url.replace("postgresql://", "postgresql+psycopg://"), pool_pre_ping=True)
    app.db.engine = eng
    app.db.SessionLocal.configure(bind=eng)
    yield eng
    eng.dispose()


# --- fake MinIO and RabbitMQ -------------------------------------------------------------

class FakeBroker:
    """Stands in for RabbitMQ: runs each job in-process, at once, through the worker's
    own dispatch, with payloads and replies JSON round-tripped as on the wire."""

    def __init__(self):
        self.published: list[tuple[str, dict]] = []
        self.calls: list[tuple[str, dict]] = []
        self.fail_next: str | None = None  # the next request/reply job fails with this

    @staticmethod
    def _wire(obj):
        from app import queue
        return json.loads(queue.dumps(obj))

    def publish(self, job: str, *payloads: dict, persistent: bool = True) -> None:
        from app import worker
        for payload in payloads:
            self.published.append((job, payload))
            if job != "prepare":
                try:
                    worker.execute(job, self._wire(payload))
                except Exception:  # noqa: BLE001  (the real worker logs and retries or dead-letters; the API never sees it)
                    logging.getLogger("tests.broker").exception("%s job failed", job)

    def call(self, job: str, payload: dict, timeout: float):
        from app import queue, worker
        self.calls.append((job, payload))
        if self.fail_next:
            msg, self.fail_next = self.fail_next, None
            reply = worker.reply_for(RuntimeError(msg))
        else:
            try:
                reply = worker.reply_for(None, worker.execute(job, self._wire(payload)))
            except Exception as e:  # noqa: BLE001  (the worker replies with any error like this)
                reply = worker.reply_for(e)
        return queue.unwrap(job, self._wire(reply))


@pytest.fixture
def minio(engine, monkeypatch):
    """Object storage (fake MinIO), with the job queue (fake broker) at minio.broker."""
    from app import queue, storage

    fake = FakeMinio()
    monkeypatch.setattr(storage, "client", fake)
    monkeypatch.setattr(storage, "_public", fake)

    fake.broker = FakeBroker()
    monkeypatch.setattr(queue, "publish", fake.broker.publish)
    monkeypatch.setattr(queue, "call", fake.broker.call)
    return fake


# --- email ------------------------------------------------------------------------------

class Outbox(list):
    def last_code(self, to: str) -> str:
        for msg in reversed(self):
            m = re.search(r"Your CyberShield code: (\d{6})", msg["subject"])
            if m and msg["to"] == to:
                return m.group(1)
        raise AssertionError(f"no code emailed to {to}")


@pytest.fixture
def outbox(monkeypatch):
    from app.modules.sharing import router as sharing
    box = Outbox()

    def send(to, subject, text_body, html_body, dev_log):
        box.append({"to": to, "subject": subject, "text": text_body, "html": html_body})
        return True
    monkeypatch.setattr(sharing, "_send_email", send)
    return box


# --- clean state between tests ---------------------------------------------------------------

@pytest.fixture(autouse=True)
def clean(engine):
    from app.modules.forensics import router as forensics
    from app.security import keystore
    yield
    with engine.begin() as c:
        tables = [r[0] for r in c.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'"))]
        if tables:
            c.execute(text(f"TRUNCATE {', '.join(tables)} CASCADE"))
    keystore.reset()
    forensics._recent.clear()


@pytest.fixture
def db(engine):
    """Direct SQL access for arranging and checking state."""
    with engine.connect() as c:
        yield c
