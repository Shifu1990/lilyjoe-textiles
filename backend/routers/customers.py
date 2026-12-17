"""Customers CRUD router (PHP contract compatible)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy import text

from backend.deps import get_current_user
from shared.db import db_transaction, execute, execute_returning, fetch_all, fetch_one
from shared.helpers import get_performer, now_nairobi, serialize_row, serialize_value

router = APIRouter(tags=["Customers"])


@router.get("/api/customers")
@router.get("/api/customers/index.php")
def list_or_get_customers(
    id: int | None = Query(default=None),
    search: str | None = Query(default=None),
    _user: dict[str, Any] = Depends(get_current_user),
):
    if id is not None:
        customer = fetch_one("SELECT * FROM customers WHERE id = :cid", {"cid": id})
        if not customer:
            return JSONResponse(status_code=404, content={"success": False, "message": "Customer not found"})
        data = serialize_row(customer) or {}
        purchases = fetch_all(
            "SELECT * FROM sales WHERE customer_id = :cid ORDER BY sale_date DESC LIMIT 10",
            {"cid": id},
        )
        debts = fetch_all(
            "SELECT * FROM debt_orders WHERE customer_id = :cid AND status != 'paid' ORDER BY due_date ASC",
            {"cid": id},
        )
        data["recent_purchases"] = [serialize_row(p) for p in purchases]
        data["pending_debts"] = [serialize_row(d) for d in debts]
        return {"success": True, "customer": data}

    if search and search.strip():
        q = f"%{search.strip()}%"
        rows = fetch_all(
            "SELECT * FROM customers WHERE name ILIKE :q OR mobile ILIKE :q OR email ILIKE :q ORDER BY name ASC",
            {"q": q},
        )
    else:
        rows = fetch_all("SELECT * FROM customers ORDER BY name ASC")

    customers = [serialize_row(r) for r in rows]
    return {"success": True, "customers": customers, "count": len(customers)}


@router.post("/api/customers", status_code=201)
@router.post("/api/customers/index.php", status_code=201)
def create_customer(
    payload: dict[str, Any] = Body(...),
    _user: dict[str, Any] = Depends(get_current_user),
):
    name = str(payload.get("name") or "").strip()
    if not name:
        return JSONResponse(status_code=400, content={"success": False, "message": "Customer name is required"})

    now = now_nairobi()
    customer = execute_returning(
        """
        INSERT INTO customers (name, mobile, email, address, created_at, updated_at)
        VALUES (:name, :mobile, :email, :address, :now, :now)
        RETURNING *
        """,
        {
            "name": name,
            "mobile": payload.get("mobile") or "",
            "email": payload.get("email") or "",
            "address": payload.get("address") or "",
            "now": now,
        },
    )
    data = serialize_row(customer)
    return JSONResponse(
        status_code=201,
        content={"success": True, "message": "Customer created successfully", "customer": data},
    )


@router.put("/api/customers")
@router.put("/api/customers/index.php")
def update_customer(
    payload: dict[str, Any] = Body(...),
    _user: dict[str, Any] = Depends(get_current_user),
):
    cust_id = payload.get("id")
    if not cust_id:
        return JSONResponse(status_code=400, content={"success": False, "message": "Customer ID is required"})

    set_clauses: list[str] = []
    params: dict[str, Any] = {"cid": int(cust_id), "now": now_nairobi()}
    for field in ("name", "mobile", "email", "address"):
        if field in payload and payload[field] is not None:
            set_clauses.append(f"{field} = :{field}")
            params[field] = payload[field]

    if not set_clauses:
        return JSONResponse(status_code=400, content={"success": False, "message": "No fields to update"})

    set_clauses.append("updated_at = :now")
    execute(f"UPDATE customers SET {', '.join(set_clauses)} WHERE id = :cid", params)
    customer = fetch_one("SELECT * FROM customers WHERE id = :cid", {"cid": int(cust_id)})
    if not customer:
        return JSONResponse(status_code=404, content={"success": False, "message": "Customer not found"})
    return {"success": True, "message": "Customer updated successfully", "customer": serialize_row(customer)}


@router.delete("/api/customers")
@router.delete("/api/customers/index.php")
def delete_customer(
    id: int | None = Query(default=None),
    payload: dict[str, Any] | None = Body(default=None),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    body = payload or {}
    cust_id = id or body.get("id")
    if not cust_id:
        return JSONResponse(status_code=400, content={"success": False, "message": "Customer ID is required"})

    debts = fetch_one(
        "SELECT COUNT(*) AS count FROM debt_orders WHERE customer_id = :cid AND status != 'paid'",
        {"cid": int(cust_id)},
    )
    if debts and int(debts["count"]) > 0:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "Cannot delete customer with pending debts"},
        )

    customer = fetch_one("SELECT * FROM customers WHERE id = :cid", {"cid": int(cust_id)})
    if not customer:
        return JSONResponse(status_code=404, content={"success": False, "message": "Customer not found"})

    performer = get_performer(body, current_user)
    with db_transaction() as conn:
        conn.execute(
            text(
                """
                INSERT INTO deleted_items
                    (entity_type, entity_id, entity_label, data, deleted_by_id, deleted_by_name, deleted_by_role, reason, deleted_at)
                VALUES
                    ('customer', :eid, :label, :data, :uid, :uname, :urole, :reason, :ts)
                """
            ),
            {
                "eid": int(customer["id"]),
                "label": customer["name"],
                "data": json.dumps(serialize_value(customer)),
                "uid": performer["id"],
                "uname": performer["name"],
                "urole": performer["role"],
                "reason": body.get("reason"),
                "ts": now_nairobi(),
            },
        )
        conn.execute(text("DELETE FROM customers WHERE id = :cid"), {"cid": int(cust_id)})

    return {"success": True, "message": "Customer deleted successfully"}
