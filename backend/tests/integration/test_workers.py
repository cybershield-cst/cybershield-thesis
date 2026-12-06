"""The worker's jobs and their rarer paths, which the API journeys in the other files
don't reach: queueing an upload, retries and repeated jobs, cached and non-image
deliveries, custody credit fallbacks, and forensics error handling."""
import io
from uuid import UUID

import pytest
from harness import Client, Photographer

# pyrefly: ignore [missing-import]
from images import encoded, jpeg, photo
from PIL import Image
from sqlalchemy import text

from app import queue
from app.config import settings
from app.jobs import delivery, forensics, ingest
from app.security import kdf, metadata


def set_profile(p: Photographer, **fields):
    p.http.put("/auth/profile", json={**p.http.get("/auth/profile").json(), **fields})


def status(p: Photographer, pid: str) -> str:
    return p.http.get(f"/transfers/{pid}").json()["status"]


# --- queueing an upload (POST /transfers/{id}/complete) ----------------------------------------

def test_complete_queues_the_ingest_job_once(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    pid, _ = ana.put_upload("a.jpg", jpeg())
    assert ana.http.post(f"/transfers/{pid}/complete").json()["status"] == "PROCESSING"
    # The cleanup counts a stuck job from here (maintenance.py)
    with engine.connect() as c:
        assert c.execute(text("SELECT queued_at IS NOT NULL FROM transfer_packages WHERE package_id = :p"),
                         {"p": pid}).scalar()
    assert minio.broker.published == [("ingest", {"package_id": pid})]
    assert status(ana, pid) == "READY"
    # Repeating it is harmless: nothing more is queued for a processed package
    assert ana.http.post(f"/transfers/{pid}/complete").json()["status"] == "READY"
    assert len(minio.broker.published) == 1


def test_complete_before_the_upload_arrives_is_a_409(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.http.post("/transfers", json={"file_name": "a.jpg", "file_size_bytes": 10}).json()["package_id"]
    assert ana.http.post(f"/transfers/{pid}/complete").status_code == 409
    assert status(ana, pid) == "PROCESSING" and not minio.broker.published


def test_complete_with_the_wrong_size_fails_the_upload_without_queueing(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.http.post("/transfers", json={"file_name": "a.jpg", "file_size_bytes": 999}).json()["package_id"]
    minio.put(settings.ingest_bucket, f"{ana.user_id}/{pid}", b"a much bigger file than declared" * 100)
    assert ana.http.post(f"/transfers/{pid}/complete").status_code == 422
    assert status(ana, pid) == "FAILED"
    assert not minio.keys(settings.ingest_bucket) and not minio.broker.published


def test_complete_when_the_queue_is_full_is_a_503(engine, minio, monkeypatch):
    ana = Photographer(engine, minio).signed_up()
    pid, _ = ana.put_upload("a.jpg", jpeg())

    def full(job, payload):
        raise queue.QueueFull("ingest queue is full")
    monkeypatch.setattr(queue, "publish", full)
    r = ana.http.post(f"/transfers/{pid}/complete")
    assert r.status_code == 503 and r.headers["retry-after"] == "30"
    assert status(ana, pid) == "PROCESSING"  # the browser can report it complete again


# --- ingest --------------------------------------------------------------------------------

def test_a_transient_error_leaves_the_package_for_a_retry(engine, minio, monkeypatch):
    ana = Photographer(engine, minio).signed_up()
    pid, key = ana.put_upload("a.jpg", jpeg())

    def down(key):
        raise ConnectionError("minio unreachable")
    real = ingest.read_ingest_object
    monkeypatch.setattr(ingest, "read_ingest_object", down)
    with pytest.raises(ConnectionError):  # reaches the worker, which retries the job
        ana.ingest(pid)
    assert status(ana, pid) == "PROCESSING"
    assert key in minio.keys(settings.ingest_bucket)  # kept for the retry

    monkeypatch.setattr(ingest, "read_ingest_object", real)
    assert ana.ingest(pid) == "READY"


def test_ingest_skips_a_package_another_run_holds(engine, minio, db):
    ana = Photographer(engine, minio).signed_up()
    pid, key = ana.put_upload("a.jpg", jpeg())
    db.execute(text("SELECT 1 FROM transfer_packages WHERE package_id = :p FOR UPDATE"), {"p": pid})
    assert ana.ingest(pid) == "SKIPPED"
    db.rollback()
    assert key in minio.keys(settings.ingest_bucket)  # the other run still needs it
    assert ana.ingest(pid) == "READY"


def test_a_repeated_ingest_removes_a_leftover_raw_upload(engine, minio):
    """A run that died after READY but before deleting the raw upload is finished by the next."""
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("a.jpg", jpeg())
    minio.put(settings.ingest_bucket, f"{ana.user_id}/{pid}", jpeg())
    assert ana.ingest(pid) == "SKIPPED"
    assert not minio.keys(settings.ingest_bucket)


def test_ingest_thumbnails_flatten_transparency(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    rgba = photo(mode="RGBA")
    rgba.putalpha(0)  # fully transparent
    pid = ana.upload("logo.png", encoded(rgba, "PNG"))
    thumb = Image.open(io.BytesIO(ana.http.get(f"/transfers/{pid}/preview").content))
    assert thumb.mode == "RGB"
    assert thumb.getpixel((5, 5)) == (255, 255, 255)  # flattened on white, not black


def test_ingest_survives_a_crashing_origin_check(engine, minio, monkeypatch, db):
    def crash(*a, **k):
        raise MemoryError("out of memory")
    monkeypatch.setattr(ingest.origin_check, "check", crash)
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("a.jpg", jpeg())
    assert status(ana, pid) == "READY"
    assert db.execute(text("SELECT origin_checked FROM transfer_packages")).scalar() is False
    assert not minio.keys(settings.ingest_bucket)


# --- delivery -----------------------------------------------------------------------------

def test_delivery_builds_once_then_reuses_the_cached_copy(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    a = ana.upload("a.jpg", jpeg())
    share = ana.share(package_id=a)
    job = {"share_id": share["share_id"], "token": share["link"].split("#")[1], "package_id": a}

    first = delivery.run(job)
    assert first["status"] == "READY" and first["watermarked"] and first["provenance"]
    cache_key = f"cache/{share['share_id']}/original/{a}"
    assert delivery.run(job) == {"status": "CACHED", "cache_key": cache_key}
    assert cache_key in minio.keys(settings.vault_bucket)


def test_delivery_unknown_share_or_file(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    share = ana.share(package_id=ana.upload("a.jpg", jpeg()))
    other = ana.upload("b.jpg", jpeg(seed=2))
    token = share["link"].split("#")[1]
    missing = UUID(int=0)
    assert delivery.process_delivery_item(missing, UUID(other), token)["status"] == "SHARE_NOT_FOUND"
    assert delivery.process_delivery_item(UUID(share["share_id"]), UUID(other), token)["status"] == "ITEM_NOT_FOUND"


def test_non_image_originals_are_delivered_unchanged(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    doc = b"%PDF-1.7 contract"
    client = Client(ana.share(package_id=ana.upload("contract.pdf", doc))["link"], outbox).open()
    r = client.download()
    assert r.status_code == 200 and r.content == doc
    assert r.headers["x-cst-watermarked"] == "0" and r.headers["x-cst-provenance"] == "none"


def test_a_broken_image_cannot_become_a_proof(engine, minio, outbox, db):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("broken.jpg", b"\xff\xd8\xff not really a jpeg")
    client = Client(ana.share(package_id=pid, mode="proof", max_downloads=1)["link"], outbox).open()
    assert client.download().status_code == 503  # the worker refuses rather than send the original
    assert client.items().json()["items"][0]["downloads_left"] == 1  # refunded
    assert db.execute(text("SELECT count(*) FROM watermark_log")).scalar() == 0


def reshare(ana, bob, outbox, name="licensed.jpg"):
    """Ana delivers a photo to Bob; Bob uploads that copy. Returns Bob's package id."""
    pid = ana.upload("bride.jpg", jpeg())
    copy = Client(ana.share(package_id=pid, recipient_email=bob.email)["link"], outbox, bob.email).open().download()
    return bob.upload(name, copy.content)


def test_credit_falls_back_to_the_file_when_the_owner_is_gone(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    set_profile(ana, creator_name="Ana Studio")
    bob = Photographer(engine, minio, email="bob@studio.com").signed_up()
    set_profile(bob, creator_name="Bob Prints")
    bobs = reshare(ana, bob, outbox)
    # Ana deletes her account: her delivery log is anonymised, so her profile is gone
    ana.http.post("/account/delete", json={"password": ana.password, "code": ana.code(),
                                           "confirm_erasure": True, "confirm_text": "DELETE"})

    leak = Client(bob.share(package_id=bobs, recipient_email="cy@mail.com")["link"], outbox, "cy@mail.com").open()
    xmp = Image.open(io.BytesIO(leak.download().content)).info["xmp"]
    assert metadata.read_xmp(Image.open(io.BytesIO(leak.download().content)))["fields"]["Creator"] == "Ana Studio"
    assert b"<rdf:li>Bob Prints</rdf:li>" in xmp  # Bob is only the distributor


def test_a_photo_coming_back_to_its_owner_uses_their_own_credit(engine, minio, outbox, db):
    """Ana -> Bob -> back to Ana: when Ana re-uploads Bob's copy, she is the chain's owner."""
    ana = Photographer(engine, minio).signed_up()
    set_profile(ana, creator_name="Ana Studio")
    bob = Photographer(engine, minio, email="bob@studio.com").signed_up()
    bobs = reshare(ana, bob, outbox)
    back = Client(bob.share(package_id=bobs, recipient_email=ana.email)["link"], outbox, ana.email).open()
    anas = ana.upload("back.jpg", back.download().content)
    assert db.execute(text("SELECT foreign_origin FROM transfer_packages WHERE package_id = :p"),
                      {"p": anas}).scalar() is True

    out = Client(ana.share(package_id=anas, recipient_email="dee@mail.com")["link"], outbox, "dee@mail.com").open()
    img = Image.open(io.BytesIO(out.download().content))
    assert metadata.read_xmp(img)["fields"]["Creator"] == "Ana Studio"
    assert b"dc:publisher" not in img.info["xmp"]  # no distributors: it's her own work


# --- forensics ----------------------------------------------------------------------------

def trace(p: Photographer, data: bytes):
    return p.http.post("/forensics/trace", files={"file": ("leak.jpg", data, "image/jpeg")}).json()


def test_forensics_skips_originals_it_cannot_decode(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    dek = kdf.new_dek()
    minio.put(settings.vault_bucket, "vault/x", kdf.encrypt(dek, b"not an image", kdf.package_aad("x")))
    minio.put(settings.vault_bucket, "staging/leak", jpeg())
    result = forensics.run({
        "staging_key": "staging/leak", "user_id": ana.user_id, "user_email": ana.email,
        "candidates": [{"package_id": "x", "storage_key": "vault/x", "dek_hex": dek.hex(), "sizes": []}],
    })
    assert result["found"] is False
    assert result["registration"] == {"attempted": True, "candidates_checked": 1, "matched": False}
    assert result["analysis"]["file_name"] == "unknown"


def test_forensics_reports_a_registration_crash(engine, minio, outbox, monkeypatch):
    ana = Photographer(engine, minio).signed_up()
    Client(ana.share(package_id=ana.upload("a.jpg", jpeg()))["link"], outbox).open().download()

    def crash(*a, **k):
        raise RuntimeError("opencv exploded")
    monkeypatch.setattr(forensics, "_register", crash)
    result = trace(ana, jpeg(seed=99))
    assert result["found"] is False
    assert result["registration"] == {"attempted": True, "matched": False, "error": True}


def test_forensics_stops_aligning_when_out_of_time(engine, minio, outbox, monkeypatch):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("scene.png", encoded(photo(1200, 900, seed=7), "PNG"))
    copy = Client(ana.share(package_id=pid)["link"], outbox).open().download().content
    cropped = encoded(Image.open(io.BytesIO(copy)).crop((200, 150, 1000, 750)), "JPEG", quality=90)
    monkeypatch.setattr(forensics, "REGISTRATION_BUDGET_S", 0)
    result = trace(ana, cropped)
    assert result["found"] is False
    assert result["registration"]["attempted"] and result["registration"]["candidates_checked"] == 0
