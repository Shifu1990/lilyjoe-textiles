"""Categories CRUD router (PHP contract compatible)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import text

from backend.deps import get_current_user
from shared.db import db_transaction, execute, execute_returning, fetch_all, fetch_one
from shared.helpers import get_performer, now_nairobi, serialize_row, serialize_value

router = APIRouter(tags=["Categories"])


@router.get("/api/categories")
@router.get("/api/categories/index.php")
def list_or_get_categories(
    id: int | None = Query(default=None),
    _user: dict[str, Any] = Depends(get_current_user),
):
    if id is not None:
        cat = fetch_one("SELECT * FROM categories WHERE id = :cid", {"cid": id})
        if not cat:
            return JSONResponse(status_code=404, content={"success": False, "message": "Category not found"})
        data = serialize_row(cat)
        return {"success": True, "category": data, "data": data}

    rows = [serialize_row(r) for r in fetch_all("SELECT * FROM categories ORDER BY name ASC")]
    return {"success": True, "categories": rows, "data": rows, "count": len(rows)}


@router.post("/api/categories", status_code=201)
@router.post("/api/categories/index.php", status_code=201)
def create_category(
    payload: dict[str, Any] = Body(...),
    _user: dict[str, Any] = Depends(get_current_user),
):
    name = str(payload.get("name") or "").strip()
    if not name:
        return JSONResponse(status_code=400, content={"success": False, "message": "Category name is required"})

    now = now_nairobi()
    cat = execute_returning(
        """
        INSERT INTO categories (name, icon, color, description, created_at, updated_at)
        VALUES (:name, :icon, :color, :desc, :now, :now)
        RETURNING *
        """,
        {
            "name": name,
            "icon": payload.get("icon") or "fa-box",
            "color": payload.get("color") or "#667eea",
            "desc": payload.get("description") or "",
            "now": now,
        },
    )
    data = serialize_row(cat)
    return JSONResponse(
        status_code=201,
        content={"success": True, "message": "Category created successfully", "category": data, "data": data},
    )


@router.put("/api/categories")
@router.put("/api/categories/index.php")
def update_category(
    payload: dict[str, Any] = Body(...),
    _user: dict[str, Any] = Depends(get_current_user),
):
    cat_id = payload.get("id")
    if not cat_id:
        return JSONResponse(status_code=400, content={"success": False, "message": "Category ID is required"})

    set_clauses: list[str] = []
    params: dict[str, Any] = {"cid": int(cat_id), "now": now_nairobi()}
    for field in ("name", "icon", "color", "description"):
        if field in payload and payload[field] is not None:
            set_clauses.append(f"{field} = :{field}")
            params[field] = payload[field]

    if not set_clauses:
        return JSONResponse(status_code=400, content={"success": False, "message": "No fields to update"})

    set_clauses.append("updated_at = :now")
    execute(f"UPDATE categories SET {', '.join(set_clauses)} WHERE id = :cid", params)
    cat = fetch_one("SELECT * FROM categories WHERE id = :cid", {"cid": int(cat_id)})
    if not cat:
        return JSONResponse(status_code=404, content={"success": False, "message": "Category not found"})
    data = serialize_row(cat)
    return {"success": True, "message": "Category updated successfully", "category": data, "data": data}


@router.delete("/api/categories")
@router.delete("/api/categories/index.php")
def delete_category(
    id: int | None = Query(default=None),
    payload: dict[str, Any] | None = Body(default=None),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    body = payload or {}
    cat_id = id or body.get("id")
    if not cat_id:
        return JSONResponse(status_code=400, content={"success": False, "message": "Category ID is required"})

    cnt = fetch_one("SELECT COUNT(*) AS count FROM products WHERE category_id = :cid", {"cid": int(cat_id)})
    if cnt and int(cnt["count"]) > 0:
        return JSONResponse(status_code=400, content={"success": False, "message": "Cannot delete category with products"})

    cat = fetch_one("SELECT * FROM categories WHERE id = :cid", {"cid": int(cat_id)})
    if not cat:
        return JSONResponse(status_code=404, content={"success": False, "message": "Category not found"})

    performer = get_performer(body, current_user)
    with db_transaction() as conn:
        conn.execute(
            text(
                """
                INSERT INTO deleted_items
                    (entity_type, entity_id, entity_label, data, deleted_by_id, deleted_by_name, deleted_by_role, reason, deleted_at)
                VALUES
                    ('category', :eid, :label, :data, :uid, :uname, :urole, :reason, :ts)
                """
            ),
            {
                "eid": int(cat["id"]),
                "label": cat["name"],
                "data": json.dumps(serialize_value(cat)),
                "uid": performer["id"],
                "uname": performer["name"],
                "urole": performer["role"],
                "reason": body.get("reason"),
                "ts": now_nairobi(),
            },
        )
        conn.execute(text("DELETE FROM categories WHERE id = :cid"), {"cid": int(cat_id)})

    return {"success": True, "message": "Category deleted successfully"}
