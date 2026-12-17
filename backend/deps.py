"""FastAPI authentication and authorization dependencies."""

from __future__ import annotations

from typing import Any, Callable

from fastapi import Depends, HTTPException, Request

from shared.db import fetch_one
from shared.helpers import now_nairobi, sanitize_user


def extract_bearer_token(request: Request) -> str | None:
    """Extract Bearer token from Authorization header (case-insensitive) or query param fallback."""
    auth_header = request.headers.get("authorization") or request.headers.get("Authorization")
    if auth_header:
        parts = auth_header.strip().split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            token = parts[1].strip()
            if token:
                return token
    token_q = request.query_params.get("token")
    return token_q.strip() if token_q else None


def get_current_user(request: Request) -> dict[str, Any]:
    """Validate Bearer session token and return the active user dictionary."""
    token = extract_bearer_token(request)
    if not token:
        raise HTTPException(status_code=401, detail="Unauthorized: Missing token")

    row = fetch_one(
        """
        SELECT s.session_token, s.expires_at,
               u.id, u.username, u.full_name, u.email, u.mobile, u.phone,
               u.role, u.modules, u.profile_image, u.status, u.last_login
        FROM sessions s
        JOIN users u ON s.user_id = u.id
        WHERE s.session_token = :token
          AND s.expires_at > :now
          AND u.status = 'active'
          AND u.deleted_at IS NULL
        """,
        {"token": token, "now": now_nairobi()},
    )
    if not row:
        raise HTTPException(status_code=401, detail="Unauthorized: Invalid or expired session")

    user = sanitize_user(row)
    user["session_token"] = token
    return user


def require_roles(*allowed_roles: str) -> Callable:
    """FastAPI dependency enforcing user role membership."""
    normalized = {r.lower() for r in allowed_roles}

    def _checker(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        role = str(user.get("role") or "").lower()
        if role not in normalized:
            raise HTTPException(status_code=403, detail="Forbidden: Insufficient permissions")
        return user

    return _checker
