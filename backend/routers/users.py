"""Users CRUD & Profile update router (PHP contract compatible)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import text

from backend.deps import get_current_user
from shared.db import db_transaction, execute, fetch_all, fetch_one
from shared.helpers import (
    compress_image_data_uri,
    get_performer,
    log_activity,
    now_nairobi,
    sanitize_user,
    serialize_value,
)
from shared.security import hash_password

router = APIRouter(tags=["Users"])

ADMIN_ROLES = {"super admin", "superadmin", "admin", "manager"}


def _is_admin(user: dict[str, Any]) -> bool:
    return str(user.get("role") or "").strip().lower() in ADMIN_ROLES


@router.get("/api/users")
@router.get("/api/users/index.php")
def list_or_get_users(
    id: int | None = Query(default=None),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    if id is not None:
        if int(id) != int(current_user["id"]) and not _is_admin(current_user):
            return JSONResponse(status_code=403, content={"success": False, "message": "Forbidden"})
        row = fetch_one("SELECT * FROM users WHERE id = :uid AND deleted_at IS NULL", {"uid": id})
        if not row:
            return JSONResponse(status_code=404, content={"success": False, "message": "User not found"})
        user_out = sanitize_user(row)
        return {"success": True, "user": user_out, "data": user_out}

    if not _is_admin(current_user):
        row = fetch_one("SELECT * FROM users WHERE id = :uid AND deleted_at IS NULL", {"uid": current_user["id"]})
        users = [sanitize_user(row)] if row else []
        return {"success": True, "users": users, "count": len(users)}

    rows = fetch_all("SELECT * FROM users WHERE deleted_at IS NULL ORDER BY id ASC")
    users = [sanitize_user(r) for r in rows]
    return {"success": True, "users": users, "count": len(users)}


@router.put("/api/users")
@router.put("/api/users/index.php")
@router.patch("/api/users")
@router.patch("/api/users/index.php")
def update_user_profile(
    payload: dict[str, Any] = Body(...),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    target_id = int(payload.get("id") or current_user["id"])
    is_admin = _is_admin(current_user)
    if target_id != int(current_user["id"]) and not is_admin:
        return JSONResponse(status_code=403, content={"success": False, "message": "Forbidden: Cannot edit another user"})

    existing = fetch_one("SELECT * FROM users WHERE id = :uid AND deleted_at IS NULL", {"uid": target_id})
    if not existing:
        return JSONResponse(status_code=404, content={"success": False, "message": "User not found"})

    set_clauses: list[str] = []
    params: dict[str, Any] = {"uid": target_id, "now": now_nairobi()}

    # Fields any user can update on their own profile
    for field in ("full_name", "email", "mobile", "phone"):
        if field in payload and payload[field] is not None:
            set_clauses.append(f"{field} = :{field}")
            params[field] = str(payload[field]).strip()

    if "profile_image" in payload:
        img = payload["profile_image"]
        if isinstance(img, str) and img.startswith("data:image/"):
            set_clauses.append("profile_image = :pimg")
            params["pimg"] = compress_image_data_uri(img, max_dim=400, quality=80)
        elif img in (None, ""):
            set_clauses.append("profile_image = NULL")

    if payload.get("password") and str(payload["password"]).strip():
        set_clauses.append("password = :pw")
        params["pw"] = hash_password(str(payload["password"]).strip())

    # Admin-only fields
    if is_admin:
        if payload.get("role"):
            set_clauses.append("role = :role")
            params["role"] = str(payload["role"]).strip()
        if payload.get("status"):
            set_clauses.append("status = :status")
            params["status"] = str(payload["status"]).strip()
        if "modules" in payload and payload["modules"] is not None:
            mods = payload["modules"]
            mods_json = json.dumps(mods) if isinstance(mods, list) else str(mods)
            set_clauses.append("modules = CAST(:mods AS jsonb)")
            params["mods"] = mods_json

    if not set_clauses:
        return JSONResponse(status_code=400, content={"success": False, "message": "No fields to update"})

    set_clauses.append("updated_at = :now")
    execute(f"UPDATE users SET {', '.join(set_clauses)} WHERE id = :uid", params)

    updated = fetch_one("SELECT * FROM users WHERE id = :uid", {"uid": target_id})
    log_activity(current_user["id"], "user_updated", f"Updated profile for user #{target_id}")
    user_out = sanitize_user(updated or existing)
    return {"success": True, "message": "User updated successfully", "user": user_out, "data": user_out}


@router.delete("/api/users")
@router.delete("/api/users/index.php")
def delete_user(
    id: int = Query(...),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    if not _is_admin(current_user):
        return JSONResponse(status_code=403, content={"success": False, "message": "Forbidden"})
    if int(id) == int(current_user["id"]):
        return JSONResponse(status_code=400, content={"success": False, "message": "Cannot delete your own active account"})

    target = fetch_one("SELECT * FROM users WHERE id = :uid AND deleted_at IS NULL", {"uid": id})
    if not target:
        return JSONResponse(status_code=404, content={"success": False, "message": "User not found"})

    performer = get_performer({}, current_user)
    now = now_nairobi()
    snap = dict(target)
    snap.pop("password", None)

    with db_transaction() as conn:
        conn.execute(
            text(
                """
                INSERT INTO deleted_items
                    (entity_type, entity_id, entity_label, data, deleted_by_id, deleted_by_name, deleted_by_role, deleted_at)
                VALUES
                    ('user', :eid, :lbl, :data, :uid, :uname, :urole, :ts)
                """
            ),
            {
                "eid": int(target["id"]),
                "lbl": target.get("username") or target.get("full_name") or f"User #{id}",
                "data": json.dumps(serialize_value(snap)),
                "uid": performer["id"],
                "uname": performer["name"],
                "urole": performer["role"],
                "ts": now,
            },
        )
        conn.execute(text("DELETE FROM sessions WHERE user_id = :uid"), {"uid": id})
        conn.execute(text("UPDATE users SET status = 'inactive', deleted_at = :ts, updated_at = :ts WHERE id = :uid"), {"ts": now, "uid": id})

    log_activity(current_user["id"], "user_deleted", f"Deactivated user '{target.get('username')}'")
    return {"success": True, "message": "User deleted successfully"}
