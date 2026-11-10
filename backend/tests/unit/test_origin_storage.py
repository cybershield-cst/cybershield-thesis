from datetime import timedelta
from unittest.mock import MagicMock

import pytest
from fake_minio import FakeMinio, minio_error
from images import png
from minio.error import S3Error

from app import storage
from app.security import origin_check, watermark
from app.security.kdf import server_secret_a

MARK = bytes.fromhex("0123456789abcdef")


# --- re-upload (origin) check -------------------------------------------------------

class FakeDb:
    """Answers the three queries origin_check makes and records the updates."""
    def __init__(self, sender=None, sizes=()):
        self.sender, self.sizes, self.updates, self.committed = sender, list(sizes), [], False

    def execute(self, stmt, params=None):
        sql = str(stmt)
        result = MagicMock()
        if "DISTINCT width" in sql:
            result.all.return_value = self.sizes
        elif "SELECT sender_id" in sql:
            result.scalar.return_value = self.sender
        else:
            self.updates.append((sql, params))
        return result

    def commit(self):
        self.committed = True


def marked_upload():
    return watermark.embed(png(), MARK, server_secret_a())


def test_another_accounts_delivery_is_flagged_with_its_mark():
    db = FakeDb(sender="alice")
    assert origin_check.check(db, marked_upload(), "pkg", "bob") is True
    flags = [p for sql, p in db.updates if "foreign_origin = TRUE" in sql]
    assert flags == [{"m": MARK.hex(), "p": "pkg"}]
    assert any("origin_checked = TRUE" in sql for sql, _ in db.updates) and db.committed


def test_owner_reuploading_their_own_delivery_is_not_flagged():
    db = FakeDb(sender="alice")
    assert origin_check.check(db, marked_upload(), "pkg", "alice") is False
    assert not any("foreign_origin" in sql for sql, _ in db.updates)


def test_unknown_mark_and_unmarked_images_are_not_flagged():
    assert origin_check.check(FakeDb(sender=None), marked_upload(), "pkg", "bob") is False
    assert origin_check.check(FakeDb(sender="alice"), png(), "pkg", "bob") is False


def test_non_images_count_as_checked():
    db = FakeDb()
    assert origin_check.check(db, b"%PDF-1.7 not an image", "pkg", "bob") is False
    assert any("origin_checked = TRUE" in sql for sql, _ in db.updates)


# --- storage helpers (MinIO) -------------------------------------------------------------

@pytest.fixture
def minio(monkeypatch):
    fake = FakeMinio()
    monkeypatch.setattr(storage, "client", fake)
    monkeypatch.setattr(storage, "_public", fake)
    return fake


def test_key_layouts():
    assert storage.ingest_key_for("u", "p") == "u/p"
    # The share's mode is part of the key, so a late proof can't stand in for an original
    assert storage.cache_key_for("s", "p", "original") == "cache/s/original/p"
    assert storage.cache_key_for("s", "p", "proof") == "cache/s/proof/p"


def test_clients_follow_the_endpoint_scheme():
    plain = storage._client("minio:9000")
    tls = storage._client("https://files.example.com")
    assert (plain._base_url.host, plain._base_url.is_https) == ("minio:9000", False)
    assert (tls._base_url.host, tls._base_url.is_https) == ("files.example.com", True)


def test_presigned_upload_url_is_for_the_ingest_bucket(minio):
    assert storage.presigned_upload_url("u/p") == "http://minio.test/test-ingest/u/p?expires=900"


def test_presigning_needs_no_server():
    """The region is fixed, so signing an upload URL never contacts MinIO (whose public
    address the API may not be able to reach)."""
    url = storage._client("localhost:9000").presigned_put_object(
        bucket_name="test-ingest", object_name="u/p", expires=timedelta(seconds=60))
    assert url.startswith("http://localhost:9000/test-ingest/u/p?") and "X-Amz-Signature=" in url


def test_missing_objects_are_none_or_false(minio):
    assert storage.ingest_object_size("k") is None
    assert storage.read_vault_object_if_exists("k") is None
    assert storage.vault_object_exists("k") is False


def test_other_errors_are_raised(minio, monkeypatch):
    def denied(**_):
        raise minio_error("AccessDenied")
    monkeypatch.setattr(minio, "stat_object", denied)
    monkeypatch.setattr(minio, "get_object", denied)
    for call in (lambda: storage.ingest_object_size("k"), lambda: storage.read_vault_object_if_exists("k"),
                 lambda: storage.vault_object_exists("k")):
        with pytest.raises(S3Error):
            call()


def test_reads_and_writes_keep_user_metadata(minio):
    storage.write_ingest_object("u/p", b"raw bytes")
    assert storage.ingest_object_size("u/p") == 9
    assert storage.read_ingest_object("u/p") == b"raw bytes"
    storage.write_vault_object("cache/s/p", b"x", metadata={"watermarked": "1"})
    assert storage.read_vault_object_with_meta("cache/s/p") == (b"x", {"watermarked": "1"})
    assert storage.vault_object_exists("cache/s/p")


def test_delete_objects_removes_upload_file_and_thumbnail(minio):
    for bucket, key in (("test-ingest", "u/p"), ("test-vault", "vault/p"), ("test-vault", "vault/p.thumb"),
                        ("test-vault", "vault/other")):
        minio.put(bucket, key, b"x")
    storage.delete_objects("u/p", "vault/p")
    assert minio.keys("test-ingest") == set() and minio.keys("test-vault") == {"vault/other"}


def test_cache_cleanup_is_best_effort(minio, monkeypatch):
    def down(**_):
        raise RuntimeError("minio down")
    monkeypatch.setattr(minio, "remove_object", down)
    monkeypatch.setattr(minio, "list_objects", down)
    storage.delete_cached_copies([("s", "p")])  # logs, does not raise
    storage.invalidate_share_cache("s")


def test_invalidate_share_cache_deletes_only_that_share(minio):
    for key in ("cache/s/1", "cache/s/2", "cache/t/1", "vault/1"):
        minio.put("test-vault", key, b"x")
    storage.invalidate_share_cache("s")
    assert minio.keys("test-vault") == {"cache/t/1", "vault/1"}


def test_ensure_buckets_creates_both_and_expires_the_cache(minio):
    minio.buckets.add("test-ingest")
    storage.ensure_buckets()
    assert minio.buckets == {"test-ingest", "test-vault"}
    rule = minio.lifecycle["test-vault"].rules[0]
    assert rule.rule_filter.prefix == "cache/" and rule.expiration.days == 1


def test_ensure_buckets_expires_leftover_raw_uploads(minio):
    storage.ensure_buckets()
    (rule,) = minio.lifecycle["test-ingest"].rules
    # Whole bucket: every object in it is an unencrypted upload
    assert rule.rule_filter.prefix == "" and rule.expiration.days == storage.INGEST_TTL_DAYS == 1
    # With versioning on, deleted or expired uploads linger as noncurrent versions
    assert rule.noncurrent_version_expiration.noncurrent_days == storage.INGEST_TTL_DAYS


def test_ensure_buckets_tolerates_losing_the_creation_race(minio, monkeypatch):
    def raced(**_):
        raise minio_error("BucketAlreadyOwnedByYou")
    monkeypatch.setattr(minio, "make_bucket", raced)
    storage.ensure_buckets()  # the worker and the API may both create them at startup
