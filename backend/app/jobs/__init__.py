"""The background worker's jobs (app/worker.py runs them, app/queue.py queues them).

ingest     encrypt a finished upload into the vault, then the re-upload check
delivery   build a recipient's watermarked, C2PA-signed copy and cache it encrypted
forensics  read the mark of a leaked copy, aligning it against originals if needed

Every job is idempotent: a job can run again after a crash or a redelivery and
leave the same result.
"""
import urllib3.exceptions
from minio.error import S3Error, ServerError
from sqlalchemy.exc import InterfaceError, OperationalError

# MinIO error codes that mean "try again later", not "this request is wrong"
_TRANSIENT_CODES = {"InternalError", "ServiceUnavailable", "SlowDown", "RequestTimeout",
                 "XMinioServerNotInitialized", "XMinioStorageFull"}


def is_transient(e: BaseException) -> bool:
    """A failure worth retrying (a dependency was briefly unavailable), as opposed to one
    that would fail the same way again (a bad upload, a bug)."""
    if isinstance(e, (OperationalError, InterfaceError)):  # database unreachable / connection dropped
        return True
    if isinstance(e, (urllib3.exceptions.HTTPError, ConnectionError, TimeoutError)):  # MinIO unreachable
        return True
    if isinstance(e, ServerError):  # MinIO 5xx without an error body
        return True
    if isinstance(e, S3Error):  # the MinIO SDK's error class (named after the S3 protocol it speaks)
        return e.code in _TRANSIENT_CODES
    return False
