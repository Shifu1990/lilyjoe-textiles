"""Authentication router: login, verify, logout (PHP contract compatible)."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from backend.deps import extract_bearer_token
from shared.db import execute, fetch_one
from shared.helpers import log_activity, now_nairobi, prune_expired_sessions, sanitize_user
from shared.security import generate_session_token, verify_password

router = APIRouter(tags=["Auth"])


class LoginRequest(BaseModel):
    username: str
    password: str
    device_time: str | None = None
    created_at: str | None = None


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:45]
    return (request.client.host if request.client else "unknown")[:45]


@router.post("/api/auth/login")
@router.post("/api/auth/login.php")
def login(payload: LoginRequest, request: Request):
    username = (payload.username or "").strip()
    password = (payload.password or "").strip()

    if not username or not password:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "Username and password cannot be empty"},
        )

    user_row = fetch_one(
        """
        SELECT * FROM users
        WHERE username = :username AND status = 'active' AND deleted_at IS NULL
        """,
        {"username": username},
    )

    if not user_row or not verify_password(password, user_row.get("password")):
        return JSONResponse(
            status_code=401,
            content={"success": False, "message": "Invalid username or password"},
        )

    now = now_nairobi()
    expires_at = now + timedelta(hours=24)
    token = generate_session_token()
    ip = _client_ip(request)
    ua = request.headers.get("user-agent", "unknown")[:500]

    prune_expired_sessions()

    execute(
        """
        INSERT INTO sessions (user_id, session_token, ip_address, user_agent, expires_at, created_at)
        VALUES (:uid, :token, :ip, :ua, :expires_at, :now)
        """,
        {
            "uid": user_row["id"],
            "token": token,
            "ip": ip,
            "ua": ua,
            "expires_at": expires_at,
            "now": now,
        },
    )

    execute("UPDATE users SET last_login = :now WHERE id = :uid", {"now": now, "uid": user_row["id"]})

    display_name = user_row.get("full_name") or user_row.get("username") or "User"
    device_time = payload.device_time or payload.created_at or request.headers.get("x-device-time")
    log_activity(
        user_id=user_row["id"],
        action="login",
        description=f"{display_name} signed in to terminal",
        ip_address=ip,
        user_agent=ua,
        device_time=device_time,
    )

    user_row["last_login"] = now
    user = sanitize_user(user_row)

    return {
        "success": True,
        "message": "Login successful",
        "user": user,
        "token": token,
        "expires_at": expires_at.strftime("%Y-%m-%d %H:%M:%S"),
    }


@router.get("/api/auth/verify")
@router.get("/api/auth/verify.php")
def verify_token(request: Request):
    token = extract_bearer_token(request)
    if not token:
        return JSONResponse(status_code=401, content={"success": False, "message": "No token provided"})

    row = fetch_one(
        """
        SELECT u.id, u.username, u.full_name, u.email, u.mobile, u.phone,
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
        return JSONResponse(status_code=401, content={"success": False, "message": "Invalid or expired token"})

    return {"success": True, "user": sanitize_user(row)}


@router.post("/api/auth/logout")
@router.post("/api/auth/logout.php")
def logout(request: Request, body: dict[str, Any] | None = Body(default=None)):
    token = extract_bearer_token(request)
    if not token:
        return JSONResponse(status_code=400, content={"success": False, "message": "No token provided"})

    sess = fetch_one(
        """
        SELECT s.user_id, u.full_name, u.username
        FROM sessions s
        JOIN users u ON s.user_id = u.id
        WHERE s.session_token = :token
        """,
        {"token": token},
    )

    if sess:
        display_name = sess.get("full_name") or sess.get("username") or "User"
        body = body or {}
        device_time = body.get("device_time") or body.get("created_at") or request.headers.get("x-device-time")
        log_activity(
            user_id=sess["user_id"],
            action="logout",
            description=f"{display_name} signed out of terminal",
            ip_address=_client_ip(request),
            user_agent=request.headers.get("user-agent", "unknown"),
            device_time=device_time,
        )
        execute("DELETE FROM sessions WHERE session_token = :token", {"token": token})

    return {"success": True, "message": "Logged out successfully"}
