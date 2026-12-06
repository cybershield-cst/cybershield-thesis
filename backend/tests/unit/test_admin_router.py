"""Unit tests for the admin router and its decomposed metric and health helpers."""

from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.modules.admin.router import (
    UpdateRolePayload,
    UpdateStatusPayload,
    _check_database_health,
    _check_queue_health,
    _check_storage_health,
    _fetch_forensic_metrics,
    _fetch_sharing_metrics,
    _fetch_storage_metrics,
    _fetch_timeline_metrics,
    _fetch_user_metrics,
    _inspect_queue_counts,
    _reactivate_user,
    _read_single_queue_count,
    _require_user_exists,
    _revoke_user_sessions,
    _safe_close_queue_conn,
    _suspend_user,
    _validate_status_target,
    get_admin_users,
    get_metrics,
    get_system_health,
    update_user_role,
    update_user_status,
)


class MockMappingResult:
    def __init__(self, data):
        self._data = data

    def mappings(self):
        return self

    def first(self):
        return self._data

    def fetchall(self):
        return self._data if isinstance(self._data, list) else [self._data]


def test_fetch_user_metrics():
    db = MagicMock()
    db.execute.return_value = MockMappingResult({"total": 10, "active": 8, "deactivated": 2, "admins": 1, "new_today": 0, "new_7d": 3})
    res = _fetch_user_metrics(db)
    assert res["total"] == 10
    assert res["active"] == 8

    # When None returned
    db.execute.return_value = MockMappingResult(None)
    assert _fetch_user_metrics(db) == {}


def test_fetch_storage_metrics():
    db = MagicMock()
    db.execute.return_value = MockMappingResult({"total_files": 5, "total_bytes": 1024, "ready_files": 4, "processing_files": 1, "watermarked_files": 3})
    res = _fetch_storage_metrics(db)
    assert res["total_files"] == 5
    assert res["total_bytes"] == 1024

    db.execute.return_value = MockMappingResult(None)
    assert _fetch_storage_metrics(db) == {}


def test_fetch_sharing_metrics():
    db = MagicMock()
    db.execute.side_effect = [
        MockMappingResult({"total_shares": 12, "active_shares": 10, "inactive_shares": 2}),
        MockMappingResult({"total_downloads": 42}),
    ]
    res = _fetch_sharing_metrics(db)
    assert res["total_shares"] == 12
    assert res["total_downloads"] == 42


def test_fetch_forensic_metrics():
    db = MagicMock()
    db.execute.return_value = MockMappingResult({"total_watermarks": 15, "total_traces": 7, "leaks_identified": 2})
    res = _fetch_forensic_metrics(db)
    assert res["total_watermarks"] == 15
    assert res["leaks_identified"] == 2

    db.execute.return_value = MockMappingResult(None)
    assert _fetch_forensic_metrics(db) == {}


def test_fetch_timeline_metrics():
    db = MagicMock()
    db.execute.return_value = MockMappingResult([
        {"date": "2026-11-01", "label": "Nov 01", "files": 2, "bytes": 500, "shares": 1}
    ])
    res = _fetch_timeline_metrics(db)
    assert len(res) == 1
    assert res[0]["date"] == "2026-11-01"

    # Exception handling
    db.execute.side_effect = Exception("DB connection timeout")
    assert _fetch_timeline_metrics(db) == []


def test_get_metrics():
    db = MagicMock()
    with patch("app.modules.admin.router._fetch_user_metrics", return_value={"total": 5}), \
         patch("app.modules.admin.router._fetch_storage_metrics", return_value={"total_files": 2}), \
         patch("app.modules.admin.router._fetch_sharing_metrics", return_value={"total_shares": 3}), \
         patch("app.modules.admin.router._fetch_forensic_metrics", return_value={"total_watermarks": 1}), \
         patch("app.modules.admin.router._fetch_timeline_metrics", return_value=[]):
        metrics = get_metrics(db)
        assert metrics["users"]["total"] == 5
        assert metrics["storage"]["total_files"] == 2
        assert "timestamp" in metrics


def test_get_admin_users():
    db = MagicMock()
    db.execute.return_value = MockMappingResult([
        {
            "user_id": "u-1",
            "email": "user@example.com",
            "display_name": "Test User",
            "is_admin": False,
            "deactivated_at": None,
            "suspended_by_admin": False,
            "created_at": None,
            "files_count": 3,
            "total_bytes": 1024,
            "shares_count": 2,
        }
    ])
    users = get_admin_users(db)
    assert len(users) == 1
    assert users[0]["user_id"] == "u-1"
    assert users[0]["is_active"] is True


def test_update_user_role_prevent_self_demotion():
    admin = {"user_id": "admin-1"}
    db = MagicMock()
    with pytest.raises(HTTPException) as exc:
        update_user_role("admin-1", UpdateRolePayload(is_admin=False), admin=admin, db=db)
    assert exc.value.status_code == 400
    assert "Cannot revoke your own administrator privileges" in exc.value.detail


def test_update_user_role_not_found():
    admin = {"user_id": "admin-1"}
    db = MagicMock()
    db.execute.return_value.fetchone.return_value = None
    with pytest.raises(HTTPException) as exc:
        update_user_role("u-999", UpdateRolePayload(is_admin=True), admin=admin, db=db)
    assert exc.value.status_code == 404


def test_update_user_role_success():
    admin = {"user_id": "admin-1"}
    db = MagicMock()
    db.execute.return_value.fetchone.return_value = ("u-2",)
    res = update_user_role("u-2", UpdateRolePayload(is_admin=True), admin=admin, db=db)
    assert res == {"status": "ok", "user_id": "u-2", "is_admin": True}
    db.commit.assert_called_once()


def test_validate_status_target():
    admin = {"user_id": "admin-1"}
    # Self suspend forbidden
    with pytest.raises(HTTPException) as exc:
        _validate_status_target("admin-1", False, admin)
    assert exc.value.status_code == 400
    assert "Cannot suspend your own account" in exc.value.detail

    # Self activate ok (e.g. no-op)
    _validate_status_target("admin-1", True, admin)
    # Target other user ok
    _validate_status_target("u-2", False, admin)


def test_require_user_exists():
    db = MagicMock()
    db.execute.return_value.fetchone.return_value = ("u-1",)
    _require_user_exists(db, "u-1")

    db.execute.return_value.fetchone.return_value = None
    with pytest.raises(HTTPException) as exc:
        _require_user_exists(db, "u-999")
    assert exc.value.status_code == 404


def test_revoke_user_sessions():
    with patch("app.security.keystore.end_sessions") as mock_end:
        _revoke_user_sessions("u-1", "Prefix error")
        mock_end.assert_called_once_with("u-1")

    with patch("app.security.keystore.end_sessions", side_effect=RuntimeError("Redis down")):
        with pytest.raises(HTTPException) as exc:
            _revoke_user_sessions("u-1", "Prefix error")
        assert exc.value.status_code == 500
        # The error text (hosts, ports) is logged, not sent to the browser (bugs.md #33)
        assert exc.value.detail.startswith("Prefix error")
        assert "Redis down" not in exc.value.detail


def test_suspend_user():
    db = MagicMock()
    db.execute.return_value.fetchone.return_value = ("u-1",)
    with patch("app.security.keystore.end_sessions"):
        _suspend_user(db, "u-1")
    assert db.commit.called


def test_reactivate_user():
    db = MagicMock()
    db.execute.return_value.fetchone.return_value = ("u-1",)
    with patch("app.security.keystore.end_sessions"):
        _reactivate_user(db, "u-1")
    assert db.commit.called


def test_update_user_status_suspend():
    admin = {"user_id": "admin-1"}
    db = MagicMock()
    with patch("app.modules.admin.router._suspend_user") as mock_suspend, \
         patch("app.security.keystore.mfa_guard"):
        res = update_user_status("u-2", UpdateStatusPayload(is_active=False), admin=admin, db=db)
        mock_suspend.assert_called_once_with(db, "u-2")
        assert res["status"] == "ok"
        assert res["is_active"] is False


def test_update_user_status_reactivate():
    admin = {"user_id": "admin-1"}
    db = MagicMock()
    with patch("app.modules.admin.router._reactivate_user") as mock_reactivate, \
         patch("app.security.keystore.mfa_guard"):
        res = update_user_status("u-2", UpdateStatusPayload(is_active=True), admin=admin, db=db)
        mock_reactivate.assert_called_once_with(db, "u-2")
        assert res["status"] == "ok"
        assert res["is_active"] is True


def test_check_database_health():
    db = MagicMock()
    res = _check_database_health(db)
    assert res["status"] == "connected"
    assert "latency_ms" in res


def test_check_storage_health():
    with patch("app.storage.client.bucket_exists", return_value=True):
        ok, res = _check_storage_health()
        assert ok is True
        assert res["status"] == "connected"

    with patch("app.storage.client.bucket_exists", side_effect=Exception("S3 error")):
        ok, res = _check_storage_health()
        assert ok is False
        assert res["status"] == "unreachable"


def test_read_single_queue_count():
    conn = MagicMock()
    ch = MagicMock()
    conn.channel.return_value = ch
    ch.queue_declare.return_value.method.message_count = 7
    assert _read_single_queue_count(conn, "cst.ingest") == 7

    ch.queue_declare.side_effect = Exception("Queue error")
    assert _read_single_queue_count(conn, "cst.ingest") == 0


def test_inspect_queue_counts():
    conn = MagicMock()
    with patch("app.modules.admin.router._read_single_queue_count", side_effect=[1, 2, 3, 4]):
        stats, total = _inspect_queue_counts(conn)
        assert total == 10
        assert stats["ingest"] == 1
        assert stats["delivery"] == 2


def test_safe_close_queue_conn():
    conn = MagicMock()
    _safe_close_queue_conn(conn)
    conn.close.assert_called_once()

    # Silent exception suppression
    conn.close.side_effect = Exception("Close error")
    _safe_close_queue_conn(conn)
    _safe_close_queue_conn(None)


def test_check_queue_health():
    with patch("app.modules.admin.router.queue_connect"), \
         patch("app.modules.admin.router._inspect_queue_counts", return_value=({"ingest": 1}, 1)):
        ok, res = _check_queue_health()
        assert ok is True
        assert res["status"] == "connected"
        assert res["pending_jobs"] == 1

    with patch("app.modules.admin.router.queue_connect", side_effect=Exception("RabbitMQ unreachable")):
        ok, res = _check_queue_health()
        assert ok is False
        assert res["status"] == "unreachable"


def test_get_system_health():
    db = MagicMock()
    with patch("app.modules.admin.router._check_database_health", return_value={"status": "connected", "latency_ms": 1.2}), \
         patch("app.modules.admin.router._check_storage_health", return_value=(True, {"status": "connected", "latency_ms": 2.5})), \
         patch("app.modules.admin.router._check_queue_health", return_value=(True, {"status": "connected", "latency_ms": 3.1, "pending_jobs": 0, "queues": {}})):
        res = get_system_health(db)
        assert res["status"] == "healthy"
        assert res["database"]["status"] == "connected"

    with patch("app.modules.admin.router._check_database_health", return_value={"status": "connected", "latency_ms": 1.2}), \
         patch("app.modules.admin.router._check_storage_health", return_value=(False, {"status": "unreachable", "latency_ms": 0.0})), \
         patch("app.modules.admin.router._check_queue_health", return_value=(True, {"status": "connected", "latency_ms": 3.1, "pending_jobs": 0, "queues": {}})):
        res = get_system_health(db)
        assert res["status"] == "degraded"


def test_user_id_must_be_a_uuid_and_self_checks_ignore_its_case():
    """bugs.md #32: a non-UUID was a 500 from Postgres, and the admin's own id in upper
    case got past the "not yourself" checks."""
    import uuid

    from fastapi.testclient import TestClient

    from app.main import app
    from app.modules.admin.dependencies import require_admin

    me = uuid.uuid4()
    app.dependency_overrides[require_admin] = lambda: {"user_id": me}
    try:
        client = TestClient(app)
        r = client.post("/admin/users/not-a-uuid/role", json={"is_admin": True})
        assert r.status_code == 422
        r = client.post(f"/admin/users/{str(me).upper()}/role", json={"is_admin": False})
        assert r.status_code == 400
        r = client.post(f"/admin/users/{str(me).upper()}/status", json={"is_active": False})
        assert r.status_code == 400
    finally:
        app.dependency_overrides.pop(require_admin, None)
