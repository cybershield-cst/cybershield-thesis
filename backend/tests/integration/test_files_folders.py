import io

from harness import Photographer

# pyrefly: ignore[missing-import]
from images import jpeg, png
from PIL import Image
from sqlalchemy import text


def test_upload_is_encrypted_at_rest_and_owner_gets_exact_bytes(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    original = jpeg()
    pid = ana.upload("bride.jpg", original)

    f = ana.http.get(f"/transfers/{pid}").json()
    assert f["status"] == "READY" and f["is_image"] and f["shareable"]
    # The raw upload is gone; the vault holds only ciphertext (file + thumbnail + working copy)
    assert not minio.keys("test-ingest")
    assert minio.keys("test-vault") == {f"vault/{pid}", f"vault/{pid}.thumb", f"vault/{pid}.base"}
    stored = minio.data("test-vault", f"vault/{pid}")
    assert original not in stored and stored[:3] != b"\xff\xd8\xff"

    r = ana.http.get(f"/transfers/{pid}/content")
    assert r.content == original  # the owner's own copy is never watermarked
    assert r.headers["content-disposition"] == "attachment; filename*=UTF-8''bride.jpg"
    assert "inline" in ana.http.get(f"/transfers/{pid}/content?inline=true").headers["content-disposition"]


def test_owner_preview_is_a_small_jpeg(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("big.png", png(1600, 1200))
    img = Image.open(io.BytesIO(ana.http.get(f"/transfers/{pid}/preview").content))
    assert img.format == "JPEG" and max(img.size) == 320


def test_non_images_are_stored_but_have_no_preview(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("contract.pdf", b"%PDF-1.7 not really")
    f = ana.http.get(f"/transfers/{pid}").json()
    assert f["status"] == "READY" and not f["is_image"]
    assert ana.http.get(f"/transfers/{pid}/preview").status_code == 415
    assert ana.http.get(f"/transfers/{pid}/content").content == b"%PDF-1.7 not really"
    # Not safe to render inline, whatever the query says
    r = ana.http.get(f"/transfers/{pid}/content?inline=true")
    assert r.headers["content-disposition"].startswith("inline")  # PDFs are on the safe list
    html = ana.upload("page.html", b"<script>alert(1)</script>")
    assert ana.http.get(f"/transfers/{html}/content?inline=true").headers["content-disposition"].startswith("attachment")


def test_upload_of_the_wrong_size_fails_and_is_removed(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    r = ana.http.post("/transfers", json={"file_name": "a.jpg", "file_size_bytes": 999})
    pid = r.json()["package_id"]
    minio.put("test-ingest", f"{ana.user_id}/{pid}", b"only a few bytes")
    assert ana.ingest(pid) == "FAILED"
    assert ana.http.get(f"/transfers/{pid}").json()["status"] == "FAILED"
    assert not minio.keys("test-ingest")  # the raw upload never outlives processing
    assert ana.http.get(f"/transfers/{pid}/content").status_code == 409


def test_ingest_ignores_repeated_events(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("a.jpg", jpeg())
    assert ana.ingest(pid) == "SKIPPED"


def test_upload_limits(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    assert ana.http.post("/transfers", json={"file_name": "a.jpg", "file_size_bytes": 101 * 1024 * 1024}).status_code == 422
    assert ana.http.post("/transfers", json={"file_name": "..", "file_size_bytes": 1}).status_code == 422


def test_rename_move_and_delete_a_file(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    fid = ana.folder("Weddings")
    pid = ana.upload("a.jpg", jpeg())
    assert ana.http.patch(f"/transfers/{pid}", json={"file_name": "../b.jpg"}).json()["file_name"] == "b.jpg"
    assert ana.http.patch(f"/transfers/{pid}", json={"folder_id": fid}).json()["folder_id"] == fid
    assert ana.http.get("/transfers").json() == []
    assert [f["package_id"] for f in ana.http.get(f"/transfers?folder_id={fid}").json()] == [pid]
    assert ana.http.patch(f"/transfers/{pid}", json={"folder_id": "root"}).json()["folder_id"] is None
    assert ana.http.patch(f"/transfers/{pid}", json={}).status_code == 422

    assert ana.http.delete(f"/transfers/{pid}").status_code == 204
    assert ana.http.get(f"/transfers/{pid}").status_code == 404
    assert not minio.keys("test-vault")


def test_confirming_rights_later_makes_a_file_shareable(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("a.jpg", jpeg(), confirm=False)
    assert not ana.http.get(f"/transfers/{pid}").json()["shareable"]
    assert ana.http.post(f"/transfers/{pid}/confirm-rights",
                         json={"rights_confirmed": True, "accept_terms": False}).status_code == 422
    assert ana.http.post(f"/transfers/{pid}/confirm-rights",
                         json={"rights_confirmed": True, "accept_terms": True}).json()["shareable"]


def test_folder_tree(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    wedding = ana.folder("Wedding")
    ceremony = ana.folder("Ceremony", wedding)
    rings = ana.folder("Rings", ceremony)
    assert [f["name"] for f in ana.http.get("/folders").json()] == ["Wedding"]
    assert [f["name"] for f in ana.http.get(f"/folders?parent_id={wedding}").json()] == ["Ceremony"]
    assert [f["name"] for f in ana.http.get(f"/folders/{rings}/path").json()] == ["Wedding", "Ceremony", "Rings"]
    assert sorted(f["name"] for f in ana.http.get("/folders/all").json()) == ["Ceremony", "Rings", "Wedding"]


def test_folder_names_are_unique_per_parent(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    wedding = ana.folder("Wedding")
    assert ana.http.post("/folders", json={"name": "Wedding"}).status_code == 409
    ana.folder("Wedding", wedding)  # same name in another folder is fine
    other = ana.folder("Other")
    assert ana.http.patch(f"/folders/{other}", json={"name": "Wedding"}).status_code == 409


def test_folder_cannot_move_into_itself_or_below(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    a = ana.folder("A")
    b = ana.folder("B", a)
    assert ana.http.patch(f"/folders/{a}", json={"parent_id": a}).status_code == 409
    assert ana.http.patch(f"/folders/{a}", json={"parent_id": b}).status_code == 409
    assert ana.http.patch(f"/folders/{b}", json={"parent_id": "root"}).json()["parent_id"] is None


def test_deleting_a_folder_crypto_shreds_everything_inside(engine, minio, db):
    ana = Photographer(engine, minio).signed_up()
    a = ana.folder("A")
    b = ana.folder("B", a)
    ana.upload("1.jpg", jpeg(), folder_id=a)
    ana.upload("2.jpg", jpeg(seed=2), folder_id=b)
    keep = ana.upload("keep.jpg", jpeg(seed=3))
    assert ana.http.delete(f"/folders/{a}").status_code == 204
    assert ana.http.get("/folders/all").json() == []
    assert [f["package_id"] for f in ana.http.get("/transfers").json()] == [keep]
    assert minio.keys("test-vault") == {f"vault/{keep}", f"vault/{keep}.thumb", f"vault/{keep}.base"}
    assert db.execute(text("SELECT count(*) FROM transfer_packages")).scalar() == 1


def test_a_rename_keeps_the_file_type(engine, minio):
    """bugs.md #20: whether a file is an image comes from its extension."""
    ana = Photographer(engine, minio).signed_up()
    pid = ana.upload("a.jpg", jpeg())
    rename = lambda name: ana.http.patch(f"/transfers/{pid}", json={"file_name": name})  # noqa: E731
    r = rename("Bride")
    assert r.json()["file_name"] == "Bride.jpg" and r.json()["is_image"]
    assert rename("Bride.JPG").json()["file_name"] == "Bride.JPG"
    r = rename("Bride.pdf")
    assert r.status_code == 422 and ".JPG" in r.json()["detail"]
    assert ana.http.get(f"/transfers/{pid}").json()["file_name"] == "Bride.JPG"


def test_a_file_added_while_a_folder_is_deleted_gives_409_and_keeps_everything(engine, minio, db):
    """bugs.md #34: the files are deleted, then the folder; a file arriving in between
    used to make the second step a 500."""
    ana = Photographer(engine, minio).signed_up()
    fid = ana.folder("Weddings")
    inside = ana.upload("a.jpg", jpeg(), folder_id=fid)
    late = ana.upload("b.jpg", jpeg())
    # Simulates the race: the moment the folder's files are deleted, another file lands in it
    db.execute(text(f"""
        CREATE FUNCTION test_file_arrives() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN UPDATE transfer_packages SET folder_id = '{fid}' WHERE package_id = '{late}'; RETURN NULL; END $$;
        CREATE TRIGGER test_file_arrives AFTER DELETE ON transfer_packages
        FOR EACH STATEMENT EXECUTE FUNCTION test_file_arrives();
    """))
    db.commit()
    try:
        r = ana.http.delete(f"/folders/{fid}")
    finally:
        db.execute(text("DROP TRIGGER test_file_arrives ON transfer_packages; DROP FUNCTION test_file_arrives();"))
        db.commit()
    assert r.status_code == 409
    assert [f["package_id"] for f in ana.http.get(f"/transfers?folder_id={fid}").json()] == [inside]
