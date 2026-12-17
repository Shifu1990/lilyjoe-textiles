"""Sales, POS checkout, offline-sync idempotency, and debt settlement router."""

from __future__ import annotations

import json
import secrets
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from backend.deps import get_current_user
from shared.config import APP_CURRENCY
from shared.db import db_transaction, execute, fetch_all, fetch_one
from shared.helpers import (
    get_performer,
    log_activity,
    now_nairobi,
    parse_device_time,
    serialize_row,
    serialize_value,
)

router = APIRouter(tags=["Sales"])


def _generate_order_number(conn, client_order_id: str | None = None) -> str:
    """Use client_order_id when provided (offline sync), else generate unique YYYYMMDD###."""
    if client_order_id and client_order_id.strip():
        return client_order_id.strip()[:50]

    now = now_nairobi()
    today_iso = now.strftime("%Y-%m-%d")
    today_prefix = now.strftime("%Y%m%d")
    row = conn.execute(
        text("SELECT COUNT(*) AS cnt FROM sales WHERE CAST(sale_date AS DATE) = :d"),
        {"d": today_iso},
    ).mappings().first()
    seq = int((row or {}).get("cnt") or 0) + 1
    candidate = f"{today_prefix}{seq:03d}"

    # Guarantee uniqueness under concurrent checkouts
    exists = conn.execute(
        text("SELECT id FROM sales WHERE order_number = :num"),
        {"num": candidate},
    ).first()
    if exists:
        candidate = f"{today_prefix}{seq:03d}-{secrets.token_hex(2).upper()}"
    return candidate


def _enforce_pos_work_hours(user_id: int, device_time: str | None) -> JSONResponse | None:
    """Enforce POS operating hours for non-admin cashiers if enabled in company_settings."""
    try:
        wh = fetch_one("SELECT setting_value FROM company_settings WHERE setting_key = 'pos_work_hours_enabled'")
        if not wh or str(wh.get("setting_value") or "").lower() not in ("true", "1"):
            return None

        user = fetch_one("SELECT role FROM users WHERE id = :uid", {"uid": user_id})
        role = str((user or {}).get("role") or "").lower()
        if role in ("super admin", "superadmin", "admin", "manager"):
            return None

        settings_rows = fetch_all(
            """
            SELECT setting_key, setting_value FROM company_settings
            WHERE setting_key IN ('pos_work_hours_days', 'pos_work_hours_start', 'pos_work_hours_end', 'pos_work_hours_message')
            """
        )
        cfg = {r["setting_key"]: r["setting_value"] for r in settings_rows}
        days_setting = cfg.get("pos_work_hours_days") or "weekdays"
        start_time = cfg.get("pos_work_hours_start") or "06:00"
        end_time = cfg.get("pos_work_hours_end") or "18:00"

        check_dt = parse_device_time(device_time) or now_nairobi()
        dow = check_dt.isoweekday()  # 1=Mon .. 7=Sun
        day_allowed = True
        if days_setting == "weekdays":
            day_allowed = 1 <= dow <= 5
        elif days_setting == "mon_sat":
            day_allowed = 1 <= dow <= 6

        hhmm = check_dt.strftime("%H:%M")
        time_allowed = start_time <= hhmm <= end_time
        if not day_allowed or not time_allowed:
            msg = cfg.get("pos_work_hours_message") or "POS terminal is restricted outside business hours."
            return JSONResponse(status_code=403, content={"success": False, "message": msg})
    except Exception:
        return None
    return None


def _handle_debt_payment(payload: dict[str, Any], request: Request, current_user: dict[str, Any]):
    sale_id = payload.get("sale_id")
    amount = payload.get("amount")
    if sale_id is None or amount is None:
        return JSONResponse(status_code=400, content={"success": False, "message": "Sale ID and amount required"})

    payment_amount = float(amount)
    if payment_amount <= 0:
        return JSONResponse(status_code=400, content={"success": False, "message": "Payment amount must be greater than zero"})

    actor_id = int(payload.get("user_id") or current_user["id"])
    raw_pay_dt = payload.get("payment_date") or request.headers.get("x-device-time")
    payment_date = parse_device_time(raw_pay_dt) or now_nairobi()

    with db_transaction() as conn:
        sale = conn.execute(text("SELECT * FROM sales WHERE id = :sid"), {"sid": int(sale_id)}).mappings().first()
        if not sale:
            return JSONResponse(status_code=404, content={"success": False, "message": "Sale not found"})

        debt_order = conn.execute(
            text("SELECT * FROM debt_orders WHERE sale_id = :sid"), {"sid": int(sale_id)}
        ).mappings().first()
        if not debt_order:
            return JSONResponse(status_code=404, content={"success": False, "message": "No debt found for this sale"})

        new_paid = float(sale.get("amount_paid") or 0) + payment_amount
        new_due = float(sale.get("total") or 0) - new_paid
        new_status = "paid" if new_due <= 0.005 else "partial"
        clamped_due = max(0.0, round(new_due, 2))

        conn.execute(
            text(
                """
                UPDATE sales
                SET amount_paid = :paid, amount_due = :due, payment_status = :status, updated_at = :now
                WHERE id = :sid
                """
            ),
            {"paid": round(new_paid, 2), "due": clamped_due, "status": new_status, "now": payment_date, "sid": int(sale_id)},
        )

        conn.execute(
            text(
                """
                UPDATE debt_orders
                SET amount_paid = COALESCE(amount_paid, 0) + :amt, status = :status, updated_at = :now
                WHERE sale_id = :sid
                """
            ),
            {"amt": payment_amount, "status": new_status, "now": payment_date, "sid": int(sale_id)},
        )

        conn.execute(
            text(
                """
                INSERT INTO debt_payments
                    (debt_id, sale_id, amount, payment_method, mpesa_code, user_id, notes, payment_date, created_at)
                VALUES
                    (:did, :sid, :amt, :pm, :mpesa, :uid, :notes, :pdate, :pdate)
                """
            ),
            {
                "did": int(debt_order["id"]),
                "sid": int(sale_id),
                "amt": payment_amount,
                "pm": payload.get("payment_method") or "cash",
                "mpesa": payload.get("mpesa_code"),
                "uid": actor_id,
                "notes": payload.get("notes") or "Debt payment",
                "pdate": payment_date,
            },
        )

        if sale.get("customer_id"):
            conn.execute(
                text(
                    "UPDATE customers SET total_debt = GREATEST(COALESCE(total_debt, 0) - :amt, 0), updated_at = :now WHERE id = :cid"
                ),
                {"amt": payment_amount, "now": payment_date, "cid": int(sale["customer_id"])},
            )

    updated = serialize_row(fetch_one("SELECT * FROM sales WHERE id = :sid", {"sid": int(sale_id)}))
    order_num = (updated or {}).get("order_number") or f"#{sale_id}"
    log_activity(
        actor_id,
        "debt_payment",
        f"Recorded debt payment of {APP_CURRENCY} {payment_amount:,.2f} for order {order_num}",
        device_time=payment_date.strftime("%Y-%m-%d %H:%M:%S"),
    )

    return JSONResponse(
        status_code=200,
        content={
            "success": True,
            "message": "Debt fully paid!" if new_status == "paid" else "Payment recorded",
            "sale": updated,
            "new_status": new_status,
        },
    )


@router.get("/api/sales")
@router.get("/api/sales/index.php")
def list_or_get_sales(
    request: Request,
    id: int | None = Query(default=None),
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    payment_status: str | None = Query(default=None),
    user_id: int | None = Query(default=None),
    all: str | None = Query(default=None),
    device_date: str | None = Query(default=None),
    _user: dict[str, Any] = Depends(get_current_user),
):
    if id is not None:
        row = fetch_one(
            """
            SELECT s.*, u.full_name AS cashier_name, c.name AS cust_name
            FROM sales s
            LEFT JOIN users u ON s.user_id = u.id
            LEFT JOIN customers c ON s.customer_id = c.id
            WHERE s.id = :sid
            """,
            {"sid": id},
        )
        if not row:
            return JSONResponse(status_code=404, content={"success": False, "message": "Sale not found"})

        sale = serialize_row(row) or {}
        items = fetch_all(
            """
            SELECT si.*, p.minimum_price
            FROM sale_items si
            LEFT JOIN products p ON si.product_id = p.id
            WHERE si.sale_id = :sid
            ORDER BY si.id ASC
            """,
            {"sid": id},
        )
        sale["items"] = [serialize_row(i) for i in items]

        if sale.get("payment_status") != "paid":
            dp = fetch_all(
                """
                SELECT dp.*
                FROM debt_payments dp
                INNER JOIN debt_orders d ON dp.debt_id = d.id
                WHERE d.sale_id = :sid
                ORDER BY dp.payment_date DESC
                """,
                {"sid": id},
            )
            sale["debt_payments"] = [serialize_row(r) for r in dp]

        return {"success": True, "sale": sale}

    where = ["1=1"]
    params: dict[str, Any] = {}

    if date_from:
        where.append("CAST(s.sale_date AS DATE) >= :date_from")
        params["date_from"] = date_from
    if date_to:
        where.append("CAST(s.sale_date AS DATE) <= :date_to")
        params["date_to"] = date_to
    if payment_status:
        where.append("s.payment_status = :pstatus")
        params["pstatus"] = payment_status
    if user_id is not None:
        where.append("s.user_id = :uid")
        params["uid"] = user_id

    if not date_from and not date_to and all is None:
        d_date = device_date
        if not d_date:
            hdr_dt = parse_device_time(request.headers.get("x-device-time"))
            d_date = hdr_dt.strftime("%Y-%m-%d") if hdr_dt else now_nairobi().strftime("%Y-%m-%d")
        where.append("CAST(s.sale_date AS DATE) = :today")
        params["today"] = d_date

    where_sql = " AND ".join(where)
    rows = fetch_all(
        f"""
        SELECT s.id, s.order_number, s.parent_sale_id, s.sale_type, s.customer_id,
               s.customer_name, s.customer_mobile, s.user_id, s.subtotal, s.tax,
               s.discount, s.total, s.profit, s.unexpected_profit, s.payment_method,
               s.mpesa_code, s.split_cash, s.split_mobile, s.payment_status,
               s.amount_paid, s.amount_due, s.notes, s.sale_date, s.created_at,
               u.full_name AS cashier_name, c.name AS cust_name,
               (SELECT COUNT(*) FROM sale_items WHERE sale_id = s.id) AS item_count
        FROM sales s
        LEFT JOIN users u ON s.user_id = u.id
        LEFT JOIN customers c ON s.customer_id = c.id
        WHERE {where_sql}
        ORDER BY s.sale_date DESC
        """,
        params,
    )

    totals = fetch_one(
        f"""
        SELECT COUNT(*) AS count,
               COALESCE(SUM(total), 0) AS revenue,
               COALESCE(SUM(profit), 0) AS profit,
               COALESCE(SUM(unexpected_profit), 0) AS unexpected_profit
        FROM sales s
        WHERE {where_sql}
        """,
        params,
    )

    sales = [serialize_row(r) for r in rows]
    return {
        "success": True,
        "sales": sales,
        "count": len(sales),
        "totals": serialize_row(totals),
    }


@router.post("/api/sales", status_code=201)
@router.post("/api/sales/index.php", status_code=201)
def create_sale_or_debt_payment(
    request: Request,
    payload: dict[str, Any] = Body(...),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    if payload.get("action") == "complete_debt":
        return _handle_debt_payment(payload, request, current_user)

    items = payload.get("items")
    if not isinstance(items, list) or len(items) == 0:
        return JSONResponse(status_code=400, content={"success": False, "message": "Sale items are required"})

    actor_id = int(payload.get("user_id") or current_user["id"])

    # Offline-sync idempotency check: if client_order_id already exists, return existing sale safely
    client_order_id = str(payload.get("client_order_id") or "").strip() or None
    if client_order_id:
        existing = fetch_one("SELECT * FROM sales WHERE order_number = :num", {"num": client_order_id})
        if existing:
            sale_out = serialize_row(existing) or {}
            sale_items = fetch_all("SELECT * FROM sale_items WHERE sale_id = :sid", {"sid": existing["id"]})
            cashier = fetch_one("SELECT full_name FROM users WHERE id = :uid", {"uid": existing["user_id"]})
            sale_out["items"] = [serialize_row(i) for i in sale_items]
            sale_out["cashier_name"] = cashier["full_name"] if cashier else "Unknown"
            return JSONResponse(
                status_code=200,
                content={
                    "success": True,
                    "duplicate": True,
                    "message": "Sale already synced",
                    "sale": sale_out,
                },
            )

    # POS operating hours guard (skipped for offline synced orders that already occurred)
    if not client_order_id:
        raw_time = payload.get("sale_date") or request.headers.get("x-device-time")
        blocked = _enforce_pos_work_hours(actor_id, raw_time)
        if blocked is not None:
            return blocked

    # Validate items & compute totals
    subtotal = 0.0
    total_profit = 0.0
    unexpected_profit = 0.0

    for item in items:
        qty = float(item.get("quantity") if item.get("quantity") is not None else 1)
        unit_price = float(item.get("unit_price") or 0)
        cost_price = float(item.get("cost_price") or 0)
        min_price = float(item.get("minimum_price") if item.get("minimum_price") is not None else unit_price)

        if cost_price > 0 and unit_price < cost_price:
            pname = str(item.get("product_name") or "Product")
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": f"Selling price for '{pname}' ({APP_CURRENCY} {unit_price}) cannot be less than its cost price ({APP_CURRENCY} {cost_price}).",
                },
            )

        subtotal += qty * unit_price
        total_profit += (unit_price - cost_price) * qty
        unexpected_profit += (unit_price - min_price) * qty

    tax = float(payload.get("tax") or 0)
    discount = float(payload.get("discount") or 0)
    total = round(subtotal + tax - discount, 2)

    # IMPORTANT: Preserve explicit 0 payment (full debt order)
    if "amount_paid" in payload and payload["amount_paid"] is not None and payload["amount_paid"] != "":
        amount_paid = float(payload["amount_paid"])
    else:
        amount_paid = total

    amount_due = round(max(0.0, total - amount_paid), 2)

    payment_status = "paid"
    payment_method = str(payload.get("payment_method") or "cash")

    if amount_due > 0:
        payment_status = "partial" if amount_paid > 0 else "pending"
        payment_method = "debt"
        if not payload.get("customer_name") and not payload.get("customer_id"):
            return JSONResponse(
                status_code=400,
                content={"success": False, "message": "Customer name and phone number are required for debt / unpaid orders."},
            )

    split_cash = payload.get("split_cash")
    split_mobile = payload.get("split_mobile")

    raw_sale_dt = payload.get("sale_date") or request.headers.get("x-device-time")
    sale_date = parse_device_time(raw_sale_dt) or now_nairobi()

    with db_transaction() as conn:
        order_number = _generate_order_number(conn, client_order_id)

        inserted = conn.execute(
            text(
                """
                INSERT INTO sales
                    (order_number, sale_date, customer_id, customer_name, customer_mobile, user_id,
                     subtotal, tax, discount, total, profit, unexpected_profit, payment_method, mpesa_code,
                     split_cash, split_mobile, payment_status, amount_paid, amount_due, notes, receipt_html,
                     created_at, updated_at)
                VALUES
                    (:order_number, :sale_date, :customer_id, :customer_name, :customer_mobile, :user_id,
                     :subtotal, :tax, :discount, :total, :profit, :unexpected_profit, :payment_method, :mpesa_code,
                     :split_cash, :split_mobile, :payment_status, :amount_paid, :amount_due, :notes, :receipt_html,
                     :sale_date, :sale_date)
                RETURNING id
                """
            ),
            {
                "order_number": order_number,
                "sale_date": sale_date,
                "customer_id": payload.get("customer_id") or None,
                "customer_name": payload.get("customer_name") or None,
                "customer_mobile": payload.get("customer_mobile") or None,
                "user_id": actor_id,
                "subtotal": round(subtotal, 2),
                "tax": round(tax, 2),
                "discount": round(discount, 2),
                "total": total,
                "profit": round(total_profit, 2),
                "unexpected_profit": round(unexpected_profit, 2),
                "payment_method": payment_method,
                "mpesa_code": payload.get("mpesa_code") or None,
                "split_cash": split_cash,
                "split_mobile": split_mobile,
                "payment_status": payment_status,
                "amount_paid": round(amount_paid, 2),
                "amount_due": amount_due,
                "notes": payload.get("notes") or None,
                "receipt_html": payload.get("receipt_html") or None,
            },
        ).mappings().first()
        sale_id = int(inserted["id"])

        for item in items:
            qty = float(item.get("quantity") if item.get("quantity") is not None else 1)
            unit_price = float(item.get("unit_price") or 0)
            cost_price = float(item.get("cost_price") or 0)
            min_price = float(item.get("minimum_price") if item.get("minimum_price") is not None else unit_price)
            item_total = round(qty * unit_price, 2)
            item_profit = round((unit_price - cost_price) * qty, 2)
            item_unexp = round((unit_price - min_price) * qty, 2)

            raw_base = item.get("base_quantity")
            base_qty = float(raw_base) if raw_base not in (None, "") else qty
            unit_label = item.get("unit_label") or None

            conn.execute(
                text(
                    """
                    INSERT INTO sale_items
                        (sale_id, product_id, product_name, quantity, unit_label, base_quantity,
                         unit_price, cost_price, minimum_price, discount, total, profit, unexpected_profit, created_at)
                    VALUES
                        (:sid, :pid, :pname, :qty, :ulbl, :bqty,
                         :uprice, :cprice, :mprice, :disc, :tot, :prof, :unexp, :ts)
                    """
                ),
                {
                    "sid": sale_id,
                    "pid": item.get("product_id"),
                    "pname": item.get("product_name") or "Item",
                    "qty": qty,
                    "ulbl": unit_label,
                    "bqty": base_qty,
                    "uprice": unit_price,
                    "cprice": cost_price,
                    "mprice": min_price,
                    "disc": float(item.get("discount") or 0),
                    "tot": item_total,
                    "prof": item_profit,
                    "unexp": item_unexp,
                    "ts": sale_date,
                },
            )

            if item.get("product_id"):
                prod = conn.execute(
                    text("SELECT id, name, current_stock FROM products WHERE id = :pid"),
                    {"pid": int(item["product_id"])},
                ).mappings().first()
                if prod:
                    prev_stock = float(prod.get("current_stock") or 0)
                    new_stock = prev_stock - base_qty
                    sold_int = int(round(base_qty))
                    conn.execute(
                        text(
                            """
                            UPDATE products
                            SET current_stock = :ns,
                                stock_quantity = :ns,
                                total_sold = COALESCE(total_sold, 0) + :si,
                                updated_at = :ts
                            WHERE id = :pid
                            """
                        ),
                        {"ns": new_stock, "si": sold_int, "ts": sale_date, "pid": int(prod["id"])},
                    )
                    reason = f"Sale - Order #{order_number}" + (f" ({qty:g} {unit_label})" if unit_label else "")
                    conn.execute(
                        text(
                            """
                            INSERT INTO stock_movements
                                (product_id, product_name, type, quantity, previous_stock, new_stock,
                                 user_id, reference_id, reference_type, reason, movement_date, created_at)
                            VALUES
                                (:pid, :pname, 'sale', :qty, :ps, :ns, :uid, :ref_id, 'sale', :reason, :ts, :ts)
                            """
                        ),
                        {
                            "pid": int(prod["id"]),
                            "pname": item.get("product_name") or prod["name"],
                            "qty": -base_qty,
                            "ps": prev_stock,
                            "ns": new_stock,
                            "uid": actor_id,
                            "ref_id": sale_id,
                            "reason": reason,
                            "ts": sale_date,
                        },
                    )

        customer_id = payload.get("customer_id") or None
        if amount_due > 0:
            raw_due = payload.get("due_date")
            due_dt = parse_device_time(raw_due)
            due_date_str = due_dt.strftime("%Y-%m-%d") if due_dt else (sale_date + timedelta(days=30)).strftime("%Y-%m-%d")

            if not customer_id and payload.get("customer_name"):
                cust_mobile = str(payload.get("customer_mobile") or "").strip()
                if cust_mobile:
                    found = conn.execute(
                        text("SELECT id FROM customers WHERE mobile = :m"), {"m": cust_mobile}
                    ).mappings().first()
                    if found:
                        customer_id = int(found["id"])
                if not customer_id:
                    new_c = conn.execute(
                        text(
                            """
                            INSERT INTO customers (name, mobile, total_purchases, total_debt, created_at, updated_at)
                            VALUES (:n, :m, 0, 0, :ts, :ts)
                            RETURNING id
                            """
                        ),
                        {"n": str(payload["customer_name"]).strip(), "m": cust_mobile or None, "ts": sale_date},
                    ).mappings().first()
                    customer_id = int(new_c["id"])

                conn.execute(
                    text("UPDATE sales SET customer_id = :cid WHERE id = :sid"),
                    {"cid": customer_id, "sid": sale_id},
                )

            conn.execute(
                text(
                    """
                    INSERT INTO debt_orders
                        (sale_id, customer_id, amount_due, amount_paid, due_date, status, notes, created_at, updated_at)
                    VALUES
                        (:sid, :cid, :due, 0, :ddate, :status, :notes, :ts, :ts)
                    """
                ),
                {
                    "sid": sale_id,
                    "cid": customer_id,
                    "due": amount_due,
                    "ddate": due_date_str,
                    "status": payment_status,
                    "notes": payload.get("notes"),
                    "ts": sale_date,
                },
            )
            if customer_id:
                conn.execute(
                    text(
                        "UPDATE customers SET total_debt = COALESCE(total_debt, 0) + :due, updated_at = :ts WHERE id = :cid"
                    ),
                    {"due": amount_due, "ts": sale_date, "cid": int(customer_id)},
                )

        if customer_id:
            conn.execute(
                text(
                    """
                    UPDATE customers
                    SET total_purchases = COALESCE(total_purchases, 0) + :tot,
                        last_purchase_date = :ts,
                        updated_at = :ts
                    WHERE id = :cid
                    """
                ),
                {"tot": total, "ts": sale_date, "cid": int(customer_id)},
            )

    sale_out = serialize_row(fetch_one("SELECT * FROM sales WHERE id = :sid", {"sid": sale_id})) or {}
    sale_items = fetch_all("SELECT * FROM sale_items WHERE sale_id = :sid ORDER BY id ASC", {"sid": sale_id})
    cashier = fetch_one("SELECT full_name FROM users WHERE id = :uid", {"uid": actor_id})
    sale_out["items"] = [serialize_row(i) for i in sale_items]
    sale_out["cashier_name"] = cashier["full_name"] if cashier else "Unknown"

    log_activity(
        actor_id,
        "debt_payment" if payment_status == "debt" else "sale_created",
        f"Processed order #{order_number} ({payment_status}) — {APP_CURRENCY} {total:,.2f}",
        device_time=sale_date.strftime("%Y-%m-%d %H:%M:%S"),
    )

    return JSONResponse(
        status_code=201,
        content={"success": True, "message": "Sale completed successfully", "sale": sale_out},
    )


@router.patch("/api/sales")
@router.patch("/api/sales/index.php")
@router.put("/api/sales")
@router.put("/api/sales/index.php")
def update_sale(
    id: int | None = Query(default=None),
    payload: dict[str, Any] = Body(default={}),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    sale_id = payload.get("id") or id
    if not sale_id:
        return JSONResponse(status_code=400, content={"success": False, "message": "Sale ID is required"})

    set_clauses: list[str] = []
    params: dict[str, Any] = {"sid": int(sale_id), "now": now_nairobi()}
    for field in ("receipt_html", "mpesa_code", "notes"):
        if field in payload:
            set_clauses.append(f"{field} = :{field}")
            params[field] = payload[field]

    if not set_clauses:
        return JSONResponse(status_code=400, content={"success": False, "message": "No valid fields provided for update"})

    set_clauses.append("updated_at = :now")
    execute(f"UPDATE sales SET {', '.join(set_clauses)} WHERE id = :sid", params)

    updated = serialize_row(fetch_one("SELECT * FROM sales WHERE id = :sid", {"sid": int(sale_id)}))
    if not updated:
        return JSONResponse(status_code=404, content={"success": False, "message": "Sale not found"})

    log_activity(current_user["id"], "sale_updated", f"Updated sale {updated.get('order_number') or f'#{sale_id}'}")
    return {"success": True, "message": "Sale updated successfully", "sale": updated}


@router.delete("/api/sales")
@router.delete("/api/sales/index.php")
def delete_sale(
    id: int = Query(...),
    reason: str | None = Query(default=None),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    sale = fetch_one("SELECT * FROM sales WHERE id = :sid", {"sid": id})
    if not sale:
        return JSONResponse(status_code=404, content={"success": False, "message": "Sale not found"})

    items = fetch_all("SELECT * FROM sale_items WHERE sale_id = :sid", {"sid": id})
    snapshot = dict(sale)
    snapshot["items"] = items
    performer = get_performer({}, current_user)
    now = now_nairobi()

    with db_transaction() as conn:
        conn.execute(
            text(
                """
                INSERT INTO deleted_items
                    (entity_type, entity_id, entity_label, data, deleted_by_id, deleted_by_name, deleted_by_role, reason, deleted_at)
                VALUES
                    ('sale', :eid, :label, :data, :uid, :uname, :urole, :reason, :ts)
                """
            ),
            {
                "eid": int(sale["id"]),
                "label": sale.get("order_number") or f"#{id}",
                "data": json.dumps(serialize_value(snapshot)),
                "uid": performer["id"],
                "uname": performer["name"],
                "urole": performer["role"],
                "reason": reason,
                "ts": now,
            },
        )

        for it in items:
            if it.get("product_id"):
                restore_qty = float(it["base_quantity"]) if it.get("base_quantity") is not None else float(it.get("quantity") or 0)
                restore_int = int(round(restore_qty))
                conn.execute(
                    text(
                        """
                        UPDATE products
                        SET current_stock = COALESCE(current_stock, 0) + :rq,
                            stock_quantity = COALESCE(stock_quantity, 0) + :rq,
                            total_sold = GREATEST(COALESCE(total_sold, 0) - :ri, 0),
                            updated_at = :ts
                        WHERE id = :pid
                        """
                    ),
                    {"rq": restore_qty, "ri": restore_int, "ts": now, "pid": int(it["product_id"])},
                )

        debt_orders = conn.execute(text("SELECT * FROM debt_orders WHERE sale_id = :sid"), {"sid": id}).mappings().all()
        for d in debt_orders:
            conn.execute(text("DELETE FROM debt_payments WHERE debt_id = :did"), {"did": int(d["id"])})
            outstanding = float(d.get("amount_due") or 0) - float(d.get("amount_paid") or 0)
            if d.get("customer_id") and outstanding > 0:
                conn.execute(
                    text("UPDATE customers SET total_debt = GREATEST(COALESCE(total_debt, 0) - :out, 0) WHERE id = :cid"),
                    {"out": outstanding, "cid": int(d["customer_id"])},
                )

        conn.execute(text("DELETE FROM debt_orders WHERE sale_id = :sid"), {"sid": id})
        conn.execute(
            text("DELETE FROM stock_movements WHERE reference_id = :sid AND reference_type = 'sale'"),
            {"sid": id},
        )
        conn.execute(text("DELETE FROM sale_items WHERE sale_id = :sid"), {"sid": id})
        conn.execute(text("DELETE FROM sales WHERE id = :sid"), {"sid": id})

    total_str = f" ({APP_CURRENCY} {float(sale.get('total') or 0):,.2f})" if sale.get("total") is not None else ""
    log_activity(current_user["id"], "sale_deleted", f"Deleted/voided order {sale.get('order_number') or f'#{id}'}{total_str}")
    return {"success": True, "message": "Order deleted successfully"}
