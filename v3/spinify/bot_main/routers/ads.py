"""Ads router — synced Saved Messages cache, text/media ad creator, Small Caps, drafts."""

from __future__ import annotations

from typing import Optional
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from spinify.bot_main import keyboards as kb
from spinify.bot_main.states import AdStates
from spinify.bot_main.ui import channel_join_kb, is_channel_member, render_card
from spinify.core.config import get_settings
from spinify.core.security import escape_html, make_user_stage_dir, sanitize_filename
from spinify.db.repositories import actions as actions_repo
from spinify.db.repositories import config as config_repo
from spinify.db.repositories import drafts as drafts_repo
from spinify.db.repositories import sessions as sessions_repo
from spinify.services.formatting import to_small_caps

router = Router(name="ads")


async def _active_phone(user_id: int) -> str | None:
    cfg = await config_repo.get_user_config(user_id)
    if cfg.get("selected_phone"):
        return cfg["selected_phone"]
    sessions = await sessions_repo.get_user_sessions(user_id, connected_only=True)
    return sessions[0]["phone"] if sessions else None


async def _render_ads_menu(call: CallbackQuery) -> None:
    uid = call.from_user.id
    cache = await actions_repo.get_ads_cache(uid)
    drafts = await drafts_repo.list_drafts(uid)
    cached_count = len((cache or {}).get("ads", []))
    has_ads = (cached_count + len(drafts)) > 0
    text = (
        f"<b>📝 My Ads</b>  ·  <code>{cached_count}</code> live\n\n"
        f"<blockquote>"
        f"<b>Synced Saved Ads</b>  <code>{cached_count}</code>\n"
        f"<b>Saved Drafts</b>      <code>{len(drafts)}</code>"
        f"</blockquote>\n\n"
        + ("<i>Create your first text or media ad — supports Small Caps preview.</i>" if not has_ads else "<i>Ads publish directly to your account's Saved Messages.</i>")
    )
    await render_card(call, text, reply_markup=kb.ads_menu_kb(has_ads=has_ads))


@router.callback_query(F.data == "ad:menu")
async def cb_menu(call: CallbackQuery, state: Optional[FSMContext] = None) -> None:
    if state is not None:
        await state.clear()
    await call.answer()
    await _render_ads_menu(call)


@router.callback_query(F.data == "ad:sync")
async def cb_sync(call: CallbackQuery) -> None:
    phone = await _active_phone(call.from_user.id)
    if not phone:
        await call.answer("Connect an account first!", show_alert=True)
        return
    await actions_repo.enqueue(call.from_user.id, "show_ads", phone=phone)
    await call.answer("Sync queued! Refresh Saved Ads in a few seconds.", show_alert=True)


@router.callback_query(F.data == "ad:saved")
async def cb_saved(call: CallbackQuery) -> None:
    await call.answer()
    cache = await actions_repo.get_ads_cache(call.from_user.id)
    ads = (cache or {}).get("ads", [])
    b = InlineKeyboardBuilder()
    lines = []
    for ad in ads[:12]:
        lines.append(f"• <code>#{ad['msg_id']}</code> {escape_html(ad.get('preview', '')[:65])}")
        b.row(InlineKeyboardButton(text=f"🗑 Delete #{ad['msg_id']}", callback_data=f"ad:del:{ad['msg_id']}"))
    b.row(InlineKeyboardButton(text="🔄 Sync Now", callback_data="ad:sync"))
    b.row(InlineKeyboardButton(text="⬅️ My Ads", callback_data="ad:menu"))
    text = "<b>📄 Synced Saved Ads</b>\n\n" + ("\n".join(lines) if lines else "<i>No synced ads yet. Tap Sync Now.</i>")
    await render_card(call, text, reply_markup=b.as_markup())


@router.callback_query(F.data.startswith("ad:del:"))
async def cb_del_ad(call: CallbackQuery) -> None:
    msg_id = int(call.data.split(":")[-1])
    phone = await _active_phone(call.from_user.id)
    if not phone:
        await call.answer("No account connected", show_alert=True)
        return
    await actions_repo.enqueue(call.from_user.id, "remove_ad", phone=phone, payload={"msg_id": msg_id})
    await call.answer(f"Queued removal of #{msg_id}", show_alert=True)


@router.callback_query(F.data == "ad:create")
async def cb_create(call: CallbackQuery, state: FSMContext) -> None:
    if not await is_channel_member(call.bot, call.from_user.id):
        s = get_settings()
        await call.answer("Join our channel first to set ads.", show_alert=True)
        await render_card(
            call,
            f"<b>📢 Join Required to Set Message</b>\n\n"
            f"Please join <b>@{escape_html(s.channel_username)}</b> to create or publish ads.",
            reply_markup=channel_join_kb(),
        )
        return
    await call.answer()
    await state.set_state(AdStates.create_content)
    await state.update_data(small_caps=False, replace=True, ad_text="", media_path=None)
    await render_card(
        call,
        "<b>➕ Create Advertisement</b>\n\n"
        "Send your ad text — or a photo/video/GIF/document with caption:",
    )


@router.callback_query(F.data == "nav:verify_join")
async def cb_verify_join_for_ad(call: CallbackQuery, state: FSMContext) -> None:
    if not await is_channel_member(call.bot, call.from_user.id):
        await call.answer("Please join the channel first!", show_alert=True)
        return
    await call.answer("Verified! You can set your ad now.")
    await state.set_state(AdStates.create_content)
    await state.update_data(small_caps=False, replace=True, ad_text="", media_path=None)
    await render_card(
        call,
        "<b>➕ Create Advertisement</b>\n\n"
        "Send your ad text — or a photo/video/GIF/document with caption:",
    )


@router.message(AdStates.create_content)
async def msg_create_content(message: Message, state: FSMContext) -> None:
    uid = message.from_user.id
    ad_text = (message.text or message.caption or "").strip()
    media_path = None

    file_obj = None
    ext = "bin"
    if message.photo:
        file_obj, ext = message.photo[-1], "jpg"
    elif message.video:
        file_obj, ext = message.video, "mp4"
    elif message.animation:
        file_obj, ext = message.animation, "mp4"
    elif message.document:
        file_obj = message.document
        ext = (message.document.file_name or "file.bin").rsplit(".", 1)[-1]

    if file_obj:
        stage_dir = make_user_stage_dir(get_settings().media_staging_dir, uid)
        target = stage_dir / sanitize_filename(f"ad_{message.message_id}.{ext}")
        await message.bot.download(file_obj, destination=target)
        media_path = str(target)

    if not ad_text and not media_path:
        await message.answer("⚠️ Send text or supported media.")
        return

    await state.update_data(ad_text=ad_text, media_path=media_path)
    preview = ad_text[:300] if ad_text else "[Media Attachment]"
    await message.answer(
        f"<b>Ad Preview</b>\n\n<blockquote>{escape_html(preview)}</blockquote>\n\n"
        f"Toggle options below and tap <b>Publish Ad</b>:",
        reply_markup=kb.ad_options_kb(small_caps=False, replace=True),
    )


@router.callback_query(F.data.startswith("ad:tog:"))
async def cb_toggle_opt(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    key = call.data.split(":")[-1]
    data = await state.get_data()
    sc = bool(data.get("small_caps", False))
    rep = bool(data.get("replace", True))
    if key == "sc":
        sc = not sc
    elif key == "rep":
        rep = not rep
    await state.update_data(small_caps=sc, replace=rep)
    raw_text = data.get("ad_text") or ""
    preview = to_small_caps(raw_text) if (sc and raw_text) else (raw_text or "[Media Attachment]")
    await render_card(
        call,
        f"<b>Ad Preview</b>\n\n<blockquote>{escape_html(preview[:300])}</blockquote>\n\n"
        f"Toggle options below and tap <b>Publish Ad</b>:",
        reply_markup=kb.ad_options_kb(small_caps=sc, replace=rep),
    )


@router.callback_query(F.data == "ad:publish")
async def cb_publish(call: CallbackQuery, state: FSMContext) -> None:
    if not await is_channel_member(call.bot, call.from_user.id):
        s = get_settings()
        await call.answer("Join our channel first to publish ads.", show_alert=True)
        await render_card(
            call,
            f"<b>📢 Join Required to Set Message</b>\n\n"
            f"Please join <b>@{escape_html(s.channel_username)}</b> before publishing.",
            reply_markup=channel_join_kb(),
        )
        return
    phone = await _active_phone(call.from_user.id)
    if not phone:
        await call.answer("Connect an account first!", show_alert=True)
        return
    data = await state.get_data()
    await actions_repo.enqueue(
        call.from_user.id,
        "set_ad",
        phone=phone,
        payload={
            "text": data.get("ad_text", ""),
            "media_path": data.get("media_path"),
            "small_caps": bool(data.get("small_caps", False)),
            "replace": bool(data.get("replace", True)),
        },
    )
    await state.clear()
    await call.answer("Ad queued for publishing!", show_alert=True)
    await render_card(call, "✅ Your ad is being published to Saved Messages.", reply_markup=kb.ads_menu_kb())


# ── Drafts ──────────────────────────────────────────────────────────────────

@router.callback_query(F.data == "ad:drafts")
async def cb_drafts(call: CallbackQuery) -> None:
    await call.answer()
    drafts = await drafts_repo.list_drafts(call.from_user.id)
    b = InlineKeyboardBuilder()
    b.row(InlineKeyboardButton(text="➕ New Draft", callback_data="ad:draft_new"))
    for d in drafts[:10]:
        b.row(InlineKeyboardButton(text=f"📝 {d['title'][:30]}", callback_data=f"ad:draft_view:{d['draft_id']}"))
    b.row(InlineKeyboardButton(text="⬅️ My Ads", callback_data="ad:menu"))
    await render_card(call, f"<b>📝 Ad Drafts ({len(drafts)})</b>", reply_markup=b.as_markup())


@router.callback_query(F.data == "ad:draft_new")
async def cb_draft_new(call: CallbackQuery, state: FSMContext) -> None:
    await call.answer()
    await state.set_state(AdStates.create_draft)
    await render_card(call, "<b>New Draft</b>\n\nSend the draft text to save:")


@router.message(AdStates.create_draft, F.text)
async def msg_draft_new(message: Message, state: FSMContext) -> None:
    d = await drafts_repo.create_draft(message.from_user.id, message.text or "")
    await state.clear()
    await message.answer(f"✅ Saved draft <code>{d['draft_id']}</code>.", reply_markup=kb.ads_menu_kb())


@router.callback_query(F.data.startswith("ad:draft_view:"))
async def cb_draft_view(call: CallbackQuery) -> None:
    await call.answer()
    did = call.data.split(":")[-1]
    d = await drafts_repo.get_draft(call.from_user.id, did)
    if not d:
        await render_card(call, "Draft not found.", reply_markup=kb.ads_menu_kb())
        return
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🚀 Publish", callback_data=f"ad:draft_pub:{did}"),
            InlineKeyboardButton(text="🗑 Delete", callback_data=f"ad:draft_del:{did}"),
        ],
        [InlineKeyboardButton(text="⬅️ Drafts", callback_data="ad:drafts")],
    ])
    await render_card(call, f"<b>Draft {did}</b>\n\n<blockquote>{escape_html(d['text'][:1200])}</blockquote>", reply_markup=markup)


@router.callback_query(F.data.startswith("ad:draft_pub:"))
async def cb_draft_pub(call: CallbackQuery) -> None:
    did = call.data.split(":")[-1]
    d = await drafts_repo.get_draft(call.from_user.id, did)
    phone = await _active_phone(call.from_user.id)
    if not d or not phone:
        await call.answer("Connect an account first!", show_alert=True)
        return
    await actions_repo.enqueue(
        call.from_user.id, "set_ad", phone=phone,
        payload={"text": d["text"], "small_caps": bool(d.get("small_caps")), "replace": True},
    )
    await call.answer("Draft queued for publishing!", show_alert=True)


@router.callback_query(F.data.startswith("ad:draft_del:"))
async def cb_draft_del(call: CallbackQuery) -> None:
    did = call.data.split(":")[-1]
    await drafts_repo.delete_draft(call.from_user.id, did)
    await call.answer("Draft deleted")
    await cb_drafts(call)


@router.callback_query(F.data == "ad:clear_confirm")
async def cb_clear_confirm(call: CallbackQuery) -> None:
    await call.answer()
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🗑 Yes, Clear Ads", callback_data="ad:clear_yes"), InlineKeyboardButton(text="✖️ Cancel", callback_data="ad:menu")]
    ])
    await render_card(call, "<b>Confirm Clear Saved Ads?</b>", reply_markup=markup)


@router.callback_query(F.data == "ad:clear_yes")
async def cb_clear_yes(call: CallbackQuery) -> None:
    phone = await _active_phone(call.from_user.id)
    if phone:
        await actions_repo.enqueue(call.from_user.id, "clear_ads", phone=phone)
    await call.answer("Clear ads queued!", show_alert=True)
    await _render_ads_menu(call)


@router.callback_query(F.data == "ad:wipe_confirm")
async def cb_wipe_confirm(call: CallbackQuery) -> None:
    await call.answer()
    markup = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💥 Yes, Wipe All", callback_data="ad:wipe_yes"), InlineKeyboardButton(text="✖️ Cancel", callback_data="ad:menu")]
    ])
    await render_card(call, "<b>⚠️ Wipe All Groups AND Saved Ads?</b>\nThis cannot be undone.", reply_markup=markup)


@router.callback_query(F.data == "ad:wipe_yes")
async def cb_wipe_yes(call: CallbackQuery) -> None:
    phone = await _active_phone(call.from_user.id)
    if phone:
        await actions_repo.enqueue(call.from_user.id, "clear_all", phone=phone)
    await call.answer("Wipe queued!", show_alert=True)
    await _render_ads_menu(call)
