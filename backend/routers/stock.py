"""Stock movements router (PostgreSQL native CAST AS DATE, fractional stock supported)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import text

from backend.deps import get_current_user
from shared.db import db_transaction, fetch_all
from shared.helpers import now_nairobi, serialize_row

router = APIRouter(tags=["Stock"])


@router.get("/api/stock")
@router.get("/api/stock/index.php")
def list_stock_movements(
    product_id: int | None = Query(default=None),
    type: str | None = Query(default=None),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    _user: dict[str, Any] = Depends(get_current_user),
):
    where = ["1=1"]
    params: dict[str, Any] = {}
    if product_id is not None:
        where.append("sm.product_id = :pid")
        params["pid"] = product_id
    if type:
        where.append("sm.type = :mtype")
        params["mtype"] = type
    if date_from:
        where.append("CAST(sm.movement_date AS DATE) >= :df")
        params["df"] = date_from
    if date_to:
        where.append("CAST(sm.movement_date AS DATE) <= :dt")
        params["dt"] = date_to

    rows = fetch_all(
        f"""
        SELECT sm.*, u.full_name AS user_name
        FROM stock_movements sm
        LEFT JOIN users u ON sm.user_id = u.id
        WHERE {' AND '.join(where)}
        ORDER BY sm.movement_date DESC
        LIMIT 100
        """,
        params,
    )
    movements = [serialize_row(r) for r in rows]
    return {"success": True, "movements": movements, "count": len(movements)}


@router.post("/api/stock")
@router.post("/api/stock/index.php")
def create_stock_movement(
    payload: dict[str, Any] = Body(...),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    product_id = payload.get("product_id")
    raw_qty = payload.get("quantity")
    mtype = payload.get("type")
    if product_id is None or raw_qty is None or not mtype:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "Product ID, quantity, and type are required"},
        )

    quantity = float(raw_qty)
    now = now_nairobi()

    with db_transaction() as conn:
        product = conn.execute(
            text("SELECT id, name, current_stock FROM products WHERE id = :pid"),
            {"pid": int(product_id)},
        ).mappings().first()
        if not product:
            return JSONResponse(status_code=404, content={"success": False, "message": "Product not found"})

        prev_stock = float(product.get("current_stock") or 0)
        if mtype in ("purchase", "return"):
            new_stock = prev_stock + abs(quantity)
            move_qty = abs(quantity)
        elif mtype in ("sale", "damage"):
            new_stock = prev_stock - abs(quantity)
            move_qty = -abs(quantity)
        elif mtype == "adjustment":
            new_stock = quantity
            move_qty = quantity - prev_stock
        else:
            return JSONResponse(status_code=400, content={"success": False, "message": "Invalid movement type"})

        if new_stock < 0:
            return JSONResponse(status_code=400, content={"success": False, "message": "Insufficient stock"})

        conn.execute(
            text("UPDATE products SET current_stock = :ns, stock_quantity = :ns, updated_at = :ts WHERE id = :pid"),
            {"ns": new_stock, "ts": now, "pid": int(product_id)},
        )
        conn.execute(
            text(
                """
                INSERT INTO stock_movements
                    (product_id, product_name, type, quantity, previous_stock, new_stock, user_id, reason, movement_date, created_at)
                VALUES
                    (:pid, :pname, :mtype, :mq, :ps, :ns, :uid, :reason, :ts, :ts)
                """
            ),
            {
                "pid": int(product_id),
                "pname": product["name"],
                "mtype": mtype,
                "mq": move_qty,
                "ps": prev_stock,
                "ns": new_stock,
                "uid": int(payload.get("user_id") or current_user["id"]),
                "reason": payload.get("reason") or "Manual adjustment",
                "ts": now,
            },
        )

    return {
        "success": True,
        "message": "Stock updated successfully",
        "previous_stock": prev_stock,
        "new_stock": new_stock,
    }
