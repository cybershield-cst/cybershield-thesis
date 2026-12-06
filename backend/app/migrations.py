"""Enterprise-grade database migration runner with schema versioning and advisory locking.

Ensures safe, idempotent database migrations on container startup across
staging and production environments with zero downtime.
"""

import logging
from pathlib import Path

from sqlalchemy import text

from app.db import engine

logger = logging.getLogger("cybershield.migrations")

# Postgres 64-bit advisory lock key unique to CyberShield schema migrations
MIGRATION_LOCK_ID = 74291001

# The one copy of the migrations, shipped in the API image (app/migrations_sql). The dev
# compose file mounts the same folder into Postgres's init directory, and the integration
# tests and scripts/apply_migrations.py read it too, so every environment applies the
# same files (bugs.md #37: a second copy in database/migrations had already drifted).
CANDIDATE_DIRS = [
    Path(__file__).resolve().parent / "migrations_sql",
]


def find_migrations_dir() -> Path | None:
    for d in CANDIDATE_DIRS:
        if d.exists() and d.is_dir() and any(d.glob("*.sql")):
            return d
    return None


def run_migrations() -> None:
    """Acquires a transaction-level advisory lock, creates schema_migrations if needed,
    and applies all unapplied SQL migration files in strict alphanumeric order."""
    migrations_dir = find_migrations_dir()
    if not migrations_dir:
        logger.warning("No migrations directory found. Skipping automated migrations.")
        return

    sql_files = sorted(migrations_dir.glob("*.sql"))
    if not sql_files:
        logger.info("No SQL migration files found in %s.", migrations_dir)
        return

    with engine.begin() as conn:
        # 1. Acquire transaction-level advisory lock (blocks concurrent containers until done)
        conn.execute(text(f"SELECT pg_advisory_xact_lock({MIGRATION_LOCK_ID});"))
        logger.info("Acquired schema migration advisory lock.")

        # 2. Ensure schema_migrations table exists
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version VARCHAR(255) PRIMARY KEY,
                applied_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
            );
        """))

        # 3. Retrieve already applied migration versions
        rows = conn.execute(text("SELECT version FROM schema_migrations;")).fetchall()
        applied_versions = {row[0] for row in rows}

        # 4. Handle baseline state for pre-existing databases (001, 002, 003)
        if not applied_versions:
            user_table_exists = conn.execute(text("""
                SELECT EXISTS (
                    SELECT FROM information_schema.tables 
                    WHERE table_schema = 'public' AND table_name = 'users'
                );
            """)).scalar()

            if user_table_exists:
                # Baseline existing migrations up to 003 so they are not re-executed
                baseline_files = ["001_init.sql", "002_cascade_watermark_log.sql", "003_add_watermark_enabled.sql"]
                for b_file in baseline_files:
                    conn.execute(
                        text("INSERT INTO schema_migrations (version) VALUES (:v) ON CONFLICT DO NOTHING;"),
                        {"v": b_file},
                    )
                    applied_versions.add(b_file)
                logger.info("Existing database detected: Baselined migrations %s.", baseline_files)

        # 5. Apply any unapplied migrations
        for sql_file in sql_files:
            version_name = sql_file.name
            if version_name in applied_versions:
                continue

            logger.info("Applying migration: %s ...", version_name)
            sql_content = sql_file.read_text(encoding="utf-8")
            
            # Execute migration content
            conn.execute(text(sql_content))
            
            # Record in schema_migrations
            conn.execute(
                text("INSERT INTO schema_migrations (version) VALUES (:v);"),
                {"v": version_name},
            )
            logger.info("Successfully applied migration: %s.", version_name)

    logger.info("Database schema is up to date.")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_migrations()
