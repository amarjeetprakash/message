"""Sessions repository — connected Telegram accounts, health, proxy, and stats."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from spinify.core.crypto import decrypt_session, encrypt_session
from spinify.core.database import get_database


def _decrypt_doc(doc: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not doc:
        return doc
    if doc.get("session_string"):
        doc["session_string"] = decrypt_session(str(doc["session_string"]))
    return doc


async def upsert_session(
    user_id: int,
    phone: str,
    session_string: str,
    api_id: Optional[int] = None,
    api_hash: Optional[str] = None,
    proxy_url: Optional[str] = None,
) -> Dict[str, Any]:
    db = get_database()
    now = datetime.utcnow()
    update: Dict[str, Any] = {
        "user_id": user_id,
        "phone": phone,
        "session_string": encrypt_session(session_string),
        "api_id": api_id,
        "api_hash": api_hash,
        "connected": True,
        "connected_at": now,
        "worker_disabled": False,
        "disabled_reason": None,
        "auth_fail_count": 0,
        "last_auth_fail": None,
        "paused": False,
    }
    if proxy_url is not None:
        update["proxy_url"] = proxy_url.strip() or None
    await db.sessions.update_one(
        {"user_id": user_id, "phone": phone},
        {"$set": update, "$setOnInsert": {"stats_total": 0, "stats_success": 0, "current_msg_index": 0}},
        upsert=True,
    )
    return await get_session(user_id, phone) or update


async def get_session(user_id: int, phone: Optional[str] = None) -> Optional[Dict[str, Any]]:
    query: Dict[str, Any] = {"user_id": user_id}
    if phone:
        query["phone"] = phone
    return _decrypt_doc(await get_database().sessions.find_one(query))


async def get_user_sessions(user_id: int, connected_only: bool = True) -> List[Dict[str, Any]]:
    query: Dict[str, Any] = {"user_id": user_id}
    if connected_only:
        query["connected"] = True
    rows = await get_database().sessions.find(query).sort("connected_at", 1).to_list(length=None)
    return [_decrypt_doc(r) for r in rows if r]


async def get_all_connected_sessions() -> List[Dict[str, Any]]:
    rows = await get_database().sessions.find(
        {"connected": True, "worker_disabled": {"$ne": True}}
    ).to_list(length=None)
    return [_decrypt_doc(r) for r in rows if r]


async def disconnect_session(user_id: int, phone: Optional[str] = None) -> int:
    query: Dict[str, Any] = {"user_id": user_id}
    if phone:
        query["phone"] = phone
    res = await get_database().sessions.update_many(
        query,
        {"$set": {"connected": False, "disconnected_at": datetime.utcnow()}},
    )
    return res.modified_count


async def set_session_paused(user_id: int, phone: str, paused: bool) -> None:
    await get_database().sessions.update_one(
        {"user_id": user_id, "phone": phone},
        {"$set": {"paused": paused, "updated_at": datetime.utcnow()}},
    )


async def set_session_proxy(user_id: int, phone: str, proxy_url: Optional[str]) -> None:
    await get_database().sessions.update_one(
        {"user_id": user_id, "phone": phone},
        {"$set": {"proxy_url": (proxy_url or "").strip() or None, "updated_at": datetime.utcnow()}},
    )


async def update_session_activity(user_id: int, phone: str, **extra: Any) -> None:
    data: Dict[str, Any] = {"last_active_at": datetime.utcnow()}
    data.update(extra)
    await get_database().sessions.update_one(
        {"user_id": user_id, "phone": phone},
        {"$set": data},
    )


async def update_current_msg_index(user_id: int, phone: str, index: int) -> None:
    await get_database().sessions.update_one(
        {"user_id": user_id, "phone": phone},
        {"$set": {"current_msg_index": int(index), "updated_at": datetime.utcnow()}},
    )


async def mark_auth_failed(user_id: int, phone: str, reason: str = "") -> int:
    db = get_database()
    await db.sessions.update_one(
        {"user_id": user_id, "phone": phone},
        {
            "$set": {"last_auth_fail": datetime.utcnow(), "last_error": reason[:200]},
            "$inc": {"auth_fail_count": 1},
        },
    )
    doc = await get_session(user_id, phone)
    return int(doc.get("auth_fail_count", 1)) if doc else 1


async def mark_disabled(user_id: int, phone: str, reason: str) -> None:
    await get_database().sessions.update_one(
        {"user_id": user_id, "phone": phone},
        {"$set": {
            "connected": False,
            "worker_disabled": True,
            "disabled_reason": reason[:240],
            "disabled_at": datetime.utcnow(),
        }},
    )


async def reset_auth_fails(user_id: int, phone: str) -> None:
    await get_database().sessions.update_one(
        {"user_id": user_id, "phone": phone},
        {"$set": {
            "auth_fail_count": 0,
            "last_auth_fail": None,
            "worker_disabled": False,
            "disabled_reason": None,
            "last_error": None,
        }},
    )


async def count_connected_sessions() -> int:
    return await get_database().sessions.count_documents({"connected": True})


def compute_health_score(session: Dict[str, Any], fail_count_24h: int = 0) -> int:
    """Compute a 0–100 account health score."""
    if not session.get("connected"):
        return 0
    if session.get("worker_disabled"):
        return 10
    score = 100
    score -= min(40, int(session.get("auth_fail_count", 0)) * 15)
    score -= min(30, fail_count_24h * 3)
    total = int(session.get("stats_total", 0))
    success = int(session.get("stats_success", 0))
    if total >= 10:
        rate = success / total
        if rate < 0.9:
            score -= int((0.9 - rate) * 50)
    return max(5, min(100, score))
