"""Admin authentication and authorization dependencies."""

from fastapi import Depends, HTTPException, status

from app.modules.auth.tokens import current_user


def require_admin(user: dict = Depends(current_user)) -> dict:
    """Enforces that the authenticated user possesses administrative privileges.
    Raises 403 Forbidden if the user is a standard user."""
    if not user.get("is_admin", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required to access this resource",
        )
    return user
