"""Persistent advertisement drafts repository."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from spinify.core.database import get_database


async def create_draft(
    user_id: int,
    text: str,
    title: str = "",
    small_caps: bool = False,
    phone: Optional[str] = None,
) -> Dict[str, Any]:
    now = datetime.utcnow()
    clean_text = (text or "").strip()[:3500]
    clean_title = (title or (clean_text.splitlines()[0] if clean_text else "Draft")).strip()[:40]
    doc = {
        "draft_id": uuid.uuid4().hex[:8].upper(),
        "user_id": user_id,
        "phone": phone,
        "title": clean_title,
        "text": clean_text,
        "small_caps": bool(small_caps),
        "created_at": now,
        "updated_at": now,
    }
    await get_database().ad_drafts.insert_one(doc)
    return doc


async def list_drafts(user_id: int, limit: int = 20) -> List[Dict[str, Any]]:
    return await get_database().ad_drafts.find(
        {"user_id": user_id}
    ).sort("updated_at", -1).limit(limit).to_list(limit)


async def get_draft(user_id: int, draft_id: str) -> Optional[Dict[str, Any]]:
    return await get_database().ad_drafts.find_one({"user_id": user_id, "draft_id": draft_id.upper()})


async def delete_draft(user_id: int, draft_id: str) -> bool:
    res = await get_database().ad_drafts.delete_one({"user_id": user_id, "draft_id": draft_id.upper()})
    return res.deleted_count > 0
