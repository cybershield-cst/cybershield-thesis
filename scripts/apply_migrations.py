"""
Applies all SQL migration scripts in database/migrations/ in alphanumeric order.
Can be run directly with python:
    python scripts/apply_migrations.py
"""
import os
import sys
from pathlib import Path
from sqlalchemy import create_engine, text

REPO_ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS_DIR = REPO_ROOT / "database" / "migrations"

# Database URL resolution: env variable, backend config fallback, or standard docker default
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
        for sql_file in sql_files:
            print(f"-> Applying {sql_file.name}...")
            content = sql_file.read_text(encoding="utf-8")
            # Execute statement
            conn.execute(text(content))
            print(f"   Done: {sql_file.name}")

    print("\nAll migrations applied successfully!")


if __name__ == "__main__":
    apply_migrations()
