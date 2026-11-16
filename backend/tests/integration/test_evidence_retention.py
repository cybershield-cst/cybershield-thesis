"""Forensic evidence outlives the files and accounts it came from (bug H-04, migration 008):
deleting a file, a folder or an account never deletes watermark_log rows, so a custody
chain stays traceable; account deletion anonymises the account's own delivery records
instead of deleting them."""
import io
from pathlib import Path

from harness import Client, Photographer

# pyrefly: ignore[missing-import]
from images import encoded, jpeg
from PIL import Image
from sqlalchemy import text

from app import migrations

MIGRATIONS = Path(__file__).resolve().parents[3] / "database" / "migrations"
FK_COUNT = text(
    "SELECT count(*) FROM pg_constraint WHERE contype = 'f' "
    "AND conrelid = 'watermark_log'::regclass AND confrelid = 'transfer_packages'::regclass"
)
ADD_002_FK = text(
    "ALTER TABLE watermark_log ADD CONSTRAINT fk_watermark_log_package FOREIGN KEY (package_id) "
    "REFERENCES transfer_packages(package_id) ON DELETE CASCADE"
)


def trace(p: Photographer, data: bytes):
    r = p.http.post("/forensics/trace", files={"file": ("found-online.jpg", data, "image/jpeg")})
    assert r.status_code == 200, r.text
    return r.json()


def deliver(sender, outbox, recipient, data=None, name="bride.jpg", folder_id=None):
    pid = sender.upload(name, data if data is not None else jpeg(), folder_id=folder_id)
    copy = Client(sender.share(package_id=pid, recipient_email=recipient)["link"], outbox, recipient).open()
    return pid, copy.download().content


def leak_of(copy: bytes) -> bytes:
    return encoded(Image.open(io.BytesIO(copy)), "JPEG", quality=85)


def delete_account(p: Photographer):
    r = p.http.post("/account/delete", json={"password": p.password, "code": p.code(),
                                             "confirm_erasure": True, "confirm_text": "DELETE"})
    assert r.status_code == 200, r.text
    return r.json()


def log_rows(db):
    return [dict(r) for r in db.execute(text(
        "SELECT mark_id, parent_mark_id, sender_id::text AS sender_id, recipient_email, file_name, width "
        "FROM watermark_log ORDER BY created_at")).mappings()]


# --- schema ---------------------------------------------------------------------------------

def test_watermark_log_has_no_foreign_key_to_packages(engine, db):
    assert db.execute(FK_COUNT).scalar() == 0


def test_migration_008_drops_the_002_cascade_and_is_idempotent(engine):
    sql = (MIGRATIONS / "008_retain_watermark_log.sql").read_text(encoding="utf-8")
    with engine.begin() as c:
        c.execute(ADD_002_FK)
        assert c.execute(FK_COUNT).scalar() == 1
        c.execute(text(sql))  # through SQLAlchemy text(), as the migration runner does
        c.execute(text(sql))
        assert c.execute(FK_COUNT).scalar() == 0


def test_runner_applies_008_when_007_is_absent(engine, monkeypatch, tmp_path):
    for f in MIGRATIONS.glob("*.sql"):
        if not f.name.startswith("007"):
            (tmp_path / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    assert not list(tmp_path.glob("007*"))
    applied = sorted(f.name for f in tmp_path.glob("*.sql") if f.name < "007")
    with engine.begin() as c:
        c.execute(ADD_002_FK)  # a database migrated up to 006, with 002's cascade in place
        c.execute(text("CREATE TABLE IF NOT EXISTS schema_migrations (version VARCHAR(255) PRIMARY KEY, "
                       "applied_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP)"))
        for name in applied:
            c.execute(text("INSERT INTO schema_migrations (version) VALUES (:v)"), {"v": name})
    monkeypatch.setattr(migrations, "engine", engine)
    monkeypatch.setattr(migrations, "CANDIDATE_DIRS", [tmp_path])

    migrations.run_migrations()

    with engine.connect() as c:
        versions = {r[0] for r in c.execute(text("SELECT version FROM schema_migrations"))}
        # Every migration on disk ran, including 008 and anything added after it
        assert "008_retain_watermark_log.sql" in versions
        assert versions == {f.name for f in tmp_path.glob("*.sql")}
        assert c.execute(FK_COUNT).scalar() == 0


# --- file and folder deletion ------------------------------------------------------------------

def test_deleting_a_file_keeps_its_delivery_records_and_the_leak_stays_traceable(engine, minio, outbox, db):
    ana = Photographer(engine, minio).signed_up()
    pid, copy = deliver(ana, outbox, "client@mail.com")
    before = log_rows(db)
    assert ana.http.delete(f"/transfers/{pid}").status_code == 204
    assert db.execute(text("SELECT count(*) FROM transfer_packages")).scalar() == 0
    assert log_rows(db) == before

    result = trace(ana, leak_of(copy))
    assert result["found"] and result["recipient_email"] == "client@mail.com"
    assert result["file_name"] == "bride.jpg" and result["package_id"] == pid


def test_deleting_a_folder_keeps_its_files_delivery_records(engine, minio, outbox, db):
    ana = Photographer(engine, minio).signed_up()
    folder = ana.folder("Weddings")
    _, copy = deliver(ana, outbox, "client@mail.com", folder_id=folder)
    assert ana.http.delete(f"/folders/{folder}").status_code == 204
    assert db.execute(text("SELECT count(*) FROM watermark_log")).scalar() == 1
    assert trace(ana, leak_of(copy))["recipient_email"] == "client@mail.com"


# --- custody chain A -> B -> C ----------------------------------------------------------------

def reshare_chain(engine, minio, outbox):
    """Ana delivers to Bob; Bob uploads that copy and shares it with Cy, whose copy leaks."""
    ana = Photographer(engine, minio).signed_up()
    bob = Photographer(engine, minio, email="bob@studio.com").signed_up()
    _, to_bob = deliver(ana, outbox, bob.email)
    bobs, to_cy = deliver(bob, outbox, "cy@mail.com", data=to_bob, name="licensed.jpg")
    return ana, bob, bobs, leak_of(to_cy)


def test_chain_survives_the_resharer_deleting_the_reuploaded_file(engine, minio, outbox, db):
    ana, bob, bobs, leak = reshare_chain(engine, minio, outbox)
    assert bob.http.delete(f"/transfers/{bobs}").status_code == 204

    result = trace(ana, leak)
    assert result["found"] and result["recipient_email"] == bob.email
    assert result["redistribution"]["via"] == [bob.email]
    assert trace(bob, leak)["recipient_email"] == "cy@mail.com"


def test_chain_survives_the_resharer_deleting_their_account_and_their_records_are_anonymised(
        engine, minio, outbox, db):
    ana, bob, _, leak = reshare_chain(engine, minio, outbox)
    bob_id = bob.user_id
    erased = delete_account(bob)["erased"]
    assert erased["deliveries_anonymised"] == 1

    to_bob, to_cy = log_rows(db)
    # Ana's delivery to Bob is Ana's evidence: unchanged, Bob's address included
    assert to_bob["recipient_email"] == bob.email and to_bob["file_name"] == "bride.jpg"
    assert to_bob["sender_id"] == ana.user_id
    # Bob's own delivery is kept for the chain, without anything personal
    assert to_cy["parent_mark_id"] == to_bob["mark_id"] and to_cy["width"]
    assert to_cy["recipient_email"] == "[erased]" and to_cy["file_name"] == "[erased]"
    assert to_cy["sender_id"] not in (bob_id, ana.user_id)

    result = trace(ana, leak)
    assert result["found"] and result["recipient_email"] == bob.email
    assert result["redistribution"]["via"] == ["a deleted account"]
    assert "cy@mail.com" not in str(result) and "[erased]" not in str(result)


def test_owner_account_deletion_keeps_downstream_evidence(engine, minio, outbox, db):
    """Ana (the original owner) deletes her account: Bob can still trace his client's leak,
    and Ana's anonymised record keeps the chain's root."""
    ana, bob, _, leak = reshare_chain(engine, minio, outbox)
    ana_id = ana.user_id
    delete_account(ana)

    to_bob, to_cy = log_rows(db)
    assert to_bob["sender_id"] != ana_id and to_bob["recipient_email"] == "[erased]"
    assert to_cy["sender_id"] == bob.user_id and to_cy["recipient_email"] == "cy@mail.com"
    assert to_cy["parent_mark_id"] == to_bob["mark_id"]
    assert trace(bob, leak)["recipient_email"] == "cy@mail.com"


def test_account_deletion_without_a_chain_still_keeps_only_anonymous_records(engine, minio, outbox, db):
    ana = Photographer(engine, minio).signed_up()
    ana_id = ana.user_id
    deliver(ana, outbox, "client@mail.com")
    delete_account(ana)
    (row,) = log_rows(db)
    assert row["sender_id"] != ana_id
    assert row["recipient_email"] == "[erased]" and row["file_name"] == "[erased]"
    assert ana.email not in str(row) and "client@mail.com" not in str(row)
