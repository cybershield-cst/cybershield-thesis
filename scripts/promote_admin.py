"""CLI script to promote a user account to Administrator.

The account must already exist: register it in the web app first (/register), so its
key pair is created and wrapped.

Usage:
    python scripts/promote_admin.py <email> [database_url]

Inside the running backend container (no local Python packages needed; DATABASE_URL
is already set there). Run from the repo root:
    docker compose -f docker-compose.dev.yml exec -T backend python - admin@example.com < scripts/promote_admin.py

Examples:
    python scripts/promote_admin.py admin@theconsortia.tech
    python scripts/promote_admin.py admin@theconsortia.tech "postgresql+psycopg://postgres:secret@host:5432/cybershield"

The database URL is taken from, in order: the second argument, the DATABASE_URL
environment variable, DATABASE_URL in a .env file (current directory, backend/, or
next to this script), then the local dev default.
"""

import codecs
import os
import socket
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

DEFAULT_DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5432/cybershield"


def fix_host_if_outside_docker(url: str) -> str:
    """Swap the compose host name `postgres` for localhost when it doesn't resolve here."""
    if "@postgres" in url:
        try:
            socket.gethostbyname("postgres")
        except socket.gaierror:
            url = url.replace("@postgres:", "@localhost:").replace("@postgres/", "@localhost:5432/")
    return url


def _env_file_candidates() -> list[Path]:
    here = Path(sys.argv[0]).resolve().parent if sys.argv[0] not in ("", "-") else Path.cwd()
    return [
        Path.cwd() / ".env",
        Path.cwd() / "backend" / ".env",
        here.parent / "backend" / ".env",
        here.parent / ".env",
    ]


def _read_env_text(path: Path) -> str | None:
    """The file's text, or None if it is missing or unreadable. Windows PowerShell 5.1's
    `echo ... > .env` writes UTF-16 with a BOM, so that is decoded too; anything else that
    is not UTF-8 is skipped (with a note) rather than crashing the script."""
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    encoding = "utf-16" if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig"
    try:
        return raw.decode(encoding)
    except UnicodeDecodeError:
        print(f"Skipping {path}: not UTF-8 or UTF-16 text.", file=sys.stderr)
        return None


def _database_url_from_env_file(path: Path) -> str | None:
    text = _read_env_text(path)
    if text is None:
        return None
    lines = text.splitlines()
    for line in lines:
        line = line.strip()
        if line.startswith("DATABASE_URL="):
            value = line.split("=", 1)[1].strip().strip('"').strip("'")
            if value:
                return value
    return None


def resolve_database_url() -> str:
    if len(sys.argv) >= 3 and sys.argv[2].strip():
        return fix_host_if_outside_docker(sys.argv[2].strip())
    if os.environ.get("DATABASE_URL", "").strip():
        return fix_host_if_outside_docker(os.environ["DATABASE_URL"].strip())
    for path in _env_file_candidates():
        if path.is_file() and (value := _database_url_from_env_file(path)):
            return fix_host_if_outside_docker(value)
    return DEFAULT_DATABASE_URL


def _print_connection_help(email: str) -> None:
    print("\nTip: if you are connecting to a remote staging or production database, supply the connection string:")
    print(f'    python scripts/promote_admin.py {email} "postgresql+psycopg://user:password@host:port/dbname"')
    print("Or set the environment variable first:")
    print('    bash:       export DATABASE_URL="postgresql+psycopg://user:password@host:port/dbname"')
    print('    PowerShell: $env:DATABASE_URL="postgresql+psycopg://user:password@host:port/dbname"')


def promote_user(email: str, db_url: str) -> None:
    host_part = db_url.split("@")[-1] if "@" in db_url else db_url  # never print the password
    print(f"Connecting to database at '{host_part}'...")

    try:
        engine = create_engine(db_url)
        with engine.begin() as conn:
            row = conn.execute(
                text("SELECT user_id, is_admin FROM users WHERE email = :email"),
                {"email": email},
            ).fetchone()
            if not row:
                print(f"Error: no user with email '{email}'. Register the account in the web app first.")
                sys.exit(1)

            user_id, is_admin = row
            if is_admin:
                print(f"User '{email}' is already an administrator.")
                return

            conn.execute(
                text("UPDATE users SET is_admin = TRUE WHERE user_id = :user_id"),
                {"user_id": user_id},
            )
            print(f"Success: user '{email}' (ID: {user_id}) has been promoted to Administrator.")
    except Exception as exc:
        print(f"\nDatabase error: {exc}")
        _print_connection_help(email)
        sys.exit(1)


if __name__ == "__main__":
    if len(sys.argv) < 2 or not sys.argv[1].strip():
        print("Usage: python scripts/promote_admin.py <email> [database_url]")
        sys.exit(1)

    # Sign-up stores emails lower-cased (auth/router.py), so match that here
    target_email = sys.argv[1].strip().lower()
    promote_user(target_email, resolve_database_url())
