"""Units CRUD router (PHP contract compatible)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import text

from backend.deps import get_current_user
from shared.db import db_transaction, execute, execute_returning, fetch_all, fetch_one
from shared.helpers import get_performer, now_nairobi, serialize_row, serialize_value

router = APIRouter(tags=["Units"])


def _format_unit(row: dict[str, Any] | None) -> dict[str, Any] | None:
    u = serialize_row(row)
    if u is not None:
        u["abbreviation"] = u.get("symbol") or u.get("abbreviation") or ""
    return u


@router.get("/api/units")
@router.get("/api/units/index.php")
def list_or_get_units(
    id: int | None = Query(default=None),
    _user: dict[str, Any] = Depends(get_current_user),
):
    if id is not None:
        unit = fetch_one("SELECT * FROM units WHERE id = :uid", {"uid": id})
        if not unit:
            return JSONResponse(status_code=404, content={"success": False, "message": "Unit not found"})
        data = _format_unit(unit)
        return {"success": True, "unit": data, "data": data}

    rows = [_format_unit(r) for r in fetch_all("SELECT * FROM units ORDER BY name ASC")]
    return {"success": True, "units": rows, "data": rows, "count": len(rows)}


@router.post("/api/units", status_code=201)
@router.post("/api/units/index.php", status_code=201)
def create_unit(
    payload: dict[str, Any] = Body(...),
    _user: dict[str, Any] = Depends(get_current_user),
):
    name = str(payload.get("name") or "").strip()
    if not name:
        return JSONResponse(status_code=400, content={"success": False, "message": "Unit name is required"})

    symbol = payload.get("symbol") if payload.get("symbol") is not None else (payload.get("abbreviation") or "")
    now = now_nairobi()
    unit = execute_returning(
        """
        INSERT INTO units (name, symbol, abbreviation, type, description, created_at, updated_at)
        VALUES (:name, :sym, :sym, :utype, :desc, :now, :now)
        RETURNING *
        """,
        {
            "name": name,
            "sym": symbol,
            "utype": payload.get("type") or "count",
            "desc": payload.get("description") or "",
            "now": now,
        },
    )
    data = _format_unit(unit)
    return JSONResponse(
        status_code=201,
        content={"success": True, "message": "Unit created successfully", "unit": data, "data": data},
    )


@router.put("/api/units")
@router.put("/api/units/index.php")
def update_unit(
    payload: dict[str, Any] = Body(...),
    _user: dict[str, Any] = Depends(get_current_user),
):
    unit_id = payload.get("id")
    if not unit_id:
        return JSONResponse(status_code=400, content={"success": False, "message": "Unit ID is required"})

    set_clauses: list[str] = []
    params: dict[str, Any] = {"uid": int(unit_id), "now": now_nairobi()}

    for field in ("name", "symbol", "type", "description"):
        if field in payload and payload[field] is not None:
            set_clauses.append(f"{field} = :{field}")
            params[field] = payload[field]

    if "abbreviation" in payload and "symbol" not in payload and payload["abbreviation"] is not None:
        set_clauses.append("symbol = :symbol")
        params["symbol"] = payload["abbreviation"]

    if "symbol" in params:
        set_clauses.append("abbreviation = :symbol")

    if not set_clauses:
        return JSONResponse(status_code=400, content={"success": False, "message": "No fields to update"})

    set_clauses.append("updated_at = :now")
    execute(f"UPDATE units SET {', '.join(set_clauses)} WHERE id = :uid", params)
    unit = fetch_one("SELECT * FROM units WHERE id = :uid", {"uid": int(unit_id)})
    if not unit:
        return JSONResponse(status_code=404, content={"success": False, "message": "Unit not found"})
    data = _format_unit(unit)
    return {"success": True, "message": "Unit updated successfully", "unit": data, "data": data}


@router.delete("/api/units")
@router.delete("/api/units/index.php")
def delete_unit(
    id: int | None = Query(default=None),
    payload: dict[str, Any] | None = Body(default=None),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    body = payload or {}
    unit_id = id or body.get("id")
    if not unit_id:
        return JSONResponse(status_code=400, content={"success": False, "message": "Unit ID is required"})

    cnt = fetch_one("SELECT COUNT(*) AS count FROM products WHERE unit_id = :uid", {"uid": int(unit_id)})
    if cnt and int(cnt["count"]) > 0:
        return JSONResponse(status_code=400, content={"success": False, "message": "Cannot delete unit in use by products"})

    unit = fetch_one("SELECT * FROM units WHERE id = :uid", {"uid": int(unit_id)})
    if not unit:
        return JSONResponse(status_code=404, content={"success": False, "message": "Unit not found"})

    performer = get_performer(body, current_user)
    with db_transaction() as conn:
        conn.execute(
            text(
                """
                INSERT INTO deleted_items
                    (entity_type, entity_id, entity_label, data, deleted_by_id, deleted_by_name, deleted_by_role, reason, deleted_at)
                VALUES
                    ('unit', :eid, :label, :data, :uid, :uname, :urole, :reason, :ts)
                """
            ),
            {
                "eid": int(unit["id"]),
                "label": unit["name"],
                "data": json.dumps(serialize_value(unit)),
                "uid": performer["id"],
                "uname": performer["name"],
                "urole": performer["role"],
                "reason": body.get("reason"),
                "ts": now_nairobi(),
            },
        )
        conn.execute(text("DELETE FROM units WHERE id = :uid"), {"uid": int(unit_id)})

    return {"success": True, "message": "Unit deleted successfully"}
