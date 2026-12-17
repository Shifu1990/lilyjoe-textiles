"""Financial, Inventory Valuation, Cashier Audit & Debtors Aging Reports with CSV & Excel exports."""

from __future__ import annotations

import io
from datetime import timedelta
from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

from shared.db import fetch_all
from shared.helpers import now_nairobi
from streamlit_app.ui import fmt_kes, load_company_settings, render_kpi_card


def _df_to_excel_bytes(sheets: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        for sheet_name, df in sheets.items():
            safe_df = df.copy()
            # Ensure timezone-naive timestamps for openpyxl compatibility
            for col in safe_df.columns:
                if isinstance(safe_df[col].dtype, pd.DatetimeTZDtype):
                    safe_df[col] = safe_df[col].dt.tz_localize(None)
            safe_df.to_excel(writer, sheet_name=sheet_name[:31], index=False)
    buf.seek(0)
    return buf.getvalue()


def render_reports(user: dict[str, Any]) -> None:
    cfg = load_company_settings()
    currency = cfg.get("currency") or "KES"

    st.title("Reports & Excel / CSV Exports")
    st.caption("Generate audit-ready financial, inventory valuation, cashier performance, and debtors aging reports.")

    today = now_nairobi().date()
    r1, r2 = st.columns(2)
    start_d = r1.date_input("Report Start Date", value=today - timedelta(days=29), key="rep_start")
    end_d = r2.date_input("Report End Date", value=today, key="rep_end")
    if start_d > end_d:
        start_d, end_d = end_d, start_d

    start_dt = f"{start_d.isoformat()} 00:00:00"
    end_dt = f"{end_d.isoformat()} 23:59:59"

    tab_sales, tab_inv, tab_cashier, tab_debtors = st.tabs(
        ["Sales & Profit", "Inventory Valuation", "Cashier Audit", "Debtors Aging"]
    )

    # -----------------------------------------------------------------------
    # TAB 1: SALES & PROFIT
    # -----------------------------------------------------------------------
    with tab_sales:
        rows = fetch_all(
            """
            SELECT s.order_number, s.sale_date,
                   COALESCE(u.full_name, u.username, 'Unknown') AS cashier,
                   COALESCE(s.customer_name, 'Walk-in') AS customer,
                   s.payment_method, s.payment_status,
                   s.subtotal, s.discount, s.total AS revenue,
                   s.profit AS net_profit, s.unexpected_profit,
                   s.amount_paid, s.amount_due
            FROM sales s
            LEFT JOIN users u ON s.user_id = u.id
            WHERE s.sale_date >= :s AND s.sale_date <= :e
            ORDER BY s.sale_date DESC
            """,
            {"s": start_dt, "e": end_dt},
        )
        df = pd.DataFrame(rows)
        if df.empty:
            st.info("No sales recorded in this date range.")
        else:
            for col in ("subtotal", "discount", "revenue", "net_profit", "unexpected_profit", "amount_paid", "amount_due"):
                df[col] = df[col].astype(float)

            tot_rev = df["revenue"].sum()
            tot_prof = df["net_profit"].sum()
            margin = (tot_prof / tot_rev * 100.0) if tot_rev > 0 else 0.0

            k1, k2, k3, k4 = st.columns(4)
            with k1:
                render_kpi_card("Period Revenue", fmt_kes(tot_rev, currency), f"{len(df):,} orders")
            with k2:
                render_kpi_card("Period Net Profit", fmt_kes(tot_prof, currency), f"Margin: {margin:.1f}%")
            with k3:
                render_kpi_card("Unexpected Profit", fmt_kes(df["unexpected_profit"].sum(), currency), "Above minimum price")
            with k4:
                render_kpi_card("Total Discounts", fmt_kes(df["discount"].sum(), currency), "Applied at checkout")

            st.markdown("")
            st.dataframe(df, width="stretch", hide_index=True)

            b1, b2 = st.columns(2)
            b1.download_button(
                "Download Sales Report (CSV)",
                data=df.to_csv(index=False).encode("utf-8"),
                file_name=f"sales_report_{start_d}_{end_d}.csv",
                mime="text/csv",
                width="stretch",
            )
            b2.download_button(
                "Download Sales Report (Excel .xlsx)",
                data=_df_to_excel_bytes({"Sales_Report": df}),
                file_name=f"sales_report_{start_d}_{end_d}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
                width="stretch",
            )

    # -----------------------------------------------------------------------
    # TAB 2: INVENTORY VALUATION
    # -----------------------------------------------------------------------
    with tab_inv:
        inv_rows = fetch_all(
            """
            SELECT p.sku, p.barcode, p.name AS product,
                   COALESCE(c.name, 'Uncategorized') AS category,
                   p.current_stock AS stock, p.minimum_stock,
                   p.cost_price, p.selling_price,
                   (p.current_stock * p.cost_price) AS cost_value,
                   (p.current_stock * p.selling_price) AS retail_value,
                   (p.current_stock * (p.selling_price - p.cost_price)) AS potential_profit
            FROM products p
            LEFT JOIN categories c ON p.category_id = c.id
            WHERE p.status = 'active' AND p.deleted_at IS NULL
            ORDER BY cost_value DESC
            """
        )
        inv_df = pd.DataFrame(inv_rows)
        if inv_df.empty:
            st.info("No active inventory found.")
        else:
            for col in ("stock", "minimum_stock", "cost_price", "selling_price", "cost_value", "retail_value", "potential_profit"):
                inv_df[col] = inv_df[col].astype(float)

            by_cat = (
                inv_df.groupby("category", as_index=False)[["stock", "cost_value", "retail_value", "potential_profit"]]
                .sum()
                .sort_values("cost_value", ascending=False)
            )

            ik1, ik2, ik3 = st.columns(3)
            with ik1:
                render_kpi_card("Total Stock Cost Value", fmt_kes(inv_df["cost_value"].sum(), currency), f"{len(inv_df):,} active SKUs")
            with ik2:
                render_kpi_card("Total Retail Value", fmt_kes(inv_df["retail_value"].sum(), currency), "At standard selling price")
            with ik3:
                render_kpi_card("Projected Gross Profit", fmt_kes(inv_df["potential_profit"].sum(), currency), "If full inventory sells")

            st.markdown("")
            fig_cat = px.bar(
                by_cat,
                x="category",
                y=["cost_value", "retail_value"],
                barmode="group",
                labels={"value": currency, "category": "Category", "variable": "Valuation"},
                color_discrete_map={"cost_value": "#64748b", "retail_value": "#2563eb"},
            )
            fig_cat.update_layout(height=300, margin=dict(l=10, r=10, t=10, b=10))
            st.plotly_chart(fig_cat, width="stretch")

            st.dataframe(inv_df, width="stretch", hide_index=True)
            e1, e2 = st.columns(2)
            e1.download_button(
                "Download Inventory Valuation (CSV)",
                data=inv_df.to_csv(index=False).encode("utf-8"),
                file_name=f"inventory_valuation_{today}.csv",
                mime="text/csv",
                width="stretch",
            )
            e2.download_button(
                "Download Inventory Valuation (Excel .xlsx)",
                data=_df_to_excel_bytes({"By_Category": by_cat, "All_SKUs": inv_df}),
                file_name=f"inventory_valuation_{today}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
                width="stretch",
            )

    # -----------------------------------------------------------------------
    # TAB 3: CASHIER AUDIT
    # -----------------------------------------------------------------------
    with tab_cashier:
        cash_rows = fetch_all(
            """
            SELECT COALESCE(u.full_name, u.username, 'Unknown') AS cashier,
                   COALESCE(u.role, 'Cashier') AS role,
                   COUNT(s.id) AS orders,
                   COALESCE(SUM(s.total), 0) AS total_sales,
                   COALESCE(SUM(CASE WHEN s.payment_method = 'cash' THEN s.amount_paid ELSE COALESCE(s.split_cash, 0) END), 0) AS cash_collected,
                   COALESCE(SUM(CASE WHEN s.payment_method = 'mobile' THEN s.amount_paid ELSE COALESCE(s.split_mobile, 0) END), 0) AS mpesa_collected,
                   COALESCE(SUM(s.amount_due), 0) AS credit_issued,
                   COALESCE(SUM(s.profit), 0) AS net_profit,
                   COALESCE(SUM(s.unexpected_profit), 0) AS unexpected_profit
            FROM sales s
            LEFT JOIN users u ON s.user_id = u.id
            WHERE s.sale_date >= :s AND s.sale_date <= :e
            GROUP BY COALESCE(u.full_name, u.username, 'Unknown'), COALESCE(u.role, 'Cashier')
            ORDER BY total_sales DESC
            """,
            {"s": start_dt, "e": end_dt},
        )
        c_df = pd.DataFrame(cash_rows)
        if c_df.empty:
            st.info("No cashier transactions in this date range.")
        else:
            st.dataframe(c_df, width="stretch", hide_index=True)
            st.download_button(
                "Download Cashier Audit (Excel .xlsx)",
                data=_df_to_excel_bytes({"Cashier_Audit": c_df}),
                file_name=f"cashier_audit_{start_d}_{end_d}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
            )

    # -----------------------------------------------------------------------
    # TAB 4: DEBTORS AGING
    # -----------------------------------------------------------------------
    with tab_debtors:
        debt_rows = fetch_all(
            """
            SELECT s.order_number,
                   COALESCE(c.name, s.customer_name, 'Unknown') AS customer,
                   COALESCE(c.mobile, s.customer_mobile, '') AS mobile,
                   s.sale_date, d.due_date, d.status,
                   s.total AS order_total, s.amount_paid, s.amount_due AS balance_due
            FROM debt_orders d
            JOIN sales s ON d.sale_id = s.id
            LEFT JOIN customers c ON d.customer_id = c.id
            WHERE d.status != 'paid' AND s.amount_due > 0
            ORDER BY d.due_date ASC NULLS LAST
            """
        )
        d_df = pd.DataFrame(debt_rows)
        if d_df.empty:
            st.success("No outstanding debtors to report.")
        else:
            today_ts = pd.Timestamp(today)
            d_df["days_overdue"] = d_df["due_date"].apply(
                lambda x: max(0, (today_ts - pd.Timestamp(x)).days) if pd.notna(x) else 0
            )
            d_df["aging_bucket"] = d_df["days_overdue"].apply(
                lambda d: "Current" if d == 0 else ("1-30 Days" if d <= 30 else ("31-60 Days" if d <= 60 else "60+ Days"))
            )
            st.dataframe(d_df, width="stretch", hide_index=True)
            st.download_button(
                "Download Debtors Aging Report (Excel .xlsx)",
                data=_df_to_excel_bytes({"Debtors_Aging": d_df}),
                file_name=f"debtors_aging_{today}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
            )
