"""Environment and database configuration shared by FastAPI and Streamlit."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import quote_plus, urlparse, urlunparse, parse_qsl, urlencode

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env", override=False)


def get_env(key: str, default: str | None = None) -> str | None:
    """Resolve config value from OS env, then Streamlit secrets (if running in Streamlit)."""
    val = os.getenv(key)
    if val is not None and val != "":
        return val

    try:
        import streamlit as st  # type: ignore

        if key in st.secrets:
            secret_val = st.secrets[key]
            if secret_val is not None and str(secret_val) != "":
                return str(secret_val)
    except Exception:
        pass

    return default


APP_NAME: str = get_env("APP_NAME", "LilyJoe Textiles") or "LilyJoe Textiles"
APP_VERSION: str = get_env("APP_VERSION", "2.0.0") or "2.0.0"
APP_ENV: str = (get_env("APP_ENV", "production") or "production").lower()
APP_TIMEZONE: str = get_env("APP_TIMEZONE", "Africa/Nairobi") or "Africa/Nairobi"
APP_CURRENCY: str = get_env("APP_CURRENCY", "KES") or "KES"
STREAMLIT_ERP_URL: str = get_env("STREAMLIT_ERP_URL", "http://localhost:8501") or "http://localhost:8501"
IS_SERVERLESS: bool = bool(os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME"))


def build_database_url() -> str:
    """Return a SQLAlchemy-compatible database URL (normalized for psycopg v3)."""
    raw_url = get_env("DATABASE_URL")
    if raw_url:
        raw_url = raw_url.strip()
        if raw_url.startswith("sqlite"):
            return raw_url
        if raw_url.startswith("postgres://"):
            raw_url = "postgresql+psycopg://" + raw_url[len("postgres://") :]
        elif raw_url.startswith("postgresql://"):
            raw_url = "postgresql+psycopg://" + raw_url[len("postgresql://") :]
        elif raw_url.startswith("postgresql+psycopg2://"):
            raw_url = "postgresql+psycopg://" + raw_url[len("postgresql+psycopg2://") :]

        # Strip pgbouncer=true query param if pasted from Prisma/Supabase UI (psycopg rejects unknown params)
        parsed = urlparse(raw_url)
        query_params = [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=True)
            if k.lower() not in {"pgbouncer", "connection_limit"}
        ]
        # Ensure sslmode is present for remote hosts
        keys_lower = {k.lower() for k, _ in query_params}
        if "sslmode" not in keys_lower and parsed.hostname not in {"localhost", "127.0.0.1"}:
            query_params.append(("sslmode", get_env("DB_SSLMODE", "require") or "require"))
        return urlunparse(parsed._replace(query=urlencode(query_params)))

    # Fallback to individual DB_* / PG* variables
    host = get_env("DB_HOST") or get_env("PGHOST") or "127.0.0.1"
    port = get_env("DB_PORT") or get_env("PGPORT") or "6543"
    name = get_env("DB_NAME") or get_env("DB_DATABASE") or get_env("PGDATABASE") or "postgres"
    user = get_env("DB_USER") or get_env("DB_USERNAME") or get_env("PGUSER") or "postgres"
    password = get_env("DB_PASS") or get_env("DB_PASSWORD") or get_env("PGPASSWORD") or ""
    sslmode = get_env("DB_SSLMODE", "require") or "require"

    encoded_user = quote_plus(user)
    encoded_pass = quote_plus(password)
    return f"postgresql+psycopg://{encoded_user}:{encoded_pass}@{host}:{port}/{name}?sslmode={sslmode}"
