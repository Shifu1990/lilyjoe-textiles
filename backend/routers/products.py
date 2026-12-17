"""Products CRUD and binary image streaming router (PHP contract compatible)."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Body, Depends, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import text

from backend.deps import get_current_user
from shared.db import db_transaction, execute, fetch_all, fetch_one
from shared.helpers import (
    compress_image_data_uri,
    get_performer,
    log_activity,
    now_nairobi,
    serialize_row,
    serialize_value,
)

router = APIRouter(tags=["Products"])

TRANSPARENT_1X1_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)

PRODUCT_SELECT_COLS = """
    p.id, p.name, p.sku, p.barcode, p.category_id, p.unit_id, p.cost_price, p.selling_price,
    p.minimum_price, p.current_stock, p.minimum_stock, p.maximum_stock, p.has_multi_unit,
    p.base_unit_label, p.package_unit_label, p.package_size, p.description, p.description_color,
    p.description_size, p.description_type, p.description_dimensions, p.description_weight,
    p.brand, p.supplier, p.total_sold, p.last_restocked, p.storage_location, p.status,
    p.deleted_at, p.created_at, p.updated_at,
    (CASE WHEN (p.image IS NOT NULL AND LENGTH(p.image) > 0)
            OR (p.image_url IS NOT NULL AND LENGTH(p.image_url) > 0) THEN 1 ELSE 0 END) AS has_image,
    p.current_stock AS stock_quantity,
    p.minimum_stock AS low_stock_threshold
"""


def _version_stamp(updated_at: Any) -> int:
    if isinstance(updated_at, datetime):
        return int(updated_at.timestamp())
    if isinstance(updated_at, str) and updated_at:
        try:
            return int(datetime.fromisoformat(updated_at.replace(" ", "T")).timestamp())
        except Exception:
            return 1
    return 1


def _enrich_product(row: dict[str, Any], include_full_image: bool = False) -> dict[str, Any]:
    p = serialize_row(row) or {}
    p["stock_quantity"] = p.get("current_stock", 0)
    p["stock"] = p.get("current_stock", 0)
    p["low_stock_threshold"] = p.get("minimum_stock", 0)
    p["min_price"] = p.get("minimum_price", 0)

    has_img = bool(p.get("has_image"))
    if has_img:
        v = _version_stamp(row.get("updated_at"))
        img_url = f"api/products/image?id={p['id']}&v={v}"
        p["image_url"] = img_url
        if not include_full_image:
            p["image"] = img_url
    else:
        p["image_url"] = None
        if not include_full_image:
            p["image"] = None
    return p


def _save_product_units_in_tx(conn, product_id: int, payload: dict[str, Any]) -> None:
    if "units_of_sale" not in payload:
        return

    units = payload.get("units_of_sale")
    if not isinstance(units, list):
        units = []

    has_multi = 1 if len(units) > 1 else (1 if payload.get("has_multi_unit") else 0)
    pkg_size = payload.get("package_size")
    if pkg_size == "":
        pkg_size = None

    conn.execute(
        text(
            """
            UPDATE products
            SET has_multi_unit = :hm,
                base_unit_label = :base_lbl,
                package_unit_label = :pkg_lbl,
                package_size = :pkg_size
            WHERE id = :pid
            """
        ),
        {
            "hm": has_multi,
            "base_lbl": payload.get("base_unit_label"),
            "pkg_lbl": payload.get("package_unit_label"),
            "pkg_size": pkg_size,
            "pid": product_id,
        },
    )

    conn.execute(text("DELETE FROM product_units WHERE product_id = :pid"), {"pid": product_id})

    for idx, u in enumerate(units):
        if not isinstance(u, dict) or not u.get("unit_label"):
            continue
        conn.execute(
            text(
                """
                INSERT INTO product_units
                    (product_id, unit_label, conversion_to_base, selling_price, minimum_price,
                     is_base, is_default, allow_custom_length, sort_order)
                VALUES
                    (:pid, :lbl, :conv, :sp, :mp, :is_base, :is_def, :acl, :so)
                """
            ),
            {
                "pid": product_id,
                "lbl": str(u["unit_label"]).strip(),
                "conv": u.get("conversion_to_base") or 1,
                "sp": u.get("selling_price") or 0,
                "mp": u.get("minimum_price") or 0,
                "is_base": 1 if u.get("is_base") else 0,
                "is_def": 1 if u.get("is_default") else 0,
                "acl": 1 if u.get("allow_custom_length") else 0,
                "so": idx,
            },
        )


def _refresh_category_count_in_tx(conn, cat_id: Any) -> None:
    if not cat_id:
        return
    conn.execute(
        text(
            "UPDATE categories SET product_count = (SELECT COUNT(*) FROM products WHERE category_id = :cid) WHERE id = :cid"
        ),
        {"cid": int(cat_id)},
    )


def _refresh_unit_count_in_tx(conn, unit_id: Any) -> None:
    if not unit_id:
        return
    conn.execute(
        text(
            "UPDATE units SET products_using = (SELECT COUNT(*) FROM products WHERE unit_id = :uid) WHERE id = :uid"
        ),
        {"uid": int(unit_id)},
    )


# ---------------------------------------------------------------------------
# Binary Image Streaming Endpoint (Public/Browser-Cacheable for <img> tags)
# ---------------------------------------------------------------------------
@router.get("/api/products/image")
@router.get("/api/products/image.php")
def stream_product_image(request: Request, id: int = Query(..., gt=0)):
    product = fetch_one(
        "SELECT id, image, image_url, updated_at FROM products WHERE id = :pid",
        {"pid": id},
    )
    if not product:
        return Response(status_code=404)

    raw_image = product.get("image") or product.get("image_url")
    if not raw_image or not isinstance(raw_image, str):
        return Response(
            content=TRANSPARENT_1X1_PNG,
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    raw_image = raw_image.strip()
    if re.match(r"^https?://", raw_image, re.IGNORECASE):
        return RedirectResponse(url=raw_image, status_code=302)

    mime_type = "image/jpeg"
    binary_data: bytes | None = None

    m_img = re.match(r"^data:image/([a-zA-Z0-9\+\-]+);base64,(.+)$", raw_image, re.DOTALL)
    m_any = re.match(r"^data:([^;]+);base64,(.+)$", raw_image, re.DOTALL) if not m_img else None

    try:
        if m_img:
            sub = m_img.group(1).lower()
            if sub == "jpg":
                sub = "jpeg"
            mime_type = f"image/{sub}"
            binary_data = base64.b64decode(m_img.group(2))
        elif m_any:
            mime_type = m_any.group(1)
            binary_data = base64.b64decode(m_any.group(2))
        else:
            decoded = base64.b64decode(raw_image, validate=True)
            binary_data = decoded
            if binary_data.startswith(b"\xff\xd8\xff"):
                mime_type = "image/jpeg"
            elif binary_data.startswith(b"\x89PNG\r\n\x1a\n"):
                mime_type = "image/png"
            elif binary_data[:4] == b"RIFF" and binary_data[8:12] == b"WEBP":
                mime_type = "image/webp"
            elif binary_data[:6] in (b"GIF87a", b"GIF89a"):
                mime_type = "image/gif"
    except Exception:
        binary_data = None

    if not binary_data:
        return Response(status_code=404)

    version = _version_stamp(product.get("updated_at"))
    etag = f'"prd-img-{id}-{version}-{len(binary_data)}"'

    if_none_match = (request.headers.get("if-none-match") or "").strip()
    if if_none_match and (if_none_match == etag or if_none_match.strip('"') == etag.strip('"')):
        return Response(
            status_code=304,
            headers={
                "ETag": etag,
                "Cache-Control": "public, max-age=604800, immutable",
            },
        )

    return Response(
        content=binary_data,
        media_type=mime_type,
        headers={
            "ETag": etag,
            "Cache-Control": "public, max-age=604800, immutable",
            "Content-Length": str(len(binary_data)),
        },
    )


# ---------------------------------------------------------------------------
# Products CRUD
# ---------------------------------------------------------------------------
@router.get("/api/products")
@router.get("/api/products/index.php")
def list_or_get_products(
    request: Request,
    response: Response,
    id: int | None = Query(default=None),
    full: str | None = Query(default=None),
    category_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    search: str | None = Query(default=None),
    low_stock: str | None = Query(default=None),
    _user: dict[str, Any] = Depends(get_current_user),
):
    if id is not None:
        include_full = str(full or "").lower() in ("true", "1")
        extra_img = "p.image," if include_full else ""
        row = fetch_one(
            f"""
            SELECT {PRODUCT_SELECT_COLS}, {extra_img}
                   c.name AS category_name, u.name AS unit_name
            FROM products p
            LEFT JOIN categories c ON p.category_id = c.id
            LEFT JOIN units u ON p.unit_id = u.id
            WHERE p.id = :pid
            """,
            {"pid": id},
        )
        if not row:
            return JSONResponse(status_code=404, content={"success": False, "message": "Product not found"})

        product = _enrich_product(row, include_full_image=include_full)
        units = fetch_all(
            "SELECT * FROM product_units WHERE product_id = :pid ORDER BY sort_order ASC, id ASC",
            {"pid": id},
        )
        product["units_of_sale"] = [serialize_row(u) for u in units]
        return {"success": True, "product": product, "data": product}

    # List endpoint with lightweight ETag conditional caching
    summary = fetch_one(
        """
        SELECT COUNT(*) AS cnt,
               COALESCE(MAX(updated_at), TIMESTAMP '1970-01-01 00:00:00') AS max_upd,
               COALESCE(SUM(current_stock), 0) AS total_stock
        FROM products
        """
    ) or {"cnt": 0, "max_upd": "0", "total_stock": 0}

    filter_fingerprint = json.dumps(
        {"category_id": category_id, "status": status, "search": search, "low_stock": low_stock},
        sort_keys=True,
    )
    etag_raw = f"{summary['cnt']}-{summary['max_upd']}-{summary['total_stock']}-{filter_fingerprint}"
    etag = '"' + hashlib.md5(etag_raw.encode("utf-8")).hexdigest() + '"'

    if_none_match = (request.headers.get("if-none-match") or "").strip()
    if if_none_match and (if_none_match == etag or if_none_match.strip('"') == etag.strip('"')):
        return Response(
            status_code=304,
            headers={"ETag": etag, "Cache-Control": "private, no-cache"},
        )

    where_clauses = ["1=1"]
    params: dict[str, Any] = {}

    if category_id and category_id != "all":
        try:
            where_clauses.append("p.category_id = :cat_id")
            params["cat_id"] = int(category_id)
        except ValueError:
            pass

    if status:
        where_clauses.append("p.status = :status")
        params["status"] = status

    if search and search.strip():
        where_clauses.append("(p.name ILIKE :q OR p.sku ILIKE :q OR p.barcode ILIKE :q)")
        params["q"] = f"%{search.strip()}%"

    if str(low_stock or "").lower() == "true":
        where_clauses.append("p.current_stock <= p.minimum_stock")

    rows = fetch_all(
        f"""
        SELECT {PRODUCT_SELECT_COLS},
               c.name AS category_name, u.name AS unit_name
        FROM products p
        LEFT JOIN categories c ON p.category_id = c.id
        LEFT JOIN units u ON p.unit_id = u.id
        WHERE {' AND '.join(where_clauses)}
        ORDER BY p.name ASC
        """,
        params,
    )

    all_units = fetch_all("SELECT * FROM product_units ORDER BY sort_order ASC, id ASC")
    units_by_product: dict[int, list[dict[str, Any]]] = {}
    for u in all_units:
        units_by_product.setdefault(int(u["product_id"]), []).append(serialize_row(u) or {})

    products: list[dict[str, Any]] = []
    for r in rows:
        if not r.get("barcode"):
            gen_bc = f"LJT{int(r['id']):06d}"
            r["barcode"] = gen_bc
            try:
                execute(
                    "UPDATE products SET barcode = :bc WHERE id = :pid AND (barcode IS NULL OR barcode = '')",
                    {"bc": gen_bc, "pid": r["id"]},
                )
            except Exception:
                pass
        p = _enrich_product(r, include_full_image=False)
        p["units_of_sale"] = units_by_product.get(int(p["id"]), [])
        products.append(p)

    response.headers["ETag"] = etag
    response.headers["Cache-Control"] = "private, no-cache"
    return {"success": True, "products": products, "data": products, "count": len(products)}


@router.post("/api/products", status_code=201)
@router.post("/api/products/index.php", status_code=201)
def create_product(
    payload: dict[str, Any] = Body(...),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    name = str(payload.get("name") or "").strip()
    if not name:
        return JSONResponse(status_code=400, content={"success": False, "message": "Product name is required"})

    sku = str(payload.get("sku") or "").strip() or f"PRD-{secrets.token_hex(4).upper()}"

    barcode = str(payload.get("barcode") or "").strip()
    if not barcode:
        while True:
            candidate = f"LJT{secrets.token_hex(4).upper()}"
            if not fetch_one("SELECT id FROM products WHERE barcode = :bc", {"bc": candidate}):
                barcode = candidate
                break

    current_stock = payload.get("current_stock", payload.get("stock_quantity", 0)) or 0
    minimum_stock = payload.get("minimum_stock", payload.get("low_stock_threshold", 10))
    if minimum_stock is None:
        minimum_stock = 10
    minimum_price = payload.get("minimum_price", payload.get("min_price", 0)) or 0

    raw_img = payload.get("image") or payload.get("image_url")
    compressed_img = compress_image_data_uri(raw_img) if isinstance(raw_img, str) and raw_img.startswith("data:") else raw_img

    now = now_nairobi()
    with db_transaction() as conn:
        inserted = conn.execute(
            text(
                """
                INSERT INTO products
                    (name, sku, barcode, category_id, unit_id, cost_price, selling_price,
                     minimum_price, current_stock, stock_quantity, minimum_stock, low_stock_threshold,
                     maximum_stock, image, image_url, description_color, description_size,
                     description_type, brand, supplier, storage_location, status, created_at, updated_at)
                VALUES
                    (:name, :sku, :barcode, :cat_id, :unit_id, :cost, :sell,
                     :min_p, :stock, :stock, :min_s, :min_s_int,
                     :max_s, :img, :img, :color, :size,
                     :dtype, :brand, :supplier, :loc, 'active', :now, :now)
                RETURNING id
                """
            ),
            {
                "name": name,
                "sku": sku,
                "barcode": barcode,
                "cat_id": payload.get("category_id") or None,
                "unit_id": payload.get("unit_id") or None,
                "cost": payload.get("cost_price") or 0,
                "sell": payload.get("selling_price") or 0,
                "min_p": minimum_price,
                "stock": current_stock,
                "min_s": minimum_stock,
                "min_s_int": int(float(minimum_stock)),
                "max_s": payload.get("maximum_stock") or 0,
                "img": compressed_img,
                "color": payload.get("description_color") or payload.get("color"),
                "size": payload.get("description_size") or payload.get("measurement"),
                "dtype": payload.get("description_type"),
                "brand": payload.get("brand"),
                "supplier": payload.get("supplier"),
                "loc": payload.get("storage_location"),
                "now": now,
            },
        ).mappings().first()

        product_id = int(inserted["id"])
        _save_product_units_in_tx(conn, product_id, payload)
        _refresh_category_count_in_tx(conn, payload.get("category_id"))
        _refresh_unit_count_in_tx(conn, payload.get("unit_id"))

    row = fetch_one(
        f"""
        SELECT {PRODUCT_SELECT_COLS}, c.name AS category_name, u.name AS unit_name
        FROM products p
        LEFT JOIN categories c ON p.category_id = c.id
        LEFT JOIN units u ON p.unit_id = u.id
        WHERE p.id = :pid
        """,
        {"pid": product_id},
    )
    product = _enrich_product(row or {}, include_full_image=False)
    units = fetch_all(
        "SELECT * FROM product_units WHERE product_id = :pid ORDER BY sort_order ASC, id ASC",
        {"pid": product_id},
    )
    product["units_of_sale"] = [serialize_row(u) for u in units]

    log_activity(
        current_user["id"],
        "product_created",
        f"Added product: {product['name']} (SKU: {product['sku']}, Stock: {product['stock_quantity']})",
    )

    return JSONResponse(
        status_code=201,
        content={"success": True, "message": "Product created successfully", "product": product, "data": product},
    )


@router.put("/api/products")
@router.put("/api/products/index.php")
@router.patch("/api/products")
@router.patch("/api/products/index.php")
def update_product(
    payload: dict[str, Any] = Body(...),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    product_id = payload.get("id")
    if not product_id:
        return JSONResponse(status_code=400, content={"success": False, "message": "Product ID is required"})

    current = fetch_one("SELECT * FROM products WHERE id = :pid", {"pid": int(product_id)})
    if not current:
        return JSONResponse(status_code=404, content={"success": False, "message": "Product not found"})

    allowed_fields = (
        "name",
        "sku",
        "barcode",
        "category_id",
        "unit_id",
        "cost_price",
        "selling_price",
        "minimum_price",
        "current_stock",
        "minimum_stock",
        "maximum_stock",
        "image",
        "description",
        "description_color",
        "description_size",
        "description_type",
        "brand",
        "supplier",
        "storage_location",
        "status",
    )
    alias_map = {
        "stock_quantity": "current_stock",
        "low_stock_threshold": "minimum_stock",
        "min_price": "minimum_price",
        "image_url": "image",
        "color": "description_color",
        "measurement": "description_size",
    }

    updates: dict[str, Any] = {}
    for field in allowed_fields:
        if field in payload:
            updates[field] = payload[field]
    for alias, real in alias_map.items():
        if alias in payload and real not in updates:
            updates[real] = payload[alias]

    set_clauses: list[str] = []
    params: dict[str, Any] = {"pid": int(product_id), "now": now_nairobi()}

    for field, val in updates.items():
        if field == "image":
            if isinstance(val, str) and val.startswith("data:"):
                compressed = compress_image_data_uri(val)
                set_clauses.append("image = :img_val")
                set_clauses.append("image_url = :img_val")
                params["img_val"] = compressed
            elif val in (None, "", False):
                set_clauses.append("image = NULL")
                set_clauses.append("image_url = NULL")
            # Ignore existing streaming URLs like api/products/image?id=...
            continue

        set_clauses.append(f"{field} = :{field}")
        params[field] = val
        if field == "current_stock":
            set_clauses.append("stock_quantity = :current_stock")
        elif field == "minimum_stock" and val is not None:
            set_clauses.append("low_stock_threshold = :low_stock_threshold_sync")
            params["low_stock_threshold_sync"] = int(float(val))

    if not set_clauses and "units_of_sale" not in payload:
        return JSONResponse(status_code=400, content={"success": False, "message": "No fields to update"})

    with db_transaction() as conn:
        if set_clauses:
            set_clauses.append("updated_at = :now")
            conn.execute(text(f"UPDATE products SET {', '.join(set_clauses)} WHERE id = :pid"), params)

        _save_product_units_in_tx(conn, int(product_id), payload)

        new_cat = updates.get("category_id")
        old_cat = current.get("category_id")
        if "category_id" in updates and new_cat != old_cat:
            _refresh_category_count_in_tx(conn, old_cat)
            _refresh_category_count_in_tx(conn, new_cat)

        new_unit = updates.get("unit_id")
        old_unit = current.get("unit_id")
        if "unit_id" in updates and new_unit != old_unit:
            _refresh_unit_count_in_tx(conn, old_unit)
            _refresh_unit_count_in_tx(conn, new_unit)

        if "current_stock" in updates and updates["current_stock"] is not None:
            prev_stock = float(current.get("current_stock") or 0)
            new_stock = float(updates["current_stock"])
            if new_stock != prev_stock:
                conn.execute(
                    text(
                        """
                        INSERT INTO stock_movements
                            (product_id, product_name, type, quantity, previous_stock, new_stock, user_id, reason, movement_date, created_at)
                        VALUES
                            (:pid, :pname, 'adjustment', :qty, :prev_s, :new_s, :uid, :reason, :now, :now)
                        """
                    ),
                    {
                        "pid": int(product_id),
                        "pname": current["name"],
                        "qty": new_stock - prev_stock,
                        "prev_s": prev_stock,
                        "new_s": new_stock,
                        "uid": payload.get("user_id") or current_user["id"],
                        "reason": payload.get("reason") or "Manual stock adjustment",
                        "now": now_nairobi(),
                    },
                )

    row = fetch_one(
        f"""
        SELECT {PRODUCT_SELECT_COLS}, c.name AS category_name, u.name AS unit_name
        FROM products p
        LEFT JOIN categories c ON p.category_id = c.id
        LEFT JOIN units u ON p.unit_id = u.id
        WHERE p.id = :pid
        """,
        {"pid": int(product_id)},
    )
    product = _enrich_product(row or {}, include_full_image=False)
    units = fetch_all(
        "SELECT * FROM product_units WHERE product_id = :pid ORDER BY sort_order ASC, id ASC",
        {"pid": int(product_id)},
    )
    product["units_of_sale"] = [serialize_row(u) for u in units]

    if "current_stock" in updates and float(updates["current_stock"] or 0) != float(current.get("current_stock") or 0):
        log_activity(
            current_user["id"],
            "stock_updated",
            f"Adjusted stock for {product['name']} from {current.get('current_stock')} to {updates['current_stock']}",
        )
    else:
        log_activity(
            current_user["id"],
            "product_updated",
            f"Updated product: {product['name']} (SKU: {product['sku']})",
        )

    return {"success": True, "message": "Product updated successfully", "product": product, "data": product}


@router.delete("/api/products")
@router.delete("/api/products/index.php")
def delete_product(
    id: int | None = Query(default=None),
    payload: dict[str, Any] | None = Body(default=None),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    body = payload or {}
    product_id = id or body.get("id")
    if not product_id:
        return JSONResponse(status_code=400, content={"success": False, "message": "Product ID is required"})

    product = fetch_one("SELECT * FROM products WHERE id = :pid", {"pid": int(product_id)})
    if not product:
        return JSONResponse(status_code=404, content={"success": False, "message": "Product not found"})

    units = fetch_all("SELECT * FROM product_units WHERE product_id = :pid", {"pid": int(product_id)})
    snapshot = dict(product)
    snapshot["units_of_sale"] = units
    performer = get_performer(body, current_user)

    with db_transaction() as conn:
        conn.execute(
            text(
                """
                INSERT INTO deleted_items
                    (entity_type, entity_id, entity_label, data, deleted_by_id, deleted_by_name, deleted_by_role, reason, deleted_at)
                VALUES
                    ('product', :eid, :label, :data, :uid, :uname, :urole, :reason, :ts)
                """
            ),
            {
                "eid": int(product["id"]),
                "label": product["name"],
                "data": json.dumps(serialize_value(snapshot)),
                "uid": performer["id"],
                "uname": performer["name"],
                "urole": performer["role"],
                "reason": body.get("reason"),
                "ts": now_nairobi(),
            },
        )
        conn.execute(text("DELETE FROM product_units WHERE product_id = :pid"), {"pid": int(product_id)})
        conn.execute(text("DELETE FROM products WHERE id = :pid"), {"pid": int(product_id)})
        _refresh_category_count_in_tx(conn, product.get("category_id"))
        _refresh_unit_count_in_tx(conn, product.get("unit_id"))

    log_activity(current_user["id"], "product_deleted", f"Deleted product: {product['name']} (SKU: {product['sku']})")
    return {"success": True, "message": "Product deleted successfully"}
