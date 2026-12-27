"""Groups repository — targets, folders, failure classification, cleanup, and exports."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from spinify.core.database import get_database
from spinify.services.error_mapper import is_group_level_failure


async def add_group(
    user_id: int,
    chat_id: int,
    chat_title: str,
    account_phone: Optional[str] = None,
    username: Optional[str] = None,
    folder: str = "General",
    member_count: int = 0,
    topic_id: Optional[int] = None,
    max_groups: Optional[int] = None,
) -> Tuple[bool, Optional[Dict[str, Any]], str]:
    """
    Add or update a target group.
    Returns (added_or_updated, doc, message).
    """
    db = get_database()
    if max_groups is not None:
        cap = int(max_groups)
    else:
        from spinify.db.repositories import config as config_repo

        cap, _ = await config_repo.get_effective_group_limits()

    query: Dict[str, Any] = {"user_id": user_id, "chat_id": int(chat_id)}
    if account_phone:
        query["account_phone"] = account_phone

    existing = await db.groups.find_one(query)
    if not existing:
        count = await count_groups(user_id, phone=account_phone)
        if count >= cap:
            return False, None, f"Group limit reached ({count}/{cap})."

    now = datetime.utcnow()
    update_set: Dict[str, Any] = {
        "chat_title": (chat_title or str(chat_id))[:120],
        "account_phone": account_phone,
        "enabled": True,
        "folder": (folder or "General")[:40],
        "member_count": int(member_count or 0),
        "topic_id": topic_id,
        "updated_at": now,
        "pause_reason": None,
        "paused_at": None,
    }
    if username:
        update_set["username"] = username.lstrip("@")

    target_filter = {"_id": existing["_id"]} if existing else query
    doc = await db.groups.find_one_and_update(
        target_filter,
        {
            "$set": update_set,
            "$setOnInsert": {"user_id": user_id, "chat_id": int(chat_id), "added_at": now},
        },
        upsert=True,
        return_document=True,
    )
    return True, doc, "Updated" if existing else "Added"


async def get_group(user_id: int, chat_id: int, phone: Optional[str] = None) -> Optional[Dict[str, Any]]:
    query: Dict[str, Any] = {"user_id": user_id, "chat_id": int(chat_id)}
    if phone:
        query["account_phone"] = phone
    return await get_database().groups.find_one(query)


async def get_user_groups(
    user_id: int,
    phone: Optional[str] = None,
    status_filter: str = "all",
    folder: Optional[str] = None,
    search: Optional[str] = None,
    enabled_only: bool = False,
) -> List[Dict[str, Any]]:
    query: Dict[str, Any] = {"user_id": user_id}
    if phone:
        query["account_phone"] = phone
    if folder and folder != "all":
        query["folder"] = folder
    if enabled_only or status_filter == "active":
        query["enabled"] = True
    elif status_filter == "paused":
        query["enabled"] = False
    elif status_filter == "fail":
        query["fail_reason"] = {"$exists": True, "$ne": None}
    if search:
        rx = {"$regex": search.strip(), "$options": "i"}
        query["$or"] = [{"chat_title": rx}, {"username": rx}]
    return await get_database().groups.find(query).sort("chat_title", 1).to_list(length=None)


async def count_groups(user_id: int, phone: Optional[str] = None, enabled_only: bool = False) -> int:
    query: Dict[str, Any] = {"user_id": user_id}
    if phone:
        query["account_phone"] = phone
    if enabled_only:
        query["enabled"] = True
    return await get_database().groups.count_documents(query)


async def toggle_group(
    user_id: int,
    chat_id: int,
    enabled: bool,
    reason: Optional[str] = None,
    phone: Optional[str] = None,
) -> bool:
    query: Dict[str, Any] = {"user_id": user_id, "chat_id": int(chat_id)}
    if phone:
        query["account_phone"] = phone
    update: Dict[str, Any] = {"enabled": enabled, "updated_at": datetime.utcnow()}
    if enabled:
        update["pause_reason"] = None
        update["paused_at"] = None
    else:
        update["pause_reason"] = reason or "Paused manually"
        update["paused_at"] = datetime.utcnow()
    res = await get_database().groups.update_one(query, {"$set": update})
    return res.modified_count > 0


async def set_all_groups_enabled(user_id: int, enabled: bool, phone: Optional[str] = None) -> int:
    query: Dict[str, Any] = {"user_id": user_id}
    if phone:
        query["account_phone"] = phone
    update: Dict[str, Any] = {"enabled": enabled, "updated_at": datetime.utcnow()}
    if enabled:
        update["pause_reason"] = None
        update["paused_at"] = None
    res = await get_database().groups.update_many(query, {"$set": update})
    return res.modified_count


async def remove_group(user_id: int, chat_id: int, phone: Optional[str] = None) -> int:
    query: Dict[str, Any] = {"user_id": user_id, "chat_id": int(chat_id)}
    if phone:
        query["account_phone"] = phone
    res = await get_database().groups.delete_many(query)
    return res.deleted_count


async def clear_all_groups(user_id: int, phone: Optional[str] = None) -> int:
    query: Dict[str, Any] = {"user_id": user_id}
    if phone:
        query["account_phone"] = phone
    res = await get_database().groups.delete_many(query)
    return res.deleted_count


AUTO_REMOVE_FAIL_THRESHOLD = 1  # Remove muted/banned/dead groups immediately so they never repeat


async def mark_group_failing(
    user_id: int,
    chat_id: int,
    reason: str,
    phone: Optional[str] = None,
    auto_remove_after: int = AUTO_REMOVE_FAIL_THRESHOLD,
) -> str:
    """
    Mark a group as failing, preserving account-level failures so groups are
    NOT deleted during temporary account restrictions (PeerFlood / FloodWait).

    Group-level permanent failures increment `fail_count` and are automatically
    removed once `fail_count >= auto_remove_after` so logs stay clean.
    Returns 'removed', 'group', or 'account'.
    """
    db = get_database()
    now = datetime.utcnow()
    base_q: Dict[str, Any] = {"user_id": user_id, "chat_id": int(chat_id)}
    if phone:
        base_q["account_phone"] = phone

    if is_group_level_failure(reason):
        existing = await db.groups.find_one(base_q)
        next_count = int((existing or {}).get("fail_count", 0)) + 1

        if existing and next_count >= auto_remove_after:
            await db.groups.delete_one(base_q)
            return "removed"

        update_fields: Dict[str, Any] = {
            "fail_reason": reason[:200],
            "fail_type": "group",
            "fail_count": next_count,
            "enabled": False,
            "pause_reason": reason[:200],
            "updated_at": now,
        }
        if not (existing or {}).get("first_fail_at"):
            update_fields["first_fail_at"] = now
        await db.groups.update_one(base_q, {"$set": update_fields})
        return "group"

    await db.groups.update_one(
        base_q,
        {"$set": {
            "enabled": False,
            "pause_reason": f"Account issue: {reason[:160]}",
            "fail_reason": reason[:200],
            "fail_type": "account",
        }},
    )
    return "account"


async def clear_group_fail(user_id: int, chat_id: int, phone: Optional[str] = None) -> None:
    query: Dict[str, Any] = {"user_id": user_id, "chat_id": int(chat_id)}
    if phone:
        query["account_phone"] = phone
    await get_database().groups.update_one(
        query,
        {
            "$unset": {"first_fail_at": "", "fail_reason": "", "fail_type": "", "fail_count": ""},
            "$set": {"enabled": True, "pause_reason": None},
        },
    )


async def remove_repeatedly_failing_groups(
    user_id: Optional[int] = None,
    min_fails: int = AUTO_REMOVE_FAIL_THRESHOLD,
) -> int:
    """Purge all groups whose group-level failure counter hit `min_fails`."""
    query: Dict[str, Any] = {
        "fail_type": "group",
        "fail_count": {"$gte": int(min_fails)},
    }
    if user_id is not None:
        query["user_id"] = user_id
    res = await get_database().groups.delete_many(query)
    return res.deleted_count


async def resume_account_paused_groups(user_id: int, phone: Optional[str] = None) -> int:
    query: Dict[str, Any] = {"user_id": user_id, "fail_type": "account", "enabled": False}
    if phone:
        query["account_phone"] = phone
    res = await get_database().groups.update_many(
        query,
        {
            "$set": {"enabled": True, "pause_reason": None},
            "$unset": {"fail_reason": "", "fail_type": ""},
        },
    )
    return res.modified_count


async def remove_stale_failing_groups(user_id: int, hours: int = 24) -> int:
    cutoff = datetime.utcnow() - timedelta(hours=hours)
    res = await get_database().groups.delete_many({
        "user_id": user_id,
        "first_fail_at": {"$lte": cutoff},
        "$or": [
            {"fail_type": "group"},
            {"fail_type": {"$exists": False}},
        ],
    })
    return res.deleted_count


async def count_total_and_failing_groups() -> Tuple[int, int]:
    db = get_database()
    total = await db.groups.count_documents({})
    failing = await db.groups.count_documents({"first_fail_at": {"$exists": True}})
    return total, failing
