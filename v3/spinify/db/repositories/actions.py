"""Bot Action Bridge & Saved Messages cache repository."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from spinify.core.database import get_database

ALLOWED_ACTION_TYPES = frozenset({
    "addgroup",
    "import_groups",
    "list_folders",
    "addfolder",
    "show_ads",
    "set_ad",
    "remove_ad",
    "clear_ads",
    "clean_groups",
    "health_check",
    "check_send",
    "restart",
    "setpfp",
    "clear_all",
})

PREMIUM_ACTION_TYPES = frozenset({"health_check", "check_send"})


async def enqueue(
    user_id: int,
    action_type: str,
    phone: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if action_type not in ALLOWED_ACTION_TYPES:
        raise ValueError(f"Unsupported action type: {action_type}")
    now = datetime.utcnow()
    doc = {
        "action_id": uuid.uuid4().hex[:10],
        "user_id": user_id,
        "phone": phone,
        "action_type": action_type,
        "payload": payload or {},
        "status": "pending",
        "result": None,
        "error": None,
        "created_at": now,
        "updated_at": now,
        "completed_at": None,
    }
    await get_database().bot_actions.insert_one(doc)
    return doc


async def claim_next(user_id: int, phone: str) -> Optional[Dict[str, Any]]:
    now = datetime.utcnow()
    cutoff = now - timedelta(minutes=30)
    return await get_database().bot_actions.find_one_and_update(
        {
            "user_id": user_id,
            "status": "pending",
            "created_at": {"$gte": cutoff},
            "$or": [{"phone": phone}, {"phone": None}, {"phone": ""}],
        },
        {"$set": {"status": "processing", "claimed_by": phone, "updated_at": now}},
        sort=[("created_at", 1)],
        return_document=True,
    )


async def complete(
    action_id: str,
    result: str,
    status: str = "completed",
    error: Optional[str] = None,
) -> None:
    now = datetime.utcnow()
    await get_database().bot_actions.update_one(
        {"action_id": action_id},
        {"$set": {
            "status": status,
            "result": str(result)[:2000],
            "error": str(error)[:240] if error else None,
            "updated_at": now,
            "completed_at": now,
        }},
    )


async def get_recent(user_id: int, limit: int = 8) -> List[Dict[str, Any]]:
    return await get_database().bot_actions.find(
        {"user_id": user_id}
    ).sort("created_at", -1).limit(limit).to_list(limit)


async def count_pending() -> int:
    return await get_database().bot_actions.count_documents(
        {"status": {"$in": ["pending", "processing"]}}
    )


async def save_ads_cache(user_id: int, phone: str, ads: List[Dict[str, Any]]) -> None:
    await get_database().saved_ads_cache.update_one(
        {"user_id": user_id, "phone": phone},
        {"$set": {"user_id": user_id, "phone": phone, "ads": ads[:50], "synced_at": datetime.utcnow()}},
        upsert=True,
    )


async def get_ads_cache(user_id: int, phone: Optional[str] = None) -> Optional[Dict[str, Any]]:
    query: Dict[str, Any] = {"user_id": user_id}
    if phone:
        query["phone"] = phone
    return await get_database().saved_ads_cache.find_one(query, sort=[("synced_at", -1)])
