"""Verification tests for /api/users profile updates and regression fixes."""

from __future__ import annotations

import uuid
from fastapi.testclient import TestClient

from backend.main import app
from shared.db import execute, execute_returning
from shared.security import hash_password

client = TestClient(app)


def test_user_profile_self_update_and_permissions():
    uname = f"__pytest_usr_{uuid.uuid4().hex[:8]}"
    pw = "UserTest#2026"
    row = execute_returning(
        """
        INSERT INTO users (username, password, full_name, email, role, modules, status)
        VALUES (:u, :p, 'Original Cashier', :e, 'cashier', '["pos"]'::jsonb, 'active')
        RETURNING id
        """,
        {"u": uname, "p": hash_password(pw), "e": f"{uname}@test.local"},
    )
    uid = int(row["id"])
    try:
        res_login = client.post("/api/auth/login", json={"username": uname, "password": pw})
        assert res_login.status_code == 200
        headers = {"Authorization": f"Bearer {res_login.json()['token']}"}

        # Cashier can update own profile via PUT /api/users (or /api/users/index.php)
        res_upd = client.put(
            "/api/users/index.php",
            headers=headers,
            json={"id": uid, "full_name": "Updated Cashier Name", "email": f"{uname}.new@test.local"},
        )
        assert res_upd.status_code == 200, res_upd.text
        assert res_upd.json()["user"]["full_name"] == "Updated Cashier Name"

        # Non-admin cashier cannot edit a different user ID
        res_forbidden = client.put(
            "/api/users",
            headers=headers,
            json={"id": uid + 999999, "full_name": "Hack"},
        )
        assert res_forbidden.status_code == 403
    finally:
        execute("DELETE FROM user_activity WHERE user_id = :uid", {"uid": uid})
        execute("DELETE FROM sessions WHERE user_id = :uid", {"uid": uid})
        execute("DELETE FROM users WHERE id = :uid", {"uid": uid})
