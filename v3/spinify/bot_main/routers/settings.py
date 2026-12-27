"""Settings router — interval, delay gaps, 5 send modes, warm-up, auto-reply, alerts, masking, TZ."""

from __future__ import annotations

from typing import Optional
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from spinify.bot_main import keyboards as kb
from spinify.bot_main.states import SettingsStates
from spinify.bot_main.ui import render_card
from spinify.core.config import get_settings
from spinify.core.security import escape_html
from spinify.db.repositories import config as config_repo
from spinify.engine.scheduling import SEND_MODES

router = Router(name="settings")

_TIMEZONES = ["Asia/Kolkata", "UTC", "Asia/Dubai", "Europe/London", "America/New_York"]


async def _render_settings_menu(call: CallbackQuery) -> None:
    cfg = await config_repo.get_user_config(call.from_user.id)
    text = (
        f"<b>⚙️ Campaign Settings</b>\n\n"
        f"<blockquote>"
        f"<b>Interval</b>     <code>{cfg.get('interval_min', 15)} min</code>\n"
        f"<b>Group Gap</b>    <code>{cfg.get('group_gap_sec', 25)}s</code>  |  <b>Msg Gap:</b> <code>{cfg.get('message_gap_sec', 120)}s</code>\n"
        f"<b>Send Mode</b>    <code>{cfg.get('send_mode', 'sequential')}</code>\n"
        f"<b>Warm-up</b>      {'ON (safer slower pacing)' if cfg.get('warmup_mode') else 'OFF'}\n"
        f"<b>Timezone</b>     <code>{cfg.get('timezone', 'Asia/Kolkata')}</code>"
        f"</blockquote>"
    )
    await render_card(call, text, reply_markup=kb.settings_menu_kb(cfg))


@router.callback_query(F.data == "set:menu")
async def cb_menu(call: CallbackQuery, state: Optional[FSMContext] = None) -> None:
    if state is not None:
        await state.clear()
    await call.answer()
    await _render_settings_menu(call)


@router.callback_query(F.data.startswith("set:tog:"))
async def cb_toggle(call: CallbackQuery) -> None:
    key = call.data.split(":")[-1]
    allowed = {"shuffle_mode", "copy_mode", "warmup_mode", "notifications_enabled", "mask_phone"}
    if key not in allowed:
        await call.answer()
        return
    cfg = await config_repo.get_user_config(call.from_user.id)
    await config_repo.update_user_config(call.from_user.id, **{key: not bool(cfg.get(key, False))})
    await call.answer("Updated!")
    await _render_settings_menu(call)


@router.callback_query(F.data == "set:interval")
async def cb_interval(call: CallbackQuery) -> None:
    await call.answer()
    b = InlineKeyboardBuilder()
    presets = [15, 20, 30, 45, 60, 120]
    for i in range(0, len(presets), 3):
        b.row(*[InlineKeyboardButton(text=f"{m}m", callback_data=f"set:int:{m}") for m in presets[i : i + 3]])
    b.row(InlineKeyboardButton(text="✏️ Custom Minutes", callback_data="set:int_custom"))
    b.row(InlineKeyboardButton(text="⬅️ Settings", callback_data="set:menu"))
    await render_card(call, "<b>⏱ Choose Send Interval</b>", reply_markup=b.as_markup())


@router.callback_query(F.data.startswith("set:int:"))
async def cb_set_interval(call: CallbackQuery) -> None:
    mins = max(get_settings().min_interval_minutes, int(call.data.split(":")[-1]))
    await config_repo.update_user_config(call.from_user.id, interval_min=mins)
    await call.answer(f"Interval set to {mins}m")
    await _render_settings_menu(call)


@router.callback_query(F.data == "set:int_custom")
async def cb_int_custom(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.set_state(SettingsStates.custom_interval)
    await render_card(call, f"Send custom interval in minutes (minimum <code>{get_settings().min_interval_minutes}</code>):")


@router.message(SettingsStates.custom_interval, F.text)
async def msg_int_custom(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer("Enter a valid number of minutes.")
        return
    mins = max(get_settings().min_interval_minutes, int(raw))
    cfg = await config_repo.update_user_config(message.from_user.id, interval_min=mins)
    await state.clear()
    await message.answer(f"✅ Interval set to <code>{mins}m</code>.", reply_markup=kb.settings_menu_kb(cfg))


@router.callback_query(F.data == "set:gaps")
async def cb_gaps(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.set_state(SettingsStates.custom_gaps)
    await render_card(
        call,
        "<b>⌛ Set Delay Gaps</b>\n\nSend two numbers separated by space: <code>group_gap msg_gap</code>\n"
        "Example: <code>30 150</code> (seconds)",
    )


@router.message(SettingsStates.custom_gaps, F.text)
async def msg_gaps(message: Message, state: FSMContext) -> None:
    parts = (message.text or "").split()
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        await message.answer("Format: <code>30 150</code>")
        return
    gg = max(10, int(parts[0]))
    mg = max(30, int(parts[1]))
    cfg = await config_repo.update_user_config(message.from_user.id, group_gap_sec=gg, message_gap_sec=mg)
    await state.clear()
    await message.answer(f"✅ Gaps updated: <code>{gg}s / {mg}s</code>", reply_markup=kb.settings_menu_kb(cfg))


@router.callback_query(F.data == "set:mode")
async def cb_mode(call: CallbackQuery) -> None:
    await call.answer()
    b = InlineKeyboardBuilder()
    for m in SEND_MODES:
        b.row(InlineKeyboardButton(text=f"📡 {m.replace('_', ' ').title()}", callback_data=f"set:mode_set:{m}"))
    b.row(InlineKeyboardButton(text="⬅️ Settings", callback_data="set:menu"))
    await render_card(call, "<b>📡 Select Send Mode</b>", reply_markup=b.as_markup())


@router.callback_query(F.data.startswith("set:mode_set:"))
async def cb_mode_set(call: CallbackQuery) -> None:
    mode = call.data.split(":")[-1]
    if mode in SEND_MODES:
        await config_repo.update_user_config(call.from_user.id, send_mode=mode)
        await call.answer(f"Mode: {mode}")
    await _render_settings_menu(call)


@router.callback_query(F.data == "set:tz")
async def cb_tz(call: CallbackQuery) -> None:
    await call.answer()
    b = InlineKeyboardBuilder()
    for tz in _TIMEZONES:
        b.row(InlineKeyboardButton(text=tz, callback_data=f"set:tz_set:{tz}"))
    b.row(InlineKeyboardButton(text="⬅️ Settings", callback_data="set:menu"))
    await render_card(call, "<b>🌍 Select Timezone</b>", reply_markup=b.as_markup())


@router.callback_query(F.data.startswith("set:tz_set:"))
async def cb_tz_set(call: CallbackQuery) -> None:
    tz = call.data.split(":", 2)[-1]
    await config_repo.update_user_config(call.from_user.id, timezone=tz)
    await call.answer(f"Timezone: {tz}")
    await _render_settings_menu(call)


async def _render_autoreply(call: CallbackQuery) -> None:
    cfg = await config_repo.get_user_config(call.from_user.id)
    en = bool(cfg.get("auto_reply_enabled"))
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="Turn OFF" if en else "Turn ON", callback_data="set:ar_tog"),
        InlineKeyboardButton(text="✏️ Edit Text", callback_data="set:ar_edit"),
    )
    b.row(InlineKeyboardButton(text="⬅️ Settings", callback_data="set:menu"))
    await render_card(
        call,
        f"<b>🤖 DM Auto-Responder</b>\n\nStatus: <b>{'ON' if en else 'OFF'}</b>\n"
        f"<blockquote>{escape_html(cfg.get('auto_reply_text', '')[:500])}</blockquote>",
        reply_markup=b.as_markup(),
    )


@router.callback_query(F.data == "set:autoreply")
async def cb_autoreply(call: CallbackQuery) -> None:
    await call.answer()
    await _render_autoreply(call)


@router.callback_query(F.data == "set:ar_tog")
async def cb_ar_tog(call: CallbackQuery) -> None:
    cfg = await config_repo.get_user_config(call.from_user.id)
    new_en = not bool(cfg.get("auto_reply_enabled"))
    await config_repo.update_user_config(call.from_user.id, auto_reply_enabled=new_en)
    await call.answer(f"Auto-Reply: {'ON' if new_en else 'OFF'}")
    await _render_autoreply(call)


@router.callback_query(F.data == "set:ar_edit")
async def cb_ar_edit(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.set_state(SettingsStates.auto_reply_text)
    await render_card(call, "Send the new DM auto-reply message:")


@router.message(SettingsStates.auto_reply_text, F.text)
async def msg_ar_edit(message: Message, state: FSMContext) -> None:
    cfg = await config_repo.update_user_config(message.from_user.id, auto_reply_text=(message.text or "").strip()[:1000])
    await state.clear()
    await message.answer("✅ Auto-reply text updated.", reply_markup=kb.settings_menu_kb(cfg))


@router.callback_query(F.data == "set:advanced")
async def cb_advanced(call: CallbackQuery) -> None:
    await call.answer()
    cfg = await config_repo.get_user_config(call.from_user.id)
    cap = int(cfg.get("daily_send_cap", get_settings().daily_send_cap_default))
    cap_lbl = f"{cap}/day" if cap > 0 else "Unlimited"
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text=f"🙈 Mask Phone: {'ON' if cfg.get('mask_phone', True) else 'OFF'}", callback_data="set:tog:mask_phone"),
        InlineKeyboardButton(text=f"🌍 TZ: {str(cfg.get('timezone', 'Asia/Kolkata')).split('/')[-1]}", callback_data="set:tz"),
    )
    b.row(
        InlineKeyboardButton(text=f"🛡 Daily Cap: {cap_lbl}", callback_data="set:daily_cap"),
        InlineKeyboardButton(text="♻️ Restore Defaults", callback_data="set:reset"),
    )
    b.row(
        InlineKeyboardButton(text="⬅️ Settings", callback_data="set:menu"),
        InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"),
    )
    await render_card(call, "<b>⚙️ Advanced Settings</b>\n\nPrivacy, timezone, daily anti-ban cap & defaults:", reply_markup=b.as_markup())


@router.callback_query(F.data == "set:daily_cap")
async def cb_daily_cap(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.set_state(SettingsStates.daily_cap)
    await render_card(call, "<b>🛡 Daily Send Cap (per account)</b>\n\nSend max messages per 24h (<code>0</code> for unlimited, recommended <code>150–300</code>):")


@router.message(SettingsStates.daily_cap, F.text)
async def msg_daily_cap(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer("Enter a number (e.g. <code>250</code> or <code>0</code> for unlimited).")
        return
    cap = max(0, min(5000, int(raw)))
    cfg = await config_repo.update_user_config(message.from_user.id, daily_send_cap=cap)
    await state.clear()
    label = f"{cap}/day" if cap > 0 else "Unlimited"
    await message.answer(f"✅ Daily send cap set to <code>{label}</code>.", reply_markup=kb.settings_menu_kb(cfg))


@router.callback_query(F.data == "set:reset")
async def cb_reset(call: CallbackQuery) -> None:
    await config_repo.reset_user_config(call.from_user.id)
    await call.answer("Defaults restored!")
    await _render_settings_menu(call)
