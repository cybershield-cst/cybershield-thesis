"""The API shell: routes that don't need a database. The client is created without
`with`, so the lifespan (and its cleanup loop, which needs Postgres) doesn't start."""
from fastapi.testclient import TestClient

from app.main import app
from app.terms import TERMS_VERSION

client = TestClient(app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok", "version": "unknown"}


def test_health_reports_the_build_commit(monkeypatch):
    import app.main as main
    sha = "0123456789abcdef0123456789abcdef01234567"
    monkeypatch.setattr(main, "BUILD_SHA", sha)
    assert client.get("/health").json() == {"status": "ok", "version": sha}


def test_readiness_probe_healthy(monkeypatch):
    from unittest.mock import MagicMock

    from app.db import get_db

    monkeypatch.setattr("app.main.keystore.is_healthy", lambda: True)
    mock_db = MagicMock()
    mock_db.execute.return_value.scalar.return_value = 1
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        r = client.get("/health/ready")
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "ready"
        assert data["database"] is True
    finally:
        app.dependency_overrides.pop(get_db, None)



def test_readiness_probe_degraded_when_db_down():
    from unittest.mock import MagicMock

    from app.db import get_db

    mock_db = MagicMock()
    mock_db.execute.side_effect = Exception("DB connection timeout")
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        r = client.get("/health/ready")
        assert r.status_code == 503
        data = r.json()
        assert data["status"] == "degraded"
        assert data["database"] is False
    finally:
        app.dependency_overrides.pop(get_db, None)



def test_security_headers_on_every_response():
    for path in ("/health", "/auth/me"):
        h = client.get(path).headers
        assert h["X-Content-Type-Options"] == "nosniff"
        assert h["X-Frame-Options"] == "DENY"
        assert h["Referrer-Policy"] == "no-referrer"


def test_cors_allows_only_the_frontend_with_credentials():
    ok = client.options("/health", headers={"Origin": "http://frontend.test", "Access-Control-Request-Method": "GET"})
    assert ok.headers["access-control-allow-origin"] == "http://frontend.test"
    assert ok.headers["access-control-allow-credentials"] == "true"
    bad = client.options("/health", headers={"Origin": "http://evil.test", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in bad.headers


def test_private_routes_need_a_session():
    for method, path in (("get", "/auth/me"), ("get", "/auth/profile"), ("get", "/account"),
                         ("get", "/transfers"), ("get", "/folders"), ("get", "/forensics/reports")):
        r = getattr(client, method)(path)
        assert r.status_code == 401, path
        assert r.json()["detail"] == "Not authenticated"


def test_expired_or_forged_cookie_is_refused():
    r = TestClient(app, cookies={"cst_session": "not-a-jwt"}).get("/auth/me")
    assert r.status_code == 401 and r.json()["detail"] == "Invalid or expired token"


def test_logout_always_succeeds_and_clears_the_cookie():
    r = TestClient(app, cookies={"cst_session": "garbage"}).post("/auth/logout")
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert 'cst_session=""' in r.headers["set-cookie"]


def test_request_validation_happens_before_any_work():
    assert client.post("/auth/register", json={"email": "bad", "password": "short"}).status_code == 422
    assert client.post("/auth/mfa/verify", json={"mfa_token": "t"}).status_code == 422
    assert client.post("/shares/claim", json={"token": "short"}).status_code == 422


def test_terms_version_is_a_date():
    from datetime import date
    date.fromisoformat(TERMS_VERSION)


def test_renewed_cookie_propagated_to_direct_response():
    import uuid
    from datetime import timedelta
    from unittest.mock import MagicMock

    from fastapi import Depends, Response

    from app.db import get_db
    from app.modules.auth import tokens
    from app.security import keystore

    uid = uuid.uuid4()
    # Expiring token (< 30m remaining of 60m TTL)
    token, jti = tokens.issue(uid, "session", timedelta(minutes=10))
    keystore.put(jti, b"private", 600, owner=str(uid))

    mock_db = MagicMock()
    mock_db.execute.return_value.mappings.return_value.first.return_value = {
        "user_id": uid, "email": "renew@app.test", "is_admin": False, "suspended_by_admin": False
    }
    app.dependency_overrides[get_db] = lambda: mock_db

    @app.get("/_test_direct_response_route")
    def _test_route(u: dict = Depends(tokens.current_user)):
        return Response(content="raw bytes", media_type="text/plain")

    @app.delete("/_test_direct_204_route", status_code=204)
    def _test_204_route(u: dict = Depends(tokens.current_user)):
        return Response(status_code=204)

    try:
        # Expiring session accessing direct Response gets renewed cookie
        r = TestClient(app, cookies={"cst_session": token}).get("/_test_direct_response_route")
        assert r.status_code == 200
        assert r.text == "raw bytes"
        assert "set-cookie" in r.headers
        assert "cst_session=" in r.headers["set-cookie"]

        # Expiring session accessing direct 204 Response gets renewed cookie
        r_204 = TestClient(app, cookies={"cst_session": token}).delete("/_test_direct_204_route")
        assert r_204.status_code == 204
        assert "set-cookie" in r_204.headers
        assert "cst_session=" in r_204.headers["set-cookie"]

        # Non-expiring session does not get set-cookie
        fresh_token, fresh_jti = tokens.issue(uid, "session", timedelta(minutes=50))
        keystore.put(fresh_jti, b"private", 3000, owner=str(uid))
        r2 = TestClient(app, cookies={"cst_session": fresh_token}).get("/_test_direct_response_route")
        assert r2.status_code == 200
        assert "set-cookie" not in r2.headers
    finally:
        app.dependency_overrides.pop(get_db, None)
        keystore.reset()

