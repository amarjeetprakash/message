"""UI rendering helpers: safe edit/send HTML cards, PFP fetching, plan badge, channel join."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from spinify.core.config import get_settings
from spinify.core.security import is_owner
from spinify.services.formatting import format_time_left

logger = logging.getLogger(__name__)


async def render_card(
    target: CallbackQuery | Message,
    text: str,
    reply_markup: Optional[InlineKeyboardMarkup] = None,
) -> None:
    """Safely edit a text or caption message in place, falling back to sending a new message."""
    if isinstance(target, CallbackQuery):
        msg = target.message
        if msg is None:
            return
        try:
            if msg.photo:
                await msg.edit_caption(caption=text, reply_markup=reply_markup)
            else:
                await msg.edit_text(text=text, reply_markup=reply_markup)
            return
        except TelegramBadRequest as exc:
            err = str(exc).lower()
            if "message is not modified" in err:
                return
            try:
                await msg.answer(text=text, reply_markup=reply_markup)
            except Exception as inner:
                logger.debug(f"render_card fallback failed: {inner}")
    else:
        await target.answer(text=text, reply_markup=reply_markup)


async def get_user_pfp_file_id(bot: Bot, user_id: int) -> Optional[str]:
    try:
        photos = await bot.get_user_profile_photos(user_id=user_id, limit=1)
        if photos and photos.total_count > 0 and photos.photos:
            return photos.photos[0][-1].file_id
    except Exception:
        pass
    return None


def describe_plan(user_id: int, plan: Optional[dict]) -> dict:
    if is_owner(user_id):
        return {"is_owner": True, "is_premium": True, "label": "Owner · Lifetime", "time_left": "∞"}
    if not plan:
        return {"is_owner": False, "is_premium": False, "label": "Free Plan", "time_left": "—"}
    exp = plan.get("expires_at")
    active = plan.get("status") == "active" and isinstance(exp, datetime) and exp > datetime.utcnow()
    tl = format_time_left(exp)
    ptype = str(plan.get("plan_type") or "free").replace("_", " ").title()
    return {
        "is_owner": False,
        "is_premium": active,
        "label": f"{ptype} · {tl} left" if active else "Free Plan",
        "time_left": tl,
    }


async def is_channel_member(bot: Bot, user_id: int) -> bool:
    if is_owner(user_id):
        return True
    chan = get_settings().channel_username.lstrip("@")
    if not chan:
        return True
    try:
        member = await bot.get_chat_member(chat_id=f"@{chan}", user_id=user_id)
        return member.status in ("member", "administrator", "creator")
    except Exception:
        # Don't lock users out if bot isn't admin in the channel
        return True


def channel_join_kb() -> InlineKeyboardMarkup:
    s = get_settings()
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"📢 Join @{s.channel_username}", url=f"https://t.me/{s.channel_username}")],
        [InlineKeyboardButton(text="✅ I Joined — Continue", callback_data="nav:verify_join")],
    ])
