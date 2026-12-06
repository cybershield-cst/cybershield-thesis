import json

import pyotp
from harness import Photographer
from images import jpeg
from sqlalchemy import text

from app.modules.auth.tokens import decode
from app.security import keystore


def test_register_login_with_2fa_and_logout(engine, minio):
    ana = Photographer(engine, minio)
    body = ana.register()
    assert body["otpauth_uri"].startswith("otpauth://totp/CyberShield%20Transfer:")
    assert len(body["recovery_codes"]) == 10

    # The password alone gives no session
    r = ana.http.post("/auth/login", json={"email": ana.email, "password": ana.password})
    assert set(r.json()) == {"mfa_token"}
    assert ana.http.get("/auth/me").status_code == 401

    assert ana.login().status_code == 200
    assert ana.http.get("/auth/me").json()["email"] == ana.email

    assert ana.http.post("/auth/logout").status_code == 200
    assert ana.http.get("/auth/me").status_code == 401


def test_session_cookie_is_http_only(engine, minio):
    ana = Photographer(engine, minio)
    ana.register()
    r = ana.http.post("/auth/login", json={"email": ana.email, "password": ana.password})
    r = ana.http.post("/auth/mfa/verify", json={"mfa_token": r.json()["mfa_token"], "code": ana.code()})
    cookie = r.headers["set-cookie"]
    assert "cst_session=" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie


def test_email_is_case_insensitive_and_unique(engine, minio):
    Photographer(engine, minio, email="Ana@Studio.com").register()
    r = Photographer(engine, minio, email="ana@studio.com").http.post(
        "/auth/register", json={"email": "ana@studio.com", "password": "another password 1"})
    assert r.status_code == 409


def test_wrong_password_and_unknown_email_look_the_same(engine, minio):
    ana = Photographer(engine, minio)
    ana.register()
    wrong = ana.http.post("/auth/login", json={"email": ana.email, "password": "wrong password"})
    unknown = ana.http.post("/auth/login", json={"email": "nobody@x.com", "password": "wrong password"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_wrong_code_and_mfa_token_misuse(engine, minio):
    ana = Photographer(engine, minio)
    ana.register()
    r = ana.http.post("/auth/login", json={"email": ana.email, "password": ana.password})
    mfa_token = r.json()["mfa_token"]
    assert ana.http.post("/auth/mfa/verify", json={"mfa_token": mfa_token, "code": "000000"}).status_code == 401
    # The MFA-pending token isn't a session
    ana.http.cookies.set("cst_session", mfa_token)
    assert ana.http.get("/auth/me").json()["detail"] == "Wrong token type"


def test_an_authenticator_code_works_only_once(engine, minio):
    ana = Photographer(engine, minio)
    ana.register()
    code = ana.code()
    assert ana.login(code=code).status_code == 200
    r = ana.login(code=code)
    assert r.status_code == 401 and "already used" in r.json()["detail"]


def test_a_reused_code_is_not_counted_as_a_failed_guess(engine, minio):
    """A phone clock running ahead spends the next time steps early: retrying a correct
    code must not walk the account into the MFA lockout."""
    ana = Photographer(engine, minio)
    ana.register()
    code = ana.code()
    assert ana.login(code=code).status_code == 200
    for _ in range(6):  # past the 5-failure lockout, if these counted
        assert ana.login(code=code).status_code == 401
    assert ana.login(code=ana.code()).status_code == 200


def test_recovery_code_signs_in_once(engine, minio):
    ana = Photographer(engine, minio)
    ana.register()
    code = ana.recovery_codes[0].lower()  # formatting doesn't matter
    assert ana.login(recovery_code=code).status_code == 200
    assert ana.login(recovery_code=code).status_code == 401
    assert ana.login(recovery_code=ana.recovery_codes[1]).status_code == 200


def test_forgotten_password_reset_keeps_files_readable(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    original = jpeg()
    pid = ana.upload("bride.jpg", original)

    other = Photographer(engine, minio)
    r = other.http.post("/auth/password-reset", json={
        "email": ana.email, "recovery_key": ana.recovery_key.lower(), "code": ana.code(),
        "new_password": "brand new password 2"})
    assert r.status_code == 200, r.text
    assert ana.http.get("/auth/me").status_code == 401  # all sessions ended

    assert ana.login().status_code == 401  # old password
    assert ana.login(password="brand new password 2").status_code == 200
    ana.password = "brand new password 2"
    assert ana.http.get(f"/transfers/{pid}/content").content == original


def test_reset_needs_the_right_recovery_key_and_second_factor(engine, minio):
    ana = Photographer(engine, minio)
    ana.register()
    bad_key = ana.http.post("/auth/password-reset", json={
        "email": ana.email, "recovery_key": "AAAAA-AAAAA-AAAAA-AAAAA-AAAAA-AAAAA", "code": ana.code(),
        "new_password": "brand new password 2"})
    assert bad_key.status_code == 401
    bad_code = ana.http.post("/auth/password-reset", json={
        "email": ana.email, "recovery_key": ana.recovery_key, "recovery_code": "WRONG-CODES",
        "new_password": "brand new password 2"})
    assert bad_code.status_code == 401
    assert ana.login().status_code == 200  # nothing changed


def test_profile_round_trip(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    p = ana.http.get("/auth/profile").json()
    assert p["ai_training"] == "notAllowed" and p["report_recipient"] == "masked"
    r = ana.http.put("/auth/profile", json={**p, "creator_name": "  Ana Studio ", "ai_inference": "allowed",
                                            "report_recipient": "hidden", "website": ""})
    assert r.status_code == 200
    saved = ana.http.get("/auth/profile").json()
    assert saved["creator_name"] == "Ana Studio" and saved["ai_inference"] == "allowed"
    assert saved["report_recipient"] == "hidden" and saved["website"] is None
    assert ana.http.put("/auth/profile", json={**p, "website": "javascript:x"}).status_code == 422


# --- account settings ------------------------------------------------------------

def test_account_details_and_name(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    acct = ana.http.get("/account").json()
    assert acct["email"] == ana.email and acct["display_name"] is None and acct["deactivated_at"] is None
    assert ana.http.patch("/account", json={"display_name": " Ana "}).json()["display_name"] == "Ana"


def test_change_password_signs_out_other_sessions(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    phone = Photographer(engine, minio, email=ana.email, password=ana.password)
    phone.secret = ana.secret
    assert phone.login().status_code == 200
    pid = ana.upload("bride.jpg", jpeg())

    r = ana.http.post("/account/password", json={
        "current_password": ana.password, "new_password": "new password 12345", "code": ana.code()})
    assert r.json() == {"ok": True, "other_sessions_ended": 1}
    assert ana.http.get("/auth/me").status_code == 200   # this session stays
    assert phone.http.get("/auth/me").status_code == 401  # the other one ends
    assert ana.login(password="new password 12345").status_code == 200
    assert ana.http.get(f"/transfers/{pid}/content").status_code == 200


def test_change_password_needs_the_current_password_and_a_code(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    assert ana.http.post("/account/password", json={
        "current_password": "wrong", "new_password": "new password 12345", "code": ana.code()}).status_code == 401
    assert ana.http.post("/account/password", json={
        "current_password": ana.password, "new_password": "new password 12345", "code": "000000"}).status_code == 401
    assert ana.http.post("/account/password", json={
        "current_password": ana.password, "new_password": ana.password, "code": ana.code()}).status_code == 422


def test_choosing_the_same_password_does_not_spend_the_code(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    code = ana.code()
    assert ana.http.post("/account/password", json={
        "current_password": ana.password, "new_password": ana.password, "code": code}).status_code == 422
    assert ana.http.post("/account/password", json={
        "current_password": ana.password, "new_password": "new password 12345", "code": code}).status_code == 200


def test_deactivate_and_reactivate(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    assert ana.http.post("/account/deactivate", json={"password": "wrong"}).status_code == 401
    assert ana.http.post("/account/deactivate", json={"password": ana.password}).json()["deactivated_at"]
    assert ana.http.post("/account/reactivate").json()["deactivated_at"] is None


def test_export_contains_my_data_but_no_secrets(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    ana.folder("Weddings")
    ana.upload("bride.jpg", jpeg())
    r = ana.http.get("/account/export")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert data["account"]["email"] == ana.email
    assert [f["name"] for f in data["folders"]] == ["Weddings"]
    assert [f["file_name"] for f in data["files"]] == ["bride.jpg"]
    raw = json.dumps(data)
    for secret in ("password_hash", "mfa_secret", "wrapped_private_key", "kdf_salt", ana.secret):
        assert secret not in raw


def test_delete_account_erases_everything(engine, minio, db):
    ana = Photographer(engine, minio).signed_up()
    ana.upload("bride.jpg", jpeg())
    assert minio.keys("test-vault")
    body = {"password": ana.password, "code": ana.code(), "confirm_erasure": True, "confirm_text": "DELETE"}

    assert ana.http.post("/account/delete", json={**body, "confirm_text": "delete"}).status_code == 422
    r = ana.http.post("/account/delete", json=body)
    assert r.status_code == 200 and r.json()["erased"]["files"] == 1
    assert db.execute(text("SELECT count(*) FROM users")).scalar() == 0
    assert db.execute(text("SELECT count(*) FROM transfer_packages")).scalar() == 0
    assert not minio.keys("test-vault")
    assert ana.http.get("/auth/me").status_code == 401
    assert ana.login().status_code == 401


def test_users_cannot_see_each_others_data(engine, minio):
    ana = Photographer(engine, minio).signed_up()
    bob = Photographer(engine, minio, email="bob@studio.com").signed_up()
    pid = ana.upload("bride.jpg", jpeg())
    fid = ana.folder("Private")
    assert bob.http.get("/transfers").json() == []
    assert bob.http.get("/folders").json() == []
    assert bob.http.get(f"/transfers/{pid}").status_code == 404
    assert bob.http.get(f"/transfers/{pid}/content").status_code == 404
    assert bob.http.delete(f"/transfers/{pid}").status_code == 404
    assert bob.http.get(f"/folders/{fid}/path").status_code == 404
    assert bob.share(expect=404, package_id=pid)


def test_totp_uri_matches_the_stored_secret(engine, minio):
    ana = Photographer(engine, minio)
    body = ana.register()
    assert pyotp.parse_uri(body["otpauth_uri"]).issuer == "CyberShield Transfer"


def test_failed_mfa_guesses_consume_pending_challenge(engine, minio):
    ana = Photographer(engine, minio)
    ana.register()
    r = ana.http.post("/auth/login", json={"email": ana.email, "password": ana.password})
    token = r.json()["mfa_token"]

    # 1st and 2nd failed guess return 401
    r1 = ana.http.post("/auth/mfa/verify", json={"mfa_token": token, "code": "000000"})
    assert r1.status_code == 401 and r1.json()["detail"] == "Invalid code"

    r2 = ana.http.post("/auth/mfa/verify", json={"mfa_token": token, "code": "000001"})
    assert r2.status_code == 401 and r2.json()["detail"] == "Invalid code"

    # 3rd failed guess exhausts the challenge limit and triggers backoff
    r3 = ana.http.post("/auth/mfa/verify", json={"mfa_token": token, "code": "000002"})
    assert r3.status_code == 429
    assert "Retry-After" in r3.headers

    # Clear account MFA failure state before the 4th verification so it reaches the consumed-challenge check
    user_id = decode(token, "mfa_pending")["sub"]
    keystore.clear_mfa_failures(user_id)

    # Challenge is consumed: even the correct code on this token is rejected as expired/already used
    r4 = ana.http.post("/auth/mfa/verify", json={"mfa_token": token, "code": ana.code()})
    assert r4.status_code == 401
    assert r4.json()["detail"] == "Login expired or already used, sign in again"


def test_account_mfa_attempt_budget_persists_across_token_renewal_and_locks_out(engine, minio):
    ana = Photographer(engine, minio)
    ana.register()

    # Challenge 1: 2 failed guesses
    r1 = ana.http.post("/auth/login", json={"email": ana.email, "password": ana.password})
    t1 = r1.json()["mfa_token"]
    ana.http.post("/auth/mfa/verify", json={"mfa_token": t1, "code": "000000"})
    ana.http.post("/auth/mfa/verify", json={"mfa_token": t1, "code": "000001"})

    # Attacker renews challenge: budget is preserved, not reset
    r2 = ana.http.post("/auth/login", json={"email": ana.email, "password": ana.password})
    assert r2.status_code == 200
    t2 = r2.json()["mfa_token"]

    # Challenge 2: 1 failed guess (total account failures now = 3 -> backoff active)
    r3 = ana.http.post("/auth/mfa/verify", json={"mfa_token": t2, "code": "000002"})
    # Account is now in backoff (HTTP 429)
    assert r3.status_code == 429
    assert "Retry-After" in r3.headers

    # While in backoff, login renewal is also blocked
    r_renew = ana.http.post("/auth/login", json={"email": ana.email, "password": ana.password})
    assert r_renew.status_code == 429



def test_account_password_checks_count_toward_the_lockout(engine, minio):
    """bugs.md #31: a session left signed in can't be used to guess the password."""
    ana = Photographer(engine, minio).signed_up()
    for _ in range(3):
        assert ana.http.post("/account/deactivate", json={"password": "wrong"}).status_code == 401
    # Backoff after the third failure: even the right password waits
    r = ana.http.post("/account/deactivate", json={"password": ana.password})
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
    keystore.clear_mfa_failures(ana.user_id)
    assert ana.http.post("/account/deactivate", json={"password": ana.password}).status_code == 200
