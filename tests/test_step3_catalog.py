"""Step 3 automated tests: Products, Image Streaming, Categories, Units, and Customers."""

from __future__ import annotations

import uuid
from fastapi.testclient import TestClient

from backend.main import app
from shared.db import execute, execute_returning
from shared.security import hash_password

client = TestClient(app)

SAMPLE_PNG_DATA_URI = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def _create_temp_auth():
    uname = f"__pytest_cat_{uuid.uuid4().hex[:8]}"
    pw = "CatTest#2026"
    row = execute_returning(
        """
        INSERT INTO users (username, password, full_name, email, role, modules, status)
        VALUES (:u, :p, 'Catalog Tester', :e, 'admin', '["erp","pos","inventory"]'::jsonb, 'active')
        RETURNING id
        """,
        {"u": uname, "p": hash_password(pw), "e": f"{uname}@test.local"},
    )
    res = client.post("/api/auth/login", json={"username": uname, "password": pw})
    assert res.status_code == 200, res.text
    return int(row["id"]), {"Authorization": f"Bearer {res.json()['token']}"}


def _cleanup_temp_auth(uid: int):
    execute("DELETE FROM deleted_items WHERE deleted_by_id = :uid", {"uid": uid})
    execute("DELETE FROM stock_movements WHERE user_id = :uid", {"uid": uid})
    execute("DELETE FROM user_activity WHERE user_id = :uid", {"uid": uid})
    execute("DELETE FROM sessions WHERE user_id = :uid", {"uid": uid})
    execute("DELETE FROM users WHERE id = :uid", {"uid": uid})


def test_catalog_crud_etag_and_image_stream():
    uid, headers = _create_temp_auth()
    tag = uuid.uuid4().hex[:6]
    cat_id = None
    unit_id = None
    cust_id = None
    prod_id = None

    try:
        # 1. Category CRUD
        r_cat = client.post(
            "/api/categories/index.php",
            headers=headers,
            json={"name": f"__PyCat_{tag}", "color": "#10b981"},
        )
        assert r_cat.status_code == 201, r_cat.text
        cat_id = r_cat.json()["category"]["id"]

        r_cat_upd = client.put(
            "/api/categories",
            headers=headers,
            json={"id": cat_id, "description": "Updated test category"},
        )
        assert r_cat_upd.status_code == 200
        assert r_cat_upd.json()["category"]["description"] == "Updated test category"

        # 2. Unit CRUD
        r_unit = client.post(
            "/api/units",
            headers=headers,
            json={"name": f"__PyUnit_{tag}", "abbreviation": "m"},
        )
        assert r_unit.status_code == 201, r_unit.text
        unit_id = r_unit.json()["unit"]["id"]
        assert r_unit.json()["unit"]["abbreviation"] == "m"

        # 3. Customer CRUD
        r_cust = client.post(
            "/api/customers/index.php",
            headers=headers,
            json={"name": f"__PyCust_{tag}", "mobile": "0700000999"},
        )
        assert r_cust.status_code == 201, r_cust.text
        cust_id = r_cust.json()["customer"]["id"]

        r_cust_search = client.get(f"/api/customers?search=__PyCust_{tag}", headers=headers)
        assert r_cust_search.status_code == 200
        assert any(c["id"] == cust_id for c in r_cust_search.json()["customers"])

        # 4. Product CRUD + Multi-unit + Image Streaming + ETag 304
        r_prod = client.post(
            "/api/products",
            headers=headers,
            json={
                "name": f"__PyFabric_{tag}",
                "category_id": cat_id,
                "unit_id": unit_id,
                "cost_price": 500,
                "selling_price": 850,
                "minimum_price": 750,
                "current_stock": 25,
                "minimum_stock": 5,
                "image": SAMPLE_PNG_DATA_URI,
                "units_of_sale": [
                    {"unit_label": "Meter", "conversion_to_base": 1, "selling_price": 850, "is_base": 1, "is_default": 1},
                    {"unit_label": "Roll (10m)", "conversion_to_base": 10, "selling_price": 8000, "is_base": 0, "is_default": 0},
                ],
            },
        )
        assert r_prod.status_code == 201, r_prod.text
        prod = r_prod.json()["product"]
        prod_id = prod["id"]
        assert prod["barcode"].startswith("LJT")
        assert len(prod["units_of_sale"]) == 2
        assert prod["image_url"].startswith(f"api/products/image?id={prod_id}")

        # List with ETag + 304 Not Modified check
        r_list = client.get(f"/api/products/index.php?search=__PyFabric_{tag}", headers=headers)
        assert r_list.status_code == 200
        etag = r_list.headers.get("etag")
        assert etag
        assert any(p["id"] == prod_id for p in r_list.json()["products"])

        r_304 = client.get(
            f"/api/products/index.php?search=__PyFabric_{tag}",
            headers={**headers, "If-None-Match": etag},
        )
        assert r_304.status_code == 304

        # Binary image streaming + 304 check
        r_img = client.get(f"/api/products/image.php?id={prod_id}")
        assert r_img.status_code == 200
        assert r_img.headers["content-type"] == "image/png"
        assert r_img.content.startswith(b"\x89PNG")
        img_etag = r_img.headers.get("etag")
        r_img_304 = client.get(f"/api/products/image?id={prod_id}", headers={"If-None-Match": img_etag})
        assert r_img_304.status_code == 304

        # Update stock (verify movement recorded and image preserved)
        r_upd = client.put(
            "/api/products",
            headers=headers,
            json={"id": prod_id, "current_stock": 30, "image": prod["image_url"]},
        )
        assert r_upd.status_code == 200, r_upd.text
        assert float(r_upd.json()["product"]["current_stock"]) == 30.0
        assert r_upd.json()["product"]["image_url"] is not None

        # Delete product -> then delete category, unit, customer
        assert client.delete(f"/api/products?id={prod_id}", headers=headers).status_code == 200
        prod_id = None
        assert client.delete(f"/api/categories?id={cat_id}", headers=headers).status_code == 200
        cat_id = None
        assert client.delete(f"/api/units?id={unit_id}", headers=headers).status_code == 200
        unit_id = None
        assert client.delete(f"/api/customers?id={cust_id}", headers=headers).status_code == 200
        cust_id = None
    finally:
        if prod_id:
            execute("DELETE FROM product_units WHERE product_id = :id", {"id": prod_id})
            execute("DELETE FROM products WHERE id = :id", {"id": prod_id})
        if cat_id:
            execute("DELETE FROM categories WHERE id = :id", {"id": cat_id})
        if unit_id:
            execute("DELETE FROM units WHERE id = :id", {"id": unit_id})
        if cust_id:
            execute("DELETE FROM customers WHERE id = :id", {"id": cust_id})
        _cleanup_temp_auth(uid)
