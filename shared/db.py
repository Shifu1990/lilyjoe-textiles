"""Shared SQLAlchemy database layer tuned for Supabase Transaction Pooler (port 6543)."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.pool import NullPool, QueuePool

from shared.config import IS_SERVERLESS, build_database_url

_ENGINE: Engine | None = None

RECONNECT_ERROR_SIGNATURES = (
    "57P01",
    "08006",
    "08001",
    "08003",
    "terminating connection",
    "server closed the connection",
    "connection is closed",
    "ssl connection has been closed",
    "broken pipe",
    "gone away",
)


def _is_transient_connection_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(sig.lower() in msg for sig in RECONNECT_ERROR_SIGNATURES)


def get_engine(force_recreate: bool = False) -> Engine:
    """Create or return the singleton SQLAlchemy engine."""
    global _ENGINE
    if _ENGINE is not None and not force_recreate:
        return _ENGINE

    if _ENGINE is not None:
        try:
            _ENGINE.dispose()
        except Exception:
            pass

    db_url = build_database_url()
    is_sqlite = db_url.startswith("sqlite")

    kwargs: dict[str, Any] = {
        "future": True,
        "pool_pre_ping": True,
    }

    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        # Critical for Supabase Transaction Pooler (Supavisor port 6543):
        # disable psycopg server-side prepared statements (`prepare_threshold=None`)
        # and fail fast on dead sockets (`connect_timeout=5`).
        kwargs["connect_args"] = {
            "connect_timeout": 5,
            "prepare_threshold": None,
        }
        if IS_SERVERLESS:
            # Serverless functions must not hold idle pooled sockets between invocations
            kwargs["poolclass"] = NullPool
        else:
            kwargs["poolclass"] = QueuePool
            kwargs["pool_size"] = 3
            kwargs["max_overflow"] = 5
            kwargs["pool_recycle"] = 240
            kwargs["pool_timeout"] = 10

    _ENGINE = create_engine(db_url, **kwargs)
    return _ENGINE


def _run_with_retry(fn):
    """Execute a read/standalone DB operation with transparent retry on Supabase 57P01 / socket drops."""
    try:
        return fn(get_engine())
    except (OperationalError, DBAPIError) as exc:
        if _is_transient_connection_error(exc):
            engine = get_engine(force_recreate=True)
            return fn(engine)
        raise


def fetch_one(sql: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Run a parameterized SELECT and return the first row as a dict, or None."""

    def _op(engine: Engine):
        with engine.connect() as conn:
            row = conn.execute(text(sql), params or {}).mappings().first()
            return dict(row) if row is not None else None

    return _run_with_retry(_op)


def fetch_all(sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Run a parameterized SELECT and return all rows as a list of dicts."""

    def _op(engine: Engine):
        with engine.connect() as conn:
            rows = conn.execute(text(sql), params or {}).mappings().all()
            return [dict(r) for r in rows]

    return _run_with_retry(_op)


def execute(sql: str, params: dict[str, Any] | None = None) -> int:
    """Run an INSERT/UPDATE/DELETE statement in an auto-committed transaction and return rowcount."""

    def _op(engine: Engine):
        with engine.begin() as conn:
            res = conn.execute(text(sql), params or {})
            return res.rowcount

    return _run_with_retry(_op)


def execute_returning(sql: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Run an INSERT/UPDATE ... RETURNING statement and return the first row as a dict."""

    def _op(engine: Engine):
        with engine.begin() as conn:
            row = conn.execute(text(sql), params or {}).mappings().first()
            return dict(row) if row is not None else None

    return _run_with_retry(_op)


@contextmanager
def db_transaction() -> Iterator[Connection]:
    """Context manager yielding a transactional SQLAlchemy Connection (auto-commits or rolls back)."""
    engine = get_engine()
    try:
        with engine.begin() as conn:
            yield conn
    except (OperationalError, DBAPIError) as exc:
        if _is_transient_connection_error(exc):
            get_engine(force_recreate=True)
        raise


def check_database_health() -> dict[str, Any]:
    """Verify live database connectivity and list key public tables."""
    try:
        row = fetch_one("SELECT 1 AS ok, current_database() AS db_name, version() AS pg_version")
        tables = fetch_all(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' ORDER BY table_name"
        )
        return {
            "connected": True,
            "database": row.get("db_name") if row else None,
            "version": (row.get("pg_version") or "").split(",")[0] if row else None,
            "tables": [t["table_name"] for t in tables],
            "table_count": len(tables),
        }
    except Exception as exc:
        return {
            "connected": False,
            "error": str(exc),
        }
