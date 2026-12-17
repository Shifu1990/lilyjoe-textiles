"""Step 2 automated tests: FastAPI Health, CORS, and Auth lifecycle against live Supabase."""

from __future__ import annotations

import uuid
from fastapi.testclient import TestClient

from backend.main import app
from shared.db import execute, execute_returning
from shared.security import hash_password

client = TestClient(app)


def test_health_endpoints():
    for path in ("/api/health", "/api/health.php"):
        res = client.get(path)
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["status"] == "healthy"
        assert data["database"]["connected"] is True
        assert isinstance(data["database"]["latency_ms"], (int, float))


def test_cors_preflight():
    res = client.options(
        "/api/auth/login",
        headers={
            "Origin": "https://lilyjoe-textiles.vercel.app",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type,x-device-time,cache-control",
        },
    )
    assert res.status_code == 200
    assert res.headers.get("access-control-allow-origin") == "*"


def test_auth_validation_and_invalid_credentials():
    res_empty = client.post("/api/auth/login", json={"username": "", "password": ""})
    assert res_empty.status_code == 400
    assert res_empty.json()["success"] is False

    res_bad = client.post("/api/auth/login", json={"username": "__nonexistent__", "password": "wrong"})
    assert res_bad.status_code == 401
    assert res_bad.json()["success"] is False

    res_no_token = client.get("/api/auth/verify")
    assert res_no_token.status_code == 401

    res_bad_token = client.get("/api/auth/verify", headers={"Authorization": "Bearer invalid_token_123"})
    assert res_bad_token.status_code == 401


def test_full_auth_lifecycle_with_php_bcrypt_hash():
    unique_user = f"__pytest_{uuid.uuid4().hex[:8]}"
    raw_pass = "PyTestSecure#2026"
    # Simulate a PHP password_hash() bcrypt ($2y$) hash in Supabase
    php_hash = "$2y$" + hash_password(raw_pass)[4:]

    inserted = execute_returning(
        """
        INSERT INTO users (username, password, full_name, email, role, modules, status)
        VALUES (:u, :p, 'Pytest Runner', :e, 'cashier', '["pos"]'::jsonb, 'active')
        RETURNING id
        """,
        {"u": unique_user, "p": php_hash, "e": f"{unique_user}@test.local"},
    )
    assert inserted and inserted["id"]
    uid = inserted["id"]

    try:
        # 1. Login via .php alias
        res_login = client.post("/api/auth/login.php", json={"username": unique_user, "password": raw_pass})
        assert res_login.status_code == 200, res_login.text
        body = res_login.json()
        assert body["success"] is True
        assert body["token"] and len(body["token"]) == 64
        assert "password" not in body["user"]
        assert body["user"]["username"] == unique_user
        assert body["user"]["modules"] == ["pos"]
        token = body["token"]

        # 2. Verify active session
        res_verify = client.get("/api/auth/verify", headers={"Authorization": f"Bearer {token}"})
        assert res_verify.status_code == 200, res_verify.text
        assert res_verify.json()["success"] is True
        assert res_verify.json()["user"]["id"] == uid

        # 3. Logout
        res_logout = client.post("/api/auth/logout.php", headers={"Authorization": f"Bearer {token}"})
        assert res_logout.status_code == 200, res_logout.text
        assert res_logout.json()["success"] is True

        # 4. Verify token is now invalidated
        res_after = client.get("/api/auth/verify", headers={"Authorization": f"Bearer {token}"})
        assert res_after.status_code == 401
    finally:
        # Clean up all synthetic test records
        execute("DELETE FROM user_activity WHERE user_id = :uid", {"uid": uid})
        execute("DELETE FROM sessions WHERE user_id = :uid", {"uid": uid})
        execute("DELETE FROM users WHERE id = :uid", {"uid": uid})
