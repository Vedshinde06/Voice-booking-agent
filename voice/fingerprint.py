"""Non-reversible fingerprint of a secret, safe to log for diagnostics.

Copy of app/utils/fingerprint.py: the worker must not import from /app.
"""
import hashlib
from typing import Optional


def fingerprint(value: Optional[str]) -> str:
    """Return "len=<n> sha8=<first 8 hex of sha256>", or "len=0 absent" if empty/missing."""
    if not value:
        return "len=0 absent"
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
    return f"len={len(value)} sha8={digest[:8]}"
