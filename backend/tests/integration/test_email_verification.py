"""Email verification end to end (bug H-01): registration emails a fragment link, and
until it is opened CyberShield sends no email that presents the account's address."""
from harness import Photographer, in_days

# pyrefly: ignore[missing-import]
from images import jpeg

from app.modules.sharing.router import VERIFY_TO_EMAIL


def verification_token(outbox, to: str) -> str:
    for msg in reversed(outbox):
        if msg["to"] == to and "/verify-email/#" in msg["text"]:
            return msg["text"].split("/verify-email/#", 1)[1].split()[0]
    raise AssertionError(f"no verification email to {to}")


def share_emails(outbox):
    return [m for m in outbox if "sent you" in m["subject"]]


def unverified(engine, minio):
    return Photographer(engine, minio).signed_up(verified=False)


def test_registration_emails_a_verification_link(engine, minio, outbox):
    ana = Photographer(engine, minio)
    assert ana.register()["verification_email_sent"] is True
    token = verification_token(outbox, ana.email)
    assert ana.login().status_code == 200  # signing in doesn't need verification
    assert token.startswith(f"{ana.user_id}.")
    assert ana.http.get("/auth/me").json()["email_verified"] is False


def test_an_unverified_account_cannot_have_shares_emailed(engine, minio, outbox):
    ana = unverified(engine, minio)
    pid = ana.upload("bride.jpg", jpeg())
    r = ana.http.post("/shares", json={"package_id": pid, "recipient_email": "staff@corp.com",
                                       "expires_at": in_days(7)})
    assert r.status_code == 403 and r.json()["detail"] == VERIFY_TO_EMAIL
    assert ana.http.get(f"/shares?package_id={pid}").json() == []  # nothing was created

    # A link-only share is allowed: CyberShield sends nothing in the sender's name
    share = ana.share(package_id=pid, recipient_email="staff@corp.com", email_link=False)
    assert share["emailed"] is False and "/share/#" in share["link"]
    # A new link for it is returned to the sender, not emailed
    rotated = ana.http.post(f"/shares/{share['share_id']}/rotate").json()
    assert rotated["emailed"] is False and rotated["email_blocked"] == VERIFY_TO_EMAIL
    assert share_emails(outbox) == []


def test_after_verifying_shares_can_be_emailed(engine, minio, outbox):
    ana = unverified(engine, minio)
    token = verification_token(outbox, ana.email)
    assert ana.http.post("/auth/verify-email", json={"token": token}).json() == {"verified": True}
    assert ana.http.get("/auth/me").json()["email_verified"] is True
    # The same link again is fine; anything else is not
    assert ana.http.post("/auth/verify-email", json={"token": token}).status_code == 200
    assert ana.http.post("/auth/verify-email", json={"token": token[:-2] + "xx"}).status_code == 400
    assert ana.http.post("/auth/verify-email", json={"token": "garbage"}).status_code == 400

    pid = ana.upload("bride.jpg", jpeg())
    assert ana.share(package_id=pid, recipient_email="client@mail.com")["emailed"] is True
    (sent,) = share_emails(outbox)
    assert sent["to"] == "client@mail.com" and sent["subject"].startswith(f"{ana.email} sent you")


def test_verification_needs_no_session(engine, minio, outbox):
    ana = unverified(engine, minio)
    token = verification_token(outbox, ana.email)
    other_browser = Photographer(engine, minio, email="someone@else.com")
    assert other_browser.http.post("/auth/verify-email", json={"token": token}).status_code == 200
    assert ana.http.get("/auth/me").json()["email_verified"] is True


def test_resend_is_rate_limited_and_replaces_the_link(engine, minio, outbox, wire_redis):
    ana = unverified(engine, minio)
    first = verification_token(outbox, ana.email)
    r = ana.http.post("/auth/verify-email/resend")  # registration's email started the cooldown
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0

    wire_redis.delete(f"email_verify_cooldown:{ana.user_id}")
    assert ana.http.post("/auth/verify-email/resend").json() == {"verified": False, "sent": True}
    second = verification_token(outbox, ana.email)
    assert second != first
    assert ana.http.post("/auth/verify-email", json={"token": first}).status_code == 400  # replaced
    assert ana.http.post("/auth/verify-email", json={"token": second}).status_code == 200
    assert ana.http.post("/auth/verify-email/resend").json() == {"verified": True, "sent": False}


def test_resend_needs_a_session(engine, minio):
    anon = Photographer(engine, minio)
    assert anon.http.post("/auth/verify-email/resend").status_code == 401
