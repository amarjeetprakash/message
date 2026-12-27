"""Referral program service — attribution, deep links, and bonus day grants."""

from __future__ import annotations

import logging
from typing import Optional

from spinify.core.config import get_settings
from spinify.db.repositories import logs as logs_repo
from spinify.db.repositories import plans as plans_repo
from spinify.db.repositories import users as users_repo

logger = logging.getLogger(__name__)


def build_referral_link(code: str) -> str:
    bot = get_settings().main_bot_username.lstrip("@")
    return f"https://t.me/{bot}?start=ref_{code}"


def extract_referral_code(start_payload: Optional[str]) -> Optional[str]:
    text = (start_payload or "").strip()
    if text.lower().startswith("ref_"):
        return text[4:].strip().upper() or None
    return None


async def resolve_referrer_id(start_payload: Optional[str], new_user_id: int) -> Optional[int]:
    code = extract_referral_code(start_payload)
    if not code:
        return None
    owner = await users_repo.get_user_by_referral_code(code)
    if not owner:
        return None
    ref_id = int(owner["user_id"])
    return ref_id if ref_id != int(new_user_id) else None


async def grant_signup_or_connect_reward(referee_id: int) -> Optional[tuple[int, int]]:
    """
    Grant one-time referral reward when a referred user first connects an account.
    Returns (referrer_id, bonus_days) if awarded, else None.
    """
    user = await users_repo.get_user(referee_id)
    if not user or user.get("referral_rewarded"):
        return None
    referrer_id = user.get("referred_by")
    if not referrer_id or int(referrer_id) == int(referee_id):
        return None

    s = get_settings()
    if s.referral_reward_days_referrer > 0:
        await plans_repo.extend_plan(int(referrer_id), s.referral_reward_days_referrer, plan_type="referral_bonus")
    if s.referral_reward_days_referee > 0:
        await plans_repo.extend_plan(int(referee_id), s.referral_reward_days_referee, plan_type="referral_bonus")

    await users_repo.record_referral_reward(int(referrer_id), int(referee_id), s.referral_reward_days_referrer)
    await logs_repo.log_event(
        event_type="plan",
        summary=f"Referral reward: +{s.referral_reward_days_referrer}d for inviting {referee_id}",
        user_id=int(referrer_id),
    )
    return int(referrer_id), s.referral_reward_days_referrer


async def grant_upgrade_bonus(buyer_id: int) -> Optional[tuple[int, int]]:
    """Bonus days for referrer when a referred user purchases a paid plan."""
    user = await users_repo.get_user(buyer_id)
    if not user or not user.get("referred_by"):
        return None
    referrer_id = int(user["referred_by"])
    bonus = get_settings().referral_upgrade_bonus_days
    if bonus <= 0:
        return None
    await plans_repo.extend_plan(referrer_id, bonus, plan_type="referral_bonus")
    await users_repo.record_referral_reward(referrer_id, buyer_id, bonus)
    await logs_repo.log_event(
        event_type="plan",
        summary=f"Referral upgrade bonus: +{bonus}d from user {buyer_id}",
        user_id=referrer_id,
    )
    return referrer_id, bonus
