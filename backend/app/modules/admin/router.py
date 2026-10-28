"""Admin router providing platform metrics, user directory, and infrastructure health."""

import time
from datetime import UTC, datetime
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.modules.admin.dependencies import require_admin
from app.storage import client as minio_client

router = APIRouter(dependencies=[Depends(require_admin)])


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

    return {
        "users": dict(user_stats) if user_stats else {},
        "storage": dict(storage_stats) if storage_stats else {},
        "sharing": {
            **(dict(sharing_stats) if sharing_stats else {}),
            "total_downloads": download_stats["total_downloads"] if download_stats else 0,
        },
        "forensics": dict(forensic_stats) if forensic_stats else {},
        "timestamp": datetime.now(UTC).isoformat(),
    }


@router.get("/users")
def get_admin_users(db: Session = Depends(get_db)):
    """Returns a directory of all registered users with their storage and transfer stats."""
    rows = db.execute(text("""
        SELECT
            u.user_id,
            u.email,
            u.display_name,
            u.is_admin,
            u.deactivated_at,
            u.created_at,
            COUNT(DISTINCT p.package_id) AS files_count,
            COALESCE(SUM(p.file_size_bytes), 0) AS total_bytes,
            COUNT(DISTINCT s.share_id) AS shares_count
        FROM users u
        LEFT JOIN transfer_packages p ON p.sender_id = u.user_id
        LEFT JOIN transfer_shares s ON s.transfer_package_id = p.package_id
        GROUP BY u.user_id, u.email, u.display_name, u.is_admin, u.deactivated_at, u.created_at
        ORDER BY u.created_at DESC;
    """)).mappings().fetchall()

    return [
        {
            "user_id": str(r["user_id"]),
            "email": r["email"],
            "display_name": r["display_name"],
            "is_admin": bool(r["is_admin"]),
            "is_active": r["deactivated_at"] is None,
            "created_at": r["created_at"].isoformat() if r["created_at"] else None,
            "files_count": r["files_count"],
            "total_bytes": r["total_bytes"],
            "shares_count": r["shares_count"],
        }
        for r in rows
    ]


@router.get("/system")
def get_system_health(db: Session = Depends(get_db)):
    """Tests connection latency and status for Core Microservices."""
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

    return {
        "status": "healthy" if storage_ok else "degraded",
        "database": {"status": "connected", "latency_ms": db_latency_ms},
        "storage": {"status": "connected" if storage_ok else "unreachable", "latency_ms": storage_latency_ms},
        "timestamp": datetime.now(UTC).isoformat(),
    }
