"""Transactions reporting router (PostgreSQL native)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from backend.deps import get_current_user
from shared.db import fetch_all, fetch_one
from shared.helpers import serialize_row

router = APIRouter(tags=["Transactions"])


@router.get("/api/transactions")
@router.get("/api/transactions/index.php")
def list_transactions(
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    user_id: int | None = Query(default=None),
    payment_status: str | None = Query(default=None),
    payment_method: str | None = Query(default=None),
    _user: dict[str, Any] = Depends(get_current_user),
):
    where = ["1=1"]
    params: dict[str, Any] = {}
    if date_from:
        where.append("CAST(s.sale_date AS DATE) >= :df")
        params["df"] = date_from
    if date_to:
        where.append("CAST(s.sale_date AS DATE) <= :dt")
        params["dt"] = date_to
    if user_id is not None:
        where.append("s.user_id = :uid")
        params["uid"] = user_id
    if payment_status:
        where.append("s.payment_status = :ps")
        params["ps"] = payment_status
    if payment_method:
        where.append("s.payment_method = :pm")
        params["pm"] = payment_method

    where_sql = " AND ".join(where)
    rows = fetch_all(
        f"""
        SELECT s.*, u.full_name AS cashier_name,
               CASE
                   WHEN s.payment_status = 'paid' THEN 'Completed'
                   WHEN s.payment_status = 'partial' THEN 'Partial Payment'
                   WHEN s.payment_status = 'pending' THEN 'Pending'
                   ELSE 'Unknown'
               END AS status_display
        FROM sales s
        LEFT JOIN users u ON s.user_id = u.id
        WHERE {where_sql}
        ORDER BY s.sale_date DESC
        LIMIT 500
        """,
        params,
    )

    totals = fetch_one(
        f"""
        SELECT COUNT(*) AS total_transactions,
               COALESCE(SUM(s.total), 0) AS revenue,
               COALESCE(SUM(s.profit), 0) AS profit,
               COALESCE(SUM(s.unexpected_profit), 0) AS unexpected_profit,
               COALESCE(SUM(CASE WHEN s.payment_method = 'cash' THEN s.total ELSE 0 END), 0) AS cash_total,
               COALESCE(SUM(CASE WHEN s.payment_method = 'mobile' THEN s.total ELSE 0 END), 0) AS mobile_total,
               COALESCE(SUM(CASE WHEN s.payment_status IN ('partial', 'pending') THEN s.amount_due ELSE 0 END), 0) AS pending_debt
        FROM sales s
        WHERE {where_sql}
        """,
        params,
    ) or {}

    txs = [serialize_row(r) for r in rows]
    return {
        "success": True,
        "transactions": txs,
        "sales": txs,
        "totals": {
            "count": int(totals.get("total_transactions") or 0),
            "revenue": float(totals.get("revenue") or 0),
            "profit": float(totals.get("profit") or 0),
            "unexpected_profit": float(totals.get("unexpected_profit") or 0),
            "cash": float(totals.get("cash_total") or 0),
            "mobile": float(totals.get("mobile_total") or 0),
            "debt": float(totals.get("pending_debt") or 0),
        },
        "count": len(txs),
    }
