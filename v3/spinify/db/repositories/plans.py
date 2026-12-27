"""Plans & redeem codes repository — subscription lifecycle with caching."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from spinify.core.cache import get_cache
from spinify.core.config import get_settings
from spinify.core.database import get_database
from spinify.core.security import is_owner

_PLAN_CACHE_TTL = 90


async def _invalidate(user_id: int) -> None:
    await get_cache().delete(f"plan:{user_id}")


async def get_plan(user_id: int) -> Dict[str, Any]:
    cache = get_cache()
    cached = await cache.get(f"plan:{user_id}")
    if cached:
        exp = cached.get("expires_at")
        if exp and isinstance(exp, datetime) and exp <= datetime.utcnow() and cached.get("status") != "expired":
            cached["status"] = "expired"
            await _invalidate(user_id)
        else:
            return cached

    db = get_database()
    plan = await db.plans.find_one({"user_id": user_id})

    if not plan:
        user = await db.users.find_one({"user_id": user_id})
        created_at = (user or {}).get("created_at") or datetime.utcnow()
        expires_at = created_at + timedelta(days=2)
        status = "active" if expires_at > datetime.utcnow() else "expired"
        plan = {
            "user_id": user_id,
            "plan_type": "free_trial",
            "status": status,
            "started_at": created_at,
            "expires_at": expires_at,
            "notified_expired": False,
            "expiration_warnings_sent": 0,
        }
        await db.plans.update_one({"user_id": user_id}, {"$setOnInsert": plan}, upsert=True)
        plan = await db.plans.find_one({"user_id": user_id}) or plan

    exp = plan.get("expires_at")
    if exp and isinstance(exp, datetime) and exp <= datetime.utcnow() and plan.get("status") != "expired":
        await db.plans.update_one({"user_id": user_id}, {"$set": {"status": "expired"}})
        plan["status"] = "expired"

    serializable = {k: v for k, v in plan.items() if k != "_id"}
    await cache.set(f"plan:{user_id}", serializable, ttl_seconds=_PLAN_CACHE_TTL)
    return plan


async def is_plan_active(user_id: int) -> bool:
    if is_owner(user_id):
        return True
    plan = await get_plan(user_id)
    exp = plan.get("expires_at")
    return bool(plan.get("status") == "active" and isinstance(exp, datetime) and exp > datetime.utcnow())


async def extend_plan(user_id: int, days: int, plan_type: str = "premium") -> Dict[str, Any]:
    db = get_database()
    now = datetime.utcnow()
    plan = await db.plans.find_one({"user_id": user_id})

    base = now
    if plan and isinstance(plan.get("expires_at"), datetime) and plan["expires_at"] > now:
        base = plan["expires_at"]

    new_expiry = base + timedelta(days=int(days))
    update = {
        "user_id": user_id,
        "plan_type": plan_type,
        "status": "active",
        "expires_at": new_expiry,
        "notified_expired": False,
        "expiration_warnings_sent": 0,
        "updated_at": now,
    }
    await db.plans.update_one(
        {"user_id": user_id},
        {"$set": update, "$setOnInsert": {"started_at": now}},
        upsert=True,
    )
    await _invalidate(user_id)
    return await get_plan(user_id)


async def reduce_plan(user_id: int, days: int) -> Optional[Dict[str, Any]]:
    db = get_database()
    plan = await db.plans.find_one({"user_id": user_id})
    if not plan or not isinstance(plan.get("expires_at"), datetime):
        return None
    now = datetime.utcnow()
    new_expiry = plan["expires_at"] - timedelta(days=int(days))
    status = "active" if new_expiry > now else "expired"
    await db.plans.update_one(
        {"user_id": user_id},
        {"$set": {"expires_at": new_expiry, "status": status, "updated_at": now}},
    )
    await _invalidate(user_id)
    return await get_plan(user_id)


async def get_subscription_stats() -> Dict[str, int]:
    db = get_database()
    now = datetime.utcnow()
    week_ago = now - timedelta(days=7)
    active = await db.plans.count_documents({"status": "active", "expires_at": {"$gt": now}})
    paid_active = await db.plans.count_documents({
        "status": "active",
        "expires_at": {"$gt": now},
        "plan_type": {"$nin": ["free_trial", "free"]},
    })
    expired_recent = await db.plans.count_documents({"status": "expired", "expires_at": {"$gte": week_ago}})
    expiring_24h = await db.plans.count_documents({
        "status": "active",
        "expires_at": {"$gt": now, "$lte": now + timedelta(hours=24)},
    })
    return {
        "active": active,
        "paid_active": paid_active,
        "expired_recent": expired_recent,
        "expiring_24h": expiring_24h,
    }


async def query_subscriptions(filter_type: str = "active", skip: int = 0, limit: int = 8) -> Tuple[int, List[Dict[str, Any]]]:
    db = get_database()
    now = datetime.utcnow()
    query: Dict[str, Any] = {}
    if filter_type == "active":
        query = {"status": "active", "expires_at": {"$gt": now}}
    elif filter_type == "expiring":
        query = {"status": "active", "expires_at": {"$gt": now, "$lte": now + timedelta(days=3)}}
    elif filter_type == "expired":
        query = {"$or": [{"status": "expired"}, {"expires_at": {"$lte": now}}]}
    total = await db.plans.count_documents(query)
    rows = await db.plans.find(query).sort("expires_at", 1 if filter_type == "expiring" else -1).skip(skip).limit(limit).to_list(limit)
    return total, rows


# ── Redeem Codes ────────────────────────────────────────────────────────────

async def generate_redeem_code(plan_type: str, days: Optional[int] = None) -> Dict[str, Any]:
    db = get_database()
    durations = get_settings().plan_durations
    code = f"SPN-{secrets.token_hex(4).upper()}"
    doc = {
        "code": code,
        "plan_type": plan_type,
        "duration_days": int(days if days is not None else durations.get(plan_type, 7)),
        "created_at": datetime.utcnow(),
        "used_by": None,
        "used_at": None,
    }
    await db.redeem_codes.insert_one(doc)
    return doc


async def redeem_code(user_id: int, raw_code: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    db = get_database()
    code = (raw_code or "").strip().upper()
    if not code:
        return False, "Please enter a promo code.", None

    # Atomic claim prevents double redemption race conditions
    doc = await db.redeem_codes.find_one_and_update(
        {"code": code, "used_by": None},
        {"$set": {"used_by": user_id, "used_at": datetime.utcnow()}},
        return_document=True,
    )
    if not doc:
        existing = await db.redeem_codes.find_one({"code": code})
        if existing and existing.get("used_by"):
            return False, "This promo code has already been redeemed.", None
        return False, "Invalid promo code.", None

    days = int(doc.get("duration_days", 7))
    plan_type = doc.get("plan_type", "premium")
    await extend_plan(user_id, days, plan_type=plan_type)
    return True, f"Redeemed +{days} days ({plan_type}).", doc


async def list_redeem_codes(filter_type: str = "unused", skip: int = 0, limit: int = 8) -> Tuple[int, List[Dict[str, Any]]]:
    db = get_database()
    query: Dict[str, Any] = {}
    if filter_type == "unused":
        query["used_by"] = None
    elif filter_type == "used":
        query["used_by"] = {"$ne": None}
    total = await db.redeem_codes.count_documents(query)
    rows = await db.redeem_codes.find(query).sort("created_at", -1).skip(skip).limit(limit).to_list(limit)
    return total, rows
