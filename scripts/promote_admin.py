"""CLI script to promote a user account to Administrator.

Usage:
    python scripts/promote_admin.py <email>
"""

import os
import sys
from sqlalchemy import create_engine, text

DATABASE_URL = os.environ.get("DATABASE_URL")


def promote_user(email: str) -> None:
    engine = create_engine(DATABASE_URL)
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


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python scripts/promote_admin.py <email>")
        sys.exit(1)

    target_email = sys.argv[1].strip()
    promote_user(target_email)
