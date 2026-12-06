"""Admin router providing platform metrics, user directory, and infrastructure health."""

import logging
import time
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.modules.admin.dependencies import require_admin
from app.queue import connect as queue_connect
from app.security import keystore
from app.storage import client as minio_client

router = APIRouter(dependencies=[Depends(require_admin)])
log = logging.getLogger("cst.admin")


class UpdateRolePayload(BaseModel):
    is_admin: bool


class UpdateStatusPayload(BaseModel):
    is_active: bool


def _fetch_user_metrics(db: Session) -> dict:
    row = db.execute(text("""
        SELECT
            COUNT(*) AS total,
            COUNT(*) FILTER (WHERE deactivated_at IS NULL) AS active,
            COUNT(*) FILTER (WHERE deactivated_at IS NOT NULL) AS deactivated,
            COUNT(*) FILTER (WHERE is_admin = TRUE) AS admins,
            COUNT(*) FILTER (WHERE created_at >= CURRENT_DATE) AS new_today,
            COUNT(*) FILTER (WHERE created_at >= (CURRENT_TIMESTAMP - INTERVAL '7 days')) AS new_7d
        FROM users;
    """)).mappings().first()
    return dict(row) if row else {}


def _fetch_storage_metrics(db: Session) -> dict:
    row = db.execute(text("""
        SELECT
            COUNT(*) AS total_files,
            COALESCE(SUM(file_size_bytes) FILTER (WHERE status = 'READY'), 0) AS total_bytes,
            COUNT(*) FILTER (WHERE status = 'READY') AS ready_files,
            COUNT(*) FILTER (WHERE status = 'PROCESSING') AS processing_files,
            COUNT(*) FILTER (WHERE watermark_enabled = TRUE AND status = 'READY') AS watermarked_files
        FROM transfer_packages;
    """)).mappings().first()
    return dict(row) if row else {}


def _fetch_sharing_metrics(db: Session) -> dict:
    sharing_stats = db.execute(text("""
        SELECT
            COUNT(*) AS total_shares,
            COUNT(*) FILTER (WHERE status = 'ACTIVE' AND expires_at > CURRENT_TIMESTAMP) AS active_shares,
            COUNT(*) FILTER (WHERE status = 'REVOKED' OR expires_at <= CURRENT_TIMESTAMP) AS inactive_shares
        FROM transfer_shares;
    """)).mappings().first()

    download_stats = db.execute(text("""
        SELECT COALESCE(SUM(download_count), 0) AS total_downloads
        FROM share_items;
    """)).mappings().first()

    return {
        **(dict(sharing_stats) if sharing_stats else {}),
        "total_downloads": download_stats["total_downloads"] if download_stats else 0,
    }


def _fetch_forensic_metrics(db: Session) -> dict:
    row = db.execute(text("""
        SELECT
            (SELECT COUNT(*) FROM watermark_log) AS total_watermarks,
            (SELECT COUNT(*) FROM trace_reports) AS total_traces,
            (SELECT COUNT(*) FROM trace_reports WHERE found = TRUE AND recipient_email IS NOT NULL) AS leaks_identified;
    """)).mappings().first()
    return dict(row) if row else {}


def _fetch_timeline_metrics(db: Session) -> list[dict]:
    try:
        rows = db.execute(text("""
            WITH days AS (
                SELECT generate_series(
                    CURRENT_DATE - INTERVAL '6 days',
                    CURRENT_DATE,
                    INTERVAL '1 day'
                )::date AS day
            ),
            uploads AS (
                SELECT DATE(created_at) AS day, COUNT(*) AS files, COALESCE(SUM(file_size_bytes), 0) AS bytes
                FROM transfer_packages
                WHERE created_at >= CURRENT_DATE - INTERVAL '6 days' AND status = 'READY'
                GROUP BY DATE(created_at)
            ),
            shares AS (
                SELECT DATE(created_at) AS day, COUNT(*) AS shares
                FROM transfer_shares
                WHERE created_at >= CURRENT_DATE - INTERVAL '6 days'
                GROUP BY DATE(created_at)
            )
            SELECT
                TO_CHAR(d.day, 'YYYY-MM-DD') AS date,
                TO_CHAR(d.day, 'Mon DD') AS label,
                COALESCE(u.files, 0) AS files,
                COALESCE(u.bytes, 0) AS bytes,
                COALESCE(s.shares, 0) AS shares
            FROM days d
            LEFT JOIN uploads u ON u.day = d.day
            LEFT JOIN shares s ON s.day = d.day
            ORDER BY d.day ASC;
        """)).mappings().fetchall()
        return [
            {
                "date": str(r["date"]),
                "label": str(r["label"]),
                "files": int(r["files"]),
                "bytes": int(r["bytes"]),
                "shares": int(r["shares"]),
            }
            for r in rows
        ]
    except Exception:
        return []


@router.get("/metrics")
def get_metrics(db: Session = Depends(get_db)):
    """Returns aggregated platform metrics for the admin dashboard."""
    return {
        "users": _fetch_user_metrics(db),
        "storage": _fetch_storage_metrics(db),
        "sharing": _fetch_sharing_metrics(db),
        "forensics": _fetch_forensic_metrics(db),
        "timeline": _fetch_timeline_metrics(db),
        "timestamp": datetime.now(UTC).isoformat(),
    }


@router.get("/users")
def get_admin_users(db: Session = Depends(get_db)):
    """Returns a directory of all registered users with their storage and transfer stats."""
    rows = db.execute(text("""
        WITH pkg_agg AS (
            SELECT
                sender_id,
                COUNT(package_id) FILTER (WHERE status = 'READY') AS files_count,
                COALESCE(SUM(file_size_bytes) FILTER (WHERE status = 'READY'), 0) AS total_bytes
            FROM transfer_packages
            GROUP BY sender_id
        ),
        share_agg AS (
            SELECT
                COALESCE(p.sender_id, f.owner_id) AS sender_id,
                COUNT(s.share_id) AS shares_count
            FROM transfer_shares s
            LEFT JOIN transfer_packages p ON p.package_id = s.transfer_package_id
            LEFT JOIN folders f ON f.folder_id = s.folder_id
            WHERE COALESCE(p.sender_id, f.owner_id) IS NOT NULL
            GROUP BY COALESCE(p.sender_id, f.owner_id)
        )
        SELECT
            u.user_id,
            u.email,
            u.display_name,
            u.is_admin,
            u.deactivated_at,
            COALESCE(u.suspended_by_admin, FALSE) AS suspended_by_admin,
            u.created_at,
            COALESCE(pa.files_count, 0) AS files_count,
            COALESCE(pa.total_bytes, 0) AS total_bytes,
            COALESCE(sa.shares_count, 0) AS shares_count
        FROM users u
        LEFT JOIN pkg_agg pa ON pa.sender_id = u.user_id
        LEFT JOIN share_agg sa ON sa.sender_id = u.user_id
        ORDER BY u.created_at DESC;
    """)).mappings().fetchall()

    return [
        {
            "user_id": str(r["user_id"]),
            "email": r["email"],
            "display_name": r["display_name"],
            "is_admin": bool(r["is_admin"]),
            "is_active": r["deactivated_at"] is None,
            "suspended_by_admin": bool(r["suspended_by_admin"]),
            "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            "files_count": r["files_count"],
            "total_bytes": r["total_bytes"],
            "shares_count": r["shares_count"],
        }
        for r in rows
    ]


@router.post("/users/{user_id}/role")
def update_user_role(
    user_id: UUID,
    payload: UpdateRolePayload,
    admin: dict = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Promotes or demotes a user from Administrator privileges."""
    if str(user_id) == str(admin.get("user_id")) and not payload.is_admin:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot revoke your own administrator privileges.",
        )

    res = db.execute(
        text("UPDATE users SET is_admin = :is_admin WHERE user_id = :user_id RETURNING user_id;"),
        {"is_admin": payload.is_admin, "user_id": user_id},
    ).fetchone()
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    db.commit()
    return {"status": "ok", "user_id": user_id, "is_admin": payload.is_admin}


def _validate_status_target(user_id: UUID, is_active: bool, admin: dict) -> None:
    if str(user_id) == str(admin.get("user_id")) and not is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot suspend your own account.",
        )


def _require_user_exists(db: Session, user_id: UUID) -> None:
    user_row = db.execute(
        text("SELECT user_id FROM users WHERE user_id = :user_id;"),
        {"user_id": user_id},
    ).fetchone()
    if not user_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")


def _revoke_user_sessions(user_id: UUID, error_prefix: str) -> None:
    try:
        keystore.end_sessions(str(user_id))
    except Exception as exc:
        # The error text can name internal hosts and ports: it goes to the log, not the browser
        log.exception("%s for user %s", error_prefix, user_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"{error_prefix}. Try again shortly.",
        ) from exc


def _suspend_user(db: Session, user_id: UUID) -> None:
    _require_user_exists(db, user_id)
    db.execute(
        text("""
            UPDATE users
            SET deactivated_at = COALESCE(deactivated_at, :deactivated_at),
                suspended_by_admin = TRUE
            WHERE user_id = :user_id;
        """),
        {"deactivated_at": datetime.now(UTC), "user_id": user_id},
    )
    db.commit()
    _revoke_user_sessions(user_id, "User suspended, but session revocation failed")


def _reactivate_user(db: Session, user_id: UUID) -> None:
    _require_user_exists(db, user_id)
    _revoke_user_sessions(user_id, "Failed to invalidate existing sessions before reactivation")
    db.execute(
        text("""
            UPDATE users
            SET deactivated_at = NULL,
                suspended_by_admin = FALSE
            WHERE user_id = :user_id;
        """),
        {"user_id": user_id},
    )
    db.commit()


@router.post("/users/{user_id}/status")
def update_user_status(
    user_id: UUID,
    payload: UpdateStatusPayload,
    admin: dict = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Suspends or reactivates a user account."""
    _validate_status_target(user_id, payload.is_active, admin)

    with keystore.mfa_guard(str(user_id)):
        if payload.is_active:
            _reactivate_user(db, user_id)
        else:
            _suspend_user(db, user_id)

    return {"status": "ok", "user_id": user_id, "is_active": payload.is_active}


def _check_database_health(db: Session) -> dict:
    t0 = time.perf_counter()
    db.execute(text("SELECT 1;"))
    latency_ms = round((time.perf_counter() - t0) * 1000, 2)
    return {"status": "connected", "latency_ms": latency_ms}


def _check_storage_health() -> tuple[bool, dict]:
    try:
        t0 = time.perf_counter()
        minio_client.bucket_exists(bucket_name=settings.vault_bucket)
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        return True, {"status": "connected", "latency_ms": latency_ms}
    except Exception:
        return False, {"status": "unreachable", "latency_ms": 0.0}


def _read_single_queue_count(conn, queue_name: str) -> int:
    try:
        ch = conn.channel()
        res = ch.queue_declare(queue=queue_name, passive=True)
        count = int(res.method.message_count)
        ch.close()
        return count
    except Exception:
        return 0


def _inspect_queue_counts(conn) -> tuple[dict[str, int], int]:
    stats: dict[str, int] = {}
    total_pending = 0
    for job in ("ingest", "delivery", "prepare", "forensics"):
        count = _read_single_queue_count(conn, f"cst.{job}")
        stats[job] = count
        total_pending += count
    return stats, total_pending


def _safe_close_queue_conn(conn) -> None:
    if conn:
        try:
            conn.close()
        except Exception:
            pass  # nosec B110


def _check_queue_health() -> tuple[bool, dict]:
    conn = None
    try:
        t0 = time.perf_counter()
        conn = queue_connect()
        stats, total_pending = _inspect_queue_counts(conn)
        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        return True, {
            "status": "connected",
            "latency_ms": latency_ms,
            "pending_jobs": total_pending,
            "queues": {**stats, "total_pending": total_pending},
        }
    except Exception:
        return False, {
            "status": "unreachable",
            "latency_ms": 0.0,
            "pending_jobs": 0,
            "queues": {"ingest": 0, "delivery": 0, "prepare": 0, "forensics": 0, "total_pending": 0},
        }
    finally:
        _safe_close_queue_conn(conn)


@router.get("/system")
def get_system_health(db: Session = Depends(get_db)):
    """Tests connection latency and status for Core Microservices including RabbitMQ."""
    db_health = _check_database_health(db)
    storage_ok, storage_health = _check_storage_health()
    queue_ok, queue_health = _check_queue_health()

    overall_status = "healthy" if (storage_ok and queue_ok) else "degraded"

    return {
        "status": overall_status,
        "database": db_health,
        "storage": storage_health,
        "queue": queue_health,
        "timestamp": datetime.now(UTC).isoformat(),
    }
