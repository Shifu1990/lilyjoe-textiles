"""Shared business, serialization, and auditing helpers for FastAPI and Streamlit."""

from __future__ import annotations

import base64
import io
import json
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from PIL import Image

from shared.config import APP_TIMEZONE
from shared.db import execute, fetch_one


def now_nairobi() -> datetime:
    """Return current local time in Africa/Nairobi as naive datetime (matches PG timestamp without tz)."""
    try:
        tz = ZoneInfo(APP_TIMEZONE)
        return datetime.now(tz).replace(tzinfo=None)
    except Exception:
        return datetime.now()


def parse_device_time(raw_time: str | None) -> datetime | None:
    """Safely parse a client/device timestamp string into naive datetime."""
    if not raw_time:
        return None
    cleaned = str(raw_time).strip().replace("T", " ")
    cleaned = re.sub(r"\.\d+.*$", "", cleaned)
    cleaned = re.sub(r"Z$", "", cleaned).strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    return None


def serialize_value(val: Any) -> Any:
    """Convert Decimal/datetime/date objects to JSON-safe Python primitives."""
    if isinstance(val, Decimal):
        return float(val)
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, dict):
        return {k: serialize_value(v) for k, v in val.items()}
    if isinstance(val, list):
        return [serialize_value(v) for v in val]
    return val


def serialize_row(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {k: serialize_value(v) for k, v in row.items()}


def parse_modules(raw_modules: Any) -> list[str]:
    """Normalize users.modules (JSONB list or JSON string) into a Python list."""
    default = ["erp", "pos", "inventory"]
    if isinstance(raw_modules, list):
        return raw_modules
    if isinstance(raw_modules, str) and raw_modules.strip():
        try:
            parsed = json.loads(raw_modules)
            if isinstance(parsed, list):
                return parsed
        except Exception:
            pass
    return default


def sanitize_user(user_row: dict[str, Any]) -> dict[str, Any]:
    """Strip password hash, normalize modules, and cap oversized base64 avatars."""
    user = serialize_row(dict(user_row)) or {}
    user.pop("password", None)
    user["modules"] = parse_modules(user.get("modules"))

    img = user.get("profile_image")
    if isinstance(img, str) and len(img) > 15000 and img.startswith("data:"):
        user["profile_image"] = "public/company-logo.png"

    return user


def prune_expired_sessions() -> None:
    """Delete expired session tokens."""
    try:
        execute("DELETE FROM sessions WHERE expires_at < :now", {"now": now_nairobi()})
    except Exception:
        pass


def get_setting(key: str, default: str | None = None) -> str | None:
    """Fetch a setting value from company_settings."""
    try:
        row = fetch_one(
            "SELECT setting_value FROM company_settings WHERE setting_key = :k",
            {"k": key},
        )
        if row and row.get("setting_value") not in (None, ""):
            return str(row["setting_value"])
    except Exception:
        pass
    return default


def log_activity(
    user_id: int | None,
    action: str,
    description: str = "",
    ip_address: str = "unknown",
    user_agent: str = "unknown",
    device_time: str | None = None,
) -> None:
    """Record a user activity row into user_activity without failing the main request."""
    try:
        uid = int(user_id) if user_id else 0
        if uid <= 0:
            admin = fetch_one("SELECT id FROM users ORDER BY id ASC LIMIT 1")
            if admin:
                uid = int(admin["id"])
        if uid <= 0:
            return

        ts = parse_device_time(device_time) or now_nairobi()
        execute(
            """
            INSERT INTO user_activity (user_id, action, description, ip_address, user_agent, created_at)
            VALUES (:uid, :action, :desc, :ip, :ua, :ts)
            """,
            {
                "uid": uid,
                "action": (action or "system_event").strip()[:100],
                "desc": (description or "").strip(),
                "ip": (ip_address or "unknown")[:45],
                "ua": (user_agent or "unknown")[:500],
                "ts": ts,
            },
        )
    except Exception:
        pass


def archive_deleted_item(
    entity_type: str,
    entity_id: int,
    label: str,
    data: Any,
    performer: dict[str, Any] | None = None,
    reason: str | None = None,
) -> None:
    """Archive a soft-deleted record snapshot into deleted_items."""
    perf = performer or {}
    payload = data if isinstance(data, str) else json.dumps(serialize_value(data))
    execute(
        """
        INSERT INTO deleted_items
            (entity_type, entity_id, entity_label, data, deleted_by_id, deleted_by_name, deleted_by_role, reason, deleted_at)
        VALUES
            (:etype, :eid, :label, :data, :uid, :uname, :urole, :reason, :ts)
        """,
        {
            "etype": entity_type,
            "eid": entity_id,
            "label": label,
            "data": payload,
            "uid": perf.get("id"),
            "uname": perf.get("name") or "Unknown",
            "urole": perf.get("role") or "Unknown",
            "reason": reason,
            "ts": now_nairobi(),
        },
    )


def get_performer(payload: dict[str, Any] | None, current_user: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build performer audit dictionary from request payload or authenticated user."""
    data = payload or {}
    cu = current_user or {}
    return {
        "id": data.get("performed_by_id") or data.get("user_id") or cu.get("id"),
        "name": data.get("performed_by_name")
        or data.get("user_name")
        or cu.get("full_name")
        or cu.get("username")
        or "Unknown",
        "role": data.get("performed_by_role") or data.get("user_role") or cu.get("role") or "Unknown",
    }


def compress_image_data_uri(raw_image: str | None, max_dim: int = 800, quality: int = 80) -> str | None:
    """Compress oversized base64 data URI images using Pillow to keep Postgres lean."""
    if not raw_image or not isinstance(raw_image, str):
        return raw_image
    raw_image = raw_image.strip()
    if not raw_image.startswith("data:image/"):
        return raw_image
    # Skip already small images (< 80 KB base64)
    if len(raw_image) < 80_000:
        return raw_image
    try:
        header, b64_part = raw_image.split(",", 1)
        raw_bytes = base64.b64decode(b64_part)
        img = Image.open(io.BytesIO(raw_bytes))
        if img.mode in ("RGBA", "P", "LA"):
            bg = Image.new("RGB", img.size, (255, 255, 255))
            if img.mode == "P":
                img = img.convert("RGBA")
            bg.paste(img, mask=img.split()[-1] if img.mode in ("RGBA", "LA") else None)
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")
        img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        img.save(out, format="JPEG", quality=quality, optimize=True)
        compressed = base64.b64encode(out.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{compressed}"
    except Exception:
        return raw_image

