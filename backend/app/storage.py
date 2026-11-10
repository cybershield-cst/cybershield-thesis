"""Object storage: MinIO, through the MinIO Python SDK.

Two private buckets: `ingest` holds raw uploads only until the worker has encrypted
them, `vault` holds ciphertext (files, thumbnails, saved reports) and the encrypted
recipient-copy cache under cache/. Browsers only ever reach the ingest bucket, with a
presigned PUT; vault objects are decrypted and streamed by the API.
"""
import io
import logging
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

from minio import Minio
from minio.commonconfig import ENABLED, Filter
from minio.error import S3Error
from minio.lifecycleconfig import Expiration, LifecycleConfig, NoncurrentVersionExpiration, Rule

from app.config import settings

log = logging.getLogger("cst.storage")

# What MinIO answers for a missing object (GET says NoSuchKey; HEAD has no body to say it)
_MISSING = {"NoSuchKey", "NoSuchObject", "ResourceNotFound"}
_META = "x-amz-meta-"
CACHE_TTL_DAYS = 1
# Raw uploads are unencrypted. The ingest job deletes them when it finishes, and
# maintenance.run_cleanup deletes those of packages stuck in PROCESSING for over an hour.
# This expiry is the backstop for anything both miss (e.g. a failed delete call, which
# cleanup does not retry once the package is FAILED). Ingest retries stop within minutes
# (worker.MAX_ATTEMPTS); a job that finds its upload already expired fails the package.
# If versioning is ever turned on for the bucket, a delete or an expiry only adds a delete
# marker and keeps the plaintext as a noncurrent version, so those expire too.
INGEST_TTL_DAYS = 1


def _client(endpoint: str) -> Minio:
    url = urlparse(endpoint if "://" in endpoint else f"http://{endpoint}")
    return Minio(
        url.netloc,
        access_key=settings.minio_access_key.get_secret_value(),
        secret_key=settings.minio_secret_key.get_secret_value(),
        secure=url.scheme == "https",
        # Known region: presigning is then purely local, no round trip to the server
        region=settings.minio_region,
    )


client = _client(settings.minio_endpoint)
# Presigned URLs are opened by the browser, so they're signed for the address it can
# reach, which may differ from the API's own (see settings.minio_public_endpoint)
_public = _client(settings.minio_public_endpoint) if settings.minio_public_endpoint else client


def ensure_buckets() -> None:
    """Create both buckets if missing, and expire leftover raw uploads and cached
    recipient copies after a day.
    Idempotent; run by the API and the worker at startup (either may start first)."""
    for bucket in (settings.ingest_bucket, settings.vault_bucket):
        if client.bucket_exists(bucket_name=bucket):
            continue
        try:
            client.make_bucket(bucket_name=bucket, location=settings.minio_region)
            log.info("Created bucket %s", bucket)
        except S3Error as e:
            if e.code not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):  # the other one won the race
                raise
    client.set_bucket_lifecycle(
        bucket_name=settings.vault_bucket,
        config=LifecycleConfig([
            Rule(ENABLED, rule_filter=Filter(prefix="cache/"),
                 rule_id="expire-watermarked-cache",
                 expiration=Expiration(days=CACHE_TTL_DAYS)),
            Rule(ENABLED, rule_filter=Filter(prefix="forensics-staging/"),
                 rule_id="expire-forensics-staging",
                 expiration=Expiration(days=1)),
        ]),
    )
    client.set_bucket_lifecycle(
        bucket_name=settings.ingest_bucket,
        config=LifecycleConfig([
            Rule(ENABLED, rule_filter=Filter(prefix=""),
                 rule_id="expire-leftover-raw-uploads",
                 expiration=Expiration(days=INGEST_TTL_DAYS),
                 noncurrent_version_expiration=NoncurrentVersionExpiration(noncurrent_days=INGEST_TTL_DAYS)),
        ]),
    )


# --- primitives ------------------------------------------------------------------------

def _put(bucket: str, key: str, data: bytes, metadata: dict | None = None) -> None:
    client.put_object(bucket_name=bucket, object_name=key, data=io.BytesIO(data), length=len(data),
                      metadata=metadata)


def _get(bucket: str, key: str, length: int | None = None) -> tuple[bytes, dict]:
    """(bytes, user metadata). Whole object in memory; fine for the MVP's payload sizes."""
    resp = client.get_object(bucket_name=bucket, object_name=key)
    try:
        meta = {k.lower()[len(_META):]: v for k, v in resp.headers.items() if k.lower().startswith(_META)}
        data = resp.read(length) if length is not None else resp.read()
        return data, meta
    finally:
        resp.close()
        resp.release_conn()


def _get_if_exists(bucket: str, key: str) -> bytes | None:
    try:
        return _get(bucket, key)[0]
    except S3Error as e:
        if e.code in _MISSING:
            return None
        raise


def _size(bucket: str, key: str) -> int | None:
    try:
        return client.stat_object(bucket_name=bucket, object_name=key).size
    except S3Error as e:
        if e.code in _MISSING:
            return None
        raise


def _delete(bucket: str, key: str) -> None:
    # Succeeds even when the key is already gone
    client.remove_object(bucket_name=bucket, object_name=key)


# --- ingest bucket -----------------------------------------------------------------------

def ingest_key_for(sender_id, package_id) -> str:
    return f"{sender_id}/{package_id}"


def presigned_upload_url(key: str, expires: int = 900) -> str:
    """Plan 3.1 step 2: the sender streams the raw file straight to the ingest bucket.
    A presigned PUT can't bind the size, so the API checks it before queueing the
    ingest job, and the worker checks it again (transfers.complete_upload, jobs/ingest.py)."""
    return _public.presigned_put_object(bucket_name=settings.ingest_bucket, object_name=key,
                                        expires=timedelta(seconds=expires))


def presigned_vault_upload_url(key: str, expires: int = 900) -> str:
    """A presigned PUT URL for streaming uploads directly to the vault bucket (e.g. forensics-staging)."""
    return _public.presigned_put_object(bucket_name=settings.vault_bucket, object_name=key,
                                        expires=timedelta(seconds=expires))


def vault_object_size(key: str) -> int | None:
    return _size(settings.vault_bucket, key)


def ingest_object_size(key: str) -> int | None:
    return _size(settings.ingest_bucket, key)


def read_ingest_object(key: str) -> bytes:
    return _get(settings.ingest_bucket, key)[0]


def write_ingest_object(key: str, data: bytes) -> None:
    _put(settings.ingest_bucket, key, data)


def delete_ingest_object(key: str) -> None:
    _delete(settings.ingest_bucket, key)


# --- vault bucket ------------------------------------------------------------------------

def write_vault_object(key: str, data: bytes, metadata: dict | None = None) -> None:
    _put(settings.vault_bucket, key, data, metadata)


def delete_vault_object(key: str) -> None:
    _delete(settings.vault_bucket, key)


def read_vault_object(key: str, length: int | None = None) -> bytes:
    return _get(settings.vault_bucket, key, length)[0]


def read_vault_object_if_exists(key: str) -> bytes | None:
    return _get_if_exists(settings.vault_bucket, key)


def read_vault_object_with_meta(key: str) -> tuple[bytes, dict]:
    return _get(settings.vault_bucket, key)


def vault_object_exists(key: str) -> bool:
    return _size(settings.vault_bucket, key) is not None


def delete_objects(key_ingest: str, key_vault: str) -> None:
    _delete(settings.ingest_bucket, key_ingest)
    _delete(settings.vault_bucket, key_vault)
    _delete(settings.vault_bucket, f"{key_vault}.thumb")  # kdf.thumb_key_for
    _delete(settings.vault_bucket, f"{key_vault}.base")   # kdf.base_key_for


# --- recipient-copy cache (vault bucket, cache/) -----------------------------------------------

SHARE_MODES = ("original", "proof")


def cache_key_for(share_id, package_id, mode: str) -> str:
    """The share's mode is part of the key. Proofs are built in the background when a
    share is created, so one can finish after the share was released as originals; it
    then lands under the proof key and can never be served as the original."""
    return f"cache/{share_id}/{mode}/{package_id}"


def delete_cached_copies(pairs) -> None:
    """Remove cached recipient copies for (share_id, package_id) pairs, e.g. on file deletion."""
    for share_id, package_id in pairs:
        for mode in SHARE_MODES:
            try:
                _delete(settings.vault_bucket, cache_key_for(share_id, package_id, mode))
            except Exception as e:
                log.warning("Failed to delete cached copy %s/%s: %s", share_id, package_id, e)


def invalidate_share_cache(share_id) -> None:
    """Invalidate pre-rendered cache (e.g. when releasing originals or revoking)."""
    try:
        for obj in client.list_objects(bucket_name=settings.vault_bucket, prefix=f"cache/{share_id}/",
                                       recursive=True):
            _delete(settings.vault_bucket, obj.object_name)
    except Exception as e:
        log.warning("Failed to invalidate share cache for %s: %s", share_id, e)


def _is_stale_staging_object(obj, now: datetime, max_age_seconds: int) -> bool:
    if getattr(obj, "is_dir", False):
        return False
    last_mod = getattr(obj, "last_modified", None)
    if last_mod is None:
        return True
    if last_mod.tzinfo is None:
        last_mod = last_mod.replace(tzinfo=UTC)
    return (now - last_mod).total_seconds() > max_age_seconds


def cleanup_stale_forensics_staging(max_age_seconds: int = 600) -> int:
    """Removes orphaned forensics staging objects older than max_age_seconds."""
    count = 0
    now = datetime.now(UTC)
    try:
        for obj in client.list_objects(bucket_name=settings.vault_bucket, prefix="forensics-staging/",
                                       recursive=True):
            if _is_stale_staging_object(obj, now, max_age_seconds):
                _delete(settings.vault_bucket, obj.object_name)
                count += 1
    except Exception as e:
        log.warning("Forensics staging cleanup failed: %s", e)
    return count

