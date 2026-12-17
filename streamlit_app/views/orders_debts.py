"""Sales Ledger, Printable Receipts/Invoices, Order Voiding & Debt Settlement view."""

from __future__ import annotations

import html
import json
from datetime import date, timedelta
from typing import Any

import pandas as pd
import streamlit as st
from sqlalchemy import text

from shared.db import db_transaction, execute, fetch_all, fetch_one
from shared.helpers import log_activity, now_nairobi, serialize_value
from streamlit_app.ui import fmt_kes, load_company_settings, render_kpi_card


def _build_receipt_html(sale: dict[str, Any], items: list[dict[str, Any]], cfg: dict[str, Any]) -> str:
    company = html.escape(str(cfg.get("company_name") or "LilyJoe Textiles"))
    phone = html.escape(str(cfg.get("company_phone") or cfg.get("company_mobile") or ""))
    address = html.escape(str(cfg.get("company_address") or ""))
    footer = html.escape(str(cfg.get("receipt_footer") or cfg.get("branding") or "Thank you for shopping with us!"))
    currency = html.escape(str(cfg.get("currency") or "KES"))

    is_debt = str(sale.get("payment_status") or "") != "paid"
    doc_title = "DEBT INVOICE" if is_debt else "SALES RECEIPT"
    rows_html = []
    for it in items:
        pname = html.escape(str(it.get("product_name") or "Item"))
        qty = float(it.get("quantity") or 0)
        ulbl = f" {html.escape(str(it.get('unit_label')))}" if it.get("unit_label") else ""
        uprice = float(it.get("unit_price") or 0)
        ltotal = float(it.get("total") or (qty * uprice))
        rows_html.append(
            f"<tr><td>{pname}</td><td class='num'>{qty:g}{ulbl}</td><td class='num'>{uprice:,.2f}</td><td class='num'>{ltotal:,.2f}</td></tr>"
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>{doc_title} - {html.escape(str(sale.get('order_number') or sale.get('id')))}</title>
<style>
  body {{ font-family: 'Segoe UI', Arial, sans-serif; margin: 20px auto; max-width: 520px; color: #0f172a; }}
  .box {{ border: 1px solid #cbd5e1; border-radius: 10px; padding: 20px; }}
  h2 {{ margin: 0; text-align: center; }}
  .sub {{ text-align: center; font-size: 12px; color: #475569; margin: 4px 0 12px; }}
  .badge {{ display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 11px; font-weight: 700;
            background: {'#fef3c7; color: #92400e;' if is_debt else '#d1fae5; color: #065f46;'} }}
  .meta {{ font-size: 12px; margin: 12px 0; display: grid; grid-template-columns: 1fr 1fr; gap: 6px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 12px; font-size: 12px; }}
  th, td {{ border-bottom: 1px solid #e2e8f0; padding: 6px 4px; text-align: left; }}
  .num {{ text-align: right; }}
  .totals {{ margin-top: 14px; font-size: 13px; }}
  .totals div {{ display: flex; justify-content: space-between; padding: 3px 0; }}
  .grand {{ font-size: 15px; font-weight: 800; border-top: 2px solid #0f172a; padding-top: 6px; margin-top: 4px; }}
  .footer {{ text-align: center; margin-top: 16px; font-size: 11px; color: #64748b; }}
  .print-btn {{ margin-top: 14px; width: 100%; padding: 9px; background: #1e40af; color: #fff; border: none; border-radius: 8px; cursor: pointer; font-weight: 600; }}
  @media print {{ .print-btn {{ display: none; }} .box {{ border: none; padding: 0; }} }}
</style>
</head>
<body>
  <div class="box">
    <h2>{company}</h2>
    <div class="sub">{address}{' • ' if address and phone else ''}{phone}</div>
    <div style="text-align:center;"><span class="badge">{doc_title}</span></div>
    <div class="meta">
      <div><strong>Order #:</strong> {html.escape(str(sale.get('order_number') or ''))}</div>
      <div><strong>Date:</strong> {html.escape(str(sale.get('sale_date') or ''))}</div>
      <div><strong>Cashier:</strong> {html.escape(str(sale.get('cashier_name') or 'Staff'))}</div>
      <div><strong>Customer:</strong> {html.escape(str(sale.get('customer_name') or 'Walk-in'))}</div>
      <div><strong>Method:</strong> {html.escape(str(sale.get('payment_method') or '').upper())}</div>
      <div><strong>Status:</strong> {html.escape(str(sale.get('payment_status') or '').upper())}</div>
    </div>
    <table>
      <thead><tr><th>Item</th><th class="num">Qty</th><th class="num">Price</th><th class="num">Total</th></tr></thead>
      <tbody>{''.join(rows_html)}</tbody>
    </table>
    <div class="totals">
      <div><span>Subtotal</span><span>{currency} {float(sale.get('subtotal') or sale.get('total') or 0):,.2f}</span></div>
      <div><span>Discount</span><span>{currency} {float(sale.get('discount') or 0):,.2f}</span></div>
      <div class="grand"><span>Total</span><span>{currency} {float(sale.get('total') or 0):,.2f}</span></div>
      <div><span>Amount Paid</span><span>{currency} {float(sale.get('amount_paid') or 0):,.2f}</span></div>
      <div><span>Balance Due</span><span>{currency} {float(sale.get('amount_due') or 0):,.2f}</span></div>
    </div>
    <div class="footer">{footer}</div>
    <button class="print-btn" onclick="window.print()">Print / Save PDF</button>
  </div>
</body>
</html>"""


def render_orders_debts(user: dict[str, Any]) -> None:
    cfg = load_company_settings()
    currency = cfg.get("currency") or "KES"

    st.title("Sales Ledger & Debt Tracking")
    st.caption("Inspect orders, print receipts/invoices, void sales safely, and settle customer debt balances.")

    tab_orders, tab_debts = st.tabs(["Sales & Orders Ledger", "Open Debts & Settlement"])

    # -----------------------------------------------------------------------
    # TAB 1: SALES LEDGER
    # -----------------------------------------------------------------------
    with tab_orders:
        today = now_nairobi().date()
        fc1, fc2, fc3, fc4, fc5 = st.columns([1.2, 1.2, 1, 1, 1.6])
        d_from = fc1.date_input("From", value=today - timedelta(days=29), key="ord_from")
        d_to = fc2.date_input("To", value=today, key="ord_to")
        p_status = fc3.selectbox("Status", ["All", "paid", "partial", "pending"], key="ord_status")
        p_method = fc4.selectbox("Method", ["All", "cash", "mobile", "split", "debt"], key="ord_method")
        search_q = fc5.text_input("Search Order / Customer / M-Pesa", placeholder="Order # or name", key="ord_search")

        where = ["CAST(s.sale_date AS DATE) >= :df", "CAST(s.sale_date AS DATE) <= :dt"]
        params: dict[str, Any] = {"df": d_from.isoformat(), "dt": d_to.isoformat()}
        if p_status != "All":
            where.append("s.payment_status = :ps")
            params["ps"] = p_status
        if p_method != "All":
            where.append("s.payment_method = :pm")
            params["pm"] = p_method
        if search_q and search_q.strip():
            where.append("(s.order_number ILIKE :q OR COALESCE(s.customer_name,'') ILIKE :q OR COALESCE(s.mpesa_code,'') ILIKE :q)")
            params["q"] = f"%{search_q.strip()}%"

        sales = fetch_all(
            f"""
            SELECT s.id, s.order_number, s.sale_date,
                   COALESCE(u.full_name, u.username, 'Unknown') AS cashier_name,
                   COALESCE(s.customer_name, 'Walk-in') AS customer_name,
                   s.customer_mobile, s.payment_method, s.mpesa_code, s.payment_status,
                   s.subtotal, s.discount, s.total, s.profit, s.amount_paid, s.amount_due, s.notes
            FROM sales s
            LEFT JOIN users u ON s.user_id = u.id
            WHERE {' AND '.join(where)}
            ORDER BY s.sale_date DESC
            LIMIT 300
            """,
            params,
        )

        tot_rev = sum(float(r.get("total") or 0) for r in sales)
        tot_prof = sum(float(r.get("profit") or 0) for r in sales)
        tot_paid = sum(float(r.get("amount_paid") or 0) for r in sales)
        tot_due = sum(float(r.get("amount_due") or 0) for r in sales)

        k1, k2, k3, k4 = st.columns(4)
        with k1:
            render_kpi_card("Matching Orders", f"{len(sales):,}", "Up to latest 300 shown")
        with k2:
            render_kpi_card("Gross Revenue", fmt_kes(tot_rev, currency), f"Net Profit: {fmt_kes(tot_prof, currency)}")
        with k3:
            render_kpi_card("Collected", fmt_kes(tot_paid, currency), "Cash / M-Pesa received")
        with k4:
            render_kpi_card("Unpaid Balance", fmt_kes(tot_due, currency), "Pending / Partial orders")

        st.markdown("")
        if not sales:
            st.info("No orders found for the selected filters.")
        else:
            df = pd.DataFrame(sales)
            disp_cols = [
                "id",
                "order_number",
                "sale_date",
                "cashier_name",
                "customer_name",
                "payment_method",
                "mpesa_code",
                "payment_status",
                "total",
                "amount_paid",
                "amount_due",
            ]
            st.dataframe(df[disp_cols], width="stretch", hide_index=True)

            st.divider()
            st.markdown('<div class="lj-section-title">Order Inspector & Actions</div>', unsafe_allow_html=True)
            sale_map = {
                f"#{s['order_number']} — {s['customer_name']} ({fmt_kes(s['total'], currency)}, {s['payment_status']})": s
                for s in sales
            }
            sel_label = st.selectbox("Select an order to inspect", list(sale_map.keys()))
            sel_sale = sale_map[sel_label]
            sale_items = fetch_all(
                "SELECT product_name, quantity, unit_label, unit_price, cost_price, total, profit FROM sale_items WHERE sale_id = :sid ORDER BY id ASC",
                {"sid": int(sel_sale["id"])},
            )

            ic1, ic2 = st.columns([1.6, 1])
            with ic1:
                st.markdown("**Line Items**")
                if sale_items:
                    st.dataframe(pd.DataFrame(sale_items), width="stretch", hide_index=True)
                else:
                    st.caption("No line items recorded for this order.")

                receipt_html = _build_receipt_html(sel_sale, sale_items, cfg)
                st.download_button(
                    "Download Printable Receipt / Invoice (HTML)",
                    data=receipt_html.encode("utf-8"),
                    file_name=f"order_{sel_sale['order_number']}.html",
                    mime="text/html",
                    type="primary",
                )

            with ic2:
                with st.form("update_order_meta_form"):
                    st.markdown("**Update M-Pesa Code / Notes**")
                    new_mpesa = st.text_input("M-Pesa Reference Code", value=str(sel_sale.get("mpesa_code") or ""))
                    new_notes = st.text_area("Order Notes", value=str(sel_sale.get("notes") or ""), height=80)
                    if st.form_submit_button("Save Order Notes", width="stretch"):
                        execute(
                            "UPDATE sales SET mpesa_code = :m, notes = :n, updated_at = :ts WHERE id = :sid",
                            {
                                "m": new_mpesa.strip() or None,
                                "n": new_notes.strip() or None,
                                "ts": now_nairobi(),
                                "sid": int(sel_sale["id"]),
                            },
                        )
                        log_activity(user["id"], "sale_updated", f"Updated order {sel_sale['order_number']} via Streamlit")
                        st.success("Order updated.")
                        st.rerun()

                with st.expander("Danger Zone — Void / Delete Order"):
                    void_reason = st.text_input("Reason for voiding", key="void_sale_reason")
                    if st.button(f"Void Order #{sel_sale['order_number']} & Restore Stock", type="secondary"):
                        sid = int(sel_sale["id"])
                        full_sale = fetch_one("SELECT * FROM sales WHERE id = :sid", {"sid": sid})
                        full_items = fetch_all("SELECT * FROM sale_items WHERE sale_id = :sid", {"sid": sid})
                        now = now_nairobi()
                        if full_sale:
                            snap = dict(full_sale)
                            snap["items"] = full_items
                            with db_transaction() as conn:
                                conn.execute(
                                    text(
                                        """
                                        INSERT INTO deleted_items
                                            (entity_type, entity_id, entity_label, data, deleted_by_id, deleted_by_name, deleted_by_role, reason, deleted_at)
                                        VALUES
                                            ('sale', :eid, :lbl, :data, :uid, :uname, :urole, :reason, :ts)
                                        """
                                    ),
                                    {
                                        "eid": sid,
                                        "lbl": full_sale.get("order_number") or f"#{sid}",
                                        "data": json.dumps(serialize_value(snap)),
                                        "uid": user["id"],
                                        "uname": user.get("full_name") or user.get("username") or "Admin",
                                        "urole": user.get("role") or "Admin",
                                        "reason": void_reason.strip() or None,
                                        "ts": now,
                                    },
                                )
                                for it in full_items:
                                    if it.get("product_id"):
                                        rq = float(it["base_quantity"]) if it.get("base_quantity") is not None else float(it.get("quantity") or 0)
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
                                            {"rq": rq, "ri": int(round(rq)), "ts": now, "pid": int(it["product_id"])},
                                        )
                                d_rows = conn.execute(text("SELECT * FROM debt_orders WHERE sale_id = :sid"), {"sid": sid}).mappings().all()
                                for d in d_rows:
                                    conn.execute(text("DELETE FROM debt_payments WHERE debt_id = :did"), {"did": int(d["id"])})
                                    out_amt = float(d.get("amount_due") or 0) - float(d.get("amount_paid") or 0)
                                    if d.get("customer_id") and out_amt > 0:
                                        conn.execute(
                                            text("UPDATE customers SET total_debt = GREATEST(COALESCE(total_debt, 0) - :o, 0) WHERE id = :cid"),
                                            {"o": out_amt, "cid": int(d["customer_id"])},
                                        )
                                conn.execute(text("DELETE FROM debt_orders WHERE sale_id = :sid"), {"sid": sid})
                                conn.execute(text("DELETE FROM stock_movements WHERE reference_id = :sid AND reference_type = 'sale'"), {"sid": sid})
                                conn.execute(text("DELETE FROM sale_items WHERE sale_id = :sid"), {"sid": sid})
                                conn.execute(text("DELETE FROM sales WHERE id = :sid"), {"sid": sid})

                            log_activity(user["id"], "sale_deleted", f"Voided order {full_sale.get('order_number')} via Streamlit")
                            st.success("Order voided, archived, and product stock restored.")
                            st.rerun()

    # -----------------------------------------------------------------------
    # TAB 2: OPEN DEBTS & PAYMENT SETTLEMENT
    # -----------------------------------------------------------------------
    with tab_debts:
        open_debts = fetch_all(
            """
            SELECT d.id AS debt_id, d.sale_id, s.order_number, s.sale_date, d.due_date, d.status,
                   COALESCE(c.name, s.customer_name, 'Unknown') AS customer_name,
                   COALESCE(c.mobile, s.customer_mobile, '') AS customer_mobile,
                   s.customer_id, s.total AS order_total, s.amount_paid, s.amount_due
            FROM debt_orders d
            JOIN sales s ON d.sale_id = s.id
            LEFT JOIN customers c ON d.customer_id = c.id
            WHERE d.status != 'paid' AND s.amount_due > 0
            ORDER BY d.due_date ASC NULLS LAST, s.sale_date DESC
            """
        )

        total_open_amt = sum(float(r.get("amount_due") or 0) for r in open_debts)
        dk1, dk2 = st.columns(2)
        with dk1:
            render_kpi_card("Open Debt Orders", f"{len(open_debts):,}", "Pending & partial balances")
        with dk2:
            render_kpi_card("Total Receivable Balance", fmt_kes(total_open_amt, currency), "Unpaid across all customers")

        st.markdown("")
        if not open_debts:
            st.success("Zero open debt balances! All customer accounts are fully settled.")
        else:
            st.dataframe(
                pd.DataFrame(open_debts)[
                    ["order_number", "customer_name", "customer_mobile", "sale_date", "due_date", "status", "order_total", "amount_paid", "amount_due"]
                ],
                width="stretch",
                hide_index=True,
            )

            st.divider()
            st.markdown('<div class="lj-section-title">Record Debt Payment</div>', unsafe_allow_html=True)
            debt_map = {
                f"#{d['order_number']} — {d['customer_name']} (Balance: {fmt_kes(d['amount_due'], currency)})": d
                for d in open_debts
            }
            chosen_debt_lbl = st.selectbox("Select Debt Order to Settle", list(debt_map.keys()))
            chosen_debt = debt_map[chosen_debt_lbl]
            balance_due = float(chosen_debt.get("amount_due") or 0)

            with st.form("record_debt_payment_form"):
                pc1, pc2, pc3 = st.columns(3)
                pay_amt = pc1.number_input(
                    f"Payment Amount ({currency})",
                    min_value=1.0,
                    max_value=max(1.0, balance_due * 1.5),
                    value=balance_due,
                    step=100.0,
                )
                pay_method = pc2.selectbox("Payment Method", ["cash", "mobile", "split"])
                pay_mpesa = pc3.text_input("M-Pesa Code (optional)")
                pay_notes = st.text_input("Notes", value="Debt settlement via Streamlit ERP")

                if st.form_submit_button("Record Payment", type="primary", width="stretch"):
                    now = now_nairobi()
                    sid = int(chosen_debt["sale_id"])
                    new_paid = float(chosen_debt.get("amount_paid") or 0) + float(pay_amt)
                    new_due = float(chosen_debt.get("order_total") or 0) - new_paid
                    new_status = "paid" if new_due <= 0.005 else "partial"
                    clamped_due = max(0.0, round(new_due, 2))

                    with db_transaction() as conn:
                        conn.execute(
                            text(
                                "UPDATE sales SET amount_paid = :ap, amount_due = :ad, payment_status = :st, updated_at = :ts WHERE id = :sid"
                            ),
                            {"ap": round(new_paid, 2), "ad": clamped_due, "st": new_status, "ts": now, "sid": sid},
                        )
                        conn.execute(
                            text(
                                "UPDATE debt_orders SET amount_paid = COALESCE(amount_paid, 0) + :amt, status = :st, updated_at = :ts WHERE id = :did"
                            ),
                            {"amt": pay_amt, "st": new_status, "ts": now, "did": int(chosen_debt["debt_id"])},
                        )
                        conn.execute(
                            text(
                                """
                                INSERT INTO debt_payments
                                    (debt_id, sale_id, amount, payment_method, mpesa_code, user_id, notes, payment_date, created_at)
                                VALUES
                                    (:did, :sid, :amt, :pm, :mc, :uid, :notes, :ts, :ts)
                                """
                            ),
                            {
                                "did": int(chosen_debt["debt_id"]),
                                "sid": sid,
                                "amt": pay_amt,
                                "pm": pay_method,
                                "mc": pay_mpesa.strip() or None,
                                "uid": user["id"],
                                "notes": pay_notes.strip() or "Debt payment",
                                "ts": now,
                            },
                        )
                        if chosen_debt.get("customer_id"):
                            conn.execute(
                                text("UPDATE customers SET total_debt = GREATEST(COALESCE(total_debt, 0) - :amt, 0), updated_at = :ts WHERE id = :cid"),
                                {"amt": pay_amt, "ts": now, "cid": int(chosen_debt["customer_id"])},
                            )

                    log_activity(
                        user["id"],
                        "debt_payment",
                        f"Recorded {currency} {pay_amt:,.2f} debt payment on #{chosen_debt['order_number']} ({new_status})",
                    )
                    st.success(f"Payment of {fmt_kes(pay_amt, currency)} recorded! Status: **{new_status.upper()}**.")
                    st.rerun()

        st.divider()
        st.markdown('<div class="lj-section-title">Recent Debt Payments (Latest 50)</div>', unsafe_allow_html=True)
        pay_hist = fetch_all(
            """
            SELECT dp.payment_date, s.order_number, COALESCE(s.customer_name, 'Customer') AS customer,
                   dp.amount, dp.payment_method, dp.mpesa_code,
                   COALESCE(u.full_name, u.username, 'Staff') AS recorded_by, dp.notes
            FROM debt_payments dp
            LEFT JOIN sales s ON dp.sale_id = s.id
            LEFT JOIN users u ON dp.user_id = u.id
            ORDER BY dp.payment_date DESC
            LIMIT 50
            """
        )
        if pay_hist:
            st.dataframe(pd.DataFrame(pay_hist), width="stretch", hide_index=True)
        else:
            st.info("No debt settlement payments recorded yet.")
