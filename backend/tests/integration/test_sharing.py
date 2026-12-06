import io
from datetime import timedelta
from urllib.parse import unquote

import pytest
from harness import Client, Photographer, in_days

# pyrefly: ignore [missing-import]
from images import jpeg, png
from PIL import Image
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.security import keystore, metadata, provenance, watermark

KEY = settings.server_secret_a.get_secret_value().encode()


def delivered_mark(data: bytes) -> str | None:
    mark = watermark.extract(data, KEY)
    return mark.hex() if mark else None


def test_full_delivery_each_copy_is_watermarked_to_its_recipient(engine, minio, outbox, db):
    ana = Photographer(engine, minio).signed_up()
    ana.http.put("/auth/profile", json={**ana.http.get("/auth/profile").json(), "creator_name": "Ana Studio"})
    original = jpeg()
    pid = ana.upload("bride.jpg", original)
    share = ana.share(package_id=pid, max_downloads=2)
    assert share["emailed"] and share["items"] == 1
    assert outbox[-1]["to"] == "client@mail.com" and share["link"] in outbox[-1]["text"]
    # Only a hash of the link token is stored
    token = share["link"].split("#")[1]
    assert token not in str(db.execute(text("SELECT access_token FROM transfer_shares")).scalar())

    client = Client(share["link"], outbox)
    claim = client.claim().json()
    assert claim["code_sent_to"] == "c***@mail.com" and claim["items"] == 1 and not claim["proof"]
    assert client.verify().status_code == 200
    items = client.items().json()["items"]
    assert items == [{"package_id": pid, "file_name": "bride.jpg", "file_size_bytes": len(original),
                      "downloads_left": 2, "is_image": True, "watermarked": True}]

    r = client.download()
    assert r.status_code == 200
    assert r.headers["x-cst-watermarked"] == "1" and r.headers["x-cst-provenance"] == "c2pa"
    assert unquote(r.headers["content-disposition"]).endswith("bride.jpg")
    copy = r.content
    assert copy != original
    # The invisible mark leads back to this recipient in the delivery log
    row = db.execute(text("SELECT mark_id, recipient_email, mode FROM watermark_log")).mappings().one()
    assert delivered_mark(copy) == row["mark_id"] and row["recipient_email"] == "client@mail.com"
    img = Image.open(io.BytesIO(copy))
    assert metadata.read_xmp(img)["fields"]["Creator"] == "Ana Studio"
    assert provenance.read(copy, "JPEG")["title"] == "bride.jpg"
    assert client.items().json()["items"][0]["downloads_left"] == 1
    # The cached copy is encrypted: the stored object isn't the delivered file
    assert minio.data("test-vault", f"cache/{share['share_id']}/original/{pid}") != copy


def test_two_recipients_get_different_marks(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("bride.jpg", jpeg())
    a = Client(ana.share(package_id=pid, recipient_email="a@mail.com")["link"], outbox, "a@mail.com").open()
    b = Client(ana.share(package_id=pid, recipient_email="b@mail.com")["link"], outbox, "b@mail.com").open()
    assert delivered_mark(a.download().content) != delivered_mark(b.download().content)


def test_download_limit_is_enforced(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("bride.jpg", jpeg())
    client = Client(ana.share(package_id=pid, max_downloads=1)["link"], outbox).open()
    first = client.download()
    assert first.status_code == 200 and first.headers["X-CST-Download-Counted"] == "1"
    # A few repeats in the same verified session are free (a download that broke on the
    # way); they deliver the very same copy
    for _ in range(keystore.SHARE_FREE_REPEATS):
        again = client.download()
        assert again.status_code == 200 and again.headers["X-CST-Download-Counted"] == "0"
        assert again.content == first.content
    assert client.items().json()["items"][0]["downloads_left"] == 0  # used up, but the list still loads
    assert client.download().status_code == 410  # past the free repeats it counts again
    assert client.claim().status_code == 410  # nothing left: the whole link is used up


def test_a_new_session_counts_again(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    client = Client(ana.share(package_id=ana.upload("a.jpg", jpeg()), max_downloads=2)["link"], outbox).open()
    assert client.download().status_code == 200
    client.open()  # a new code, a new download session
    assert client.download().headers["X-CST-Download-Counted"] == "1"
    assert client.items().json()["items"][0]["downloads_left"] == 0


def test_a_failed_first_download_counts_once_on_retry(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    client = Client(ana.share(package_id=ana.upload("a.jpg", jpeg()), max_downloads=1)["link"], outbox).open()
    minio.broker.fail_next = "out of memory"
    assert client.download().status_code == 503  # refunded, and the session forgets it
    r = client.download()
    assert r.status_code == 200 and r.headers["X-CST-Download-Counted"] == "1"


def test_a_free_repeat_stops_once_the_share_is_revoked(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    share = ana.share(package_id=ana.upload("a.jpg", jpeg()))
    client = Client(share["link"], outbox).open()
    assert client.download().status_code == 200
    ana.http.patch(f"/shares/{share['share_id']}", json={"status": "REVOKED"})
    assert client.download().status_code == 410


def test_the_code_a_resend_replaced_still_works_once(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    client = Client(ana.share(package_id=ana.upload("a.jpg", jpeg()))["link"], outbox)
    client.claim()
    older = outbox.last_code(client.email)
    for key in keystore._redis.scan_iter("share_cooldown:*"):  # skip the resend cooldown
        keystore._redis.delete(key)
    client.claim()
    newer = outbox.last_code(client.email)
    if newer == older:
        return  # one chance in a million: nothing to tell apart
    assert client.verify(code=older).status_code == 200
    # Both are spent now
    assert client.verify(code=older).status_code == 401
    assert client.verify(code=newer).status_code == 401


def test_email_code_rules(engine, minio, outbox, db):
    ana = Photographer(engine, minio).signed_up()
    client = Client(ana.share(package_id=ana.upload("a.jpg", jpeg()))["link"], outbox)
    assert client.verify(code="123456").status_code == 401  # no code requested yet
    client.claim()
    real = outbox.last_code(client.email)
    wrong = "000000" if real != "000000" else "111111"
    assert [client.verify(code=wrong).status_code for _ in range(5)] == [401] * 5
    r = client.verify(code=real)  # too many attempts: the right code no longer works
    assert r.status_code == 401 and "expired" in r.json()["detail"]
    client.claim()  # a new code resets the attempts
    assert client.verify().status_code == 200
    assert client.verify(code=outbox.last_code(client.email)).status_code == 401  # single use


def test_items_and_download_need_a_verified_session(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    link = ana.share(package_id=ana.upload("a.jpg", jpeg()))["link"]
    client = Client(link, outbox)
    client.download_token = "forged"
    assert client.items().status_code == 401
    assert client.download().status_code == 401
    # A download token from another share doesn't work here
    other = Client(ana.share(package_id=ana.upload("b.jpg", jpeg(seed=2)))["link"], outbox).open()
    client.download_token = other.download_token
    assert client.items().json()["detail"] == "Download token is for another share"


def test_unknown_link(engine, minio, outbox):
    r = Client("http://x/share#" + "x" * 43, outbox).claim()
    assert r.status_code == 410


def test_share_rules(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    unconfirmed = ana.upload("a.jpg", jpeg(), confirm=False)
    ana.share(expect=403, package_id=unconfirmed)
    pdf = ana.upload("doc.pdf", b"%PDF")
    ana.share(expect=422, package_id=pdf, mode="proof")
    ana.share(expect=201, package_id=pdf)  # originals of any file are fine
    ana.share(expect=422, package_id=ana.upload("b.jpg", jpeg()), expires_at=in_days(31))
    ana.share(expect=422, package_id=pdf, expires_at=in_days(-1))


def test_a_30_day_share_from_a_clock_running_ahead_is_clamped_to_the_limit(engine, minio, db):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("a.jpg", jpeg())
    # The device's clock is 20 minutes fast: "30 days" lands just past the limit
    ana.share(expect=201, package_id=pid, expires_at=in_days(30 + 20 / 1440))
    over = db.execute(text("SELECT expires_at - now() FROM transfer_shares")).scalar()
    assert over <= timedelta(days=30)
    r = ana.http.post("/transfers", json={"file_name": "c.jpg", "file_size_bytes": 5})
    ana.share(expect=409, package_id=r.json()["package_id"])  # still processing


def test_proof_share_then_release_originals(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("bride.png", png(1600, 1200))
    share = ana.share(package_id=pid, mode="proof", proof_px=800)
    client = Client(share["link"], outbox).open()
    r = client.download()
    proof = Image.open(io.BytesIO(r.content))
    assert r.headers["x-cst-proof"] == "1" and max(proof.size) == 800
    assert "PROOF - bride.png" in unquote(r.headers["content-disposition"])
    assert delivered_mark(r.content)

    rel = ana.http.patch(f"/shares/{share['share_id']}", json={"mode": "original"})
    assert rel.json()["mode"] == "original"
    r = client.download()
    assert r.headers["x-cst-proof"] == "0"
    assert Image.open(io.BytesIO(r.content)).size == (1600, 1200)
    assert delivered_mark(r.content)


def test_a_proof_share_queues_its_proofs_in_the_background(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("bride.png", png(1600, 1200))
    share = ana.share(package_id=pid, mode="proof", proof_px=800)
    queued = [p for job, p in minio.broker.published if job == "prepare"]
    assert [(p["share_id"], p["package_id"]) for p in queued] == [(share["share_id"], pid)]


def test_a_proof_built_after_release_is_never_served_as_the_original(engine, minio, outbox):
    """The share-time proof job can finish after the photographer released originals.
    Its proof lands under the proof cache key, so the download still builds the original."""
    from app import worker
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("bride.png", png(1600, 1200))
    share = ana.share(package_id=pid, mode="proof", proof_px=800)
    (late_proof_job,) = [p for job, p in minio.broker.published if job == "prepare"]
    assert worker.execute("prepare", minio.broker._wire(late_proof_job))["status"] == "READY"  # still a proof share

    assert ana.http.patch(f"/shares/{share['share_id']}", json={"mode": "original"}).json()["mode"] == "original"
    worker.execute("prepare", minio.broker._wire(late_proof_job))  # a redelivered/late run after the release
    r = Client(share["link"], outbox).open().download()
    assert r.headers["x-cst-proof"] == "0"
    assert Image.open(io.BytesIO(r.content)).size == (1600, 1200)


def test_revoke_kills_the_link_and_its_keys(engine, minio, outbox, db):
    ana = Photographer(engine, minio).signed_up()
    share = ana.share(package_id=ana.upload("a.jpg", jpeg()))
    client = Client(share["link"], outbox).open()
    assert ana.http.patch(f"/shares/{share['share_id']}", json={"status": "REVOKED"}).json()["status"] == "REVOKED"
    assert client.download().status_code == 410
    assert db.execute(text("SELECT count(*) FROM share_items WHERE wrapped_dek IS NOT NULL")).scalar() == 0
    assert ana.http.patch(f"/shares/{share['share_id']}", json={"status": "REVOKED"}).status_code == 404


def test_new_link_replaces_the_old_one(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    share = ana.share(package_id=ana.upload("a.jpg", jpeg()))
    new = ana.http.post(f"/shares/{share['share_id']}/rotate").json()
    assert new["link"] != share["link"]
    assert Client(share["link"], outbox).claim().status_code == 410
    assert Client(new["link"], outbox).open().download().status_code == 200


def test_new_link_after_a_download_still_delivers(engine, minio, outbox):
    """The first download caches the copy encrypted under the old token; after "New link"
    that cache must go, or the new link can never decrypt it (every download 503s)."""
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("a.jpg", jpeg())
    share = ana.share(package_id=pid)
    assert Client(share["link"], outbox).open().download().status_code == 200
    assert any(k.startswith(f"cache/{share['share_id']}/") for k in minio.keys("test-vault"))

    new = ana.http.post(f"/shares/{share['share_id']}/rotate").json()
    assert not any(k.startswith(f"cache/{share['share_id']}/") for k in minio.keys("test-vault"))
    r = Client(new["link"], outbox).open().download()
    assert r.status_code == 200 and r.headers["x-cst-watermarked"] == "1"


def test_list_shares_counts_downloads(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("a.jpg", jpeg())
    Client(ana.share(package_id=pid)["link"], outbox).open().download()
    [s] = ana.http.get(f"/shares?package_id={pid}").json()
    assert (s["status"], s["downloads"], s["items"], s["gallery"]) == ("ACTIVE", 1, 1, False)
    assert ana.http.get("/shares").status_code == 422
    assert ana.http.get(f"/transfers/{pid}").json()["active_shares"] == 1


def test_gallery_share_of_a_folder_and_its_subfolders(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    wedding = ana.folder("Wedding")
    ceremony = ana.folder("Ceremony", wedding)
    a = ana.upload("a.jpg", jpeg(), folder_id=wedding)
    b = ana.upload("b.png", png(seed=2), folder_id=ceremony)
    ana.upload("notes.pdf", b"%PDF", folder_id=wedding)
    ana.upload("unconfirmed.jpg", jpeg(seed=3), folder_id=wedding, confirm=False)

    share = ana.share(folder_id=wedding, mode="proof")
    assert share["items"] == 2  # proofs: images only, and only confirmed files
    client = Client(share["link"], outbox).open()
    assert client.claim().json()["gallery"]
    names = [i["file_name"] for i in client.items().json()["items"]]
    assert names == ["a.jpg", "b.png"]
    assert client.download().status_code == 404  # which file? a gallery needs package_id
    assert client.download(a).status_code == 200 and client.download(b).status_code == 200
    preview = Image.open(io.BytesIO(client.preview(a).content))
    assert preview.format == "JPEG" and max(preview.size) <= 480
    # (registration's verification email comes first)
    assert [m["subject"] for m in outbox if "sent you" in m["subject"]][0] == 'ana@studio.com sent you the folder "Wedding" (2 files)'

    originals = ana.share(folder_id=wedding)
    assert originals["items"] == 3  # originals include the PDF


def test_empty_folder_cannot_be_shared(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    ana.share(expect=422, folder_id=ana.folder("Empty"))


def test_deactivated_account_pauses_its_links(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("a.jpg", jpeg())
    share = ana.share(package_id=pid)
    ana.http.post("/account/deactivate", json={"password": ana.password})
    assert Client(share["link"], outbox).claim().status_code == 410
    ana.share(expect=403, package_id=pid)
    ana.http.post("/account/reactivate")
    assert Client(share["link"], outbox).open().download().status_code == 200


def test_deleting_the_file_ends_its_links(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("a.jpg", jpeg())
    share = ana.share(package_id=pid)
    client = Client(share["link"], outbox).open()
    client.download()
    ana.http.delete(f"/transfers/{pid}")
    assert client.claim().status_code == 410
    assert not any(k.startswith("cache/") for k in minio.keys("test-vault"))


def test_worker_failure_refunds_the_download(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    client = Client(ana.share(package_id=ana.upload("a.jpg", jpeg()), max_downloads=1)["link"], outbox).open()
    minio.broker.fail_next = "out of memory"
    assert client.download().status_code == 503
    assert client.items().json()["items"][0]["downloads_left"] == 1
    assert client.download().status_code == 200


def test_expired_share_is_gone(engine, minio, outbox, db):
    ana = Photographer(engine, minio).signed_up()
    client = Client(ana.share(package_id=ana.upload("a.jpg", jpeg()))["link"], outbox)
    db.execute(text("UPDATE transfer_shares SET expires_at = now() - interval '1 minute'"))
    db.commit()
    assert client.claim().status_code == 410
    assert db.execute(text("SELECT status::text FROM transfer_shares")).scalar() == "EXPIRED"


def test_share_cumulative_attempt_budget_persists_across_replacement_and_locks_out(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    share_info = ana.share(package_id=ana.upload("a.jpg", jpeg()))
    client = Client(share_info["link"], outbox)

    # 1. Request Code 1
    assert client.claim().status_code == 200
    real1 = outbox.last_code(client.email)
    wrong = "000000" if real1 != "000000" else "111111"

    # Fail 5 times on Code 1 (Code 1 is exhausted)
    for _ in range(5):
        assert client.verify(code=wrong).status_code == 401
    assert client.verify(code=real1).status_code == 401  # exhausted

    # 2. Attacker requests Code 2 (replacement): cumulative failure count persists!
    assert client.claim().status_code == 200
    real2 = outbox.last_code(client.email)
    wrong2 = "000000" if real2 != "000000" else "111111"

    # Attacker tries guessing on Code 2: failures 6, 7, 8, 9 return 401
    for _ in range(4):
        assert client.verify(code=wrong2).status_code == 401

    # 10th cumulative failure triggers share lockout (HTTP 429)
    r_lock = client.verify(code=wrong2)
    assert r_lock.status_code == 429
    assert "Retry-After" in r_lock.headers

    # While locked out, requesting new codes via claim() is blocked with 429
    r_claim_locked = client.claim()
    assert r_claim_locked.status_code == 429
    assert "Retry-After" in r_claim_locked.headers

    # While locked out, verifying is blocked with 429
    r_verify_locked = client.verify(code=real2)
    assert r_verify_locked.status_code == 429


def test_share_claim_resend_cooldown_enforced(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    client = Client(ana.share(package_id=ana.upload("a.jpg", jpeg()))["link"], outbox)

    # Initial claim succeeds
    assert client.claim().status_code == 200

    # Immediate second claim on active unexhausted code triggers cooldown (HTTP 429)
    r_cooldown = client.claim()
    assert r_cooldown.status_code == 429
    assert "Retry-After" in r_cooldown.headers


def test_proof_px_check_constraint_accepts_expanded_range_and_rejects_out_of_bounds(db):
    for ok_px in (400, 2500, 5000):
        db.execute(
            text(
                "INSERT INTO transfer_shares (recipient_email, access_token, expires_at, proof_px) "
                "VALUES (:email, :token, now() + interval '1 day', :px)"
            ),
            {"email": "client@mail.com", "token": f"token_{ok_px}", "px": ok_px},
        )
        db.commit()
        val = db.execute(
            text("SELECT proof_px FROM transfer_shares WHERE access_token = :token"),
            {"token": f"token_{ok_px}"},
        ).scalar()
        assert val == ok_px

    for bad_px in (399, 5001):
        with pytest.raises(IntegrityError) as exc_info:
            db.execute(
                text(
                    "INSERT INTO transfer_shares (recipient_email, access_token, expires_at, proof_px) "
                    "VALUES (:email, :token, now() + interval '1 day', :px)"
                ),
                {"email": "client@mail.com", "token": f"token_{bad_px}", "px": bad_px},
            )
            db.commit()
        db.rollback()
        assert "transfer_shares_proof_px_check" in str(exc_info.value)



def test_releasing_originals_gives_back_the_downloads_used_on_proofs(engine, minio, outbox):
    ana = Photographer(engine, minio).signed_up()
    share = ana.share(package_id=ana.upload("a.jpg", jpeg()), mode="proof", max_downloads=1)
    client = Client(share["link"], outbox).open()
    assert client.download().status_code == 200
    assert client.items().json()["items"][0]["downloads_left"] == 0
    ana.http.patch(f"/shares/{share['share_id']}", json={"mode": "original"})
    client.open()
    assert client.items().json()["items"][0]["downloads_left"] == 1
    assert client.download().status_code == 200
