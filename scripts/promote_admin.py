"""CLI script to promote a user account to Administrator.

Usage:
    python scripts/promote_admin.py <email> [database_url]

Examples:
    python scripts/promote_admin.py admin@theconsortia.tech
    python scripts/promote_admin.py admin@theconsortia.tech "postgresql+psycopg://postgres:secret@host:5432/cybershield"
"""

import os
import sys
import socket
from pathlib import Path
from sqlalchemy import create_engine, text


def fix_host_if_outside_docker(url: str) -> str:
    if "@postgres" in url:
        try:
            socket.gethostbyname("postgres")
        except socket.gaierror:
            url = url.replace("@postgres:", "@localhost:").replace("@postgres/", "@localhost:5432/")
    return url


def resolve_database_url() -> str:
    raw_url = None

    # 1. Passed as second CLI argument
    if len(sys.argv) >= 3 and sys.argv[2].strip():
        raw_url = sys.argv[2].strip()

    # 2. Set in environment variable
    elif os.environ.get("DATABASE_URL"):
        raw_url = os.environ["DATABASE_URL"].strip()

    # 3. Look for DATABASE_URL in .env files
    if not raw_url:
        candidates = [
            Path.cwd() / ".env",
            Path.cwd() / "backend" / ".env",
            Path(__file__).resolve().parent.parent / "backend" / ".env",
            Path(__file__).resolve().parent.parent / ".env",
        ]
        for path in candidates:
            if path.is_file():
                try:
                    for line in path.read_text(encoding="utf-8").splitlines():
                        line = line.strip()
                        if line.startswith("DATABASE_URL="):
                            val = line.split("=", 1)[1].strip().strip('"').strip("'")
                            if val:
                                raw_url = val
                                break
                    if raw_url:
                        break
                except Exception:
                    pass

    # 4. Default to local dev postgres
    if not raw_url:
        raw_url = "postgresql+psycopg://postgres:postgres@localhost:5432/cybershield"

    return fix_host_if_outside_docker(raw_url)


def promote_user(email: str, db_url: str) -> None:
    masked_url = db_url.split("@")[-1] if "@" in db_url else db_url
    print(f"Connecting to database at '{masked_url}'...")

    try:
        engine = create_engine(db_url)
        with engine.begin() as conn:
            row = conn.execute(
                text("SELECT user_id, is_admin FROM users WHERE email = :email;"),
                {"email": email},
            ).fetchone()

            if not row:
                print(f"Error: User with email '{email}' does not exist in the database.")
                sys.exit(1)

            user_id, is_admin = row
            if is_admin:
                print(f"User '{email}' is already an administrator.")
                return

            conn.execute(
                text("UPDATE users SET is_admin = TRUE WHERE user_id = :user_id;"),
                {"user_id": user_id},
            )
            print(f"Success: User '{email}' (ID: {user_id}) has been promoted to Administrator.")
    except Exception as exc:
        print(f"\nDatabase error: {exc}")
        print("\nTip: If you are connecting to a remote staging or production database, supply the connection string:")
        print(f"    python scripts/promote_admin.py {email} \"postgresql+psycopg://user:password@host:port/dbname\"")
        print("Or set the environment variable:")
        print("    $env:DATABASE_URL=\"postgresql+psycopg://user:password@host:port/dbname\"")
        sys.exit(1)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python scripts/promote_admin.py <email> [database_url]")
        sys.exit(1)

    target_email = sys.argv[1].strip()
    db_connection_url = resolve_database_url()
    promote_user(target_email, db_connection_url)

