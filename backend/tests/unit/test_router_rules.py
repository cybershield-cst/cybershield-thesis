"""Request validation and pure helpers of the API routers. Endpoint behaviour against a
real Postgres database belongs in the integration tests."""
import time
import uuid
from datetime import UTC, datetime, timedelta

import pyotp
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.modules import names
from app.modules.account import router as account
from app.modules.auth import router as auth
from app.modules.folders import router as folders
from app.modules.forensics import router as forensics
from app.modules.sharing import router as sharing
from app.modules.transfers import router as transfers
from app.security import kdf

FUTURE = datetime.now(UTC) + timedelta(days=7)


# --- names ------------------------------------------------------------------------

@pytest.mark.parametrize("raw, clean", [
    ("photo.jpg", "photo.jpg"), ("  photo.jpg ", "photo.jpg"),
    ("../../etc/passwd", "passwd"), ("C:\\Users\\x\\photo.jpg", "photo.jpg"), ("Šarūnas 2026.png", "Šarūnas 2026.png"),
])
def test_clean_name_keeps_only_the_bare_name(raw, clean):
    assert names.clean_name(raw) == clean


@pytest.mark.parametrize("bad", ["", "   ", ".", "..", "folder/", "a\nb", "tab\there", "nul\x00"])
def test_clean_name_rejects_bad_names(bad):
    with pytest.raises(ValueError):
        names.clean_name(bad)


# --- auth ---------------------------------------------------------------------------

def test_credentials_need_a_valid_email_and_12_char_password():
    auth.Credentials(email="a@b.com", password="x" * 12)
    for kwargs in ({"email": "nope", "password": "x" * 12}, {"email": "a@b.com", "password": "x" * 11},
                   {"email": "a@b.com", "password": "x" * 257}):
        with pytest.raises(ValidationError):
            auth.Credentials(**kwargs)


@pytest.mark.parametrize("model, extra", [
    (auth.MfaVerify, {"mfa_token": "t"}),
    (auth.PasswordReset, {"email": "a@b.com", "recovery_key": "k", "new_password": "x" * 12}),
])
def test_second_factor_must_be_exactly_one(model, extra):
    model(**extra, code="123456")
    model(**extra, recovery_code="ABCDE-12345")
    with pytest.raises(ValidationError):
        model(**extra)
    with pytest.raises(ValidationError):
        model(**extra, code="123456", recovery_code="ABCDE-12345")
    with pytest.raises(ValidationError):
        model(**extra, code="12345a")


def test_recovery_codes_are_normalised_and_bound_to_the_account():
    assert auth._normalise_recovery(" abcde-fg0O1 ") == "ABCDEFG"  # 0/O/1 aren't in the alphabet
    u1, u2 = uuid.uuid4(), uuid.uuid4()
    assert auth._recovery_hash(u1, "abcde-fghjk") == auth._recovery_hash(u1, "ABCDEFGHJK")
    assert auth._recovery_hash(u1, "ABCDE-FGHJK") != auth._recovery_hash(u2, "ABCDE-FGHJK")


def test_new_recovery_key_format():
    key = auth.new_recovery_key()
    groups = key.split("-")
    assert len(groups) == 6 and all(len(g) == 5 for g in groups)
    assert set(key.replace("-", "")) <= set(auth._RECOVERY_ALPHABET)
    assert key != auth.new_recovery_key()


def test_recovery_kek_ignores_formatting():
    assert auth._recovery_kek("abcde-fghjk") == auth._recovery_kek("ABCDEFGHJK")
    assert auth._recovery_kek("ABCDEFGHJK") != auth._recovery_kek("ABCDEFGHJM")


def test_totp_accepts_the_current_and_neighbour_steps_only():
    secret = pyotp.random_base32()
    totp = pyotp.TOTP(secret)
    now = int(time.time() // totp.interval)
    assert auth._matching_totp_step(secret, totp.at(now * totp.interval)) == now
    assert auth._matching_totp_step(secret, totp.at((now - 1) * totp.interval)) == now - 1
    assert auth._matching_totp_step(secret, totp.at((now + 1) * totp.interval)) == now + 1
    old = totp.at((now - 3) * totp.interval)
    if old not in {totp.at(s * totp.interval) for s in (now - 1, now, now + 1)}:
        assert auth._matching_totp_step(secret, old) is None


def test_user_kek_depends_on_password_and_salt():
    salt = kdf.new_salt()
    assert auth._user_kek("password one", salt) == auth._user_kek("password one", salt)
    assert auth._user_kek("password one", salt) != auth._user_kek("password two", salt)


def test_profile_cleans_text_and_validates_urls():
    p = auth.Profile(creator_name="  Ana  ", copyright_notice="   ", website="https://ana.lt")
    assert p.creator_name == "Ana" and p.copyright_notice is None
    assert p.report_recipient == "masked" and p.ai_training == "notAllowed"
    for bad in ({"website": "javascript:alert(1)"}, {"ai_policy_url": "ftp://x"}, {"creator_name": "a\nb"},
                {"ai_training": "maybe"}, {"report_recipient": "everyone"}, {"creator_name": "x" * 201}):
        with pytest.raises(ValidationError):
            auth.Profile(**bad)


def test_profile_fields_are_the_column_whitelist():
    assert "creator_name" in auth.PROFILE_FIELDS and "password_hash" not in auth.PROFILE_FIELDS


# --- account ------------------------------------------------------------------------

def test_name_update_is_cleaned():
    assert account.NameUpdate(display_name="  Ana ").display_name == "Ana"
    assert account.NameUpdate(display_name="  ").display_name is None
    with pytest.raises(ValidationError):
        account.NameUpdate(display_name="a\tb")


def test_password_change_rules():
    account.PasswordChange(current_password="old", new_password="x" * 12, code="123456")
    with pytest.raises(ValidationError):
        account.PasswordChange(current_password="old", new_password="short", code="123456")
    with pytest.raises(ValidationError):
        account.PasswordChange(current_password="old", new_password="x" * 12, code="12345")


def test_check_password():
    acct = {"password_hash": auth.hasher.hash("right password")}
    account._check_password(acct, "right password")
    with pytest.raises(HTTPException) as e:
        account._check_password(acct, "wrong")
    assert e.value.status_code == 401
    with pytest.raises(HTTPException):
        account._check_password({"password_hash": "not-a-hash"}, "x")


def test_check_code_without_mfa_is_refused():
    with pytest.raises(HTTPException) as e:
        account._check_code(None, {"mfa_secret": None, "user_id": "u"}, "123456")
    assert e.value.detail == "Invalid authenticator code"


# --- folders / transfers --------------------------------------------------------------

def test_folder_names_are_cleaned():
    assert folders.FolderCreate(name=" Weddings ").name == "Weddings"
    assert folders.FolderUpdate(name=None).name is None
    assert folders.FolderUpdate(parent_id="root").parent_id == "root"
    with pytest.raises(ValidationError):
        folders.FolderCreate(name="..")


def test_owned_folder_root_needs_no_lookup():
    folders.owned_folder(None, None, {"user_id": "u"})  # no db call for the root


def test_package_create_rules():
    p = transfers.PackageCreate(file_name="dir/photo.jpg", file_size_bytes=10)
    assert p.file_name == "photo.jpg" and not p.rights_confirmed and not p.accept_terms and p.watermark_enabled
    p_off = transfers.PackageCreate(file_name="dir/photo.jpg", file_size_bytes=10, watermark_enabled=False)
    assert not p_off.watermark_enabled
    for bad in ({"file_size_bytes": 0}, {"file_size_bytes": transfers.MAX_FILE_BYTES + 1}, {"file_name": "\x07"}):
        with pytest.raises(ValidationError):
            transfers.PackageCreate(**{"file_name": "a.jpg", "file_size_bytes": 10, **bad})


def test_package_update_rules():
    assert transfers.PackageUpdate(file_name="x/y.png").file_name == "y.png"
    assert transfers.PackageUpdate().file_name is None
    assert transfers.PackageUpdate(watermark_enabled=False).watermark_enabled is False
    assert transfers.PackageUpdate(watermark_enabled=True).watermark_enabled is True
    assert transfers.PackageUpdate().watermark_enabled is None


# --- sharing --------------------------------------------------------------------------

def share(**kw):
    return sharing.ShareCreate(**{"package_id": uuid.uuid4(), "recipient_email": "c@mail.com", "expires_at": FUTURE, **kw})


def test_share_create_defaults_and_limits():
    s = share()
    assert (s.max_downloads, s.mode, s.proof_px, s.email_link) == (3, "original", 1200, True)
    for ok_px in (800, 1200, 1600, 2500, 5000):
        assert share(proof_px=ok_px).proof_px == ok_px
    for bad in ({"max_downloads": 0}, {"max_downloads": 101}, {"proof_px": 1000}, {"mode": "thumbnail"},
                {"recipient_email": "nope"}):
        with pytest.raises(ValidationError):
            share(**bad)


def test_share_targets_exactly_one_file_or_folder():
    sharing.ShareCreate(folder_id=uuid.uuid4(), recipient_email="c@mail.com", expires_at=FUTURE)
    with pytest.raises(ValidationError):
        sharing.ShareCreate(recipient_email="c@mail.com", expires_at=FUTURE)
    with pytest.raises(ValidationError):
        share(folder_id=uuid.uuid4())


def test_share_update_only_allows_revoke_and_release():
    sharing.ShareUpdate(status="REVOKED", mode="original")
    with pytest.raises(ValidationError):
        sharing.ShareUpdate(status="ACTIVE")
    with pytest.raises(ValidationError):
        sharing.ShareUpdate(mode="proof")  # no downgrade


def test_recipient_request_bodies():
    with pytest.raises(ValidationError):
        sharing.ClaimBody(token="short")
    with pytest.raises(ValidationError):
        sharing.VerifyBody(token="t" * 43, code="12345")
    assert sharing.ItemBody(token="t" * 43, download_token="d").package_id is None


def test_share_helpers():
    assert sharing._mask("client@mail.com") == "c***@mail.com"
    assert sharing._link("tok") == "http://frontend.test/share/#tok"
    assert sharing._describe("Wedding", 1, True) == 'the folder "Wedding" (1 file)'
    assert sharing._describe(None, 3, True) == 'the folder "files" (3 files)'
    assert sharing._describe("bride.jpg", 1, False) == "bride.jpg"
    assert sharing._otp_hash("s", "123456") != sharing._otp_hash("s2", "123456")
    assert sharing._gone().status_code == 410


def test_share_item_keys_wrap_and_unwrap_with_the_token():
    priv, pub = kdf.generate_keypair()
    dek = kdf.new_dek()
    pkg = {"package_id": "p1", "sealed_dek": kdf.seal(pub, dek, kdf.package_aad("p1"))}
    assert sharing._open_deks(priv, [pkg]) == [("p1", dek)]
    [item] = sharing._wrap_items("s1", "token-" + "x" * 40, [("p1", dek)])
    wrapped = {"package_id": "p1", "wrapped_dek": item["wrapped"]}
    assert sharing._unwrap("token-" + "x" * 40, "s1", wrapped) == dek
    from cryptography.exceptions import InvalidTag
    with pytest.raises(InvalidTag):
        sharing._unwrap("another-token-" + "x" * 30, "s1", wrapped)


def test_unwrap_rejects_a_key_bound_to_the_share_only():
    """The pre-gallery binding (share id alone) is no longer accepted."""
    from cryptography.exceptions import InvalidTag
    token, dek = "token-" + "x" * 40, kdf.new_dek()
    share_only = kdf.encrypt(sharing._share_kek(token), dek, aad=b"share:s1")
    with pytest.raises(InvalidTag):
        sharing._unwrap(token, "s1", {"package_id": "p1", "wrapped_dek": share_only})


def test_send_email_without_an_api_key_only_logs(caplog):
    assert sharing._send_email("c@mail.com", "subject", "text", "<p>html</p>", dev_log="dev message") is True
    assert "dev message" in caplog.text


def test_email_link_text(monkeypatch):
    sent = {}
    monkeypatch.setattr(sharing, "_send_email", lambda to, subject, text, html, dev_log: sent.update(
        to=to, subject=subject, text=text, html=html) or True)
    assert sharing._email_link("c@mail.com", "http://x/share#t", "ana@<b>.com", "bride.jpg",
                               datetime(2026, 1, 2, 15, 30, tzinfo=UTC))
    assert sent["subject"] == "ana@<b>.com sent you bride.jpg"
    assert "02 Jan 2026, 15:30 UTC" in sent["text"]
    assert "ana@&lt;b&gt;.com" in sent["html"]  # user text is escaped in HTML


def test_send_code_failure_is_a_502(monkeypatch):
    monkeypatch.setattr(sharing, "_send_email", lambda *a, **k: False)
    with pytest.raises(HTTPException) as e:
        sharing._send_code("c@mail.com", "123456", "bride.jpg")
    assert e.value.status_code == 502


# --- forensics ---------------------------------------------------------------------------

def test_report_storage_key():
    assert forensics._report_key("u", "r") == "reports/u/r.json.enc"


def test_recent_traces_are_kept_in_redis_encrypted_and_per_owner():
    from app.security import keystore, recent_traces
    result = {"analysis": {"report_id": "r1"}, "recipient_email": "client@mail.com"}
    forensics._remember("u", result)
    # Outlives this process (bugs.md #35), for an hour, and isn't readable in Redis
    assert 0 < keystore._redis.ttl("recent_trace:u:r1") <= recent_traces.RECENT_TTL_S
    assert b"client@mail.com" not in keystore._redis.get("recent_trace:u:r1")
    assert forensics._get_recent_trace("u", "r1") == result
    with pytest.raises(HTTPException) as e:
        forensics._get_recent_trace("someone-else", "r1")
    assert e.value.status_code == 404
    recent_traces.forget("u")
    assert recent_traces.recall("u", "r1") is None


def test_save_report_title_limit():
    forensics.SaveReport(report_id=uuid.uuid4(), title="x" * 200)
    with pytest.raises(ValidationError):
        forensics.SaveReport(report_id=uuid.uuid4(), title="x" * 201)


def test_list_packages_supports_limit_and_offset():
    executed = {}

    class DummyResult:
        def mappings(self):
            return self

        def all(self):
            return []

    class DummyDb:
        def execute(self, stmt, params):
            executed["query"] = str(stmt)
            executed["params"] = params
            return DummyResult()

    db = DummyDb()
    user = {"user_id": uuid.uuid4()}
    transfers.list_packages(folder_id=None, limit=25, offset=50, user=user, db=db)
    assert "ORDER BY p.created_at DESC, p.package_id DESC LIMIT :limit OFFSET :offset" in executed["query"]
    assert executed["params"]["limit"] == 25
    assert executed["params"]["offset"] == 50



def test_email_template_uses_app_design_and_escapes_text():
    from app.modules.sharing import email_templates as tpl

    page = tpl.render(tpl.Email(
        preheader="pre <x>", eyebrow="Secure share", heading="<b>ana</b> sent you a.jpg",
        paragraphs=["p & q"], code="123456", button=("Open", 'https://x/s#t"><script>'),
        details=[("From", "<ana>")], note="watermarked"))
    assert page.startswith("<!doctype html>")
    assert tpl.BLUE == "#0000ff"
    assert tpl.BLUE in page
    assert tpl.BORDER in page  # app accent + hairlines
    assert f'src="cid:{tpl.LOGO_CID}"' in page  # shield mark via inline CID attachment
    assert tpl.FONTS_URL in page
    assert "12px/1.4" in page
    assert "11px/1.4" not in page
    for expected in ("123456", "Open", "watermarked", "&lt;b&gt;ana&lt;/b&gt;", "p &amp; q"):
        assert expected in page
    for forbidden in ("<script>", "<b>ana</b>", "<ana>"):
        assert forbidden not in page


def test_code_email_uses_template(monkeypatch):
    sent = {}
    monkeypatch.setattr(sharing, "_send_email", lambda to, subject, text, html, dev_log: sent.update(
        subject=subject, html=html) or True)
    sharing._send_code("c@mail.com", "654321", "bride.jpg")
    assert sent["subject"] == "654321 is your CyberShield verification code"
    assert "654321" in sent["html"] and "Verification code" in sent["html"]


def test_send_email_includes_inline_logo_attachment(monkeypatch):
    from app.modules.sharing import email_templates as tpl

    captured = {}
    monkeypatch.setattr(sharing.settings, "resend_api_key", __import__("pydantic").SecretStr("re_test"))
    monkeypatch.setattr(sharing.resend.Emails, "send", lambda payload: captured.update(payload))
    html = tpl.render(tpl.Email(preheader="p", eyebrow="e", heading="h"))
    assert sharing._send_email("c@mail.com", "subj", "text", html) is True
    assert captured["attachments"] == [dict(tpl.logo_attachment())]
    assert captured["attachments"][0]["content_id"] == tpl.LOGO_CID


def test_email_heading_keeps_file_names_exact():
    assert sharing._as_heading("iPhone_export.zip") == "iPhone_export.zip"
    assert sharing._as_heading("eBook.pdf") == "eBook.pdf"
    assert sharing._as_heading(sharing._describe("Holiday", 2, True)) == 'The folder "Holiday" (2 files)'


def test_send_email_failure_does_not_log_the_subject(monkeypatch, caplog):
    class Boom(sharing.resend.exceptions.ResendError):
        def __init__(self):
            Exception.__init__(self, "boom")

    def fail(_payload):
        raise Boom()

    monkeypatch.setattr(sharing.settings, "resend_api_key", __import__("pydantic").SecretStr("re_test"))
    monkeypatch.setattr(sharing.resend.Emails, "send", fail)
    assert sharing._send_email("client@mail.com", "483920 is your CyberShield verification code", "t", "h") is False
    assert "483920" not in caplog.text and "client@mail.com" not in caplog.text
    assert "c***@mail.com" in caplog.text

def test_share_image_name_matches_supported_formats_and_excludes_gif():
    for ok_name in ("a.jpg", "b.JPEG", "c.png", "d.webp", "e.tif", "f.TIFF", "g.bmp", "h.heic", "i.heif", "j.mpo"):
        assert sharing.IMAGE_NAME.search(ok_name), ok_name
    for bad_name in ("anim.gif", "doc.pdf", "note.txt"):
        assert not sharing.IMAGE_NAME.search(bad_name), bad_name


def test_validate_package_mode_requires_watermark_for_proof():
    sharing._validate_package_mode({"file_name": "a.jpg", "watermark_enabled": True}, "proof")
    sharing._validate_package_mode({"file_name": "a.jpg", "watermark_enabled": False}, "original")
    with pytest.raises(HTTPException) as e:
        sharing._validate_package_mode({"file_name": "a.jpg", "watermark_enabled": False}, "proof")
    assert e.value.status_code == 422


# --- saved trace reports ------------------------------------------------------------

@pytest.mark.parametrize("trace, recipient", [
    ({"found": True, "mode": "original", "recipient_email": "c@x.com"}, "c@x.com"),
    ({"found": True, "mode": "vault_original", "visual_only": True,
      "recipient_email": "None (unwatermarked vault original)"}, None),
    ({"found": True, "visual_only": True, "recipient_email": "placeholder"}, None),
    ({"found": False, "reason": "no mark"}, None),
])
def test_saved_report_recipient_is_null_for_vault_matches(trace, recipient):
    assert forensics._report_recipient(trace) == recipient


@pytest.mark.parametrize("name, enabled, watermarked", [
    ("a.jpg", True, True), ("a.jpg", False, False), ("a.pdf", True, False), ("a.png", None, True),
])
def test_recipient_item_says_whether_its_copy_is_watermarked(name, enabled, watermarked):
    row = {"package_id": "p", "file_name": name, "file_size_bytes": 1, "downloads_left": 1, "watermark_enabled": enabled}
    item = sharing._recipient_item(row)
    assert item["watermarked"] is watermarked
    assert "watermark_enabled" not in item
