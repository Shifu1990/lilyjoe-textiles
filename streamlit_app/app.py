"""LilyJoe Textiles ERP - Streamlit Admin Portal Entrypoint.

Deploy on Streamlit Community Cloud with main file: `streamlit_app/app.py`.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure repository root is on sys.path for `shared.*` imports on Streamlit Cloud & locally
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import streamlit as st

from shared.config import APP_NAME, APP_VERSION, get_env
from shared.db import execute, fetch_one
from shared.helpers import log_activity, now_nairobi, parse_modules, sanitize_user
from shared.security import verify_password
from streamlit_app.ui import inject_custom_css, load_company_settings
from streamlit_app.views.dashboard import render_dashboard
from streamlit_app.views.inventory import render_inventory
from streamlit_app.views.orders_debts import render_orders_debts
from streamlit_app.views.reports import render_reports
from streamlit_app.views.settings_users import render_settings_users

st.set_page_config(
    page_title=f"{APP_NAME} — ERP Admin Hub",
    page_icon="🧵",
    layout="wide",
    initial_sidebar_state="expanded",
)

inject_custom_css()

ADMIN_ALLOWED_ROLES = {"super admin", "superadmin", "admin", "manager", "inventory manager", "inventory"}

PAGE_MAP = {
    "dashboard": "Executive Dashboard",
    "inventory": "Inventory & Barcodes",
    "orders": "Sales & Debts",
    "reports": "Reports & Exports",
    "settings": "Users & Settings",
}


def _can_access_admin(user: dict) -> bool:
    role = str(user.get("role") or "").strip().lower()
    if role in ADMIN_ALLOWED_ROLES:
        return True
    modules = [str(m).lower() for m in parse_modules(user.get("modules"))]
    return "erp" in modules or "inventory" in modules


def _render_login_screen() -> None:
    cfg = load_company_settings()
    company_name = cfg.get("company_name") or APP_NAME

    _, center, _ = st.columns([1.2, 1.4, 1.2])
    with center:
        st.markdown(f"## 🧵 {company_name}")
        st.caption(f"Admin ERP & Inventory Portal • v{APP_VERSION}")
        st.markdown("")

        with st.form("erp_login_form", clear_on_submit=False):
            username = st.text_input("Username", placeholder="Enter admin username")
            password = st.text_input("Password", type="password", placeholder="Enter password")
            submitted = st.form_submit_button("Sign In to ERP Hub", type="primary", width="stretch")

            if submitted:
                u = (username or "").strip()
                p = (password or "").strip()
                if not u or not p:
                    st.error("Please enter both username and password.")
                    return

                row = fetch_one(
                    "SELECT * FROM users WHERE username = :u AND status = 'active' AND deleted_at IS NULL",
                    {"u": u},
                )
                if not row or not verify_password(p, row.get("password")):
                    st.error("Invalid username or password.")
                    return

                user = sanitize_user(row)
                if not _can_access_admin(user):
                    st.error("Access denied. Your account is assigned to POS Terminal only.")
                    return

                now = now_nairobi()
                try:
                    execute("UPDATE users SET last_login = :now WHERE id = :uid", {"now": now, "uid": user["id"]})
                    log_activity(user["id"], "login", f"{user.get('full_name') or u} signed in to Streamlit ERP Hub")
                except Exception:
                    pass

                st.session_state["erp_user"] = user
                st.rerun()

        pos_url = get_env("POS_APP_URL", "http://localhost:8000/pos.html")
        st.markdown(f"<div style='text-align:center;margin-top:0.75rem;font-size:0.85rem;'>Cashier? <a href='{pos_url}' target='_blank'>Open Standalone POS Terminal &rarr;</a></div>", unsafe_allow_html=True)


def main() -> None:
    user = st.session_state.get("erp_user")
    if not user:
        _render_login_screen()
        return

    cfg = load_company_settings()
    company_name = cfg.get("company_name") or APP_NAME

    # Honor ?page= query param from POS / Login links on initial load
    if "active_nav" not in st.session_state:
        qp_page = str(st.query_params.get("page", "dashboard")).lower()
        st.session_state["active_nav"] = PAGE_MAP.get(qp_page, "Executive Dashboard")

    with st.sidebar:
        st.markdown(f"### 🧵 {company_name}")
        st.caption(f"ERP Admin Hub • v{APP_VERSION}")
        st.divider()

        nav_options = list(PAGE_MAP.values())
        default_idx = nav_options.index(st.session_state["active_nav"]) if st.session_state["active_nav"] in nav_options else 0
        selected = st.radio("Navigation", nav_options, index=default_idx, label_visibility="collapsed")
        st.session_state["active_nav"] = selected

        st.divider()
        pos_url = get_env("POS_APP_URL", "http://localhost:8000/pos.html")
        st.link_button("Open POS Terminal", pos_url, width="stretch")

        st.markdown("")
        st.caption(f"**{user.get('full_name') or user.get('username')}**\n\nRole: `{user.get('role')}`")
        if st.button("Sign Out", width="stretch"):
            try:
                log_activity(user["id"], "logout", f"{user.get('full_name') or user.get('username')} signed out of Streamlit ERP Hub")
            except Exception:
                pass
            st.session_state.pop("erp_user", None)
            st.session_state.pop("active_nav", None)
            st.rerun()

    if selected == "Executive Dashboard":
        render_dashboard(user)
    elif selected == "Inventory & Barcodes":
        render_inventory(user)
    elif selected == "Sales & Debts":
        render_orders_debts(user)
    elif selected == "Reports & Exports":
        render_reports(user)
    elif selected == "Users & Settings":
        render_settings_users(user)


if __name__ == "__main__":
    main()
