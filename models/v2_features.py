"""
Spinify Ads Bot V2 — Database models for:
  - activity_events (personal user logs + immutable admin audit logs)
  - support_tickets (user tickets + admin replies/status)
  - payment_records (revenue records + user subscription history)
  - ad_drafts       (persistent advertisement drafts)
  - real analytics  (aggregated strictly from db.send_logs)
"""

import uuid
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any

from core.database import get_database


# ══════════════════════════════════════════════════════════════════════════════
#  ACTIVITY EVENTS & ADMIN AUDIT LOGS
# ══════════════════════════════════════════════════════════════════════════════

async def log_activity_event(
    event_type: str,
    summary: str,
    user_id: Optional[int] = None,
    phone: Optional[str] = None,
    scope: str = "user",
    details: Optional[str] = None,
    actor_id: Optional[int] = None,
):
    """Record a structured activity or admin audit event."""
    db = get_database()
    doc = {
        "event_id": uuid.uuid4().hex[:12],
        "scope": scope,  # "user" | "admin"
        "event_type": event_type,  # delivery | error | permission | account | plan | service | admin
        "user_id": user_id,
        "actor_id": actor_id,
        "phone": phone,
        "summary": str(summary)[:240],
        "details": str(details)[:800] if details else None,
        "created_at": datetime.utcnow(),
    }
    try:
        await db.activity_events.insert_one(doc)
    except Exception:
        pass
    return doc


async def query_activity_events(
    scope: str = "user",
    user_id: Optional[int] = None,
    event_type: Optional[str] = None,
    phone: Optional[str] = None,
    skip: int = 0,
    limit: int = 8,
) -> tuple[int, List[Dict[str, Any]]]:
    """Query paginated activity or admin audit events with strict scope/user filtering."""
    db = get_database()
    query: Dict[str, Any] = {"scope": scope}
    if scope == "user":
        query["user_id"] = user_id
    if event_type and event_type != "all":
        query["event_type"] = event_type
    if phone:
        query["phone"] = phone

    total = await db.activity_events.count_documents(query)
    cursor = db.activity_events.find(query).sort("created_at", -1).skip(skip).limit(limit)
    return total, await cursor.to_list(length=limit)


# ══════════════════════════════════════════════════════════════════════════════
#  SUPPORT TICKETS
# ══════════════════════════════════════════════════════════════════════════════

async def create_ticket(
    user_id: int,
    subject: str,
    message: str,
    username: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a new user support ticket."""
    db = get_database()
    now = datetime.utcnow()
    ticket_id = f"TKT-{uuid.uuid4().hex[:6].upper()}"
    doc = {
        "ticket_id": ticket_id,
        "user_id": user_id,
        "username": username,
        "subject": subject.strip()[:120],
        "message": message.strip()[:2000],
        "status": "open",  # open | in_progress | resolved | closed
        "replies": [],
        "created_at": now,
        "updated_at": now,
    }
    await db.support_tickets.insert_one(doc)
    return doc


async def get_ticket(ticket_id: str, user_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """Fetch a single ticket (optionally scoped to owner user_id)."""
    db = get_database()
    query: Dict[str, Any] = {"ticket_id": ticket_id.upper()}
    if user_id is not None:
        query["user_id"] = user_id
    return await db.support_tickets.find_one(query)


async def list_user_tickets(user_id: int, skip: int = 0, limit: int = 6) -> tuple[int, List[Dict[str, Any]]]:
    db = get_database()
    query = {"user_id": user_id}
    total = await db.support_tickets.count_documents(query)
    cursor = db.support_tickets.find(query).sort("updated_at", -1).skip(skip).limit(limit)
    return total, await cursor.to_list(length=limit)


async def list_admin_tickets(status: str = "open", skip: int = 0, limit: int = 6) -> tuple[int, List[Dict[str, Any]]]:
    db = get_database()
    query: Dict[str, Any] = {}
    if status and status != "all":
        query["status"] = status
    total = await db.support_tickets.count_documents(query)
    cursor = db.support_tickets.find(query).sort("updated_at", -1).skip(skip).limit(limit)
    return total, await cursor.to_list(length=limit)


async def update_ticket_status(ticket_id: str, status: str) -> bool:
    if status not in ("open", "in_progress", "resolved", "closed"):
        return False
    db = get_database()
    res = await db.support_tickets.update_one(
        {"ticket_id": ticket_id.upper()},
        {"$set": {"status": status, "updated_at": datetime.utcnow()}},
    )
    return res.modified_count > 0


async def add_ticket_reply(ticket_id: str, sender_role: str, sender_id: int, text: str) -> bool:
    """Append a reply to a support ticket and update timestamp."""
    db = get_database()
    now = datetime.utcnow()
    entry = {
        "role": sender_role,  # "admin" | "user"
        "sender_id": sender_id,
        "text": text.strip()[:1500],
        "created_at": now,
    }
    res = await db.support_tickets.update_one(
        {"ticket_id": ticket_id.upper()},
        {
            "$push": {"replies": entry},
            "$set": {"updated_at": now},
        },
    )
    return res.modified_count > 0


# ══════════════════════════════════════════════════════════════════════════════
#  FINANCIAL RECORDS & SUBSCRIPTION HISTORY
# ══════════════════════════════════════════════════════════════════════════════

async def record_payment(
    user_id: int,
    plan_type: str,
    amount_inr: float,
    days: int,
    status: str = "verified",
    note: str = "",
    recorded_by: Optional[int] = None,
) -> Dict[str, Any]:
    """Record a subscription payment, grant, or refund event."""
    db = get_database()
    doc = {
        "record_id": f"PAY-{uuid.uuid4().hex[:8].upper()}",
        "user_id": user_id,
        "plan_type": plan_type,
        "amount_inr": float(amount_inr),
        "days": int(days),
        "status": status,  # verified | pending | granted | refunded
        "note": (note or "").strip()[:240],
        "recorded_by": recorded_by,
        "created_at": datetime.utcnow(),
    }
    await db.payment_records.insert_one(doc)
    return doc


async def get_user_payment_history(user_id: int, limit: int = 10) -> List[Dict[str, Any]]:
    db = get_database()
    cursor = db.payment_records.find({"user_id": user_id}).sort("created_at", -1).limit(limit)
    return await cursor.to_list(length=limit)


async def list_payment_records(skip: int = 0, limit: int = 8) -> tuple[int, List[Dict[str, Any]]]:
    db = get_database()
    total = await db.payment_records.count_documents({})
    cursor = db.payment_records.find({}).sort("created_at", -1).skip(skip).limit(limit)
    return total, await cursor.to_list(length=limit)


async def get_revenue_summary() -> Dict[str, Any]:
    """Aggregate verified revenue strictly from db.payment_records."""
    db = get_database()
    now = datetime.utcnow()
    since_1d = now - timedelta(days=1)
    since_30d = now - timedelta(days=30)

    pipeline = [
        {"$match": {"status": "verified"}},
        {"$facet": {
            "all_time": [{"$group": {"_id": None, "total": {"$sum": "$amount_inr"}, "count": {"$sum": 1}}}],
            "last_30d": [{"$match": {"created_at": {"$gte": since_30d}}}, {"$group": {"_id": None, "total": {"$sum": "$amount_inr"}, "count": {"$sum": 1}}}],
            "last_24h": [{"$match": {"created_at": {"$gte": since_1d}}}, {"$group": {"_id": None, "total": {"$sum": "$amount_inr"}, "count": {"$sum": 1}}}],
        }},
    ]
    res = await db.payment_records.aggregate(pipeline).to_list(1)
    if not res:
        return {"total_all": 0.0, "count_all": 0, "total_30d": 0.0, "count_30d": 0, "total_24h": 0.0, "count_24h": 0}
    r = res[0]
    return {
        "total_all": float(r["all_time"][0]["total"]) if r["all_time"] else 0.0,
        "count_all": int(r["all_time"][0]["count"]) if r["all_time"] else 0,
        "total_30d": float(r["last_30d"][0]["total"]) if r["last_30d"] else 0.0,
        "count_30d": int(r["last_30d"][0]["count"]) if r["last_30d"] else 0,
        "total_24h": float(r["last_24h"][0]["total"]) if r["last_24h"] else 0.0,
        "count_24h": int(r["last_24h"][0]["count"]) if r["last_24h"] else 0,
    }


# ══════════════════════════════════════════════════════════════════════════════
#  PERSISTENT ADVERTISEMENT DRAFTS
# ══════════════════════════════════════════════════════════════════════════════

async def save_ad_draft(user_id: int, text: str, title: str = "", small_caps: bool = False, phone: Optional[str] = None) -> Dict[str, Any]:
    db = get_database()
    now = datetime.utcnow()
    clean_title = (title or text.split("\n")[0] or "Draft").strip()[:40]
    doc = {
        "draft_id": uuid.uuid4().hex[:8].upper(),
        "user_id": user_id,
        "phone": phone,
        "title": clean_title,
        "text": text.strip()[:3500],
        "small_caps": bool(small_caps),
        "created_at": now,
        "updated_at": now,
    }
    await db.ad_drafts.insert_one(doc)
    return doc


async def list_ad_drafts(user_id: int, limit: int = 20) -> List[Dict[str, Any]]:
    db = get_database()
    cursor = db.ad_drafts.find({"user_id": user_id}).sort("updated_at", -1).limit(limit)
    return await cursor.to_list(length=limit)


async def get_ad_draft(user_id: int, draft_id: str) -> Optional[Dict[str, Any]]:
    db = get_database()
    return await db.ad_drafts.find_one({"user_id": user_id, "draft_id": draft_id.upper()})


async def update_ad_draft(user_id: int, draft_id: str, text: str, small_caps: Optional[bool] = None) -> bool:
    db = get_database()
    updates: Dict[str, Any] = {
        "text": text.strip()[:3500],
        "title": (text.split("\n")[0] or "Draft").strip()[:40],
        "updated_at": datetime.utcnow(),
    }
    if small_caps is not None:
        updates["small_caps"] = bool(small_caps)
    res = await db.ad_drafts.update_one(
        {"user_id": user_id, "draft_id": draft_id.upper()},
        {"$set": updates},
    )
    return res.modified_count > 0


async def delete_ad_draft(user_id: int, draft_id: str) -> bool:
    db = get_database()
    res = await db.ad_drafts.delete_one({"user_id": user_id, "draft_id": draft_id.upper()})
    return res.deleted_count > 0


# ══════════════════════════════════════════════════════════════════════════════
#  REAL ANALYTICS AGGREGATION (No Fabricated Metrics)
# ══════════════════════════════════════════════════════════════════════════════

async def get_user_analytics(user_id: int, days: int = 1) -> Dict[str, Any]:
    """Aggregate real delivery analytics strictly from db.send_logs for the given window."""
    if days not in (1, 7, 30):
        days = 1
    db = get_database()
    since = datetime.utcnow() - timedelta(days=days)

    pipeline = [
        {"$match": {"user_id": user_id, "sent_at": {"$gte": since}}},
        {"$facet": {
            "summary": [{
                "$group": {
                    "_id": None,
                    "total": {"$sum": 1},
                    "delivered": {"$sum": {"$cond": [{"$eq": ["$status", "success"]}, 1, 0]}},
                    "failed": {"$sum": {"$cond": [{"$eq": ["$status", "failed"]}, 1, 0]}},
                    "flood": {"$sum": {"$cond": [{"$in": ["$status", ["flood_wait", "peer_flood"]]}, 1, 0]}},
                    "permission": {"$sum": {"$cond": [{"$in": ["$status", ["removed", "failing"]]}, 1, 0]}},
                }
            }],
            "by_phone": [{
                "$group": {
                    "_id": "$phone",
                    "total": {"$sum": 1},
                    "delivered": {"$sum": {"$cond": [{"$eq": ["$status", "success"]}, 1, 0]}},
                    "failed": {"$sum": {"$cond": [{"$ne": ["$status", "success"]}, 1, 0]}},
                }
            }, {"$sort": {"total": -1}}, {"$limit": 5}],
        }},
    ]
    res = await db.send_logs.aggregate(pipeline).to_list(1)
    summary_raw = res[0]["summary"][0] if (res and res[0]["summary"]) else {}
    by_phone = res[0]["by_phone"] if res else []

    total = int(summary_raw.get("total", 0))
    delivered = int(summary_raw.get("delivered", 0))
    failed = int(summary_raw.get("failed", 0))
    flood = int(summary_raw.get("flood", 0))
    permission = int(summary_raw.get("permission", 0))
    attempts = delivered + failed + flood
    rate = round((delivered / attempts) * 100, 1) if attempts > 0 else 0.0

    return {
        "days": days,
        "total": total,
        "delivered": delivered,
        "failed": failed,
        "flood": flood,
        "permission": permission,
        "success_rate": rate,
        "by_phone": by_phone,
    }
