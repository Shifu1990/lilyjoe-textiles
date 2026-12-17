"""Step 1 verification: environment, password hash compatibility, and live Supabase health."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shared.config import APP_NAME, APP_VERSION, build_database_url, get_env
from shared.db import check_database_health
from shared.security import generate_session_token, hash_password, verify_password


def main() -> int:
    print(f"=== {APP_NAME} v{APP_VERSION} - Step 1 Verification ===")

    # 1. Verify bcrypt + PHP $2y$ compatibility
    sample_hash = hash_password("TestPass123!")
    assert verify_password("TestPass123!", sample_hash), "Standard bcrypt verify failed"
    php_style_hash = "$2y$" + sample_hash[4:]
    assert verify_password("TestPass123!", php_style_hash), "PHP $2y$ bcrypt verify failed"
    assert not verify_password("WrongPass", php_style_hash), "Invalid password should fail"
    token = generate_session_token()
    assert len(token) == 64, "Token length mismatch"
    print("[OK] Password hashing (PHP $2y$ compatible) & token generation verified.")

    # 2. Verify DATABASE_URL normalization
    raw_env = get_env("DATABASE_URL")
    if not raw_env:
        print("[PENDING] No DATABASE_URL found in .env yet. Skipping live Supabase check.")
        return 0

    normalized = build_database_url()
    redacted = normalized.split("@")[-1] if "@" in normalized else normalized
    print(f"[INFO] Normalized DB target: ...@{redacted}")

    # 3. Verify live Supabase PostgreSQL connection
    health = check_database_health()
    if not health.get("connected"):
        print(f"[FAIL] Database connection failed: {health.get('error')}")
        return 1

    print(f"[OK] Connected to PostgreSQL: {health.get('version')}")
    print(f"[OK] Found {health.get('table_count')} public tables: {', '.join(health.get('tables', []))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
