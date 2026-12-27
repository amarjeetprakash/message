"""Users repository — profile capture, referral codes, and admin user queries."""

from __future__ import annotations

import secrets
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from spinify.core.database import get_database


def _generate_referral_code(user_id: int) -> str:
    return f"SP{abs(user_id) % 10000:04d}{secrets.token_hex(2).upper()}"


async def ensure_user(
    user_id: int,
    username: Optional[str] = None,
    first_name: Optional[str] = None,
    last_name: Optional[str] = None,
    referred_by: Optional[int] = None,
) -> Tuple[Dict[str, Any], bool]:
    """
    Create or update a user record.
    Returns (user_doc, is_new_user).
    """
    db = get_database()
    now = datetime.utcnow()
    existing = await db.users.find_one({"user_id": user_id})

    if existing:
        updates: Dict[str, Any] = {"last_active": now}
        if username is not None:
            updates["username"] = username
        if first_name is not None:
            updates["first_name"] = first_name
        if last_name is not None:
            updates["last_name"] = last_name
        if not existing.get("referral_code"):
            updates["referral_code"] = _generate_referral_code(user_id)
        await db.users.update_one({"user_id": user_id}, {"$set": updates})
        existing.update(updates)
        return existing, False

    doc: Dict[str, Any] = {
        "user_id": user_id,
        "username": username,
        "first_name": first_name,
        "last_name": last_name,
        "referral_code": _generate_referral_code(user_id),
        "referred_by": referred_by if referred_by and referred_by != user_id else None,
        "referral_count": 0,
        "referral_bonus_days": 0,
        "referral_rewarded": False,
        "created_at": now,
        "last_active": now,
    }
    await db.users.update_one({"user_id": user_id}, {"$setOnInsert": doc}, upsert=True)
    created = await db.users.find_one({"user_id": user_id})
    return (created or doc), True


async def get_user(user_id: int) -> Optional[Dict[str, Any]]:
    return await get_database().users.find_one({"user_id": user_id})


async def get_user_by_referral_code(code: str) -> Optional[Dict[str, Any]]:
    clean = (code or "").strip().upper()
    if not clean:
        return None
    return await get_database().users.find_one({"referral_code": clean})


async def record_referral_reward(referrer_id: int, referee_id: int, bonus_days: int) -> None:
    db = get_database()
    await db.users.update_one(
        {"user_id": referrer_id},
        {"$inc": {"referral_count": 1, "referral_bonus_days": bonus_days}},
    )
    await db.users.update_one(
        {"user_id": referee_id},
        {"$set": {"referral_rewarded": True}},
    )


async def get_referral_stats(user_id: int) -> Dict[str, Any]:
    db = get_database()
    user, _ = await ensure_user(user_id)
    total_invited = await db.users.count_documents({"referred_by": user_id})
    rewarded = await db.users.count_documents({"referred_by": user_id, "referral_rewarded": True})
    return {
        "referral_code": user.get("referral_code", ""),
        "invited": total_invited,
        "rewarded": rewarded,
        "bonus_days": int(user.get("referral_bonus_days", 0)),
    }


async def count_users() -> int:
    return await get_database().users.count_documents({})


async def query_users(
    filter_type: str = "all",
    search_query: str = "",
    skip: int = 0,
    limit: int = 8,
) -> Tuple[int, List[Dict[str, Any]]]:
    db = get_database()
    now = datetime.utcnow()
    pipeline: List[Dict[str, Any]] = []

    if search_query:
        s = search_query.strip().lstrip("@")
        if s.isdigit():
            pipeline.append({"$match": {"user_id": int(s)}})
        else:
            rx = {"$regex": s, "$options": "i"}
            pipeline.append({"$match": {"$or": [
                {"username": rx},
                {"first_name": rx},
                {"last_name": rx},
            ]}})

    pipeline.extend([
        {
            "$lookup": {
                "from": "plans",
                "localField": "user_id",
                "foreignField": "user_id",
                "as": "plan_info",
            }
        },
        {"$unwind": {"path": "$plan_info", "preserveNullAndEmptyArrays": True}},
        {
            "$lookup": {
                "from": "sessions",
                "let": {"uid": "$user_id"},
                "pipeline": [
                    {"$match": {"$expr": {"$and": [
                        {"$eq": ["$user_id", "$$uid"]},
                        {"$eq": ["$connected", True]},
                    ]}}},
                    {"$count": "count"},
                ],
                "as": "sess_stats",
            }
        },
        {
            "$addFields": {
                "connected_count": {"$ifNull": [{"$arrayElemAt": ["$sess_stats.count", 0]}, 0]},
            }
        },
    ])

    if filter_type == "connected":
        pipeline.append({"$match": {"connected_count": {"$gt": 0}}})
    elif filter_type == "premium":
        pipeline.append({"$match": {"plan_info.status": "active", "plan_info.expires_at": {"$gt": now}}})
    elif filter_type == "free":
        pipeline.append({"$match": {"$or": [
            {"plan_info": None},
            {"plan_info.status": {"$ne": "active"}},
            {"plan_info.expires_at": {"$lte": now}},
        ]}})

    count_res = await db.users.aggregate(pipeline + [{"$count": "total"}]).to_list(1)
    total = int(count_res[0]["total"]) if count_res else 0

    pipeline.extend([
        {"$sort": {"last_active": -1, "created_at": -1}},
        {"$skip": skip},
        {"$limit": limit},
    ])
    rows = await db.users.aggregate(pipeline).to_list(limit)
    return total, rows


async def get_broadcast_user_ids(filter_type: str = "all") -> List[int]:
    db = get_database()
    now = datetime.utcnow()
    if filter_type == "connected":
        ids = await db.sessions.distinct("user_id", {"connected": True})
        return [int(i) for i in ids if i is not None]
    if filter_type == "paid":
        cursor = db.plans.find({"status": "active", "expires_at": {"$gt": now}}, {"user_id": 1})
        return [int(d["user_id"]) async for d in cursor]
    cursor = db.users.find({}, {"user_id": 1})
    return [int(d["user_id"]) async for d in cursor]
