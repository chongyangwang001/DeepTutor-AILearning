from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from .db import CommercialDatabase, get_commercial_db, new_id, utcnow


def _master_key_path(db: CommercialDatabase) -> Path:
    return db.path.with_suffix(db.path.suffix + ".master.key")


def get_or_create_master_key(db: CommercialDatabase | None = None) -> bytes:
    configured = os.getenv("DEEPTUTOR_COMMERCIAL_MASTER_KEY", "").strip()
    if configured:
        return configured.encode("ascii")
    database = db or get_commercial_db()
    path = _master_key_path(database)
    if path.exists():
        return path.read_bytes().strip()
    key = Fernet.generate_key()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(key)
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return key


def _fernet(db: CommercialDatabase) -> Fernet:
    return Fernet(get_or_create_master_key(db))


def _get(db: CommercialDatabase, key: str) -> str:
    row = db.one("SELECT value,encrypted FROM commercial_settings WHERE key=?", (key,))
    if not row:
        return ""
    value = str(row["value"] or "")
    if row["encrypted"]:
        try:
            return _fernet(db).decrypt(value.encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError):
            return ""
    return value


def _set(db: CommercialDatabase, key: str, value: str, encrypted: bool = False) -> None:
    stored = _fernet(db).encrypt(value.encode("utf-8")).decode("ascii") if encrypted and value else value
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO commercial_settings(key,value,encrypted,updated_at) VALUES (?,?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value,encrypted=excluded.encrypted,updated_at=excluded.updated_at",
            (key, stored, 1 if encrypted else 0, utcnow()),
        )


def get_new_api_credentials(db: CommercialDatabase | None = None) -> dict[str, Any]:
    database = db or get_commercial_db()
    env_base = os.getenv("NEW_API_BASE_URL", "").strip()
    env_key = os.getenv("NEW_API_SERVICE_KEY", "").strip()
    base_url = env_base or _get(database, "new_api_base_url")
    api_key = env_key or _get(database, "new_api_service_key")
    timeout_raw = os.getenv("NEW_API_TIMEOUT_SECONDS", "").strip() or _get(database, "new_api_timeout_seconds") or "180"
    try:
        timeout = max(5.0, min(float(timeout_raw), 1800.0))
    except ValueError:
        timeout = 180.0
    # Store and expose the API origin only. All callers append their own /v1 or /api path.
    normalized = base_url.rstrip("/")
    if normalized.endswith("/v1"):
        normalized = normalized[:-3].rstrip("/")
    return {"base_url": normalized, "api_key": api_key, "timeout": timeout, "source": "environment" if env_base or env_key else "admin"}


def get_usd_to_cny(db: CommercialDatabase | None = None) -> float:
    database = db or get_commercial_db()
    raw = _get(database, "new_api_usd_to_cny") or "7.2"
    try:
        return max(0.1, min(float(raw), 100.0))
    except ValueError:
        return 7.2


def public_new_api_settings(db: CommercialDatabase | None = None) -> dict[str, Any]:
    cfg = get_new_api_credentials(db)
    key = cfg["api_key"]
    masked = "" if not key else (key[:4] + "••••••••" + key[-4:] if len(key) > 10 else "••••••••")
    return {"base_url": cfg["base_url"], "timeout_seconds": cfg["timeout"], "usd_to_cny": get_usd_to_cny(db), "configured": bool(cfg["base_url"] and key), "api_key_masked": masked, "source": cfg["source"]}


def save_new_api_settings(base_url: str, api_key: str | None, timeout_seconds: float, usd_to_cny: float = 7.2, db: CommercialDatabase | None = None) -> None:
    database = db or get_commercial_db()
    _set(database, "new_api_base_url", base_url.strip().rstrip("/"))
    _set(database, "new_api_timeout_seconds", str(timeout_seconds))
    _set(database, "new_api_usd_to_cny", str(max(0.1, min(float(usd_to_cny), 100.0))))
    if api_key is not None and api_key.strip():
        _set(database, "new_api_service_key", api_key.strip(), encrypted=True)


def _json_get(db: CommercialDatabase, key: str, default: Any) -> Any:
    raw = _get(db, key)
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return default


def _json_set(db: CommercialDatabase, key: str, value: Any) -> None:
    _set(db, key, json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def get_model_policy(db: CommercialDatabase | None = None) -> dict[str, Any]:
    database = db or get_commercial_db()
    available = _json_get(database, "new_api_available_models", [])
    if not isinstance(available, list):
        available = []
    pricing = database.one("SELECT id FROM pricing_versions WHERE status='active' ORDER BY effective_at DESC LIMIT 1")
    pricing_models = database.query(
        "SELECT model,input_yuan_per_million,output_yuan_per_million,fixed_yuan "
        "FROM model_prices WHERE pricing_version_id=? ORDER BY model",
        (pricing["id"],),
    ) if pricing else []
    priced_ids = [
        str(item["model"]) for item in pricing_models
        if float(item.get("input_yuan_per_million") or 0) > 0
        or float(item.get("output_yuan_per_million") or 0) > 0
        or float(item.get("fixed_yuan") or 0) > 0
    ]
    pending_pricing_ids = [str(item["model"]) for item in pricing_models if str(item["model"]) not in priced_ids]
    if not isinstance(available, list):
        available = []
    # Keep configured pricing models visible even when a provider's /models
    # endpoint omits aliases that are still valid in the gateway.
    known_ids = {str(item.get("id")) for item in available if isinstance(item, dict)}
    for model in priced_ids:
        if model not in known_ids:
            available.append({"id": model, "name": model, "owned_by": "pricing"})
            known_ids.add(model)
    raw_enabled = _json_get(database, "new_api_enabled_models", priced_ids)
    if not isinstance(raw_enabled, list):
        raw_enabled = priced_ids
    eligible = set(priced_ids)
    enabled = [str(item) for item in raw_enabled if str(item) in eligible]
    if not enabled:
        enabled = list(priced_ids)
    assignments = _json_get(database, "new_api_feature_models", {})
    if not isinstance(assignments, dict):
        assignments = {}
    stored_default = _get(database, "new_api_default_model")
    default_model = stored_default if stored_default in enabled else (enabled[0] if enabled else "")
    features = database.query("SELECT code,name FROM feature_prices WHERE pricing_version_id=? ORDER BY name", (pricing["id"],)) if pricing else []
    normalized_assignments = {
        str(key): str(value) for key, value in assignments.items()
        if value and str(value) in enabled
    }
    for feature in features:
        normalized_assignments.setdefault(str(feature["code"]), default_model)
    return {
        "available_models": available,
        "priced_models": priced_ids,
        "pending_pricing_models": pending_pricing_ids,
        "enabled_models": enabled,
        "default_model": default_model,
        "feature_models": normalized_assignments,
        "features": features,
    }


def save_available_models(models: list[dict[str, Any]], db: CommercialDatabase | None = None) -> None:
    database = db or get_commercial_db()
    clean = []
    seen: set[str] = set()
    for item in models:
        if isinstance(item, str):
            model_id = item.strip()
            name = model_id
            owned_by = ""
        elif isinstance(item, dict):
            model_id = str(item.get("id") or item.get("model") or "").strip()
            name = str(item.get("name") or model_id)
            owned_by = str(item.get("owned_by") or "")
        else:
            continue
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        clean.append({"id": model_id, "name": name, "owned_by": owned_by})
    _json_set(database, "new_api_available_models", clean)



def merge_available_models_into_active_pricing(db: CommercialDatabase | None = None) -> int:
    """Ensure every synced New API model is visible in the active price editor.

    New rows start at zero cost and therefore remain *pending* until an
    operator fills prices and publishes a new pricing version.
    """
    database = db or get_commercial_db()
    available = _json_get(database, "new_api_available_models", [])
    if not isinstance(available, list) or not available:
        return 0
    pricing = database.one(
        "SELECT id FROM pricing_versions WHERE status='active' ORDER BY effective_at DESC LIMIT 1"
    )
    if not pricing:
        return 0
    added = 0
    with database.transaction() as conn:
        existing = {
            str(row["model"])
            for row in conn.execute(
                "SELECT model FROM model_prices WHERE pricing_version_id=?",
                (pricing["id"],),
            ).fetchall()
        }
        for item in available:
            model = str(item.get("id") or "").strip() if isinstance(item, dict) else str(item).strip()
            if not model or model in existing:
                continue
            conn.execute(
                "INSERT INTO model_prices VALUES (?,?,?,?,?,?,?)",
                (new_id("model"), pricing["id"], model, 0, 0, 0, 1),
            )
            existing.add(model)
            added += 1
    return added


def sync_upstream_prices_to_active_pricing(pricing_items: list[dict[str, Any]], usd_to_cny: float, group_ratio: float = 1.0, db: CommercialDatabase | None = None) -> dict[str, int]:
    """Sync New API upstream prices into the active editable price version.

    New API ratio billing uses USD/M input = model_ratio * 2 and
    USD/M output = model_ratio * completion_ratio * 2. Fixed-price models
    map model_price (USD/request) to fixed_yuan.
    """
    database = db or get_commercial_db()
    version = database.one("SELECT id FROM pricing_versions WHERE status='active' ORDER BY effective_at DESC LIMIT 1")
    if not version:
        return {"updated": 0, "skipped": len(pricing_items)}
    rate = max(0.1, min(float(usd_to_cny), 100.0))
    group = max(0.0, min(float(group_ratio), 100.0))
    updated = 0
    skipped = 0
    with database.transaction() as conn:
        for item in pricing_items:
            if not isinstance(item, dict):
                skipped += 1
                continue
            model = str(item.get("model_name") or item.get("model") or "").strip()
            if not model:
                skipped += 1
                continue
            quota_type = int(item.get("quota_type") or 0)
            model_price = float(item.get("model_price") or 0)
            model_ratio = float(item.get("model_ratio") or 0)
            completion_ratio = float(item.get("completion_ratio") or 1)
            if quota_type == 1 and model_price > 0:
                input_yuan = 0.0
                output_yuan = 0.0
                fixed_yuan = round(model_price * rate * group, 6)
            elif model_ratio > 0:
                input_yuan = round(model_ratio * 2.0 * rate * group, 6)
                output_yuan = round(model_ratio * completion_ratio * 2.0 * rate * group, 6)
                fixed_yuan = 0.0
            else:
                skipped += 1
                continue
            existing = conn.execute("SELECT id FROM model_prices WHERE pricing_version_id=? AND model=?", (version["id"], model)).fetchone()
            if existing:
                conn.execute("UPDATE model_prices SET input_yuan_per_million=?,output_yuan_per_million=?,fixed_yuan=? WHERE id=?", (input_yuan, output_yuan, fixed_yuan, existing["id"]))
            else:
                conn.execute("INSERT INTO model_prices VALUES (?,?,?,?,?,?,?)", (new_id("model"), version["id"], model, input_yuan, output_yuan, fixed_yuan, 1))
            updated += 1
    return {"updated": updated, "skipped": skipped}

def save_model_policy(enabled_models: list[str], default_model: str, feature_models: dict[str, str], db: CommercialDatabase | None = None) -> None:
    database = db or get_commercial_db()
    enabled = list(dict.fromkeys(str(item).strip() for item in enabled_models if str(item).strip()))
    default = str(default_model or "").strip()
    if default and default not in enabled:
        enabled.insert(0, default)
    assignments = {str(key): str(value) for key, value in feature_models.items() if value and str(value) in enabled}
    _json_set(database, "new_api_enabled_models", enabled)
    _set(database, "new_api_default_model", default)
    _json_set(database, "new_api_feature_models", assignments)



def native_new_api_base_url(base_url: str) -> str:
    base = str(base_url or "").rstrip("/")
    if not base:
        return ""
    if base.endswith("/v1"):
        return base
    return base + "/v1"

def native_model_id(model: str) -> str:
    return "commercial-" + hashlib.sha1(model.encode("utf-8")).hexdigest()[:16]


def sync_native_model_catalog(db: CommercialDatabase | None = None) -> None:
    """Mirror commercial model metadata into the native catalog without the Key."""
    database = db or get_commercial_db()
    config = get_new_api_credentials(database)
    policy = get_model_policy(database)
    if not config["base_url"]:
        return
    from deeptutor.services.config.model_catalog import ModelCatalogService
    from deeptutor.multi_user.paths import get_admin_path_service
    service = ModelCatalogService(path=get_admin_path_service().get_settings_file("model_catalog"))
    available = policy.get("available_models") or []
    def mutate(catalog: dict[str, Any]) -> None:
        llm = catalog.setdefault("services", {}).setdefault("llm", {"active_profile_id": None, "active_model_id": None, "profiles": []})
        profiles = llm.setdefault("profiles", [])
        profile = next((item for item in profiles if item.get("id") == "commercial-new-api"), None)
        if profile is None:
            profile = {"id": "commercial-new-api"}
            profiles.append(profile)
        profile.update({
            "name": "平台 New API（商业学生）",
            "binding": "openai",
            "base_url": native_new_api_base_url(config["base_url"]),
            "api_key": "",
            "api_version": "",
            "extra_headers": {},
            "models": [{"id": native_model_id(str(item.get("id"))), "name": str(item.get("name") or item.get("id")), "model": str(item.get("id"))} for item in available if item.get("id")],
        })
        llm["active_profile_id"] = "commercial-new-api"
        default_model = str(policy.get("default_model") or "")
        llm["active_model_id"] = native_model_id(default_model) if default_model else None
    service.update(mutate)
