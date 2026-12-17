"""User activity audit log router (PostgreSQL native)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request

from backend.deps import get_current_user
from shared.db import fetch_all, fetch_one
from shared.helpers import log_activity, serialize_row

router = APIRouter(tags=["Activity"])


@router.post("/api/user_activity")
@router.post("/api/user_activity/index.php")
def create_activity(
    request: Request,
    payload: dict[str, Any] = Body(default={}),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    action = str(payload.get("action") or "system_event").strip()
    description = str(payload.get("description") or "").strip()
    device_time = payload.get("created_at") or payload.get("device_time") or request.headers.get("x-device-time")
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "unknown")).split(",")[0].strip()
    log_activity(
        user_id=current_user["id"],
        action=action,
        description=description,
        ip_address=ip,
        user_agent=request.headers.get("user-agent", "unknown"),
        device_time=device_time,
    )
    return {"success": True, "message": "Activity logged successfully"}


@router.get("/api/user_activity")
@router.get("/api/user_activity/index.php")
def list_activity(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    search: str | None = Query(default=None),
    type: str | None = Query(default=None),
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    role = str(current_user.get("role") or "").lower()
    is_admin = role in ("admin", "super admin", "superadmin", "manager")

    where: list[str] = []
    params: dict[str, Any] = {"lim": limit, "off": offset}

    if not is_admin:
        where.append("ua.user_id = :uid")
        params["uid"] = current_user["id"]
    if search and search.strip():
        where.append("(ua.action ILIKE :q OR ua.description ILIKE :q OR u.full_name ILIKE :q OR u.username ILIKE :q)")
        params["q"] = f"%{search.strip()}%"
    if type and type.strip():
        where.append("ua.action = :atype")
        params["atype"] = type.strip()
    if start:
        where.append("CAST(ua.created_at AS DATE) >= :start_d")
        params["start_d"] = start
    if end:
        where.append("CAST(ua.created_at AS DATE) <= :end_d")
        params["end_d"] = end

    where_sql = f"WHERE {' AND '.join(where)}" if where else ""

    rows = fetch_all(
        f"""
        SELECT ua.id, ua.user_id, ua.action, ua.description, ua.ip_address, ua.created_at,
               u.full_name, u.username, u.role AS user_role
        FROM user_activity ua
        LEFT JOIN users u ON ua.user_id = u.id
        {where_sql}
        ORDER BY ua.created_at DESC
        LIMIT :lim OFFSET :off
        """,
        params,
    )

    count_params = {k: v for k, v in params.items() if k not in ("lim", "off")}
    count_row = fetch_one(
        f"SELECT COUNT(*) AS total FROM user_activity ua LEFT JOIN users u ON ua.user_id = u.id {where_sql}",
        count_params,
    )
    action_types = fetch_all("SELECT DISTINCT action FROM user_activity ORDER BY action ASC")

    return {
        "success": True,
        "activity": [serialize_row(r) for r in rows],
        "total": int((count_row or {}).get("total") or 0),
        "limit": limit,
        "offset": offset,
        "action_types": [r["action"] for r in action_types if r.get("action")],
    }
