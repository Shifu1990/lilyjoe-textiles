"""Step 4 automated tests: Sales, 0-KES Debt Orders, Debt Settlement, Offline Idempotency, Stock, Transactions, Settings & Activity."""

from __future__ import annotations

import uuid
from fastapi.testclient import TestClient

from backend.main import app
from shared.db import execute, execute_returning, fetch_one
from shared.security import hash_password

client = TestClient(app)


def _create_temp_auth():
    uname = f"__pytest_pos_{uuid.uuid4().hex[:8]}"
    pw = "PosTest#2026"
    row = execute_returning(
        """
        INSERT INTO users (username, password, full_name, email, role, modules, status)
        VALUES (:u, :p, 'POS Tester', :e, 'admin', '["erp","pos","inventory"]'::jsonb, 'active')
        RETURNING id
        """,
        {"u": uname, "p": hash_password(pw), "e": f"{uname}@test.local"},
    )
    res = client.post("/api/auth/login", json={"username": uname, "password": pw})
    assert res.status_code == 200, res.text
    return int(row["id"]), {"Authorization": f"Bearer {res.json()['token']}"}


def _cleanup(uid: int, prod_id: int | None, cust_ids: list[int], sale_ids: list[int]):
    for sid in sale_ids:
        execute("DELETE FROM debt_payments WHERE sale_id = :sid", {"sid": sid})
        execute("DELETE FROM debt_orders WHERE sale_id = :sid", {"sid": sid})
        execute("DELETE FROM stock_movements WHERE reference_id = :sid AND reference_type = 'sale'", {"sid": sid})
        execute("DELETE FROM sale_items WHERE sale_id = :sid", {"sid": sid})
        execute("DELETE FROM sales WHERE id = :sid", {"sid": sid})
    if prod_id:
        execute("DELETE FROM stock_movements WHERE product_id = :pid", {"pid": prod_id})
        execute("DELETE FROM product_units WHERE product_id = :pid", {"pid": prod_id})
        execute("DELETE FROM products WHERE id = :pid", {"pid": prod_id})
    for cid in cust_ids:
        execute("DELETE FROM customers WHERE id = :cid", {"cid": cid})
    execute("DELETE FROM deleted_items WHERE deleted_by_id = :uid", {"uid": uid})
    execute("DELETE FROM stock_movements WHERE user_id = :uid", {"uid": uid})
    execute("DELETE FROM user_activity WHERE user_id = :uid", {"uid": uid})
    execute("DELETE FROM sessions WHERE user_id = :uid", {"uid": uid})
    execute("DELETE FROM users WHERE id = :uid", {"uid": uid})


def test_sales_checkout_idempotency_debts_and_ops():
    uid, headers = _create_temp_auth()
    tag = uuid.uuid4().hex[:6]
    prod_id = None
    cust_ids: list[int] = []
    sale_ids: list[int] = []

    try:
        # Setup synthetic product with 20 units
        r_p = client.post(
            "/api/products",
            headers=headers,
            json={
                "name": f"__PyPOSItem_{tag}",
                "cost_price": 400,
                "selling_price": 700,
                "minimum_price": 600,
                "current_stock": 20,
                "minimum_stock": 5,
            },
        )
        assert r_p.status_code == 201, r_p.text
        prod_id = r_p.json()["product"]["id"]

        # 1. Offline-synced Cash Sale + Idempotency guard
        offline_order_id = f"OFF-TEST-{tag.upper()}"
        sale_payload = {
            "client_order_id": offline_order_id,
            "payment_method": "cash",
            "amount_paid": 1400,
            "items": [
                {
                    "product_id": prod_id,
                    "product_name": f"__PyPOSItem_{tag}",
                    "quantity": 2,
                    "unit_price": 700,
                    "cost_price": 400,
                    "minimum_price": 600,
                }
            ],
        }
        r_sale1 = client.post("/api/sales/index.php", headers=headers, json=sale_payload)
        assert r_sale1.status_code == 201, r_sale1.text
        s1 = r_sale1.json()["sale"]
        sale_ids.append(int(s1["id"]))
        assert s1["order_number"] == offline_order_id
        assert float(s1["total"]) == 1400.0
        assert float(s1["profit"]) == 600.0
        assert float(s1["unexpected_profit"]) == 200.0

        # Stock should now be 18
        p_after1 = fetch_one("SELECT current_stock FROM products WHERE id = :pid", {"pid": prod_id})
        assert float(p_after1["current_stock"]) == 18.0

        # Duplicate offline retry MUST return 200 duplicate=True and NOT deduct stock again
        r_dup = client.post("/api/sales", headers=headers, json=sale_payload)
        assert r_dup.status_code == 200, r_dup.text
        assert r_dup.json().get("duplicate") is True
        p_after_dup = fetch_one("SELECT current_stock FROM products WHERE id = :pid", {"pid": prod_id})
        assert float(p_after_dup["current_stock"]) == 18.0

        # 2. Zero-payment (0 KES) full debt order
        r_debt = client.post(
            "/api/sales",
            headers=headers,
            json={
                "payment_method": "cash",
                "amount_paid": 0,
                "customer_name": f"__Debtor_{tag}",
                "customer_mobile": f"0711{tag[:6]}",
                "items": [
                    {
                        "product_id": prod_id,
                        "product_name": f"__PyPOSItem_{tag}",
                        "quantity": 3,
                        "unit_price": 700,
                        "cost_price": 400,
                        "minimum_price": 600,
                    }
                ],
            },
        )
        assert r_debt.status_code == 201, r_debt.text
        s_debt = r_debt.json()["sale"]
        sale_ids.append(int(s_debt["id"]))
        if s_debt.get("customer_id"):
            cust_ids.append(int(s_debt["customer_id"]))
        assert s_debt["payment_status"] == "pending"
        assert s_debt["payment_method"] == "debt"
        assert float(s_debt["amount_paid"]) == 0.0
        assert float(s_debt["amount_due"]) == 2100.0

        # 3. Partial + Final Debt Payment
        r_pay1 = client.post(
            "/api/sales/index.php",
            headers=headers,
            json={"action": "complete_debt", "sale_id": s_debt["id"], "amount": 1000, "payment_method": "cash"},
        )
        assert r_pay1.status_code == 200, r_pay1.text
        assert r_pay1.json()["new_status"] == "partial"

        r_pay2 = client.post(
            "/api/sales",
            headers=headers,
            json={"action": "complete_debt", "sale_id": s_debt["id"], "amount": 1100, "payment_method": "mobile", "mpesa_code": "QWE123TEST"},
        )
        assert r_pay2.status_code == 200, r_pay2.text
        assert r_pay2.json()["new_status"] == "paid"

        # 4. PATCH mpesa_code on sale 1
        r_patch = client.patch("/api/sales", headers=headers, json={"id": s1["id"], "mpesa_code": "MPESA999"})
        assert r_patch.status_code == 200
        assert r_patch.json()["sale"]["mpesa_code"] == "MPESA999"

        # 5. Stock movement endpoint (stock is currently 15; add 5 purchase -> 20)
        r_stk = client.post(
            "/api/stock/index.php",
            headers=headers,
            json={"product_id": prod_id, "quantity": 5, "type": "purchase", "reason": "Restock test"},
        )
        assert r_stk.status_code == 200, r_stk.text
        assert float(r_stk.json()["new_stock"]) == 20.0
        assert client.get(f"/api/stock?product_id={prod_id}", headers=headers).status_code == 200

        # 6. Transactions, Settings & Activity GET/POST
        assert client.get("/api/transactions/index.php", headers=headers).status_code == 200
        r_set = client.get("/api/settings/index.php", headers=headers)
        assert r_set.status_code == 200, r_set.text
        assert r_set.json()["success"] is True

        r_act_post = client.post(
            "/api/user_activity",
            headers=headers,
            json={"action": "pytest_check", "description": f"Step 4 check {tag}"},
        )
        assert r_act_post.status_code == 200
        assert client.get("/api/user_activity?limit=5", headers=headers).status_code == 200

        # 7. DELETE / Void Sale 1 restores its 2 units (20 -> 22)
        r_del = client.delete(f"/api/sales?id={s1['id']}", headers=headers)
        assert r_del.status_code == 200, r_del.text
        sale_ids.remove(int(s1["id"]))
        p_restored = fetch_one("SELECT current_stock FROM products WHERE id = :pid", {"pid": prod_id})
        assert float(p_restored["current_stock"]) == 22.0
    finally:
        _cleanup(uid, prod_id, cust_ids, sale_ids)
