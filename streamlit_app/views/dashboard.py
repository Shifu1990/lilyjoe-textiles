"""Executive ERP Dashboard view for LilyJoe Textiles Streamlit Admin Hub."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from shared.db import fetch_all, fetch_one
from shared.helpers import now_nairobi
from streamlit_app.ui import fmt_delta_html, fmt_kes, load_company_settings, render_kpi_card


@st.cache_data(ttl=45, show_spinner=False)
def _load_dashboard_metrics(start_iso: str, end_iso: str) -> dict[str, Any]:
    start_dt = f"{start_iso} 00:00:00"
    end_dt = f"{end_iso} 23:59:59"

    d_start = date.fromisoformat(start_iso)
    d_end = date.fromisoformat(end_iso)
    span_days = max(1, (d_end - d_start).days + 1)
    prev_end = d_start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=span_days - 1)
    prev_start_dt = f"{prev_start.isoformat()} 00:00:00"
    prev_end_dt = f"{prev_end.isoformat()} 23:59:59"

    summary = fetch_one(
        """
        SELECT COUNT(*) AS total_orders,
               COALESCE(SUM(total), 0) AS total_revenue,
               COALESCE(SUM(profit), 0) AS total_profit,
               COALESCE(SUM(unexpected_profit), 0) AS unexpected_profit,
               COALESCE(SUM(amount_paid), 0) AS total_collected,
               COUNT(*) FILTER (WHERE payment_status = 'paid') AS paid_orders,
               COUNT(*) FILTER (WHERE payment_status = 'partial') AS partial_orders,
               COUNT(*) FILTER (WHERE payment_status = 'pending') AS pending_orders
        FROM sales
        WHERE sale_date >= :s AND sale_date <= :e
        """,
        {"s": start_dt, "e": end_dt},
    ) or {}

    prev_summary = fetch_one(
        """
        SELECT COUNT(*) AS total_orders,
               COALESCE(SUM(total), 0) AS total_revenue,
               COALESCE(SUM(profit), 0) AS total_profit
        FROM sales
        WHERE sale_date >= :ps AND sale_date <= :pe
        """,
        {"ps": prev_start_dt, "pe": prev_end_dt},
    ) or {}

    debts = fetch_one(
        """
        SELECT COUNT(*) AS open_debts,
               COALESCE(SUM(GREATEST(amount_due - amount_paid, 0)), 0) AS outstanding_total
        FROM debt_orders
        WHERE status != 'paid'
        """
    ) or {}

    inventory = fetch_one(
        """
        SELECT COUNT(*) AS total_products,
               COUNT(*) FILTER (WHERE current_stock > 0) AS in_stock_count,
               COUNT(*) FILTER (WHERE current_stock <= minimum_stock AND current_stock > 0) AS low_stock_count,
               COUNT(*) FILTER (WHERE current_stock <= 0) AS out_of_stock_count,
               COALESCE(SUM(current_stock * cost_price), 0) AS stock_cost_value,
               COALESCE(SUM(current_stock * selling_price), 0) AS stock_retail_value
        FROM products
        WHERE status = 'active' AND deleted_at IS NULL
        """
    ) or {}

    daily_trend = fetch_all(
        """
        SELECT CAST(sale_date AS DATE) AS day,
               COUNT(*) AS orders,
               COALESCE(SUM(total), 0) AS revenue,
               COALESCE(SUM(profit), 0) AS profit
        FROM sales
        WHERE sale_date >= :s AND sale_date <= :e
        GROUP BY CAST(sale_date AS DATE)
        ORDER BY day ASC
        """,
        {"s": start_dt, "e": end_dt},
    )

    payment_mix = fetch_all(
        """
        SELECT COALESCE(NULLIF(payment_method, ''), 'cash') AS method,
               COUNT(*) AS orders,
               COALESCE(SUM(total), 0) AS amount
        FROM sales
        WHERE sale_date >= :s AND sale_date <= :e
        GROUP BY COALESCE(NULLIF(payment_method, ''), 'cash')
        ORDER BY amount DESC
        """,
        {"s": start_dt, "e": end_dt},
    )

    cashiers = fetch_all(
        """
        SELECT COALESCE(u.full_name, u.username, 'Unknown') AS cashier,
               COUNT(s.id) AS orders,
               COALESCE(SUM(s.total), 0) AS revenue,
               COALESCE(SUM(s.profit), 0) AS profit,
               COALESCE(SUM(s.unexpected_profit), 0) AS unexpected_profit
        FROM sales s
        LEFT JOIN users u ON s.user_id = u.id
        WHERE s.sale_date >= :s AND s.sale_date <= :e
        GROUP BY COALESCE(u.full_name, u.username, 'Unknown')
        ORDER BY revenue DESC
        """,
        {"s": start_dt, "e": end_dt},
    )

    top_products = fetch_all(
        """
        SELECT si.product_name AS product,
               COALESCE(SUM(si.quantity), 0) AS qty_sold,
               COALESCE(SUM(si.total), 0) AS revenue,
               COALESCE(SUM(si.profit), 0) AS profit
        FROM sale_items si
        JOIN sales s ON si.sale_id = s.id
        WHERE s.sale_date >= :s AND s.sale_date <= :e
        GROUP BY si.product_name
        ORDER BY revenue DESC
        LIMIT 10
        """,
        {"s": start_dt, "e": end_dt},
    )

    low_stock = fetch_all(
        """
        SELECT p.id, p.name, p.sku, p.current_stock, p.minimum_stock, p.selling_price,
               COALESCE(c.name, 'Uncategorized') AS category
        FROM products p
        LEFT JOIN categories c ON p.category_id = c.id
        WHERE p.status = 'active' AND p.deleted_at IS NULL AND p.current_stock <= p.minimum_stock
        ORDER BY p.current_stock ASC, p.name ASC
        LIMIT 25
        """
    )

    recent_orders = fetch_all(
        """
        SELECT s.order_number, s.sale_date,
               COALESCE(u.full_name, u.username, 'Unknown') AS cashier,
               COALESCE(s.customer_name, 'Walk-in') AS customer,
               s.payment_method, s.payment_status, s.total, s.amount_paid, s.amount_due
        FROM sales s
        LEFT JOIN users u ON s.user_id = u.id
        WHERE s.sale_date >= :s AND s.sale_date <= :e
        ORDER BY s.sale_date DESC
        LIMIT 20
        """,
        {"s": start_dt, "e": end_dt},
    )

    return {
        "span_days": span_days,
        "summary": summary,
        "prev_summary": prev_summary,
        "debts": debts,
        "inventory": inventory,
        "daily_trend": daily_trend,
        "payment_mix": payment_mix,
        "cashiers": cashiers,
        "top_products": top_products,
        "low_stock": low_stock,
        "recent_orders": recent_orders,
    }


def render_dashboard(user: dict[str, Any]) -> None:
    cfg = load_company_settings()
    currency = cfg.get("currency") or "KES"
    daily_target = float(cfg.get("daily_target") or 50000)

    hdr_l, hdr_r = st.columns([3, 1])
    with hdr_l:
        st.title("Executive ERP Dashboard")
        st.caption(f"Live PostgreSQL analytics for **{cfg.get('company_name')}** • Signed in as {user.get('full_name') or user.get('username')}")
    with hdr_r:
        if st.button("Refresh Live Data", width="stretch", type="secondary"):
            _load_dashboard_metrics.clear()
            load_company_settings.clear()
            st.rerun()

    # Period quick filters
    today = now_nairobi().date()
    if "dash_start" not in st.session_state:
        st.session_state["dash_start"] = today - timedelta(days=29)
        st.session_state["dash_end"] = today

    p1, p2, p3, p4, dcol1, dcol2 = st.columns([1, 1, 1, 1, 1.4, 1.4])
    if p1.button("Today", width="stretch"):
        st.session_state["dash_start"] = today
        st.session_state["dash_end"] = today
    if p2.button("7 Days", width="stretch"):
        st.session_state["dash_start"] = today - timedelta(days=6)
        st.session_state["dash_end"] = today
    if p3.button("30 Days", width="stretch"):
        st.session_state["dash_start"] = today - timedelta(days=29)
        st.session_state["dash_end"] = today
    if p4.button("This Month", width="stretch"):
        st.session_state["dash_start"] = today.replace(day=1)
        st.session_state["dash_end"] = today

    start_date = dcol1.date_input("From", value=st.session_state["dash_start"], key="dash_from_input")
    end_date = dcol2.date_input("To", value=st.session_state["dash_end"], key="dash_to_input")
    if start_date > end_date:
        start_date, end_date = end_date, start_date
    st.session_state["dash_start"] = start_date
    st.session_state["dash_end"] = end_date

    with st.spinner("Loading live analytics from Supabase..."):
        data = _load_dashboard_metrics(start_date.isoformat(), end_date.isoformat())

    s = data["summary"]
    ps = data["prev_summary"]
    debts = data["debts"]
    inv = data["inventory"]
    span_days = data["span_days"]

    rev = float(s.get("total_revenue") or 0)
    prev_rev = float(ps.get("total_revenue") or 0)
    prof = float(s.get("total_profit") or 0)
    prev_prof = float(ps.get("total_profit") or 0)
    unexp_prof = float(s.get("unexpected_profit") or 0)
    orders = int(s.get("total_orders") or 0)
    prev_orders = int(ps.get("total_orders") or 0)
    open_debt_amt = float(debts.get("outstanding_total") or 0)
    open_debt_cnt = int(debts.get("open_debts") or 0)
    total_prods = int(inv.get("total_products") or 0)
    in_stock = int(inv.get("in_stock_count") or 0)
    low_stock_cnt = int(inv.get("low_stock_count") or 0)
    oos_cnt = int(inv.get("out_of_stock_count") or 0)
    in_stock_rate = (in_stock / total_prods * 100.0) if total_prods > 0 else 100.0

    # KPI Row
    k1, k2, k3, k4, k5 = st.columns(5)
    with k1:
        render_kpi_card("Total Revenue", fmt_kes(rev, currency), fmt_delta_html(rev, prev_rev))
    with k2:
        extra = f' • Bonus: <span class="lj-badge-up">{fmt_kes(unexp_prof, currency)}</span>' if unexp_prof > 0 else ""
        render_kpi_card("Net Profit", fmt_kes(prof, currency), fmt_delta_html(prof, prev_prof) + extra)
    with k3:
        paid_n = int(s.get("paid_orders") or 0)
        unpaid_n = int(s.get("partial_orders") or 0) + int(s.get("pending_orders") or 0)
        render_kpi_card("Total Orders", f"{orders:,}", f"{fmt_delta_html(orders, prev_orders)} • {paid_n} paid / {unpaid_n} debt")
    with k4:
        render_kpi_card(
            "Outstanding Debts",
            fmt_kes(open_debt_amt, currency),
            f'<span class="lj-badge-warn">{open_debt_cnt} open debt order(s)</span> (all-time)',
        )
    with k5:
        render_kpi_card(
            "Inventory Health",
            f"{in_stock_rate:.1f}% In Stock",
            f"{total_prods} SKUs • <span class='lj-badge-warn'>{low_stock_cnt} low</span> • <span class='lj-badge-down'>{oos_cnt} out</span>",
        )

    # Finance Target Progress Bar
    period_target = max(1.0, daily_target * span_days)
    pct_target = min(rev / period_target, 1.0)
    st.markdown("")
    tcol1, tcol2 = st.columns([3, 1])
    with tcol1:
        st.progress(pct_target, text=f"Period Sales Target ({span_days} day{'s' if span_days > 1 else ''}): {fmt_kes(rev, currency)} / {fmt_kes(period_target, currency)} ({(rev / period_target) * 100:.1f}%)")
    with tcol2:
        st.caption(f"Stock Valuation: **{fmt_kes(inv.get('stock_cost_value'), currency)}** cost / **{fmt_kes(inv.get('stock_retail_value'), currency)}** retail")

    st.divider()

    # Charts Row 1: Revenue/Profit Trend + Payment Method Mix
    c1, c2 = st.columns([2.2, 1])
    with c1:
        st.markdown('<div class="lj-section-title">Revenue & Profit Trend</div>', unsafe_allow_html=True)
        trend_df = pd.DataFrame(data["daily_trend"])
        if not trend_df.empty:
            trend_df["revenue"] = trend_df["revenue"].astype(float)
            trend_df["profit"] = trend_df["profit"].astype(float)
            fig = go.Figure()
            fig.add_trace(
                go.Scatter(
                    x=trend_df["day"],
                    y=trend_df["revenue"],
                    name="Revenue",
                    mode="lines+markers",
                    fill="tozeroy",
                    line=dict(color="#2563eb", width=2.5),
                )
            )
            fig.add_trace(
                go.Scatter(
                    x=trend_df["day"],
                    y=trend_df["profit"],
                    name="Net Profit",
                    mode="lines+markers",
                    line=dict(color="#10b981", width=2.5),
                )
            )
            fig.update_layout(
                height=320,
                margin=dict(l=10, r=10, t=10, b=10),
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                yaxis_title=currency,
                hovermode="x unified",
            )
            st.plotly_chart(fig, width="stretch")
        else:
            st.info("No sales recorded in this date range.")

    with c2:
        st.markdown('<div class="lj-section-title">Payment Methods</div>', unsafe_allow_html=True)
        pm_df = pd.DataFrame(data["payment_mix"])
        if not pm_df.empty:
            pm_df["amount"] = pm_df["amount"].astype(float)
            pm_df["label"] = pm_df["method"].str.upper()
            fig_pm = px.pie(
                pm_df,
                names="label",
                values="amount",
                hole=0.55,
                color_discrete_sequence=["#10b981", "#3b82f6", "#8b5cf6", "#f59e0b", "#ef4444"],
            )
            fig_pm.update_layout(height=320, margin=dict(l=10, r=10, t=10, b=10))
            st.plotly_chart(fig_pm, width="stretch")
        else:
            st.info("No payment breakdown available.")

    # Charts Row 2: Top Selling Products + Cashier Performance
    c3, c4 = st.columns(2)
    with c3:
        st.markdown('<div class="lj-section-title">Top Selling Products</div>', unsafe_allow_html=True)
        tp_df = pd.DataFrame(data["top_products"])
        if not tp_df.empty:
            tp_df["revenue"] = tp_df["revenue"].astype(float)
            tp_df["qty_sold"] = tp_df["qty_sold"].astype(float)
            fig_tp = px.bar(
                tp_df.sort_values("revenue", ascending=True),
                x="revenue",
                y="product",
                orientation="h",
                text_auto=".2s",
                color_discrete_sequence=["#3b82f6"],
                labels={"revenue": f"Revenue ({currency})", "product": ""},
            )
            fig_tp.update_layout(height=320, margin=dict(l=10, r=10, t=10, b=10))
            st.plotly_chart(fig_tp, width="stretch")
        else:
            st.info("No product sales in selected period.")

    with c4:
        st.markdown('<div class="lj-section-title">Cashier Performance</div>', unsafe_allow_html=True)
        cash_df = pd.DataFrame(data["cashiers"])
        if not cash_df.empty:
            for col in ("revenue", "profit", "unexpected_profit"):
                cash_df[col] = cash_df[col].astype(float)
            fig_c = px.bar(
                cash_df,
                x="cashier",
                y=["revenue", "profit"],
                barmode="group",
                color_discrete_map={"revenue": "#2563eb", "profit": "#10b981"},
                labels={"value": currency, "cashier": "Staff", "variable": "Metric"},
            )
            fig_c.update_layout(height=230, margin=dict(l=10, r=10, t=10, b=10))
            st.plotly_chart(fig_c, width="stretch")
            st.dataframe(cash_df, width="stretch", hide_index=True)
        else:
            st.info("No cashier activity in selected period.")

    st.divider()

    # Tables Row: Low Stock Alerts + Recent Orders
    t1, t2 = st.columns([1, 1.3])
    with t1:
        st.markdown('<div class="lj-section-title">Low Stock Alerts</div>', unsafe_allow_html=True)
        ls_df = pd.DataFrame(data["low_stock"])
        if not ls_df.empty:
            st.dataframe(
                ls_df[["name", "sku", "category", "current_stock", "minimum_stock", "selling_price"]],
                width="stretch",
                hide_index=True,
            )
        else:
            st.success("All active products are above minimum stock levels.")

    with t2:
        st.markdown('<div class="lj-section-title">Recent Orders</div>', unsafe_allow_html=True)
        ro_df = pd.DataFrame(data["recent_orders"])
        if not ro_df.empty:
            st.dataframe(ro_df, width="stretch", hide_index=True)
        else:
            st.info("No orders in selected date range.")
