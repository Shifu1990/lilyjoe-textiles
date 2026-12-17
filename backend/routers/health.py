"""System health check router (used by monitoring and GitHub Actions Supabase keep-alive)."""

from __future__ import annotations

import platform
import time

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from shared.config import APP_NAME, APP_VERSION
from shared.db import fetch_one
from shared.helpers import now_nairobi, serialize_value

router = APIRouter(tags=["Health"])


def _run_health_check() -> JSONResponse:
    started = time.perf_counter()
    payload = {
        "status": "healthy",
        "timestamp": now_nairobi().isoformat(),
        "app": APP_NAME,
        "version": APP_VERSION,
        "python_version": platform.python_version(),
        "driver": "pgsql",
        "database": {
            "connected": False,
            "latency_ms": None,
            "server_time": None,
        },
    }
    try:
        row = fetch_one("SELECT 1 AS alive, CURRENT_TIMESTAMP AS now")
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        payload["database"]["connected"] = bool(row and row.get("alive"))
        payload["database"]["server_time"] = serialize_value(row.get("now")) if row else None
        payload["database"]["latency_ms"] = latency_ms
        return JSONResponse(status_code=200, content=payload)
    except Exception as exc:
        payload["status"] = "degraded"
        payload["database"]["connected"] = False
        payload["database"]["error"] = str(exc)
        return JSONResponse(status_code=503, content=payload)


@router.get("/api/health")
@router.get("/api/health.php")
def health_check():
    return _run_health_check()
