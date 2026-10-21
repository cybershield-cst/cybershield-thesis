"""Validation shared by file and folder names."""


def clean_name(v: str) -> str:
    """A bare display name: no path parts, no control characters."""
    v = v.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not v or v in (".", "..") or any(ord(c) < 32 for c in v):
        raise ValueError("invalid name")
    return v
