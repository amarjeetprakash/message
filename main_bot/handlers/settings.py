"""
Settings handler for Main Bot.
All automation controls (.interval, .gap, .shuffle, .copymode, .sendmode, .responder)
exposed as clean buttons with Redis cache invalidation and server-side plan enforcement.
"""

import asyncio
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, ConversationHandler

from config import MIN_INTERVAL_MINUTES, GROUP_GAP_SECONDS, MESSAGE_GAP_SECONDS
from db.models import get_plan, get_global_settings
from models.user import get_user_config, update_user_config
from main_bot.utils.keyboards import (
    get_settings_menu_keyboard,
    get_interval_keyboard,
    get_sendmode_keyboard,
    get_responder_keyboard,
    get_cancel_keyboard,
    get_confirm_keyboard,
)
from main_bot.utils.ui import (
    safe_answer,
    render_screen,
    get_plan_state,
    SUPPORTED_TIMEZONES,
    escape_markdown,
)

# Conversation states
WAITING_CUSTOM_INTERVAL = 30
WAITING_RESPONDER_TEXT = 31

SEND_MODE_INFO = {
    "sequential": "Sends every ad to each group in order.",
    "cycle": "Sends one ad per cycle, rotating to the next ad each loop.",
    "rotate": "Rotates ads evenly across groups so groups vary.",
    "random": "Picks a random ad for each group.",
    "smart": "Distributes ads adaptively to minimize repetition.",
}


async def settings_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show centralized Settings hub."""
    query = update.callback_query
    user_id = update.effective_user.id
    await safe_answer(query)
    context.user_data.pop("waiting_for", None)

    plan, config, global_settings = await asyncio.gather(
        get_plan(user_id),
        get_user_config(user_id),
        get_global_settings(),
    )
    is_premium = get_plan_state(user_id, plan)["is_premium"]

    interval = config.get("interval_min", MIN_INTERVAL_MINUTES) if is_premium else 20
    group_gap = int(config.get("group_gap") or GROUP_GAP_SECONDS)
    msg_gap = int(config.get("message_gap") or MESSAGE_GAP_SECONDS)
    send_mode = (config.get("send_mode") or "sequential").title() if is_premium else "Sequential"
    shuffle_s = "🟢 ON" if (is_premium and config.get("shuffle_mode")) else "⚪ OFF"
    copy_s = "🟢 ON" if (is_premium and config.get("copy_mode")) else "⚪ OFF"
    resp_s = "🟢 ON" if config.get("auto_reply_enabled") else "⚪ OFF"
    notif_s = "ON" if config.get("notify_enabled", True) else "OFF"
    mask_s = "ON" if config.get("mask_phones", True) else "OFF"
    tz = config.get("timezone") or "Asia/Kolkata"
    night_s = (global_settings.get("night_mode_force") or "auto").upper()

    lock_hint = "" if is_premium else "\n\n🔒 _Items marked with lock require Premium._"
    text = (
        "⚙️ *Settings*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Interval:* `{interval} min` · *Gaps:* `{group_gap}s/{msg_gap}s`\n"
        f"• *Shuffle:* {shuffle_s} · *Copy:* {copy_s}\n"
        f"• *Send Mode:* `{send_mode}` · *Responder:* {resp_s}\n"
        f"• *Notifications:* `{notif_s}` · *Mask Phones:* `{mask_s}`\n"
        f"• *Timezone:* `{escape_markdown(tz)}`\n"
        f"• *Night Mode (Global):* `{night_s}`"
        f"{lock_hint}"
    )
    rows = list(get_settings_menu_keyboard(config, is_premium).inline_keyboard)
    extra = [
        [
            InlineKeyboardButton(f"🔔 Alerts: {notif_s}", callback_data="set_tog_notif"),
            InlineKeyboardButton(f"🛡 Mask #: {mask_s}", callback_data="set_tog_mask"),
        ],
        [
            InlineKeyboardButton(f"🕒 Timezone", callback_data="set_tz_menu"),
            InlineKeyboardButton("♻️ Reset Defaults", callback_data="set_reset_c"),
        ],
    ]
    rows[-1:-1] = extra
    await render_screen(update, text, reply_markup=InlineKeyboardMarkup(rows))


async def set_interval_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        await safe_answer(query, "⚠️ Premium feature: Free tier uses a fixed 20m interval.", show_alert=True)
        return
    await safe_answer(query)
    config = await get_user_config(user_id)
    current = int(config.get("interval_min") or MIN_INTERVAL_MINUTES)
    text = (
        "⏱ *Loop Interval*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Current:* `{current} min`\n"
        f"• *Allowed:* `{MIN_INTERVAL_MINUTES}` – `1440` min\n\n"
        "Select a preset or enter a custom value:"
    )
    await render_screen(update, text, reply_markup=get_interval_keyboard(current, MIN_INTERVAL_MINUTES))


async def set_interval_value_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        await safe_answer(query, "⚠️ Premium required.", show_alert=True)
        return
    try:
        val = int((query.data or "").split(":")[1])
    except (ValueError, IndexError):
        await safe_answer(query, "Invalid interval.", show_alert=True)
        return

    if not (MIN_INTERVAL_MINUTES <= val <= 1440):
        await safe_answer(query, f"Interval must be {MIN_INTERVAL_MINUTES}–1440 min.", show_alert=True)
        return

    await update_user_config(user_id, interval_min=val)
    await safe_answer(query, f"✅ Interval set to {val} min")
    await set_interval_menu_callback(update, context)


async def set_interval_custom_init_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        await safe_answer(query, "⚠️ Premium required.", show_alert=True)
        return ConversationHandler.END
    await safe_answer(query)
    await render_screen(
        update,
        f"✏️ *Custom Interval*\n━━━━━━━━━━━━━━━━━━\nSend a number of minutes between `{MIN_INTERVAL_MINUTES}` and `1440`:",
        reply_markup=get_cancel_keyboard("set_interval_menu"),
    )
    return WAITING_CUSTOM_INTERVAL


async def receive_custom_interval(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        return ConversationHandler.END
    raw = (update.message.text or "").strip() if update.message else ""
    if not raw.isdigit():
        await update.message.reply_text("❌ Send digits only (e.g. `45`).", parse_mode="Markdown", reply_markup=get_cancel_keyboard("set_interval_menu"))
        return WAITING_CUSTOM_INTERVAL
    val = int(raw)
    if not (MIN_INTERVAL_MINUTES <= val <= 1440):
        await update.message.reply_text(
            f"❌ Must be between `{MIN_INTERVAL_MINUTES}` and `1440` minutes.",
            parse_mode="Markdown",
            reply_markup=get_cancel_keyboard("set_interval_menu"),
        )
        return WAITING_CUSTOM_INTERVAL

    await update_user_config(user_id, interval_min=val)
    await update.message.reply_text(
        f"✅ Interval updated to `{val} min`.",
        parse_mode="Markdown",
        reply_markup=get_interval_keyboard(val, MIN_INTERVAL_MINUTES),
    )
    return ConversationHandler.END


async def toggle_shuffle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        await safe_answer(query, "⚠️ Premium feature: upgrade to enable Shuffle.", show_alert=True)
        return
    config = await get_user_config(user_id)
    new_val = not bool(config.get("shuffle_mode"))
    await update_user_config(user_id, shuffle_mode=new_val)
    await safe_answer(query, f"🔀 Shuffle: {'ON' if new_val else 'OFF'}")
    await settings_menu_callback(update, context)


async def toggle_copymode_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        await safe_answer(query, "⚠️ Premium feature: upgrade to enable Copy Mode.", show_alert=True)
        return
    config = await get_user_config(user_id)
    new_val = not bool(config.get("copy_mode"))
    await update_user_config(user_id, copy_mode=new_val)
    await safe_answer(query, f"📄 Copy Mode: {'ON' if new_val else 'OFF'}")
    await settings_menu_callback(update, context)


async def set_sendmode_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        await safe_answer(query, "⚠️ Premium feature: Free tier uses Sequential mode.", show_alert=True)
        return
    await safe_answer(query)
    config = await get_user_config(user_id)
    current = (config.get("send_mode") or "sequential").lower()
    desc_lines = [f"• *{k.title()}:* {v}" for k, v in SEND_MODE_INFO.items()]
    text = (
        "🔄 *Send Mode*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Current:* `{current.title()}`\n\n"
        + "\n".join(desc_lines)
    )
    await render_screen(update, text, reply_markup=get_sendmode_keyboard(current))


async def set_sendmode_value_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        await safe_answer(query, "⚠️ Premium required.", show_alert=True)
        return
    mode = (query.data or "").split(":")[1] if ":" in (query.data or "") else ""
    if mode not in SEND_MODE_INFO:
        await safe_answer(query, "Invalid send mode.", show_alert=True)
        return
    await update_user_config(user_id, send_mode=mode)
    await safe_answer(query, f"✅ Send Mode: {mode.title()}")
    await set_sendmode_menu_callback(update, context)


async def set_responder_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    await safe_answer(query)
    plan, config = await asyncio.gather(get_plan(user_id), get_user_config(user_id))
    is_premium = get_plan_state(user_id, plan)["is_premium"]
    enabled = bool(config.get("auto_reply_enabled"))
    reply_text = (config.get("auto_reply_text") or "").strip() or "(default message)"
    note = "" if is_premium else "\n\n🔒 _Customizing reply text requires Premium._"
    text = (
        "🤖 *DM Auto-Responder*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Status:* {'🟢 ON' if enabled else '⚪ OFF'}\n\n"
        f"*Current Reply:*\n_{escape_markdown(reply_text[:400])}_"
        f"{note}"
    )
    await render_screen(update, text, reply_markup=get_responder_keyboard(enabled, is_premium))


async def responder_toggle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    config = await get_user_config(user_id)
    new_val = not bool(config.get("auto_reply_enabled"))
    await update_user_config(user_id, auto_reply_enabled=new_val)
    await safe_answer(query, f"🤖 Auto-Responder: {'ON' if new_val else 'OFF'}")
    await set_responder_menu_callback(update, context)


async def responder_edit_init_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        await safe_answer(query, "⚠️ Premium feature: upgrade to customize your auto-reply text.", show_alert=True)
        return ConversationHandler.END
    await safe_answer(query)
    await render_screen(
        update,
        "✏️ *Edit Auto-Reply Text*\n━━━━━━━━━━━━━━━━━━\nSend the message to reply automatically to incoming DMs (max 1000 chars):",
        reply_markup=get_cancel_keyboard("set_responder_menu"),
    )
    return WAITING_RESPONDER_TEXT


async def receive_responder_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    plan = await get_plan(user_id)
    if not get_plan_state(user_id, plan)["is_premium"]:
        return ConversationHandler.END
    raw = (update.message.text or "").strip() if update.message else ""
    if not raw or len(raw) > 1000:
        await update.message.reply_text("❌ Please send 1–1000 characters.", reply_markup=get_cancel_keyboard("set_responder_menu"))
        return WAITING_RESPONDER_TEXT

    await update_user_config(user_id, auto_reply_text=raw, auto_reply_enabled=True)
    await update.message.reply_text(
        "✅ *Auto-Responder Updated & Enabled!*\n━━━━━━━━━━━━━━━━━━\n"
        f"_{escape_markdown(raw[:400])}_",
        parse_mode="Markdown",
        reply_markup=get_responder_keyboard(True, True),
    )
    return ConversationHandler.END


async def toggle_notifications_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    cfg = await get_user_config(user_id)
    new_val = not bool(cfg.get("notify_enabled", True))
    await update_user_config(user_id, notify_enabled=new_val)
    await safe_answer(update.callback_query, f"🔔 Notifications: {'ON' if new_val else 'OFF'}")
    await settings_menu_callback(update, context)


async def toggle_mask_phones_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    cfg = await get_user_config(user_id)
    new_val = not bool(cfg.get("mask_phones", True))
    await update_user_config(user_id, mask_phones=new_val)
    await safe_answer(update.callback_query, f"🛡 Phone Masking: {'ON' if new_val else 'OFF'}")
    await settings_menu_callback(update, context)


async def set_timezone_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await safe_answer(update.callback_query)
    cfg = await get_user_config(update.effective_user.id)
    curr = cfg.get("timezone") or "Asia/Kolkata"
    rows = [
        [InlineKeyboardButton(f"{'✅ ' if tz == curr else ''}{label}", callback_data=f"set_tz:{tz}")]
        for tz, label in SUPPORTED_TIMEZONES
    ]
    rows.append([InlineKeyboardButton("🔙 Settings", callback_data="settings_menu"), InlineKeyboardButton("🏠 Home", callback_data="home")])
    await render_screen(
        update,
        f"🕒 *Timezone Preference*\n━━━━━━━━━━━━━━━━━━\n• *Current:* `{escape_markdown(curr)}`\n\nChoose your preferred timezone:",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def set_timezone_value_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    tz = (update.callback_query.data or "").split(":", 1)[1] if ":" in (update.callback_query.data or "") else ""
    valid = {t for t, _ in SUPPORTED_TIMEZONES}
    if tz not in valid:
        await safe_answer(update.callback_query, "Invalid timezone.", show_alert=True)
        return
    await update_user_config(update.effective_user.id, timezone=tz)
    await safe_answer(update.callback_query, f"✅ Timezone: {tz}")
    await set_timezone_menu_callback(update, context)


async def reset_defaults_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await safe_answer(update.callback_query)
    await render_screen(
        update,
        "♻️ *Restore Default Settings?*\n━━━━━━━━━━━━━━━━━━\nResets interval, delay gaps, shuffle, copy mode, send mode, notifications, privacy masking, and timezone to defaults.",
        reply_markup=get_confirm_keyboard("set_reset_x", "settings_menu", "✅ Restore", "❌ Cancel"),
    )


async def reset_defaults_exec_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    await update_user_config(
        user_id,
        interval_min=MIN_INTERVAL_MINUTES,
        group_gap=GROUP_GAP_SECONDS,
        message_gap=MESSAGE_GAP_SECONDS,
        shuffle_mode=False,
        copy_mode=False,
        send_mode="sequential",
        auto_reply_enabled=False,
        notify_enabled=True,
        mask_phones=True,
        timezone="Asia/Kolkata",
    )
    await safe_answer(update.callback_query, "♻️ Defaults restored!", show_alert=True)
    await settings_menu_callback(update, context)
