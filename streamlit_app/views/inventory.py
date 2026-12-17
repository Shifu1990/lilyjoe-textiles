"""Inventory, Products CRUD, Multi-Units, Stock Movements & Barcode Label Sheet view."""

from __future__ import annotations

import base64
import html
import io
import json
import secrets
from typing import Any

import barcode
from barcode.writer import SVGWriter
import pandas as pd
import streamlit as st
from sqlalchemy import text

from shared.db import db_transaction, execute, fetch_all, fetch_one
from shared.helpers import (
    compress_image_data_uri,
    log_activity,
    now_nairobi,
    serialize_value,
)
from streamlit_app.ui import fmt_kes, load_company_settings, render_kpi_card


@st.cache_data(ttl=30, show_spinner=False)
def _load_products_lean() -> list[dict[str, Any]]:
    return fetch_all(
        """
        SELECT p.id, p.name, p.sku, p.barcode, p.category_id, p.unit_id,
               p.cost_price, p.selling_price, p.minimum_price,
               p.current_stock, p.minimum_stock, p.maximum_stock,
               p.has_multi_unit, p.base_unit_label, p.package_unit_label, p.package_size,
               p.description_color, p.description_size, p.description_type,
               p.brand, p.supplier, p.storage_location, p.total_sold, p.status, p.updated_at,
               (CASE WHEN (p.image IS NOT NULL AND LENGTH(p.image) > 0)
                       OR (p.image_url IS NOT NULL AND LENGTH(p.image_url) > 0) THEN 1 ELSE 0 END) AS has_image,
               COALESCE(c.name, 'Uncategorized') AS category_name,
               COALESCE(u.name, '') AS unit_name
        FROM products p
        LEFT JOIN categories c ON p.category_id = c.id
        LEFT JOIN units u ON p.unit_id = u.id
        WHERE p.deleted_at IS NULL
        ORDER BY p.name ASC
        """
    )


@st.cache_data(ttl=60, show_spinner=False)
def _load_categories() -> list[dict[str, Any]]:
    return fetch_all("SELECT * FROM categories ORDER BY name ASC")


@st.cache_data(ttl=60, show_spinner=False)
def _load_units() -> list[dict[str, Any]]:
    return fetch_all("SELECT * FROM units ORDER BY name ASC")


def _clear_inventory_caches() -> None:
    _load_products_lean.clear()
    _load_categories.clear()
    _load_units.clear()


def _generate_barcode_svg(code_str: str) -> str:
    code = (code_str or "LJT000000").strip()
    buf = io.BytesIO()
    code128 = barcode.get("code128", code, writer=SVGWriter())
    code128.write(
        buf,
        options={
            "module_width": 0.24,
            "module_height": 10.0,
            "font_size": 7,
            "text_distance": 3.0,
            "quiet_zone": 2.0,
            "write_text": True,
        },
    )
    svg = buf.getvalue().decode("utf-8", errors="ignore")
    # Strip XML declaration for safe inline HTML embedding
    if svg.startswith("<?xml"):
        svg = svg.split("?>", 1)[-1].strip()
    return svg


def _build_printable_barcode_html(
    selected_products: list[dict[str, Any]],
    copies: int,
    company_name: str,
    currency: str,
    show_price: bool,
) -> str:
    cards: list[str] = []
    for p in selected_products:
        code = (p.get("barcode") or f"LJT{int(p['id']):06d}").strip()
        svg = _generate_barcode_svg(code)
        pname = html.escape(str(p.get("name") or "Product")[:42])
        sku = html.escape(str(p.get("sku") or ""))
        price_line = f"<div class='price'>{html.escape(currency)} {float(p.get('selling_price') or 0):,.2f}</div>" if show_price else ""
        card_html = (
            f"<div class='label'>"
            f"<div class='brand'>{html.escape(company_name)}</div>"
            f"<div class='pname'>{pname}</div>"
            f"<div class='svg-wrap'>{svg}</div>"
            f"<div class='meta'><span>SKU: {sku}</span>{price_line}</div>"
            f"</div>"
        )
        cards.extend([card_html] * copies)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>{html.escape(company_name)} — Barcode Labels</title>
<style>
  * {{ box-sizing: border-box; font-family: Arial, sans-serif; }}
  body {{ margin: 16px; background: #f8fafc; color: #0f172a; }}
  .toolbar {{ margin-bottom: 16px; display: flex; gap: 10px; align-items: center; }}
  .btn {{ background: #1e40af; color: #fff; border: none; padding: 8px 16px; border-radius: 8px; cursor: pointer; font-weight: 600; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 10px; }}
  .label {{ background: #fff; border: 1px dashed #94a3b8; border-radius: 6px; padding: 8px 10px; text-align: center; page-break-inside: avoid; }}
  .brand {{ font-size: 9px; text-transform: uppercase; letter-spacing: 0.06em; color: #475569; font-weight: 700; }}
  .pname {{ font-size: 11px; font-weight: 700; margin: 3px 0 4px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .svg-wrap svg {{ width: 100%; height: auto; max-height: 62px; }}
  .meta {{ display: flex; justify-content: space-between; align-items: center; font-size: 9px; margin-top: 3px; color: #334155; }}
  .price {{ font-size: 11px; font-weight: 800; color: #0f172a; }}
  @media print {{
    body {{ margin: 0; background: #fff; }}
    .toolbar {{ display: none; }}
    .grid {{ grid-template-columns: repeat(3, 1fr); gap: 6px; }}
  }}
</style>
</head>
<body>
  <div class="toolbar">
    <button class="btn" onclick="window.print()">Print Barcode Sheet</button>
    <span>Total labels: {len(cards)}</span>
  </div>
  <div class="grid">{''.join(cards)}</div>
</body>
</html>"""


def _save_product_units_in_tx(conn, product_id: int, units_df: pd.DataFrame | None) -> None:
    if units_df is None:
        return
    valid_rows: list[dict[str, Any]] = []
    for _, row in units_df.iterrows():
        lbl = str(row.get("unit_label") or "").strip()
        if not lbl:
            continue
        valid_rows.append(
            {
                "unit_label": lbl,
                "conversion_to_base": float(row.get("conversion_to_base") or 1),
                "selling_price": float(row.get("selling_price") or 0),
                "minimum_price": float(row.get("minimum_price") or 0),
                "is_base": 1 if bool(row.get("is_base")) else 0,
                "is_default": 1 if bool(row.get("is_default")) else 0,
                "allow_custom_length": 1 if bool(row.get("allow_custom_length")) else 0,
            }
        )

    has_multi = 1 if len(valid_rows) > 1 else 0
    conn.execute(
        text("UPDATE products SET has_multi_unit = :hm WHERE id = :pid"),
        {"hm": has_multi, "pid": product_id},
    )
    conn.execute(text("DELETE FROM product_units WHERE product_id = :pid"), {"pid": product_id})
    for idx, u in enumerate(valid_rows):
        conn.execute(
            text(
                """
                INSERT INTO product_units
                    (product_id, unit_label, conversion_to_base, selling_price, minimum_price,
                     is_base, is_default, allow_custom_length, sort_order)
                VALUES
                    (:pid, :lbl, :conv, :sp, :mp, :ib, :id, :acl, :so)
                """
            ),
            {
                "pid": product_id,
                "lbl": u["unit_label"],
                "conv": u["conversion_to_base"],
                "sp": u["selling_price"],
                "mp": u["minimum_price"],
                "ib": u["is_base"],
                "id": u["is_default"],
                "acl": u["allow_custom_length"],
                "so": idx,
            },
        )


def render_inventory(user: dict[str, Any]) -> None:
    cfg = load_company_settings()
    currency = cfg.get("currency") or "KES"
    company_name = cfg.get("company_name") or "LilyJoe Textiles"

    h1, h2 = st.columns([3, 1])
    with h1:
        st.title("Inventory, Stock & Barcodes")
        st.caption("Manage products, multi-unit pricing, stock movements, categories, units & printable barcode sheets.")
    with h2:
        if st.button("Refresh Inventory", width="stretch", type="secondary"):
            _clear_inventory_caches()
            st.rerun()

    products = _load_products_lean()
    categories = _load_categories()
    units = _load_units()

    # Top Inventory KPIs
    total_skus = len(products)
    in_stock = sum(1 for p in products if float(p.get("current_stock") or 0) > 0)
    low_stock = sum(
        1 for p in products if 0 < float(p.get("current_stock") or 0) <= float(p.get("minimum_stock") or 0)
    )
    out_of_stock = sum(1 for p in products if float(p.get("current_stock") or 0) <= 0)
    cost_val = sum(float(p.get("current_stock") or 0) * float(p.get("cost_price") or 0) for p in products)

    k1, k2, k3, k4, k5 = st.columns(5)
    with k1:
        render_kpi_card("Total Products", f"{total_skus:,}", "Active catalog SKUs")
    with k2:
        render_kpi_card("In Stock", f"{in_stock:,}", f"{(in_stock / total_skus * 100) if total_skus else 100:.1f}% available")
    with k3:
        render_kpi_card("Low Stock", f"{low_stock:,}", '<span class="lj-badge-warn">Needs restocking</span>')
    with k4:
        render_kpi_card("Out of Stock", f"{out_of_stock:,}", '<span class="lj-badge-down">Zero quantity</span>')
    with k5:
        render_kpi_card("Inventory Cost Value", fmt_kes(cost_val, currency), "At current cost price")

    st.markdown("")
    tab_cat, tab_edit, tab_stock, tab_meta, tab_barcodes = st.tabs(
        ["Product Catalog", "Add / Edit Product", "Stock Adjustments", "Categories & Units", "Barcode Labels"]
    )

    # -----------------------------------------------------------------------
    # TAB 1: PRODUCT CATALOG
    # -----------------------------------------------------------------------
    with tab_cat:
        f1, f2, f3 = st.columns([2, 1.2, 1.2])
        q = f1.text_input("Search by Name, SKU, or Barcode", placeholder="e.g. Cotton, PRD-, LJT...")
        cat_names = ["All Categories"] + [c["name"] for c in categories]
        sel_cat = f2.selectbox("Category", cat_names)
        stock_filter = f3.selectbox("Stock Status", ["All", "In Stock", "Low Stock", "Out of Stock"])

        filtered = products
        if q and q.strip():
            ql = q.strip().lower()
            filtered = [
                p
                for p in filtered
                if ql in str(p.get("name") or "").lower()
                or ql in str(p.get("sku") or "").lower()
                or ql in str(p.get("barcode") or "").lower()
            ]
        if sel_cat != "All Categories":
            filtered = [p for p in filtered if p.get("category_name") == sel_cat]
        if stock_filter == "In Stock":
            filtered = [p for p in filtered if float(p.get("current_stock") or 0) > float(p.get("minimum_stock") or 0)]
        elif stock_filter == "Low Stock":
            filtered = [
                p
                for p in filtered
                if 0 < float(p.get("current_stock") or 0) <= float(p.get("minimum_stock") or 0)
            ]
        elif stock_filter == "Out of Stock":
            filtered = [p for p in filtered if float(p.get("current_stock") or 0) <= 0]

        st.caption(f"Showing **{len(filtered)}** of {len(products)} product(s)")
        if filtered:
            df = pd.DataFrame(filtered)
            cols = [
                "id",
                "name",
                "sku",
                "barcode",
                "category_name",
                "unit_name",
                "cost_price",
                "selling_price",
                "minimum_price",
                "current_stock",
                "minimum_stock",
                "status",
            ]
            disp = df[[c for c in cols if c in df.columns]].copy()
            for num_c in ("cost_price", "selling_price", "minimum_price", "current_stock", "minimum_stock"):
                if num_c in disp.columns:
                    disp[num_c] = disp[num_c].astype(float)
            st.dataframe(disp, width="stretch", hide_index=True)

            csv_bytes = disp.to_csv(index=False).encode("utf-8")
            st.download_button(
                "Export Filtered Catalog (CSV)",
                data=csv_bytes,
                file_name="lilyjoe_inventory_catalog.csv",
                mime="text/csv",
            )
        else:
            st.info("No products match the current filters.")

    # -----------------------------------------------------------------------
    # TAB 2: ADD / EDIT / DELETE PRODUCT
    # -----------------------------------------------------------------------
    with tab_edit:
        mode = st.radio("Action", ["Add New Product", "Edit / Delete Existing Product"], horizontal=True)
        cat_opts = {c["name"]: int(c["id"]) for c in categories}
        unit_opts = {f"{u['name']} ({u.get('symbol') or ''})": int(u["id"]) for u in units}
        cat_labels = ["-- None --"] + list(cat_opts.keys())
        unit_labels = ["-- None --"] + list(unit_opts.keys())

        existing_prod: dict[str, Any] | None = None
        existing_units_df = pd.DataFrame(
            columns=[
                "unit_label",
                "conversion_to_base",
                "selling_price",
                "minimum_price",
                "is_base",
                "is_default",
                "allow_custom_length",
            ]
        )

        if mode == "Edit / Delete Existing Product":
            if not products:
                st.info("No products available to edit yet.")
            else:
                prod_labels = {f"#{p['id']} — {p['name']} ({p.get('sku') or 'no SKU'})": int(p["id"]) for p in products}
                chosen_lbl = st.selectbox("Select Product", list(prod_labels.keys()))
                chosen_id = prod_labels[chosen_lbl]
                existing_prod = fetch_one("SELECT * FROM products WHERE id = :pid", {"pid": chosen_id})
                pu_rows = fetch_all(
                    "SELECT unit_label, conversion_to_base, selling_price, minimum_price, is_base, is_default, allow_custom_length "
                    "FROM product_units WHERE product_id = :pid ORDER BY sort_order ASC, id ASC",
                    {"pid": chosen_id},
                )
                if pu_rows:
                    existing_units_df = pd.DataFrame(pu_rows)
                    for bcol in ("is_base", "is_default", "allow_custom_length"):
                        existing_units_df[bcol] = existing_units_df[bcol].astype(bool)
                    for fcol in ("conversion_to_base", "selling_price", "minimum_price"):
                        existing_units_df[fcol] = existing_units_df[fcol].astype(float)

                if existing_prod and existing_prod.get("image"):
                    raw_i = str(existing_prod["image"])
                    if raw_i.startswith("data:image/"):
                        try:
                            b64_part = raw_i.split(",", 1)[1]
                            st.image(base64.b64decode(b64_part), caption="Current Product Image", width=160)
                        except Exception:
                            pass

        if mode == "Add New Product" or existing_prod is not None:
            ep = existing_prod or {}
            default_cat_idx = 0
            if ep.get("category_id"):
                for idx, cname in enumerate(cat_labels):
                    if cat_opts.get(cname) == int(ep["category_id"]):
                        default_cat_idx = idx
                        break

            default_unit_idx = 0
            if ep.get("unit_id"):
                for idx, uname in enumerate(unit_labels):
                    if unit_opts.get(uname) == int(ep["unit_id"]):
                        default_unit_idx = idx
                        break

            with st.form("product_crud_form", clear_on_submit=(mode == "Add New Product")):
                r1a, r1b, r1c = st.columns([2, 1, 1])
                p_name = r1a.text_input("Product Name *", value=str(ep.get("name") or ""))
                p_sku = r1b.text_input("SKU (auto if blank)", value=str(ep.get("sku") or ""))
                p_barcode = r1c.text_input("Barcode (auto if blank)", value=str(ep.get("barcode") or ""))

                r2a, r2b, r2c = st.columns(3)
                p_cat_lbl = r2a.selectbox("Category", cat_labels, index=default_cat_idx)
                p_unit_lbl = r2b.selectbox("Base Unit", unit_labels, index=default_unit_idx)
                p_status = r2c.selectbox("Status", ["active", "inactive"], index=0 if (ep.get("status") or "active") == "active" else 1)

                r3a, r3b, r3c = st.columns(3)
                p_cost = r3a.number_input(f"Cost Price ({currency})", min_value=0.0, value=float(ep.get("cost_price") or 0), step=10.0)
                p_sell = r3b.number_input(f"Selling Price ({currency})", min_value=0.0, value=float(ep.get("selling_price") or 0), step=10.0)
                p_minp = r3c.number_input(f"Minimum Price ({currency})", min_value=0.0, value=float(ep.get("minimum_price") or 0), step=10.0)

                r4a, r4b, r4c = st.columns(3)
                p_stock = r4a.number_input("Current Stock", min_value=0.0, value=float(ep.get("current_stock") or 0), step=1.0)
                p_min_stock = r4b.number_input("Low Stock Alert Level", min_value=0.0, value=float(ep.get("minimum_stock") or 10), step=1.0)
                p_max_stock = r4c.number_input("Max Stock", min_value=0.0, value=float(ep.get("maximum_stock") or 0), step=1.0)

                r5a, r5b, r5c = st.columns(3)
                p_brand = r5a.text_input("Brand", value=str(ep.get("brand") or ""))
                p_supplier = r5b.text_input("Supplier", value=str(ep.get("supplier") or ""))
                p_location = r5c.text_input("Storage Location", value=str(ep.get("storage_location") or ""))

                r6a, r6b, r6c = st.columns(3)
                p_color = r6a.text_input("Color", value=str(ep.get("description_color") or ""))
                p_size = r6b.text_input("Size / Measurement", value=str(ep.get("description_size") or ""))
                p_type = r6c.text_input("Fabric / Type", value=str(ep.get("description_type") or ""))

                uploaded_img = st.file_uploader(
                    "Product Image (auto-compressed to keep Supabase storage lean)",
                    type=["png", "jpg", "jpeg", "webp"],
                )

                st.markdown("**Multi-Unit-of-Sale Pricing (Optional — e.g. Meter + Roll)**")
                edited_units = st.data_editor(
                    existing_units_df,
                    num_rows="dynamic",
                    width="stretch",
                    key=f"units_editor_{ep.get('id', 'new')}",
                )

                save_btn = st.form_submit_button(
                    "Create Product" if mode == "Add New Product" else "Save Product Changes",
                    type="primary",
                    width="stretch",
                )

                if save_btn:
                    if not p_name.strip():
                        st.error("Product Name is required.")
                    elif p_cost > 0 and p_sell > 0 and p_sell < p_cost:
                        st.error("Selling price cannot be less than cost price.")
                    else:
                        new_img_uri: str | None = None
                        if uploaded_img is not None:
                            raw_bytes = uploaded_img.getvalue()
                            mime = uploaded_img.type or "image/jpeg"
                            data_uri = f"data:{mime};base64,{base64.b64encode(raw_bytes).decode('ascii')}"
                            new_img_uri = compress_image_data_uri(data_uri, max_dim=800, quality=80)

                        cat_id = cat_opts.get(p_cat_lbl)
                        unit_id = unit_opts.get(p_unit_lbl)
                        sku_val = p_sku.strip() or f"PRD-{secrets.token_hex(4).upper()}"
                        bc_val = p_barcode.strip() or f"LJT{secrets.token_hex(4).upper()}"
                        now = now_nairobi()

                        try:
                            if mode == "Add New Product":
                                with db_transaction() as conn:
                                    ins = conn.execute(
                                        text(
                                            """
                                            INSERT INTO products
                                                (name, sku, barcode, category_id, unit_id, cost_price, selling_price,
                                                 minimum_price, current_stock, stock_quantity, minimum_stock, low_stock_threshold,
                                                 maximum_stock, image, image_url, description_color, description_size,
                                                 description_type, brand, supplier, storage_location, status, created_at, updated_at)
                                            VALUES
                                                (:name, :sku, :bc, :cid, :uid, :cost, :sell,
                                                 :minp, :stk, :stk, :mins, :mins_i,
                                                 :maxs, :img, :img, :col, :sz,
                                                 :dtype, :brand, :sup, :loc, :st, :now, :now)
                                            RETURNING id
                                            """
                                        ),
                                        {
                                            "name": p_name.strip(),
                                            "sku": sku_val,
                                            "bc": bc_val,
                                            "cid": cat_id,
                                            "uid": unit_id,
                                            "cost": p_cost,
                                            "sell": p_sell,
                                            "minp": p_minp,
                                            "stk": p_stock,
                                            "mins": p_min_stock,
                                            "mins_i": int(p_min_stock),
                                            "maxs": p_max_stock,
                                            "img": new_img_uri,
                                            "col": p_color.strip() or None,
                                            "sz": p_size.strip() or None,
                                            "dtype": p_type.strip() or None,
                                            "brand": p_brand.strip() or None,
                                            "sup": p_supplier.strip() or None,
                                            "loc": p_location.strip() or None,
                                            "st": p_status,
                                            "now": now,
                                        },
                                    ).mappings().first()
                                    new_pid = int(ins["id"])
                                    _save_product_units_in_tx(conn, new_pid, edited_units)
                                    if cat_id:
                                        conn.execute(text("UPDATE categories SET product_count = (SELECT COUNT(*) FROM products WHERE category_id = :c) WHERE id = :c"), {"c": cat_id})
                                    if unit_id:
                                        conn.execute(text("UPDATE units SET products_using = (SELECT COUNT(*) FROM products WHERE unit_id = :u) WHERE id = :u"), {"u": unit_id})

                                log_activity(user["id"], "product_created", f"Added product via Streamlit: {p_name.strip()} (SKU: {sku_val})")
                                _clear_inventory_caches()
                                st.success(f"Created product **{p_name.strip()}** (Barcode: `{bc_val}`).")
                                st.rerun()
                            else:
                                pid = int(ep["id"])
                                prev_stock = float(ep.get("current_stock") or 0)
                                with db_transaction() as conn:
                                    img_sql = ", image = :img, image_url = :img" if new_img_uri is not None else ""
                                    upd_params: dict[str, Any] = {
                                        "pid": pid,
                                        "name": p_name.strip(),
                                        "sku": sku_val,
                                        "bc": bc_val,
                                        "cid": cat_id,
                                        "uid": unit_id,
                                        "cost": p_cost,
                                        "sell": p_sell,
                                        "minp": p_minp,
                                        "stk": p_stock,
                                        "mins": p_min_stock,
                                        "mins_i": int(p_min_stock),
                                        "maxs": p_max_stock,
                                        "col": p_color.strip() or None,
                                        "sz": p_size.strip() or None,
                                        "dtype": p_type.strip() or None,
                                        "brand": p_brand.strip() or None,
                                        "sup": p_supplier.strip() or None,
                                        "loc": p_location.strip() or None,
                                        "st": p_status,
                                        "now": now,
                                    }
                                    if new_img_uri is not None:
                                        upd_params["img"] = new_img_uri

                                    conn.execute(
                                        text(
                                            f"""
                                            UPDATE products
                                            SET name = :name, sku = :sku, barcode = :bc, category_id = :cid, unit_id = :uid,
                                                cost_price = :cost, selling_price = :sell, minimum_price = :minp,
                                                current_stock = :stk, stock_quantity = :stk, minimum_stock = :mins,
                                                low_stock_threshold = :mins_i, maximum_stock = :maxs,
                                                description_color = :col, description_size = :sz, description_type = :dtype,
                                                brand = :brand, supplier = :sup, storage_location = :loc,
                                                status = :st, updated_at = :now {img_sql}
                                            WHERE id = :pid
                                            """
                                        ),
                                        upd_params,
                                    )
                                    _save_product_units_in_tx(conn, pid, edited_units)

                                    if p_stock != prev_stock:
                                        conn.execute(
                                            text(
                                                """
                                                INSERT INTO stock_movements
                                                    (product_id, product_name, type, quantity, previous_stock, new_stock, user_id, reason, movement_date, created_at)
                                                VALUES
                                                    (:pid, :pname, 'adjustment', :qty, :ps, :ns, :uid, 'Streamlit product edit', :now, :now)
                                                """
                                            ),
                                            {
                                                "pid": pid,
                                                "pname": p_name.strip(),
                                                "qty": p_stock - prev_stock,
                                                "ps": prev_stock,
                                                "ns": p_stock,
                                                "uid": user["id"],
                                                "now": now,
                                            },
                                        )

                                log_activity(user["id"], "product_updated", f"Updated product via Streamlit: {p_name.strip()} (SKU: {sku_val})")
                                _clear_inventory_caches()
                                st.success(f"Saved changes to **{p_name.strip()}**.")
                                st.rerun()
                        except Exception as exc:
                            st.error(f"Database error: {exc}")

            if mode == "Edit / Delete Existing Product" and existing_prod is not None:
                with st.expander("Danger Zone — Delete Product"):
                    del_reason = st.text_input("Deletion Reason (optional)", key="del_prod_reason")
                    if st.button(f"Delete '{existing_prod['name']}'", type="secondary"):
                        pid = int(existing_prod["id"])
                        now = now_nairobi()
                        try:
                            with db_transaction() as conn:
                                conn.execute(
                                    text(
                                        """
                                        INSERT INTO deleted_items
                                            (entity_type, entity_id, entity_label, data, deleted_by_id, deleted_by_name, deleted_by_role, reason, deleted_at)
                                        VALUES
                                            ('product', :eid, :lbl, :data, :uid, :uname, :urole, :reason, :ts)
                                        """
                                    ),
                                    {
                                        "eid": pid,
                                        "lbl": existing_prod["name"],
                                        "data": json.dumps(serialize_value(existing_prod)),
                                        "uid": user["id"],
                                        "uname": user.get("full_name") or user.get("username") or "Admin",
                                        "urole": user.get("role") or "Admin",
                                        "reason": del_reason.strip() or None,
                                        "ts": now,
                                    },
                                )
                                conn.execute(text("DELETE FROM product_units WHERE product_id = :pid"), {"pid": pid})
                                conn.execute(text("DELETE FROM products WHERE id = :pid"), {"pid": pid})
                                if existing_prod.get("category_id"):
                                    conn.execute(text("UPDATE categories SET product_count = (SELECT COUNT(*) FROM products WHERE category_id = :c) WHERE id = :c"), {"c": int(existing_prod["category_id"])})
                                if existing_prod.get("unit_id"):
                                    conn.execute(text("UPDATE units SET products_using = (SELECT COUNT(*) FROM products WHERE unit_id = :u) WHERE id = :u"), {"u": int(existing_prod["unit_id"])})
                            log_activity(user["id"], "product_deleted", f"Deleted product via Streamlit: {existing_prod['name']}")
                            _clear_inventory_caches()
                            st.success("Product archived and deleted.")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Delete failed: {exc}")

    # -----------------------------------------------------------------------
    # TAB 3: STOCK ADJUSTMENTS & MOVEMENT LOG
    # -----------------------------------------------------------------------
    with tab_stock:
        st.markdown('<div class="lj-section-title">Record Stock Movement</div>', unsafe_allow_html=True)
        if products:
            prod_map = {f"{p['name']} (Current: {float(p.get('current_stock') or 0):g})": p for p in products}
            with st.form("stock_adjust_form"):
                sc1, sc2, sc3 = st.columns([2, 1, 1])
                sel_p_lbl = sc1.selectbox("Product", list(prod_map.keys()))
                move_type = sc2.selectbox("Movement Type", ["purchase", "return", "damage", "adjustment"])
                move_qty = sc3.number_input("Quantity (or Exact Stock if 'adjustment')", min_value=0.0, step=1.0, value=1.0)
                move_reason = st.text_input("Reason / Reference", placeholder="e.g. Supplier restock invoice #442")
                if st.form_submit_button("Apply Stock Update", type="primary"):
                    target_p = prod_map[sel_p_lbl]
                    prev_s = float(target_p.get("current_stock") or 0)
                    if move_type in ("purchase", "return"):
                        new_s = prev_s + abs(move_qty)
                        delta_q = abs(move_qty)
                    elif move_type == "damage":
                        new_s = prev_s - abs(move_qty)
                        delta_q = -abs(move_qty)
                    else:
                        new_s = move_qty
                        delta_q = move_qty - prev_s

                    if new_s < 0:
                        st.error("Insufficient stock for this deduction.")
                    else:
                        now = now_nairobi()
                        with db_transaction() as conn:
                            conn.execute(
                                text("UPDATE products SET current_stock = :ns, stock_quantity = :ns, last_restocked = CASE WHEN :mt = 'purchase' THEN :ts ELSE last_restocked END, updated_at = :ts WHERE id = :pid"),
                                {"ns": new_s, "mt": move_type, "ts": now, "pid": int(target_p["id"])},
                            )
                            conn.execute(
                                text(
                                    """
                                    INSERT INTO stock_movements
                                        (product_id, product_name, type, quantity, previous_stock, new_stock, user_id, reason, movement_date, created_at)
                                    VALUES
                                        (:pid, :pname, :mt, :dq, :ps, :ns, :uid, :reason, :ts, :ts)
                                    """
                                ),
                                {
                                    "pid": int(target_p["id"]),
                                    "pname": target_p["name"],
                                    "mt": move_type,
                                    "dq": delta_q,
                                    "ps": prev_s,
                                    "ns": new_s,
                                    "uid": user["id"],
                                    "reason": move_reason.strip() or f"Manual {move_type}",
                                    "ts": now,
                                },
                            )
                        log_activity(user["id"], "stock_updated", f"{move_type.title()} for {target_p['name']}: {prev_s:g} -> {new_s:g}")
                        _clear_inventory_caches()
                        st.success(f"Updated **{target_p['name']}**: {prev_s:g} → **{new_s:g}**")
                        st.rerun()

        st.divider()
        st.markdown('<div class="lj-section-title">Recent Stock Movements (Latest 100)</div>', unsafe_allow_html=True)
        movements = fetch_all(
            """
            SELECT sm.movement_date, sm.product_name, sm.type, sm.quantity, sm.previous_stock, sm.new_stock,
                   COALESCE(u.full_name, u.username, 'System') AS staff, sm.reason
            FROM stock_movements sm
            LEFT JOIN users u ON sm.user_id = u.id
            ORDER BY sm.movement_date DESC
            LIMIT 100
            """
        )
        if movements:
            st.dataframe(pd.DataFrame(movements), width="stretch", hide_index=True)
        else:
            st.info("No stock movements recorded yet.")

    # -----------------------------------------------------------------------
    # TAB 4: CATEGORIES & UNITS
    # -----------------------------------------------------------------------
    with tab_meta:
        mc1, mc2 = st.columns(2)
        with mc1:
            st.markdown('<div class="lj-section-title">Categories</div>', unsafe_allow_html=True)
            with st.form("add_category_form", clear_on_submit=True):
                c_name = st.text_input("New Category Name")
                c_desc = st.text_input("Description")
                c_color = st.color_picker("Accent Color", value="#2563eb")
                if st.form_submit_button("Add Category", type="primary"):
                    if not c_name.strip():
                        st.error("Category name is required.")
                    else:
                        now = now_nairobi()
                        execute(
                            "INSERT INTO categories (name, icon, color, description, created_at, updated_at) VALUES (:n, 'fa-box', :c, :d, :ts, :ts)",
                            {"n": c_name.strip(), "c": c_color, "d": c_desc.strip(), "ts": now},
                        )
                        _clear_inventory_caches()
                        st.success(f"Category '{c_name.strip()}' added.")
                        st.rerun()

            if categories:
                st.dataframe(pd.DataFrame(categories)[["id", "name", "product_count", "description"]], width="stretch", hide_index=True)

        with mc2:
            st.markdown('<div class="lj-section-title">Units of Measurement</div>', unsafe_allow_html=True)
            with st.form("add_unit_form", clear_on_submit=True):
                u_name = st.text_input("New Unit Name (e.g. Meter, Roll, Piece)")
                u_sym = st.text_input("Symbol / Abbreviation (e.g. m, rl, pcs)")
                u_type = st.selectbox("Unit Type", ["count", "length", "weight", "volume"])
                if st.form_submit_button("Add Unit", type="primary"):
                    if not u_name.strip():
                        st.error("Unit name is required.")
                    else:
                        now = now_nairobi()
                        execute(
                            "INSERT INTO units (name, symbol, abbreviation, type, description, created_at, updated_at) VALUES (:n, :s, :s, :t, '', :ts, :ts)",
                            {"n": u_name.strip(), "s": u_sym.strip(), "t": u_type, "ts": now},
                        )
                        _clear_inventory_caches()
                        st.success(f"Unit '{u_name.strip()}' added.")
                        st.rerun()

            if units:
                st.dataframe(pd.DataFrame(units)[["id", "name", "symbol", "type", "products_using"]], width="stretch", hide_index=True)

    # -----------------------------------------------------------------------
    # TAB 5: PRINTABLE BARCODE LABELS
    # -----------------------------------------------------------------------
    with tab_barcodes:
        st.markdown('<div class="lj-section-title">Printable Barcode Label Sheet Generator (Code128 SVG)</div>', unsafe_allow_html=True)
        if not products:
            st.info("Add products first to generate barcode labels.")
        else:
            bc_map = {
                f"{p['name']} [{p.get('barcode') or 'LJT' + str(int(p['id'])).zfill(6)}]": p
                for p in products
            }
            selected_keys = st.multiselect("Select Products for Barcode Sheet", list(bc_map.keys()), default=list(bc_map.keys())[:3])
            bc_c1, bc_c2 = st.columns(2)
            copies = bc_c1.number_input("Copies per Product", min_value=1, max_value=30, value=2)
            show_price = bc_c2.checkbox("Print Selling Price on Labels", value=True)

            if selected_keys:
                sel_prods = [bc_map[k] for k in selected_keys]
                sheet_html = _build_printable_barcode_html(sel_prods, int(copies), company_name, currency, show_price)
                st.download_button(
                    f"Download Printable Barcode Sheet ({len(sel_prods) * int(copies)} labels)",
                    data=sheet_html.encode("utf-8"),
                    file_name="lilyjoe_barcode_labels.html",
                    mime="text/html",
                    type="primary",
                )
                with st.expander("Preview Barcode Sheet", expanded=True):
                    if hasattr(st, "iframe"):
                        st.iframe(sheet_html, height=420)
                    else:
                        st.components.v1.html(sheet_html, height=420, scrolling=True)
