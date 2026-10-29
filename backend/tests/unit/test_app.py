"""The API shell: routes that don't need a database. The client is created without
`with`, so the lifespan (and its cleanup loop, which needs Postgres) doesn't start."""
from fastapi.testclient import TestClient

from app.main import app
from app.terms import TERMS_VERSION

client = TestClient(app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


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
