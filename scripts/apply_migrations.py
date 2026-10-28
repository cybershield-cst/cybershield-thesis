"""Enterprise-grade database migration runner with schema versioning and advisory locking.

Applies all SQL migration scripts in database/migrations/ in alphanumeric order.
Tracks applied versions in `schema_migrations` so scripts run exactly once.
"""

import os
import sys
from pathlib import Path
from sqlalchemy import create_engine, text

REPO_ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = REPO_ROOT / "database" / "migrations"
MIGRATION_LOCK_ID = 74291001

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@localhost:5432/cybershield",
)


def apply_migrations():
    if not MIGRATIONS_DIR.exists():
        print(f"Migrations directory not found: {MIGRATIONS_DIR}")
        sys.exit(1)

    sql_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    if not sql_files:
        print("No SQL migrations found.")
        return

    print(f"Connecting to database at {DATABASE_URL.split('@')[-1]}...")
    engine = create_engine(DATABASE_URL)

    with engine.begin() as conn:
        # Acquire advisory lock
        conn.execute(text(f"SELECT pg_advisory_xact_lock({MIGRATION_LOCK_ID});"))
        print("Acquired database migration lock.")

        # Ensure tracking table exists
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version VARCHAR(255) PRIMARY KEY,
                applied_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
            );
        """))

        rows = conn.execute(text("SELECT version FROM schema_migrations;")).fetchall()
        applied_versions = {row[0] for row in rows}

        # Baseline check for legacy databases
        if not applied_versions:
            user_table_exists = conn.execute(text("""
                SELECT EXISTS (
                    SELECT FROM information_schema.tables 
                    WHERE table_schema = 'public' AND table_name = 'users'
                );
            """)).scalar()

            if user_table_exists:
                baseline_files = ["001_init.sql", "002_cascade_watermark_log.sql", "003_add_watermark_enabled.sql"]
                for b_file in baseline_files:
                    conn.execute(
                        text("INSERT INTO schema_migrations (version) VALUES (:v) ON CONFLICT DO NOTHING;"),
                        {"v": b_file},
                    )
                    applied_versions.add(b_file)
                print(f"Existing database detected. Baselined versions: {baseline_files}")

        applied_count = 0
        for sql_file in sql_files:
            version_name = sql_file.name
            if version_name in applied_versions:
                continue

            print(f"-> Applying {version_name}...")
            content = sql_file.read_text(encoding="utf-8")
            conn.execute(text(content))
            conn.execute(
                text("INSERT INTO schema_migrations (version) VALUES (:v);"),
                {"v": version_name},
            )
            print(f"   Done: {version_name}")
            applied_count += 1

    if applied_count == 0:
        print("Database schema is already up to date. (0 migrations to apply)")
    else:
        print(f"\nSuccessfully applied {applied_count} new migration(s)!")


if __name__ == "__main__":
    apply_migrations()
