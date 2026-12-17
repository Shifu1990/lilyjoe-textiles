"""Company settings CRUD router (PostgreSQL native JSONB support)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text

from backend.deps import get_current_user
from shared.db import db_transaction, fetch_all, fetch_one
from shared.helpers import log_activity, now_nairobi

router = APIRouter(tags=["Settings"])


def _load_settings_dict() -> dict[str, Any]:
    rows = fetch_all("SELECT setting_key, setting_value FROM company_settings")
    result: dict[str, Any] = {r["setting_key"]: r["setting_value"] for r in rows}

    if "company_mobile" in result and "company_phone" not in result:
        result["company_phone"] = result["company_mobile"]
    if "company_phone" in result and "company_mobile" not in result:
        result["company_mobile"] = result["company_phone"]
    if "company_phone" in result and "phone" not in result:
        result["phone"] = result["company_phone"]
    if "company_email" in result and "email" not in result:
        result["email"] = result["company_email"]
    if "company_address" in result and "address" not in result:
        result["address"] = result["company_address"]
    if "receipt_footer" in result and "branding" not in result:
        result["branding"] = result["receipt_footer"]
    if "branding" in result and "receipt_footer" not in result:
        result["receipt_footer"] = result["branding"]
    if "twitter" in result and "x_url" not in result:
        result["x_url"] = result["twitter"]

    if isinstance(result.get("preferences"), str):
        try:
            decoded = json.loads(result["preferences"])
            if isinstance(decoded, dict):
                result["preferences_data"] = decoded
        except Exception:
            pass

    return result


@router.get("/api/settings")
@router.get("/api/settings/index.php")
def get_settings(_user: dict[str, Any] = Depends(get_current_user)):
    result = _load_settings_dict()
    try:
        pos_users = fetch_one(
            "SELECT COUNT(*) AS count FROM users WHERE status = 'active' AND deleted_at IS NULL AND modules @> '[\"pos\"]'::jsonb"
        )
        result["pos_user_count"] = int(pos_users["count"]) if pos_users else 1
    except Exception:
        result["pos_user_count"] = 1

    return {"success": True, "data": result, "settings": result}


@router.post("/api/settings")
@router.post("/api/settings/index.php")
def save_settings(
    payload: dict[str, Any] = Body(...),
    current_user: dict[str, Any] = Depends(get_current_user),
):
    if not payload:
        return JSONResponse(status_code=400, content={"success": False, "message": "Invalid JSON data"})

    company_phone = payload.get("phone") or payload.get("company_phone") or payload.get("company_mobile")
    branding = payload.get("branding") or payload.get("receipt_footer")
    x_url = payload.get("x_url") or payload.get("twitter")

    pos_wh_raw = payload.get("pos_work_hours_enabled")
    pos_wh = None
    if pos_wh_raw is not None:
        pos_wh = "true" if str(pos_wh_raw).lower() in ("true", "1") else "false"

    tax_raw = payload["taxEnabled"] if "taxEnabled" in payload else payload.get("tax_enabled")
    tax_en = None
    if tax_raw is not None:
        tax_en = "true" if (tax_raw is True or str(tax_raw).lower() in ("true", "1")) else "false"

    prefs_json = None
    if "preferences" in payload and payload["preferences"] is not None:
        prefs_json = (
            json.dumps(payload["preferences"])
            if isinstance(payload["preferences"], (dict, list))
            else str(payload["preferences"])
        )

    raw_logo = payload.get("logo_url") or payload.get("logoUrl")
    if isinstance(raw_logo, str) and (raw_logo.startswith("data:") or len(raw_logo) > 500):
        raw_logo = None
    raw_company_logo = payload.get("company_logo") or payload.get("companyLogo") or raw_logo
    if isinstance(raw_company_logo, str) and (raw_company_logo.startswith("data:") or len(raw_company_logo) > 500):
        raw_company_logo = None

    settings_map = {
        "company_name": payload.get("companyName") or payload.get("company_name"),
        "company_phone": company_phone,
        "company_mobile": company_phone,
        "phone_code": payload.get("phoneCode") or payload.get("phone_code"),
        "company_email": payload.get("email") or payload.get("company_email"),
        "company_address": payload.get("address") or payload.get("company_address"),
        "currency": payload.get("currency"),
        "support_email": payload.get("supportEmail") or payload.get("support_email"),
        "timezone": payload.get("timezone"),
        "daily_target": payload.get("dailyTarget") if "dailyTarget" in payload else payload.get("daily_target"),
        "sync_interval": payload.get("syncInterval") if "syncInterval" in payload else payload.get("sync_interval"),
        "tax_enabled": tax_en,
        "tax_rate": payload.get("taxRate") if "taxRate" in payload else payload.get("tax_rate"),
        "receipt_header": payload.get("receiptHeader") or payload.get("receipt_header"),
        "receipt_footer": branding,
        "branding": branding,
        "facebook": payload.get("facebook"),
        "twitter": x_url,
        "x_url": x_url,
        "linkedin": payload.get("linkedin"),
        "instagram": payload.get("instagram"),
        "mpesa_mode": payload.get("mpesa_mode") or payload.get("mpesaMode"),
        "daraja_shortcode": payload.get("daraja_shortcode") or payload.get("darajaShortcode"),
        "daraja_passkey": payload.get("daraja_passkey") or payload.get("darajaPasskey"),
        "daraja_consumer_key": payload.get("daraja_consumer_key") or payload.get("darajaConsumerKey"),
        "daraja_consumer_secret": payload.get("daraja_consumer_secret") or payload.get("darajaConsumerSecret"),
        "pos_work_hours_enabled": pos_wh,
        "pos_work_hours_days": payload.get("pos_work_hours_days"),
        "pos_work_hours_start": payload.get("pos_work_hours_start"),
        "pos_work_hours_end": payload.get("pos_work_hours_end"),
        "pos_work_hours_message": payload.get("pos_work_hours_message"),
        "preferences": prefs_json,
        "notification_frequency": payload.get("notification_frequency") or payload.get("notificationFrequency"),
        "receipt_delivery_mode": payload.get("receipt_delivery_mode") or payload.get("receiptDeliveryMode"),
        "logo_url": raw_logo,
        "company_logo": raw_company_logo,
    }

    now = now_nairobi()
    with db_transaction() as conn:
        for key, val in settings_map.items():
            if val is None:
                continue
            existing = conn.execute(
                text("SELECT id FROM company_settings WHERE setting_key = :k"),
                {"k": key},
            ).first()
            if existing:
                conn.execute(
                    text("UPDATE company_settings SET setting_value = :v, updated_at = :ts WHERE setting_key = :k"),
                    {"v": str(val), "ts": now, "k": key},
                )
            else:
                conn.execute(
                    text(
                        """
                        INSERT INTO company_settings (setting_key, setting_value, setting_type, created_at, updated_at)
                        VALUES (:k, :v, 'string', :ts, :ts)
                        """
                    ),
                    {"k": key, "v": str(val), "ts": now},
                )

    saved = _load_settings_dict()
    log_activity(current_user["id"], "settings_updated", "Updated company settings and preferences")
    return {"success": True, "message": "Settings saved successfully", "settings": saved, "data": saved}
