"""Staff Accounts, Company & POS Settings, User Activity Log & Deleted Items Archive view."""

from __future__ import annotations

import json
from typing import Any

import pandas as pd
import streamlit as st
from sqlalchemy import text

from shared.db import db_transaction, execute, fetch_all, fetch_one
from shared.helpers import log_activity, now_nairobi, parse_modules
from shared.security import hash_password
from streamlit_app.ui import load_company_settings


ROLE_OPTIONS = ["Super Admin", "Admin", "Manager", "Inventory Manager", "Cashier"]
MODULE_OPTIONS = ["erp", "pos", "inventory"]


def render_settings_users(user: dict[str, Any]) -> None:
    st.title("Users, Audit Log & Settings")
    st.caption("Manage staff accounts and roles, configure company & POS operating hours, and inspect compliance logs.")

    tab_users, tab_settings, tab_activity, tab_deleted = st.tabs(
        ["Staff & Roles", "Company & POS Settings", "User Activity Log", "Deleted Items Archive"]
    )

    # -----------------------------------------------------------------------
    # TAB 1: STAFF & ROLES
    # -----------------------------------------------------------------------
    with tab_users:
        users = fetch_all(
            """
            SELECT id, username, full_name, email, mobile, role, modules, status, last_login, created_at
            FROM users
            WHERE deleted_at IS NULL
            ORDER BY id ASC
            """
        )
        if users:
            u_df = pd.DataFrame(users)
            u_df["modules"] = u_df["modules"].apply(lambda m: ", ".join(parse_modules(m)))
            st.dataframe(u_df, width="stretch", hide_index=True)

        st.divider()
        uc1, uc2 = st.columns(2)
        with uc1:
            st.markdown('<div class="lj-section-title">Create New Staff Account</div>', unsafe_allow_html=True)
            with st.form("create_user_form", clear_on_submit=True):
                nu_username = st.text_input("Username *")
                nu_full = st.text_input("Full Name *")
                nu_email = st.text_input("Email")
                nu_mobile = st.text_input("Mobile")
                nu_role = st.selectbox("Role", ROLE_OPTIONS, index=4)
                nu_mods = st.multiselect("Assigned Modules", MODULE_OPTIONS, default=["pos"])
                nu_pass = st.text_input("Initial Password *", type="password")
                if st.form_submit_button("Create Staff Account", type="primary", width="stretch"):
                    if not nu_username.strip() or not nu_full.strip() or not nu_pass.strip():
                        st.error("Username, Full Name, and Password are required.")
                    else:
                        exists = fetch_one("SELECT id FROM users WHERE username = :u", {"u": nu_username.strip()})
                        if exists:
                            st.error("Username already exists.")
                        else:
                            now = now_nairobi()
                            execute(
                                """
                                INSERT INTO users
                                    (username, password, full_name, email, mobile, role, modules, status, created_at, updated_at)
                                VALUES
                                    (:u, :pw, :fn, :em, :mob, :role, CAST(:mods AS jsonb), 'active', :ts, :ts)
                                """,
                                {
                                    "u": nu_username.strip(),
                                    "pw": hash_password(nu_pass.strip()),
                                    "fn": nu_full.strip(),
                                    "em": nu_email.strip() or None,
                                    "mob": nu_mobile.strip() or None,
                                    "role": nu_role,
                                    "mods": json.dumps(nu_mods or ["pos"]),
                                    "ts": now,
                                },
                            )
                            log_activity(user["id"], "user_created", f"Created staff account '{nu_username.strip()}' ({nu_role})")
                            st.success(f"User **{nu_username.strip()}** created.")
                            st.rerun()

        with uc2:
            st.markdown('<div class="lj-section-title">Edit Existing Staff Account</div>', unsafe_allow_html=True)
            if users:
                umap = {f"#{u['id']} — {u['username']} ({u['role']})": u for u in users}
                sel_u_lbl = st.selectbox("Select Staff Member", list(umap.keys()))
                sel_u = umap[sel_u_lbl]
                cur_mods = [m for m in parse_modules(sel_u.get("modules")) if m in MODULE_OPTIONS]
                role_idx = ROLE_OPTIONS.index(sel_u["role"]) if sel_u.get("role") in ROLE_OPTIONS else 0

                with st.form("edit_user_form"):
                    eu_full = st.text_input("Full Name", value=str(sel_u.get("full_name") or ""))
                    eu_email = st.text_input("Email", value=str(sel_u.get("email") or ""))
                    eu_mobile = st.text_input("Mobile", value=str(sel_u.get("mobile") or ""))
                    eu_role = st.selectbox("Role", ROLE_OPTIONS, index=role_idx)
                    eu_mods = st.multiselect("Modules", MODULE_OPTIONS, default=cur_mods or ["pos"])
                    eu_status = st.selectbox("Status", ["active", "inactive"], index=0 if sel_u.get("status") == "active" else 1)
                    eu_newpass = st.text_input("Reset Password (leave blank to keep current)", type="password")
                    if st.form_submit_button("Update Staff Member", type="primary", width="stretch"):
                        now = now_nairobi()
                        params: dict[str, Any] = {
                            "uid": int(sel_u["id"]),
                            "fn": eu_full.strip(),
                            "em": eu_email.strip() or None,
                            "mob": eu_mobile.strip() or None,
                            "role": eu_role,
                            "mods": json.dumps(eu_mods or ["pos"]),
                            "st": eu_status,
                            "ts": now,
                        }
                        pw_sql = ""
                        if eu_newpass.strip():
                            pw_sql = ", password = :pw"
                            params["pw"] = hash_password(eu_newpass.strip())
                        execute(
                            f"""
                            UPDATE users
                            SET full_name = :fn, email = :em, mobile = :mob, role = :role,
                                modules = CAST(:mods AS jsonb), status = :st, updated_at = :ts {pw_sql}
                            WHERE id = :uid
                            """,
                            params,
                        )
                        if eu_status != "active":
                            execute("DELETE FROM sessions WHERE user_id = :uid", {"uid": int(sel_u["id"])})
                        log_activity(user["id"], "user_updated", f"Updated staff account '{sel_u['username']}'")
                        st.success("Staff member updated.")
                        st.rerun()

    # -----------------------------------------------------------------------
    # TAB 2: COMPANY & POS SETTINGS
    # -----------------------------------------------------------------------
    with tab_settings:
        cfg = load_company_settings()
        with st.form("company_settings_form"):
            st.markdown('<div class="lj-section-title">Business Profile & Receipts</div>', unsafe_allow_html=True)
            s1, s2 = st.columns(2)
            c_name = s1.text_input("Company Name", value=str(cfg.get("company_name") or "LilyJoe Textiles"))
            c_phone = s2.text_input("Phone / Mobile", value=str(cfg.get("company_phone") or cfg.get("company_mobile") or ""))
            s3, s4 = st.columns(2)
            c_email = s3.text_input("Company Email", value=str(cfg.get("company_email") or ""))
            c_addr = s4.text_input("Business Address", value=str(cfg.get("company_address") or ""))

            s5, s6, s7 = st.columns(3)
            c_curr = s5.text_input("Currency", value=str(cfg.get("currency") or "KES"))
            c_target = s6.number_input("Daily Sales Target", min_value=0.0, value=float(cfg.get("daily_target") or 50000), step=1000.0)
            c_tax_rate = s7.number_input("Tax Rate (%)", min_value=0.0, max_value=100.0, value=float(cfg.get("tax_rate") or 0), step=0.5)
            c_tax_en = st.checkbox("Enable Tax Calculation", value=str(cfg.get("tax_enabled") or "false").lower() in ("true", "1"))
            c_header = st.text_input("Receipt Header", value=str(cfg.get("receipt_header") or ""))
            c_footer = st.text_input("Receipt Footer / Branding", value=str(cfg.get("receipt_footer") or cfg.get("branding") or ""))

            st.divider()
            st.markdown('<div class="lj-section-title">POS Terminal Operating Hours Guard</div>', unsafe_allow_html=True)
            wh_en = st.checkbox(
                "Restrict non-admin POS checkouts outside business hours",
                value=str(cfg.get("pos_work_hours_enabled") or "false").lower() in ("true", "1"),
            )
            w1, w2, w3 = st.columns(3)
            days_opts = ["weekdays", "mon_sat", "everyday"]
            cur_days = str(cfg.get("pos_work_hours_days") or "weekdays")
            wh_days = w1.selectbox("Allowed Days", days_opts, index=days_opts.index(cur_days) if cur_days in days_opts else 0)
            wh_start = w2.text_input("Start Time (HH:MM)", value=str(cfg.get("pos_work_hours_start") or "06:00"))
            wh_end = w3.text_input("End Time (HH:MM)", value=str(cfg.get("pos_work_hours_end") or "18:00"))
            wh_msg = st.text_input(
                "After-Hours Lock Message",
                value=str(cfg.get("pos_work_hours_message") or "POS terminal is restricted outside business hours."),
            )

            if st.form_submit_button("Save Settings", type="primary", width="stretch"):
                updates = {
                    "company_name": c_name.strip(),
                    "company_phone": c_phone.strip(),
                    "company_mobile": c_phone.strip(),
                    "company_email": c_email.strip(),
                    "company_address": c_addr.strip(),
                    "currency": c_curr.strip() or "KES",
                    "daily_target": str(c_target),
                    "tax_enabled": "true" if c_tax_en else "false",
                    "tax_rate": str(c_tax_rate),
                    "receipt_header": c_header.strip(),
                    "receipt_footer": c_footer.strip(),
                    "branding": c_footer.strip(),
                    "pos_work_hours_enabled": "true" if wh_en else "false",
                    "pos_work_hours_days": wh_days,
                    "pos_work_hours_start": wh_start.strip(),
                    "pos_work_hours_end": wh_end.strip(),
                    "pos_work_hours_message": wh_msg.strip(),
                }
                now = now_nairobi()
                with db_transaction() as conn:
                    for k, v in updates.items():
                        ex = conn.execute(text("SELECT id FROM company_settings WHERE setting_key = :k"), {"k": k}).first()
                        if ex:
                            conn.execute(
                                text("UPDATE company_settings SET setting_value = :v, updated_at = :ts WHERE setting_key = :k"),
                                {"v": v, "ts": now, "k": k},
                            )
                        else:
                            conn.execute(
                                text("INSERT INTO company_settings (setting_key, setting_value, setting_type, created_at, updated_at) VALUES (:k, :v, 'string', :ts, :ts)"),
                                {"k": k, "v": v, "ts": now},
                            )
                log_activity(user["id"], "settings_updated", "Updated company & POS settings via Streamlit")
                load_company_settings.clear()
                st.success("Company settings saved.")
                st.rerun()

    # -----------------------------------------------------------------------
    # TAB 3: USER ACTIVITY AUDIT LOG
    # -----------------------------------------------------------------------
    with tab_activity:
        a1, a2 = st.columns([2, 1])
        act_q = a1.text_input("Search activity", placeholder="order #, login, product name...", key="act_search")
        act_types = [r["action"] for r in fetch_all("SELECT DISTINCT action FROM user_activity ORDER BY action ASC") if r.get("action")]
        sel_act_type = a2.selectbox("Action Type", ["All"] + act_types)

        where = ["1=1"]
        params = {}
        if act_q and act_q.strip():
            where.append("(ua.action ILIKE :q OR ua.description ILIKE :q OR COALESCE(u.full_name,'') ILIKE :q)")
            params["q"] = f"%{act_q.strip()}%"
        if sel_act_type != "All":
            where.append("ua.action = :at")
            params["at"] = sel_act_type

        acts = fetch_all(
            f"""
            SELECT ua.created_at, COALESCE(u.full_name, u.username, 'System') AS staff,
                   COALESCE(u.role, '') AS role, ua.action, ua.description, ua.ip_address
            FROM user_activity ua
            LEFT JOIN users u ON ua.user_id = u.id
            WHERE {' AND '.join(where)}
            ORDER BY ua.created_at DESC
            LIMIT 200
            """,
            params,
        )
        if acts:
            st.dataframe(pd.DataFrame(acts), width="stretch", hide_index=True)
        else:
            st.info("No activity logs match your filter.")

    # -----------------------------------------------------------------------
    # TAB 4: DELETED ITEMS ARCHIVE
    # -----------------------------------------------------------------------
    with tab_deleted:
        deleted = fetch_all(
            """
            SELECT id, deleted_at, entity_type, entity_id, entity_label,
                   deleted_by_name, deleted_by_role, reason
            FROM deleted_items
            ORDER BY deleted_at DESC
            LIMIT 100
            """
        )
        if not deleted:
            st.info("No deleted items archived yet.")
        else:
            del_df = pd.DataFrame(deleted)
            st.dataframe(
                del_df[["id", "deleted_at", "entity_type", "entity_label", "deleted_by_name", "deleted_by_role", "reason"]],
                width="stretch",
                hide_index=True,
            )
            sel_del_id = st.selectbox("Inspect Archived Snapshot (ID)", [int(d["id"]) for d in deleted])
            if st.button("Load Snapshot JSON", key="load_del_snap"):
                snap_row = fetch_one("SELECT data FROM deleted_items WHERE id = :did", {"did": sel_del_id})
                if snap_row and snap_row.get("data"):
                    try:
                        parsed = json.loads(snap_row["data"])
                        if isinstance(parsed, dict):
                            for img_k in ("image", "image_url", "receipt_html", "invoice_html"):
                                if isinstance(parsed.get(img_k), str) and len(parsed[img_k]) > 300:
                                    parsed[img_k] = f"[{len(parsed[img_k])} chars omitted]"
                        st.json(parsed)
                    except Exception:
                        st.code(str(snap_row["data"])[:4000])
