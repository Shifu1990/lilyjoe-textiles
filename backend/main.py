"""Main FastAPI application for LilyJoe Textiles POS & ERP Backend."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.routers import (
    activity,
    auth,
    categories,
    customers,
    health,
    products,
    sales,
    settings,
    stock,
    transactions,
    units,
    users,
)
from shared.config import APP_NAME, APP_VERSION, IS_SERVERLESS, ROOT_DIR

app = FastAPI(
    title=f"{APP_NAME} API",
    version=APP_VERSION,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    expose_headers=["ETag", "Content-Length", "Content-Type"],
    max_age=86400,
)


@app.exception_handler(HTTPException)
async def http_exception_handler(_request: Request, exc: HTTPException):
    detail = exc.detail if isinstance(exc.detail, str) else "Request failed"
    return JSONResponse(status_code=exc.status_code, content={"success": False, "message": detail})


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(_request: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    field = ".".join(str(x) for x in first.get("loc", []) if x != "body")
    msg = first.get("msg", "Invalid request payload")
    return JSONResponse(
        status_code=400,
        content={"success": False, "message": f"{field}: {msg}" if field else msg},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(_request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={"success": False, "message": f"Internal server error: {exc}"},
    )


app.include_router(health.router)
app.include_router(auth.router)
app.include_router(products.router)
app.include_router(categories.router)
app.include_router(units.router)
app.include_router(customers.router)
app.include_router(sales.router)
app.include_router(stock.router)
app.include_router(transactions.router)
app.include_router(settings.router)
app.include_router(activity.router)
app.include_router(users.router)

# Local development convenience: serve the static POS PWA files on the same origin as /api/*
if not IS_SERVERLESS:
    _PUBLIC_DIR = ROOT_DIR / "public"
    if _PUBLIC_DIR.is_dir():
        app.mount("/public", StaticFiles(directory=str(_PUBLIC_DIR)), name="public")

    _STATIC_FILES = {
        "/": "login.html",
        "/login.html": "login.html",
        "/pos.html": "pos.html",
        "/offline.html": "offline.html",
        "/config.js": "config.js",
        "/offline-queue.js": "offline-queue.js",
        "/sw.js": "sw.js",
        "/manifest.json": "manifest.json",
    }

    for _route_path, _filename in _STATIC_FILES.items():
        _file_path = ROOT_DIR / _filename

        def _make_handler(fp=_file_path):
            def _serve():
                if not fp.is_file():
                    raise HTTPException(status_code=404, detail="File not found")
                return FileResponse(str(fp))

            return _serve

        app.add_api_route(_route_path, _make_handler(), methods=["GET"], include_in_schema=False)
