"""Support tickets repository."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from spinify.core.database import get_database


async def create_ticket(
    user_id: int,
    subject: str,
    message: str,
    username: Optional[str] = None,
) -> Dict[str, Any]:
    now = datetime.utcnow()
    doc = {
        "ticket_id": f"TKT-{uuid.uuid4().hex[:6].upper()}",
        "user_id": user_id,
        "username": username,
        "subject": subject.strip()[:120],
        "message": message.strip()[:2000],
        "status": "open",
        "replies": [],
        "created_at": now,
        "updated_at": now,
    }
    await get_database().support_tickets.insert_one(doc)
    return doc


async def get_ticket(ticket_id: str, user_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
    query: Dict[str, Any] = {"ticket_id": ticket_id.upper()}
    if user_id is not None:
        query["user_id"] = user_id
    return await get_database().support_tickets.find_one(query)


async def list_user_tickets(user_id: int, skip: int = 0, limit: int = 6) -> Tuple[int, List[Dict[str, Any]]]:
    db = get_database()
    query = {"user_id": user_id}
    total = await db.support_tickets.count_documents(query)
    rows = await db.support_tickets.find(query).sort("updated_at", -1).skip(skip).limit(limit).to_list(limit)
    return total, rows


async def list_admin_tickets(status: str = "open", skip: int = 0, limit: int = 6) -> Tuple[int, List[Dict[str, Any]]]:
    db = get_database()
    query: Dict[str, Any] = {} if status == "all" else {"status": status}
    total = await db.support_tickets.count_documents(query)
    rows = await db.support_tickets.find(query).sort("updated_at", -1).skip(skip).limit(limit).to_list(limit)
    return total, rows


async def update_status(ticket_id: str, status: str) -> bool:
    if status not in ("open", "in_progress", "resolved", "closed"):
        return False
    res = await get_database().support_tickets.update_one(
        {"ticket_id": ticket_id.upper()},
        {"$set": {"status": status, "updated_at": datetime.utcnow()}},
    )
    return res.modified_count > 0


async def add_reply(ticket_id: str, role: str, sender_id: int, text: str) -> bool:
    now = datetime.utcnow()
    res = await get_database().support_tickets.update_one(
        {"ticket_id": ticket_id.upper()},
        {
            "$push": {"replies": {"role": role, "sender_id": sender_id, "text": text.strip()[:1500], "created_at": now}},
            "$set": {"updated_at": now},
        },
    )
    return res.modified_count > 0
