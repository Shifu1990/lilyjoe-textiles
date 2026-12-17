"""Shared UI styling, formatters, and cached settings helpers for Streamlit ERP Hub."""

from __future__ import annotations

from typing import Any

import streamlit as st

from shared.config import APP_CURRENCY, APP_NAME
from shared.db import fetch_all


def inject_custom_css() -> None:
    st.markdown(
        """
        <style>
        .block-container {
            padding-top: 1.5rem;
            padding-bottom: 2rem;
            max-width: 1400px;
        }
        .lj-kpi-card {
            background: var(--secondary-background-color);
            border: 1px solid rgba(148, 163, 184, 0.22);
            border-radius: 14px;
            padding: 1rem 1.15rem;
            box-shadow: 0 2px 8px rgba(15, 23, 42, 0.04);
            height: 100%;
        }
        .lj-kpi-label {
            font-size: 0.76rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            opacity: 0.72;
            margin-bottom: 0.35rem;
        }
        .lj-kpi-value {
            font-size: 1.55rem;
            font-weight: 800;
            line-height: 1.2;
            margin-bottom: 0.25rem;
        }
        .lj-kpi-sub {
            font-size: 0.78rem;
            opacity: 0.78;
        }
        .lj-badge-up { color: #10b981; font-weight: 700; }
        .lj-badge-down { color: #ef4444; font-weight: 700; }
        .lj-badge-warn { color: #f59e0b; font-weight: 700; }
        .lj-section-title {
            font-size: 1.05rem;
            font-weight: 700;
            margin: 0.25rem 0 0.75rem 0;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def fmt_kes(value: float | int | None, currency: str = APP_CURRENCY) -> str:
    try:
        num = float(value or 0)
    except (TypeError, ValueError):
        num = 0.0
    return f"{currency} {num:,.2f}"


def fmt_delta_html(current: float, previous: float, invert: bool = False) -> str:
    if previous <= 0:
        if current > 0:
            return '<span class="lj-badge-up">New activity</span> vs prior period'
        return "vs prior period"
    pct = ((current - previous) / previous) * 100.0
    up = pct >= 0
    good = (not up) if invert else up
    cls = "lj-badge-up" if good else "lj-badge-down"
    arrow = "▲" if up else "▼"
    return f'<span class="{cls}">{arrow} {pct:+.1f}%</span> vs prior period'


def render_kpi_card(label: str, value: str, sub_html: str = "") -> None:
    st.markdown(
        f"""
        <div class="lj-kpi-card">
            <div class="lj-kpi-label">{label}</div>
            <div class="lj-kpi-value">{value}</div>
            <div class="lj-kpi-sub">{sub_html}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


@st.cache_data(ttl=60, show_spinner=False)
def load_company_settings() -> dict[str, Any]:
    rows = fetch_all("SELECT setting_key, setting_value FROM company_settings")
    cfg = {r["setting_key"]: r["setting_value"] for r in rows}
    cfg.setdefault("company_name", APP_NAME)
    cfg.setdefault("currency", APP_CURRENCY)
    cfg.setdefault("daily_target", "50000")
    return cfg
