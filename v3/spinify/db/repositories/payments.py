"""Payment records repository — invoices, UPI/Razorpay verification, revenue summary."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from spinify.core.database import get_database


async def create_payment_record(
    user_id: int,
    plan_type: str,
    amount_inr: float,
    days: int,
    status: str = "pending",
    method: str = "upi",
    reference: str = "",
    note: str = "",
    recorded_by: Optional[int] = None,
) -> Dict[str, Any]:
    doc = {
        "record_id": f"PAY-{uuid.uuid4().hex[:8].upper()}",
        "user_id": user_id,
        "plan_type": plan_type,
        "amount_inr": float(amount_inr),
        "days": int(days),
        "status": status,  # pending | verified | rejected | granted | refunded
        "method": method,  # upi | razorpay | manual | promo
        "reference": (reference or "").strip()[:100],
        "note": (note or "").strip()[:240],
        "recorded_by": recorded_by,
        "created_at": datetime.utcnow(),
        "updated_at": datetime.utcnow(),
    }
    await get_database().payment_records.insert_one(doc)
    return doc


async def get_payment(record_id: str) -> Optional[Dict[str, Any]]:
    return await get_database().payment_records.find_one({"record_id": record_id.upper()})


async def update_payment_status(
    record_id: str,
    status: str,
    recorded_by: Optional[int] = None,
    reference: Optional[str] = None,
    note: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    update: Dict[str, Any] = {"status": status, "updated_at": datetime.utcnow()}
    if recorded_by is not None:
        update["recorded_by"] = recorded_by
    if reference is not None:
        update["reference"] = reference.strip()[:100]
    if note is not None:
        update["note"] = note.strip()[:240]
    return await get_database().payment_records.find_one_and_update(
        {"record_id": record_id.upper()},
        {"$set": update},
        return_document=True,
    )


async def list_user_payments(user_id: int, limit: int = 10) -> List[Dict[str, Any]]:
    return await get_database().payment_records.find(
        {"user_id": user_id}
    ).sort("created_at", -1).limit(limit).to_list(limit)


async def list_payments(
    status: Optional[str] = None,
    skip: int = 0,
    limit: int = 8,
) -> Tuple[int, List[Dict[str, Any]]]:
    db = get_database()
    query: Dict[str, Any] = {} if not status or status == "all" else {"status": status}
    total = await db.payment_records.count_documents(query)
    rows = await db.payment_records.find(query).sort("created_at", -1).skip(skip).limit(limit).to_list(limit)
    return total, rows


async def get_revenue_summary() -> Dict[str, Any]:
    db = get_database()
    now = datetime.utcnow()
    since_1d = now - timedelta(days=1)
    since_30d = now - timedelta(days=30)

    pipeline = [
        {"$match": {"status": "verified"}},
        {"$facet": {
            "all": [{"$group": {"_id": None, "total": {"$sum": "$amount_inr"}, "count": {"$sum": 1}}}],
            "d30": [{"$match": {"created_at": {"$gte": since_30d}}}, {"$group": {"_id": None, "total": {"$sum": "$amount_inr"}, "count": {"$sum": 1}}}],
            "d1": [{"$match": {"created_at": {"$gte": since_1d}}}, {"$group": {"_id": None, "total": {"$sum": "$amount_inr"}, "count": {"$sum": 1}}}],
        }},
    ]
    res = await db.payment_records.aggregate(pipeline).to_list(1)
    pending_count = await db.payment_records.count_documents({"status": "pending"})
    r = res[0] if res else {}
    return {
        "total_all": float(r["all"][0]["total"]) if r.get("all") else 0.0,
        "count_all": int(r["all"][0]["count"]) if r.get("all") else 0,
        "total_30d": float(r["d30"][0]["total"]) if r.get("d30") else 0.0,
        "count_30d": int(r["d30"][0]["count"]) if r.get("d30") else 0,
        "total_24h": float(r["d1"][0]["total"]) if r.get("d1") else 0.0,
        "count_24h": int(r["d1"][0]["count"]) if r.get("d1") else 0,
        "pending_count": int(pending_count),
    }


async def upsert_worker_heartbeat(worker_id: str, active_accounts: int, processed_actions: int = 0) -> None:
    await get_database().worker_heartbeats.update_one(
        {"worker_id": worker_id},
        {"$set": {
            "worker_id": worker_id,
            "active_accounts": int(active_accounts),
            "processed_actions": int(processed_actions),
            "updated_at": datetime.utcnow(),
        }},
        upsert=True,
    )


async def list_worker_heartbeats() -> List[Dict[str, Any]]:
    cutoff = datetime.utcnow() - timedelta(minutes=3)
    return await get_database().worker_heartbeats.find(
        {"updated_at": {"$gte": cutoff}}
    ).sort("updated_at", -1).to_list(length=50)
