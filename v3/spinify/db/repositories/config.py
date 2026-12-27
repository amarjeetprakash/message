"""User config and global settings repositories with caching."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict

from spinify.core.cache import get_cache
from spinify.core.config import get_settings
from spinify.core.database import get_database


def default_user_config(user_id: int) -> Dict[str, Any]:
    s = get_settings()
    return {
        "user_id": user_id,
        "interval_min": s.default_interval_minutes,
        "group_gap_sec": s.group_gap_seconds,
        "message_gap_sec": s.message_gap_seconds,
        "last_saved_id": 0,
        "shuffle_mode": False,
        "copy_mode": False,
        "send_mode": "sequential",  # sequential | round_robin | random | batch | smart
        "auto_reply_enabled": False,
        "auto_reply_text": s.default_ad_message,
        "notifications_enabled": True,
        "mask_phone": True,
        "timezone": s.timezone,
        "warmup_mode": False,
        "daily_send_cap": s.daily_send_cap_default,
        "selected_phone": None,
        "updated_at": datetime.utcnow(),
    }


async def get_user_config(user_id: int) -> Dict[str, Any]:
    cache = get_cache()
    cached = await cache.get(f"cfg:{user_id}")
    if cached:
        return cached

    db = get_database()
    cfg = await db.config.find_one({"user_id": user_id})
    if not cfg:
        cfg = default_user_config(user_id)
        await db.config.update_one({"user_id": user_id}, {"$setOnInsert": cfg}, upsert=True)
        cfg = await db.config.find_one({"user_id": user_id}) or cfg

    clean = {k: v for k, v in cfg.items() if k != "_id"}
    await cache.set(f"cfg:{user_id}", clean, ttl_seconds=60)
    return cfg


async def update_user_config(user_id: int, **kwargs: Any) -> Dict[str, Any]:
    kwargs["updated_at"] = datetime.utcnow()
    await get_database().config.update_one(
        {"user_id": user_id},
        {"$set": kwargs},
        upsert=True,
    )
    await get_cache().delete(f"cfg:{user_id}")
    return await get_user_config(user_id)


async def reset_user_config(user_id: int) -> Dict[str, Any]:
    defaults = default_user_config(user_id)
    defaults.pop("user_id", None)
    await get_database().config.update_one(
        {"user_id": user_id},
        {"$set": defaults},
        upsert=True,
    )
    await get_cache().delete(f"cfg:{user_id}")
    return await get_user_config(user_id)


# ── Global Settings ──────────────────────────────────────────────────────────

async def get_global_settings() -> Dict[str, Any]:
    cache = get_cache()
    cached = await cache.get("global:settings")
    if cached:
        return cached

    db = get_database()
    doc = await db.settings.find_one({"key": "global"})
    if not doc:
        s = get_settings()
        doc = {
            "key": "global",
            "night_mode_force": "auto",  # auto | on | off
            "maintenance_mode": False,
            "max_groups_premium": s.max_groups_per_user,
            "max_groups_free": s.free_max_groups,
            "brand_name": s.brand_name,
            "append_tag": "@SpinifyAd",
            "announcement": "",
            "updated_at": datetime.utcnow(),
        }
        await db.settings.update_one({"key": "global"}, {"$setOnInsert": doc}, upsert=True)
        doc = await db.settings.find_one({"key": "global"}) or doc

    clean = {k: v for k, v in doc.items() if k != "_id"}
    await cache.set("global:settings", clean, ttl_seconds=30)
    return doc


async def get_effective_group_limits() -> tuple[int, int]:
    """Return live (premium_limit, free_limit) controlled by the owner, falling back to env defaults."""
    s = get_settings()
    doc = await get_global_settings()
    prem = int(doc.get("max_groups_premium") or s.max_groups_per_user)
    free = int(doc.get("max_groups_free") or s.free_max_groups)
    return max(1, prem), max(1, free)


async def update_global_settings(**kwargs: Any) -> Dict[str, Any]:
    kwargs["updated_at"] = datetime.utcnow()
    await get_database().settings.update_one(
        {"key": "global"},
        {"$set": kwargs},
        upsert=True,
    )
    await get_cache().delete("global:settings")
    return await get_global_settings()
