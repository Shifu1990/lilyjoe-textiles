"""Password hashing and session token helpers (PHP bcrypt compatible)."""

from __future__ import annotations

import secrets
import bcrypt


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using bcrypt ($2b$)."""
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, stored_hash: str | None) -> bool:
    """Verify password against bcrypt ($2y$/$2a$/$2b$) or legacy plaintext fallback."""
    if not plain_password or not stored_hash:
        return False

    stored_hash = stored_hash.strip()
    # PHP password_hash() uses $2y$; Python bcrypt expects $2b$ (cryptographically identical)
    if stored_hash.startswith("$2y$") or stored_hash.startswith("$2a$") or stored_hash.startswith("$2b$"):
        normalized = "$2b$" + stored_hash[4:] if stored_hash.startswith("$2y$") else stored_hash
        try:
            return bcrypt.checkpw(plain_password.encode("utf-8"), normalized.encode("utf-8"))
        except ValueError:
            return False

    # Legacy fallback if seed user has unhashed password
    return secrets.compare_digest(plain_password, stored_hash)


def generate_session_token() -> str:
    """Generate a cryptographically secure 64-character hex bearer token."""
    return secrets.token_hex(32)
