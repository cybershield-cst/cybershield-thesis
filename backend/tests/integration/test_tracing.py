import io
from datetime import timedelta

from harness import Client, Photographer

# pyrefly: ignore[missing-import]
from images import encoded, jpeg, photo, png
from PIL import Image
from sqlalchemy import text

from app import maintenance
from app.security import keystore


def trace(p: Photographer, data: bytes, name="found-online.jpg"):
    return p.http.post("/forensics/trace", files={"file": (name, data, "image/jpeg")})


def deliver(ana, outbox, data: bytes, recipient="client@mail.com", name="bride.jpg", **share):
    pid = ana.upload(name, data)
    client = Client(ana.share(package_id=pid, recipient_email=recipient, **share)["link"], outbox, recipient).open()
    return pid, client.download().content


def test_a_leaked_copy_names_its_recipient(engine, minio, outbox, db):
    ana = Photographer(engine, minio).signed_up()
    _, copy = deliver(ana, outbox, jpeg())
    # Someone re-saved it for the web
    leak = encoded(Image.open(io.BytesIO(copy)), "JPEG", quality=80)
    r = trace(ana, leak)
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["found"] and result["recipient_email"] == "client@mail.com"
    assert result["file_name"] == "bride.jpg" and result["registration"] == {"attempted": False}
    assert result["analysis"]["analysed_by"] == ana.email and result["analysis"]["file_name"] == "found-online.jpg"
    assert result["mark_id"] == db.execute(text("SELECT mark_id FROM watermark_log")).scalar()
    assert "signature" not in result
    # The leak is staged only during analysis
    assert not any(k.startswith("forensics-staging/") for k in minio.keys("test-vault"))


def test_a_resized_copy_is_found_via_the_delivered_sizes(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    _, copy = deliver(ana, outbox, png(1600, 1200), name="big.png")
    small = Image.open(io.BytesIO(copy)).resize((800, 600), Image.Resampling.LANCZOS)
    assert trace(ana, encoded(small, "JPEG", quality=85)).json()["recipient_email"] == "client@mail.com"


def test_a_cropped_copy_is_found_by_aligning_with_the_original(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    _, copy = deliver(ana, outbox, encoded(photo(1200, 900, seed=7), "PNG"), name="scene.png")
    cropped = Image.open(io.BytesIO(copy)).crop((200, 150, 1000, 750))
    result = trace(ana, encoded(cropped, "JPEG", quality=90)).json()
    assert result["found"] and result["recipient_email"] == "client@mail.com"
    assert result["registration"]["matched"] and result["registration"]["attempted"]
    assert 0.4 < result["registration"]["transform"]["area_covered"] < 0.6


def test_an_unrelated_image_is_not_blamed_on_anyone(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    deliver(ana, outbox, jpeg())
    result = trace(ana, jpeg(seed=99)).json()
    assert result["found"] is False and "reason" in result
    assert result["registration"]["attempted"]


def test_another_photographer_cannot_trace_my_deliveries(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    bob = Photographer(engine, minio, email="bob@studio.com").signed_up()
    _, copy = deliver(ana, outbox, jpeg())
    assert trace(bob, copy).json()["found"] is False


def test_saved_reports_are_private_and_can_be_deleted(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    _, copy = deliver(ana, outbox, jpeg())
    result = trace(ana, copy).json()
    rid = result["analysis"]["report_id"]

    assert ana.http.post("/forensics/reports", json={"report_id": rid, "title": "Forum leak"}).status_code == 201
    [listed] = ana.http.get("/forensics/reports").json()
    assert listed["title"] == "Forum leak" and listed["found"] and listed["recipient_email"] == "client@mail.com"
    full = ana.http.get(f"/forensics/reports/{rid}").json()
    assert full["result"] == result  # exactly what the trace returned
    # Stored encrypted
    [key] = [k for k in minio.keys("test-vault") if k.startswith("reports/")]
    assert b"client@mail.com" not in minio.data("test-vault", key)

    bob = Photographer(engine, minio, email="bob@studio.com").signed_up()
    assert bob.http.get(f"/forensics/reports/{rid}").status_code == 404
    assert bob.http.post("/forensics/reports", json={"report_id": rid}).status_code == 404
    assert bob.http.delete(f"/forensics/reports/{rid}").status_code == 404

    assert ana.http.delete(f"/forensics/reports/{rid}").status_code == 204
    assert ana.http.get("/forensics/reports").json() == []
    assert not any(k.startswith("reports/") for k in minio.keys("test-vault"))


def test_only_a_real_recent_trace_can_be_saved(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    r = ana.http.post("/forensics/reports", json={"report_id": "00000000-0000-0000-0000-000000000000"})
    assert r.status_code == 404


def test_custody_chain_a_reshared_copy_traces_back_to_the_owner(engine, minio, outbox, db):
    """Ana delivers to Bob (a licensee with an account). Bob uploads that copy and shares it
    with his client Cy. When Cy's copy leaks, Ana can still trace it: the chain leads to her
    delivery to Bob, and names Bob as the re-sharer (but not his client)."""
    ana = Photographer(engine, minio).signed_up()
    ana.http.put("/auth/profile", json={**ana.http.get("/auth/profile").json(), "creator_name": "Ana Studio"})
    bob = Photographer(engine, minio, email="bob@studio.com").signed_up()
    _, to_bob = deliver(ana, outbox, jpeg(), recipient="bob@studio.com")

    bobs = bob.upload("licensed.jpg", to_bob)
    flags = db.execute(text("SELECT foreign_origin, origin_mark_id IS NOT NULL FROM transfer_packages "
                            "WHERE package_id = :p"), {"p": bobs}).one()
    assert flags == (True, True)

    cy = Client(bob.share(package_id=bobs, recipient_email="cy@mail.com")["link"], outbox, "cy@mail.com").open()
    leak = cy.download().content
    from app.security import metadata
    assert metadata.read_xmp(Image.open(io.BytesIO(leak)))["fields"]["Creator"] == "Ana Studio"  # credit follows

    result = trace(ana, leak).json()
    assert result["found"] and result["recipient_email"] == "bob@studio.com"
    assert result["redistribution"]["via"] == ["bob@studio.com"]
    assert "cy@mail.com" not in str(result)
    assert trace(bob, leak).json()["recipient_email"] == "cy@mail.com"  # Bob traces his own client


def test_trace_worker_failure_is_a_503(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    minio.broker.fail_next = "timeout"
    assert trace(ana, jpeg()).status_code == 503
    assert not any(k.startswith("forensics-staging/") for k in minio.keys("test-vault"))


# --- periodic cleanup ------------------------------------------------------------------

def test_cleanup_expires_shares_and_destroys_their_keys(engine, minio, outbox, db):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("a.jpg", jpeg())
    old = ana.share(package_id=pid)
    used = ana.share(package_id=pid, max_downloads=1)
    live = ana.share(package_id=pid)
    Client(used["link"], outbox).open().download()
    db.execute(text("UPDATE transfer_shares SET expires_at = now() - interval '1 second' WHERE share_id = :s"),
               {"s": old["share_id"]})
    db.commit()

    # The used-up share's download session is still open: a broken download may be repeated
    assert maintenance.run_cleanup()["shares_expired"] == 1
    assert _share_status(db)[used["share_id"]] == "ACTIVE"
    for key in keystore._redis.scan_iter("share_dl_grace:*"):  # the session's 15 minutes pass
        keystore._redis.delete(key)

    assert maintenance.run_cleanup() == {"shares_expired": 1, "packages_failed": 0, "forensics_staged_cleaned": 0}
    assert _share_status(db) == {old["share_id"]: "EXPIRED", used["share_id"]: "EXPIRED", live["share_id"]: "ACTIVE"}
    keys = dict(db.execute(text("SELECT share_id::text, wrapped_dek IS NOT NULL FROM share_items")).all())
    assert keys == {old["share_id"]: False, used["share_id"]: False, live["share_id"]: True}


def _share_status(db) -> dict:
    return dict(db.execute(text("SELECT share_id::text, status::text FROM transfer_shares")).all())


def test_cleanup_keeps_a_used_up_proof_share_for_release(engine, minio, outbox, db):
    ana = Photographer(engine, minio).signed_up()
    share = ana.share(package_id=ana.upload("a.jpg", jpeg()), mode="proof", max_downloads=1)
    Client(share["link"], outbox).open().download()
    for key in keystore._redis.scan_iter("share_dl_grace:*"):
        keystore._redis.delete(key)
    maintenance.run_cleanup()
    assert _share_status(db)[share["share_id"]] == "ACTIVE"
    assert db.execute(text("SELECT wrapped_dek IS NOT NULL FROM share_items")).scalar()
    # Releasing the originals gives the download back, and the link works again
    ana.http.patch(f"/shares/{share['share_id']}", json={"mode": "original"})
    assert Client(share["link"], outbox).open().download().status_code == 200


def test_cleanup_fails_stuck_uploads_and_removes_the_raw_file(engine, minio, db):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.http.post("/transfers", json={"file_name": "a.jpg", "file_size_bytes": 5}).json()["package_id"]
    minio.put("test-ingest", f"{ana.user_id}/{pid}", b"12345")
    assert maintenance.run_cleanup()["packages_failed"] == 0  # not stale yet
    # Two hours in, an upload that hasn't completed may still be running on a slow link
    db.execute(text("UPDATE transfer_packages SET created_at = now() - :age"), {"age": timedelta(hours=2)})
    db.commit()
    assert maintenance.run_cleanup()["packages_failed"] == 0
    db.execute(text("UPDATE transfer_packages SET created_at = now() - :age"), {"age": timedelta(hours=7)})
    db.commit()
    assert maintenance.run_cleanup()["packages_failed"] == 1
    assert ana.http.get(f"/transfers/{pid}").json()["status"] == "FAILED"
    assert not minio.keys("test-ingest")


def test_cleanup_counts_queued_work_from_complete(engine, minio, db):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.http.post("/transfers", json={"file_name": "a.jpg", "file_size_bytes": 5}).json()["package_id"]
    # Queued by /complete half an hour ago: the worker may just be busy
    db.execute(
        text("UPDATE transfer_packages SET created_at = now() - :c, queued_at = now() - :q"),
        {"c": timedelta(hours=3), "q": timedelta(minutes=30)},
    )
    db.commit()
    assert maintenance.run_cleanup()["packages_failed"] == 0
    db.execute(text("UPDATE transfer_packages SET queued_at = now() - :q"), {"q": timedelta(minutes=90)})
    db.commit()
    assert maintenance.run_cleanup()["packages_failed"] == 1
    assert ana.http.get(f"/transfers/{pid}").json()["status"] == "FAILED"


def test_trace_via_presigned_upload_url_and_async_job(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    _, copy = deliver(ana, outbox, jpeg())
    leak = encoded(Image.open(io.BytesIO(copy)), "JPEG", quality=80)

    # 1. Request presigned upload URL
    res_url = ana.http.post("/forensics/upload-url")
    assert res_url.status_code == 200
    meta = res_url.json()
    staging_key = meta["staging_key"]
    assert staging_key.startswith("forensics-staging/")
    assert "upload_url" in meta

    # Simulate direct S3 PUT to staging key
    minio.put("test-vault", staging_key, leak)

    # 2. Trigger async trace using staging_key
    res_async = ana.http.post(
        "/forensics/trace?async_run=true",
        data={"staging_key": staging_key, "filename": "leak.jpg"},
    )
    assert res_async.status_code == 202
    job_info = res_async.json()
    assert job_info["status"] == "QUEUED"
    job_id = job_info["job_id"]

    # 3. Check job status endpoint
    res_job = ana.http.get(f"/forensics/jobs/{job_id}")
    assert res_job.status_code == 200
    assert res_job.json()["job_id"] == job_id

    # 4. Another user cannot check this job (returns 404)
    bob = Photographer(engine, minio, email="bob@studio.com").signed_up()
    assert bob.http.get(f"/forensics/jobs/{job_id}").status_code == 404

    # 5. Staging key security validation (path traversal rejected with 400, another user's key with 403)
    assert ana.http.post("/forensics/trace", data={"staging_key": "forensics-staging/../bad"}).status_code == 400
    other_key = f"forensics-staging/{bob.user_id}/11111111-1111-1111-1111-111111111111"
    assert ana.http.post("/forensics/trace", data={"staging_key": other_key}).status_code == 403
