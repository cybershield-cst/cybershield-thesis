"""Admin router providing platform metrics, user directory, and infrastructure health."""

import time
from datetime import UTC, datetime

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


class UpdateRolePayload(BaseModel):
    is_admin: bool


class UpdateStatusPayload(BaseModel):
    is_active: bool


@router.get("/metrics")
def get_metrics(db: Session = Depends(get_db)):
    """Returns aggregated platform metrics for the admin dashboard."""
    # 1. User metrics
    user_stats = db.execute(text("""
        SELECT
            COUNT(*) AS total,
            COUNT(*) FILTER (WHERE deactivated_at IS NULL) AS active,
            COUNT(*) FILTER (WHERE deactivated_at IS NOT NULL) AS deactivated,
            COUNT(*) FILTER (WHERE is_admin = TRUE) AS admins,
            COUNT(*) FILTER (WHERE created_at >= CURRENT_DATE) AS new_today,
            COUNT(*) FILTER (WHERE created_at >= (CURRENT_TIMESTAMP - INTERVAL '7 days')) AS new_7d
        FROM users;
    """)).mappings().first()

    # 2. Storage / File metrics
    storage_stats = db.execute(text("""
        SELECT
            COUNT(*) AS total_files,
            COALESCE(SUM(file_size_bytes), 0) AS total_bytes,
            COUNT(*) FILTER (WHERE status = 'READY') AS ready_files,
            COUNT(*) FILTER (WHERE status = 'PROCESSING') AS processing_files,
            COUNT(*) FILTER (WHERE watermark_enabled = TRUE) AS watermarked_files
        FROM transfer_packages;
    """)).mappings().first()

    # 3. Sharing & Delivery metrics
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

    # 4. Forensic & Watermark metrics
    forensic_stats = db.execute(text("""
        SELECT
            (SELECT COUNT(*) FROM watermark_log) AS total_watermarks,
            (SELECT COUNT(*) FROM trace_reports) AS total_traces,
            (SELECT COUNT(*) FROM trace_reports WHERE found = TRUE) AS leaks_identified;
    """)).mappings().first()

    # 5. 7-Day Timeline Metrics for charts
    timeline_rows = []
    try:
        timeline_rows = db.execute(text("""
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
                WHERE created_at >= CURRENT_DATE - INTERVAL '6 days'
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
    except Exception:
        timeline_rows = []

    return {
        "users": dict(user_stats) if user_stats else {},
        "storage": dict(storage_stats) if storage_stats else {},
        "sharing": {
            **(dict(sharing_stats) if sharing_stats else {}),
            "total_downloads": download_stats["total_downloads"] if download_stats else 0,
        },
        "forensics": dict(forensic_stats) if forensic_stats else {},
        "timeline": [
            {
                "date": str(r["date"]),
                "label": str(r["label"]),
                "files": int(r["files"]),
                "bytes": int(r["bytes"]),
                "shares": int(r["shares"]),
            }
            for r in timeline_rows
        ],
        "timestamp": datetime.now(UTC).isoformat(),
    }


@router.get("/users")
def get_admin_users(db: Session = Depends(get_db)):
    """Returns a directory of all registered users with their storage and transfer stats."""
    rows = db.execute(text("""
        WITH pkg_agg AS (
            SELECT
                sender_id,
                COUNT(package_id) AS files_count,
                COALESCE(SUM(file_size_bytes), 0) AS total_bytes
            FROM transfer_packages
            GROUP BY sender_id
        ),
        share_agg AS (
            SELECT
                p.sender_id,
                COUNT(s.share_id) AS shares_count
            FROM transfer_packages p
            JOIN transfer_shares s ON s.transfer_package_id = p.package_id
            GROUP BY p.sender_id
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
    user_id: str,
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


@router.post("/users/{user_id}/status")
def update_user_status(
    user_id: str,
    payload: UpdateStatusPayload,
    admin: dict = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Suspends or reactivates a user account."""
    if str(user_id) == str(admin.get("user_id")) and not payload.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot suspend your own account.",
        )

    with keystore.mfa_guard(str(user_id)):
        if not payload.is_active:
            user_row = db.execute(
                text("SELECT user_id, deactivated_at, suspended_by_admin FROM users WHERE user_id = :user_id;"),
                {"user_id": user_id},
            ).fetchone()
            if not user_row:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

            # 1. Suspending: update and commit database first, preserving existing deactivated_at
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

            # 2. Revoke active sessions; do not undo committed suspension if revocation fails
            try:
                keystore.end_sessions(str(user_id))
            except Exception as exc:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"User suspended, but session revocation failed: {exc}",
                ) from exc
        else:
            # 1. Reactivating: check user exists
            user_row = db.execute(
                text("SELECT user_id, suspended_by_admin FROM users WHERE user_id = :user_id;"),
                {"user_id": user_id},
            ).fetchone()
            if not user_row:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

            # 2. Revoke old sessions before clearing suspension flag; leave suspended if revocation fails
            try:
                keystore.end_sessions(str(user_id))
            except Exception as exc:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Failed to invalidate existing sessions before reactivation: {exc}",
                ) from exc

            # 3. Clear suspension flag and commit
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

    return {"status": "ok", "user_id": user_id, "is_active": payload.is_active}


@router.get("/system")
def get_system_health(db: Session = Depends(get_db)):
    """Tests connection latency and status for Core Microservices including RabbitMQ."""
    # 1. Database check
    t0 = time.perf_counter()
    db.execute(text("SELECT 1;"))
    db_latency_ms = round((time.perf_counter() - t0) * 1000, 2)

    # 2. Storage / RustFS check
    storage_ok = False
    storage_latency_ms = 0.0
    try:
        t0 = time.perf_counter()
        minio_client.bucket_exists(bucket_name=settings.vault_bucket)
        storage_latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        storage_ok = True
    except Exception:
        storage_ok = False

    # 3. RabbitMQ Queue Telemetry
    queue_ok = False
    queue_latency_ms = 0.0
    queue_stats = {"ingest": 0, "delivery": 0, "prepare": 0, "forensics": 0, "total_pending": 0}
    conn = None
    try:
        t0 = time.perf_counter()
        conn = queue_connect()
        total_pending = 0
        for job in ("ingest", "delivery", "prepare", "forensics"):
            try:
                ch = conn.channel()
                res = ch.queue_declare(queue=f"cst.{job}", passive=True)
                cnt = res.method.message_count
                queue_stats[job] = cnt
                total_pending += cnt
                ch.close()
            except Exception:
                queue_stats[job] = 0
        queue_stats["total_pending"] = total_pending
        queue_latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        queue_ok = True
    except Exception:
        queue_ok = False
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass

    overall_status = "healthy" if (storage_ok and queue_ok) else "degraded"

    return {
        "status": overall_status,
        "database": {"status": "connected", "latency_ms": db_latency_ms},
        "storage": {"status": "connected" if storage_ok else "unreachable", "latency_ms": storage_latency_ms},
        "queue": {
            "status": "connected" if queue_ok else "unreachable",
            "latency_ms": queue_latency_ms,
            "pending_jobs": queue_stats["total_pending"],
            "queues": queue_stats,
        },
        "timestamp": datetime.now(UTC).isoformat(),
    }

