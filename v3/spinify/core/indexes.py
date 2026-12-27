"""Idempotent MongoDB index definitions — 100% compatible with V2 collections."""

from __future__ import annotations

import logging
from motor.motor_asyncio import AsyncIOMotorDatabase
from pymongo.errors import OperationFailure

logger = logging.getLogger(__name__)


async def ensure_indexes(db: AsyncIOMotorDatabase) -> None:
    """Create missing indexes safely without breaking existing V2 collections."""
    # Drop legacy conflicting unique group indexes if still present
    try:
        existing_g = await db.groups.index_information()
        for legacy in ("user_id_1_chat_id_1", "chat_id_1"):
            if legacy in existing_g:
                await db.groups.drop_index(legacy)
                logger.info(f"Dropped legacy index groups.{legacy}")
    except Exception as exc:
        logger.debug(f"Legacy index check skipped: {exc}")

    specs = [
        # users
        ("users", "user_id", {"unique": True}),
        ("users", "referred_by", {}),
        ("users", "referral_code", {"sparse": True, "unique": True, "name": "idx_users_referral_code"}),
        # sessions
        ("sessions", [("user_id", 1), ("phone", 1)], {"unique": True}),
        ("sessions", "connected", {}),
        # config
        ("config", "user_id", {"unique": True}),
        # groups
        ("groups", [("user_id", 1), ("account_phone", 1), ("chat_id", 1)], {"name": "idx_groups_user_phone_chat", "sparse": True}),
        ("groups", [("user_id", 1), ("enabled", 1)], {"name": "idx_groups_user_enabled"}),
        ("groups", [("user_id", 1), ("folder", 1)], {"name": "idx_groups_user_folder"}),
        # plans
        ("plans", "user_id", {"unique": True}),
        ("plans", [("status", 1), ("expires_at", 1)], {"name": "idx_plans_status_expires"}),
        # redeem_codes
        ("redeem_codes", "code", {"unique": True}),
        ("redeem_codes", "used_by", {}),
        # send_logs (30-day TTL)
        ("send_logs", [("user_id", 1), ("phone", 1), ("chat_id", 1), ("saved_msg_id", 1), ("sent_at", -1)], {"name": "idx_anti_duplicate"}),
        ("send_logs", [("user_id", 1), ("status", 1), ("sent_at", -1)], {"name": "idx_send_logs_status"}),
        ("send_logs", "sent_at", {"name": "idx_logs_ttl", "expireAfterSeconds": 2592000}),
        # bot_actions (7-day TTL)
        ("bot_actions", "action_id", {"unique": True}),
        ("bot_actions", [("user_id", 1), ("status", 1), ("created_at", 1)], {"name": "idx_bot_actions_poll"}),
        ("bot_actions", "created_at", {"name": "idx_bot_actions_ttl", "expireAfterSeconds": 604800}),
        # saved_ads_cache
        ("saved_ads_cache", [("user_id", 1), ("phone", 1)], {"unique": True, "name": "idx_saved_ads_user_phone"}),
        # activity_events (90-day TTL)
        ("activity_events", "event_id", {"unique": True}),
        ("activity_events", [("scope", 1), ("user_id", 1), ("created_at", -1)], {"name": "idx_activity_user_time"}),
        ("activity_events", "created_at", {"name": "idx_activity_ttl", "expireAfterSeconds": 7776000}),
        # support_tickets
        ("support_tickets", "ticket_id", {"unique": True}),
        ("support_tickets", [("user_id", 1), ("updated_at", -1)], {"name": "idx_tickets_user"}),
        ("support_tickets", [("status", 1), ("updated_at", -1)], {"name": "idx_tickets_status"}),
        # payment_records
        ("payment_records", "record_id", {"unique": True}),
        ("payment_records", [("user_id", 1), ("created_at", -1)], {"name": "idx_payments_user"}),
        ("payment_records", [("status", 1), ("created_at", -1)], {"name": "idx_payments_status"}),
        # ad_drafts
        ("ad_drafts", "draft_id", {"unique": True}),
        ("ad_drafts", [("user_id", 1), ("updated_at", -1)], {"name": "idx_ad_drafts_user"}),
        # ad_sequences
        ("ad_sequences", "user_id", {"unique": True}),
        # worker_heartbeats (V3 monitoring)
        ("worker_heartbeats", "worker_id", {"unique": True}),
        ("worker_heartbeats", "updated_at", {"name": "idx_heartbeat_ttl", "expireAfterSeconds": 600}),
    ]

    for coll_name, keys, options in specs:
        coll = db[coll_name]
        name = options.get("name") or (
            f"{keys}_1" if isinstance(keys, str) else "_".join(f"{k}_{v}" for k, v in keys)
        )
        try:
            existing = await coll.index_information()
            if name in existing:
                continue
            await coll.create_index(keys, **options)
        except OperationFailure as exc:
            if exc.code in (85, 86):
                logger.warning(f"Index conflict on {coll_name}.{name}, keeping existing index.")
            else:
                logger.error(f"Index error on {coll_name}.{name}: {exc}")
        except Exception as exc:
            logger.error(f"Unexpected index error on {coll_name}.{name}: {exc}")

    logger.info("MongoDB indexes synchronized.")
