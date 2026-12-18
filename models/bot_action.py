"""
Bot Action Bridge model — MongoDB queue for user-initiated Main Bot actions
that require a live Telethon user client, plus Saved Messages ads preview cache.

All records are strictly scoped by user_id and restricted to allowlisted action types.
"""

import uuid
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any

from core.database import get_database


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

PREMIUM_ACTION_TYPES = frozenset({
    "health_check",
    "check_send",
})


async def enqueue_bot_action(
    user_id: int,
    action_type: str,
    phone: Optional[str] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Create a pending bot action strictly scoped to user_id."""
    if action_type not in ALLOWED_ACTION_TYPES:
        raise ValueError(f"Unsupported action type: {action_type}")

    db = get_database()
    now = datetime.utcnow()
    action_id = uuid.uuid4().hex[:10]

    doc = {
        "action_id": action_id,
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
    await db.bot_actions.insert_one(doc)
    return doc


async def get_user_action(user_id: int, action_id: str) -> Optional[Dict[str, Any]]:
    """Fetch a single action strictly owned by user_id."""
    db = get_database()
    return await db.bot_actions.find_one({"user_id": user_id, "action_id": action_id})


async def get_recent_user_actions(user_id: int, limit: int = 6) -> List[Dict[str, Any]]:
    """Return recent bot actions for a user."""
    db = get_database()
    cursor = db.bot_actions.find({"user_id": user_id}).sort("created_at", -1).limit(limit)
    return await cursor.to_list(length=limit)


async def get_pending_actions_count() -> int:
    """Count pending/processing actions across the system (admin monitoring)."""
    db = get_database()
    return await db.bot_actions.count_documents({"status": {"$in": ["pending", "processing"]}})


async def claim_pending_action(user_id: int, phone: str) -> Optional[Dict[str, Any]]:
    """
    Atomically claim one pending action matching (user_id, phone) or phone=None.
    Returns None if no action is waiting.
    """
    db = get_database()
    now = datetime.utcnow()
    stale_cutoff = now - timedelta(minutes=30)
    query = {
        "user_id": user_id,
        "status": "pending",
        "created_at": {"$gte": stale_cutoff},
        "$or": [{"phone": phone}, {"phone": None}, {"phone": ""}],
    }
    return await db.bot_actions.find_one_and_update(
        query,
        {"$set": {"status": "processing", "claimed_by": phone, "updated_at": now}},
        sort=[("created_at", 1)],
        return_document=True,
    )


async def complete_bot_action(action_id: str, result: str, status: str = "completed", error: Optional[str] = None):
    """Mark an action as completed or failed."""
    db = get_database()
    now = datetime.utcnow()
    await db.bot_actions.update_one(
        {"action_id": action_id},
        {"$set": {
            "status": status,
            "result": result,
            "error": error,
            "updated_at": now,
            "completed_at": now,
        }},
    )


# ── SAVED ADS PREVIEW CACHE ─────────────────────────────────────────────────

async def save_ads_preview_cache(user_id: int, phone: str, ads: List[Dict[str, Any]]):
    """Store sanitized preview metadata for a user's Saved Messages ads."""
    db = get_database()
    now = datetime.utcnow()
    await db.saved_ads_cache.update_one(
        {"user_id": user_id, "phone": phone},
        {"$set": {
            "user_id": user_id,
            "phone": phone,
            "ads": ads[:50],
            "count": len(ads),
            "synced_at": now,
        }},
        upsert=True,
    )


async def get_ads_preview_cache(user_id: int, phone: Optional[str] = None) -> List[Dict[str, Any]]:
    """Fetch cached Saved Messages ad previews for a user."""
    db = get_database()
    query: Dict[str, Any] = {"user_id": user_id}
    if phone:
        query["phone"] = phone
    cursor = db.saved_ads_cache.find(query).sort("synced_at", -1)
    return await cursor.to_list(length=20)
