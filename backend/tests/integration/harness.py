"""Actors for the integration tests: a photographer with an account, and a client who
opens a share link. Each has their own HTTP client (and so their own cookies)."""
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse
from uuid import UUID

import pyotp
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import settings
from app.jobs import ingest
from app.main import app


def in_days(n: float) -> str:
    return (datetime.now(UTC) + timedelta(days=n)).isoformat()


class Photographer:
    def __init__(self, engine, minio, email="ana@studio.com", password="correct horse battery staple"):
        self.engine, self.minio = engine, minio
        self.email, self.password = email, password
        self.http = TestClient(app)
        self.secret = self.recovery_key = self.user_id = None
        self.recovery_codes: list[str] = []

    # --- account ---
    def register(self):
        r = self.http.post("/auth/register", json={"email": self.email, "password": self.password})
        assert r.status_code == 201, r.text
        body = r.json()
        self.secret = pyotp.parse_uri(body["otpauth_uri"]).secret
        self.recovery_codes, self.recovery_key = body["recovery_codes"], body["recovery_key"]
        return body

    def code(self) -> str:
        """A valid authenticator code. Each code works once (replay protection), so the
        last used step is reset first: tests sign in more often than every 30 seconds."""
        with self.engine.begin() as c:
            c.execute(text("UPDATE users SET totp_last_step = 0 WHERE email = :e"), {"e": self.email})
        return pyotp.TOTP(self.secret).now()

    def login(self, password=None, **factor):
        r = self.http.post("/auth/login", json={"email": self.email, "password": password or self.password})
        if r.status_code != 200:
            return r
        factor = factor or {"code": self.code()}
        r = self.http.post("/auth/mfa/verify", json={"mfa_token": r.json()["mfa_token"], **factor})
        if r.status_code == 200:
            self.user_id = self.http.get("/auth/me").json()["user_id"]
        return r

    def signed_up(self, verified=True):
        """Registered and signed in. `verified` marks the email address confirmed, as most
        tests share by email; test_email_verification.py covers the real link flow."""
        self.register()
        if verified:
            self.mark_email_verified()
        assert self.login().status_code == 200
        return self

    def mark_email_verified(self):
        with self.engine.begin() as c:
            c.execute(text("UPDATE users SET email_verified_at = now() WHERE email = :e"), {"e": self.email})

    # --- files ---
    def upload(self, name: str, data: bytes, folder_id=None, confirm=True) -> str:
        """Create the package, PUT the bytes to the presigned URL, then report the upload
        complete, as the browser does; the queued ingest job runs at once (FakeBroker)."""
        pid, _ = self.put_upload(name, data, folder_id=folder_id, confirm=confirm)
        r = self.http.post(f"/transfers/{pid}/complete")
        assert r.status_code == 202, r.text
        return pid

    def put_upload(self, name: str, data: bytes, folder_id=None, confirm=True) -> tuple[str, str]:
        """POST /transfers and PUT the bytes, without reporting the upload complete.
        Returns (package id, ingest key)."""
        r = self.http.post("/transfers", json={
            "file_name": name, "file_size_bytes": len(data), "folder_id": folder_id,
            "rights_confirmed": confirm, "accept_terms": confirm,
        })
        assert r.status_code == 201, r.text
        body = r.json()
        key = urlparse(body["upload_url"]).path.split("/", 2)[2]
        self.minio.put(settings.ingest_bucket, key, data)
        return body["package_id"], key

    def ingest(self, package_id: str) -> str:
        """Run the ingest job directly, as a repeated or redelivered job would."""
        return ingest.process_package(UUID(package_id))

    def folder(self, name: str, parent_id=None) -> str:
        r = self.http.post("/folders", json={"name": name, "parent_id": parent_id})
        assert r.status_code == 201, r.text
        return r.json()["folder_id"]

    def share(self, expect=201, **body) -> dict:
        body = {"recipient_email": "client@mail.com", "expires_at": in_days(7), **body}
        r = self.http.post("/shares", json=body)
        assert r.status_code == expect, r.text
        return r.json()


class Client:
    """A share recipient: no account, just the link and their email."""

    def __init__(self, link: str, outbox, email="client@mail.com"):
        self.token = link.split("#", 1)[1]
        self.outbox, self.email = outbox, email
        self.http = TestClient(app)
        self.download_token = None

    def claim(self):
        return self.http.post("/shares/claim", json={"token": self.token})

    def verify(self, code=None):
        r = self.http.post("/shares/claim/verify", json={"token": self.token, "code": code or self.outbox.last_code(self.email)})
        if r.status_code == 200:
            self.download_token = r.json()["download_token"]
        return r

    def open(self):
        assert self.claim().status_code == 200
        assert self.verify().status_code == 200
        return self

    def items(self):
        return self.http.post("/shares/items", json={"token": self.token, "download_token": self.download_token})

    def download(self, package_id=None):
        return self.http.post("/shares/download", json={
            "token": self.token, "download_token": self.download_token, "package_id": package_id})

    def preview(self, package_id=None):
        return self.http.post("/shares/preview", json={
            "token": self.token, "download_token": self.download_token, "package_id": package_id})
