"""In-memory stand-in for the MinIO client (minio.Minio): the calls app/storage.py makes,
with MinIO's own answers (S3Error codes, x-amz-meta- user metadata)."""
from types import SimpleNamespace

from minio.error import S3Error


def minio_error(code: str) -> S3Error:
    return S3Error(None, code, f"{code} (fake)", "resource", "request-id", "host-id")


class _Response:
    def __init__(self, data: bytes, headers: dict):
        self._data, self.headers = data, headers

    def read(self, amt: int | None = None) -> bytes:
        if amt is None:
            return self._data
        return self._data[:amt]

    def close(self):
        pass

    def release_conn(self):
        pass


class FakeMinio:
    def __init__(self):
        self.objects: dict[tuple[str, str], tuple[bytes, dict]] = {}
        self.buckets: set[str] = set()
        self.lifecycle: dict[str, object] = {}

    def _object(self, bucket, key):
        if (bucket, key) not in self.objects:
            raise minio_error("NoSuchKey")
        return self.objects[(bucket, key)]

    def put_object(self, bucket_name, object_name, data, length, metadata=None, **_):
        body = data.read()
        assert len(body) == length
        # MinIO stores user metadata as x-amz-meta-* headers
        self.objects[(bucket_name, object_name)] = (body, {f"x-amz-meta-{k}": v for k, v in (metadata or {}).items()})

    def get_object(self, bucket_name, object_name, **_):
        data, headers = self._object(bucket_name, object_name)
        return _Response(data, {"Content-Length": str(len(data)), **headers})

    def stat_object(self, bucket_name, object_name, **_):
        return SimpleNamespace(size=len(self._object(bucket_name, object_name)[0]))

    def remove_object(self, bucket_name, object_name, **_):
        self.objects.pop((bucket_name, object_name), None)

    def list_objects(self, bucket_name, prefix=None, recursive=False, **_):
        return [SimpleNamespace(object_name=k) for b, k in list(self.objects)
                if b == bucket_name and k.startswith(prefix or "")]

    def presigned_put_object(self, bucket_name, object_name, expires):
        return f"http://minio.test/{bucket_name}/{object_name}?expires={int(expires.total_seconds())}"

    def bucket_exists(self, bucket_name):
        return bucket_name in self.buckets

    def make_bucket(self, bucket_name, location=None, **_):
        self.buckets.add(bucket_name)

    def set_bucket_lifecycle(self, bucket_name, config):
        self.lifecycle[bucket_name] = config

    # --- helpers for tests ---
    def put(self, bucket: str, key: str, data: bytes) -> None:
        self.objects[(bucket, key)] = (bytes(data), {})

    def keys(self, bucket) -> set[str]:
        return {k for b, k in self.objects if b == bucket}

    def data(self, bucket, key) -> bytes:
        return self.objects[(bucket, key)][0]
