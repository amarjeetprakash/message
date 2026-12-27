"""Send logs, activity events, admin audit logs, and real analytics repository."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from spinify.core.database import get_database


async def log_send(
    user_id: int,
    chat_id: int,
    saved_msg_id: int,
    status: str = "success",
    error: Optional[str] = None,
    phone: Optional[str] = None,
) -> None:
    db = get_database()
    now = datetime.utcnow()
    await db.send_logs.insert_one({
        "user_id": user_id,
        "phone": phone,
        "chat_id": int(chat_id),
        "saved_msg_id": int(saved_msg_id or 0),
        "sent_at": now,
        "status": status,
        "error": str(error)[:240] if error else None,
    })
    if phone:
        inc: Dict[str, int] = {"stats_total": 1}
        if status == "success":
            inc["stats_success"] = 1
        await db.sessions.update_one(
            {"user_id": user_id, "phone": phone},
            {"$set": {"last_active_at": now}, "$inc": inc},
        )


async def count_sends_last_24h(user_id: int, phone: Optional[str] = None) -> int:
    """Count successful sends in the last 24 hours for daily anti-ban cap checks."""
    since = datetime.utcnow() - timedelta(hours=24)
    query: Dict[str, Any] = {"user_id": user_id, "status": "success", "sent_at": {"$gte": since}}
    if phone:
        query["phone"] = phone
    return await get_database().send_logs.count_documents(query)


async def get_user_analytics(user_id: int, hours: int = 24, phone: Optional[str] = None) -> Dict[str, Any]:
    db = get_database()
    since = datetime.utcnow() - timedelta(hours=hours)
    match: Dict[str, Any] = {"user_id": user_id, "sent_at": {"$gte": since}}
    if phone:
        match["phone"] = phone

    pipeline = [
        {"$match": match},
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
    ]
    rows = await db.send_logs.aggregate(pipeline).to_list(length=20)
    by_status = {r["_id"]: int(r["count"]) for r in rows}

    success = by_status.get("success", 0)
    flood = by_status.get("flood_wait", 0) + by_status.get("peer_flood", 0)
    failed = by_status.get("failed", 0) + by_status.get("failing", 0) + flood
    removed = by_status.get("removed", 0) + by_status.get("skipped", 0)
    actionable = success + failed
    rate = round((success / actionable * 100), 1) if actionable else 0.0

    return {
        "hours": hours,
        "total": success + failed + removed,
        "success": success,
        "failed": failed,
        "flood": flood,
        "removed": removed,
        "success_rate": rate,
    }


async def get_global_send_stats(hours: int = 24) -> Dict[str, Any]:
    db = get_database()
    since = datetime.utcnow() - timedelta(hours=hours)
    rows = await db.send_logs.aggregate([
        {"$match": {"sent_at": {"$gte": since}}},
        {"$group": {"_id": "$status", "count": {"$sum": 1}}},
    ]).to_list(length=20)
    by_status = {r["_id"]: int(r["count"]) for r in rows}
    success = by_status.get("success", 0)
    failed = by_status.get("failed", 0) + by_status.get("peer_flood", 0) + by_status.get("flood_wait", 0)
    removed = by_status.get("removed", 0) + by_status.get("failing", 0) + by_status.get("skipped", 0)
    actionable = success + failed
    return {
        "total": success + failed + removed,
        "success": success,
        "failed": failed,
        "removed": removed,
        "success_rate": round((success / actionable * 100), 1) if actionable else 0.0,
    }


async def get_failed_logs(
    user_id: int,
    phone: Optional[str] = None,
    skip: int = 0,
    limit: int = 8,
) -> Tuple[int, List[Dict[str, Any]]]:
    db = get_database()
    query: Dict[str, Any] = {
        "user_id": user_id,
        "status": {"$in": ["failed", "peer_flood", "flood_wait", "failing", "removed"]},
    }
    if phone:
        query["phone"] = phone
    total = await db.send_logs.count_documents(query)
    rows = await db.send_logs.find(query).sort("sent_at", -1).skip(skip).limit(limit).to_list(limit)
    return total, rows


async def log_event(
    event_type: str,
    summary: str,
    user_id: Optional[int] = None,
    phone: Optional[str] = None,
    scope: str = "user",
    details: Optional[str] = None,
    actor_id: Optional[int] = None,
) -> Dict[str, Any]:
    doc = {
        "event_id": uuid.uuid4().hex[:12],
        "scope": scope,
        "event_type": event_type,
        "user_id": user_id,
        "actor_id": actor_id,
        "phone": phone,
        "summary": str(summary)[:240],
        "details": str(details)[:800] if details else None,
        "created_at": datetime.utcnow(),
    }
    try:
        await get_database().activity_events.insert_one(doc)
    except Exception:
        pass
    return doc


async def query_events(
    scope: str = "user",
    user_id: Optional[int] = None,
    event_type: Optional[str] = None,
    skip: int = 0,
    limit: int = 8,
) -> Tuple[int, List[Dict[str, Any]]]:
    db = get_database()
    query: Dict[str, Any] = {"scope": scope}
    if scope == "user":
        query["user_id"] = user_id
    if event_type and event_type != "all":
        query["event_type"] = event_type
    total = await db.activity_events.count_documents(query)
    rows = await db.activity_events.find(query).sort("created_at", -1).skip(skip).limit(limit).to_list(limit)
    return total, rows
