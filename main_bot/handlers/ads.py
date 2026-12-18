"""
Advertisement Management handler for Main Bot.
Supports TEXT and MEDIA (photo, video, GIF, document) ads directly inside Main Bot,
multi-account switching, real synced previews, and immediate inline result polling.
"""

import os
import asyncio
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes, ConversationHandler

from db.models import get_all_user_sessions
from models.bot_action import enqueue_bot_action, get_ads_preview_cache
from models.v2_features import (
    save_ad_draft,
    list_ad_drafts,
    get_ad_draft,
    update_ad_draft,
    delete_ad_draft,
)
from main_bot.utils.keyboards import (
    get_ads_menu_keyboard,
    get_ad_confirm_keyboard,
    get_ads_remove_list_keyboard,
    get_confirm_keyboard,
    get_cancel_keyboard,
    get_back_home_keyboard,
)
from main_bot.utils.ui import (
    safe_answer,
    render_screen,
    format_relative_time,
    get_active_phone,
    build_account_switcher_row,
    wait_and_render_action,
    cleanup_staged_file,
    AD_MEDIA_DIR,
    escape_markdown,
)
from shared.utils import to_small_caps

# Conversation state
WAITING_AD_TEXT = 20
WAITING_DRAFT_TEXT = 21
ADS_PER_PAGE = 6


def _clear_ad_draft(context, user_id: int):
    media_path = context.user_data.pop("ad_draft_media", None)
    if media_path:
        cleanup_staged_file(media_path, user_id, AD_MEDIA_DIR)
    context.user_data.pop("ad_draft_text", None)
    context.user_data.pop("ad_draft_media_label", None)


async def ads_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show Advertisement Management hub scoped to the active account."""
    query = update.callback_query
    user_id = update.effective_user.id
    await safe_answer(query)
    _clear_ad_draft(context, user_id)

    sessions = await get_all_user_sessions(user_id)
    if not sessions:
        text = (
            "📢 *Advertisement Manager*\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "⚪ No connected account yet.\n\n"
            "Connect your account first to create and manage ads."
        )
        await render_screen(update, text, reply_markup=get_ads_menu_keyboard(has_ads=False))
        return

    active_phone = get_active_phone(context, sessions)
    caches = await get_ads_preview_cache(user_id, phone=active_phone)
    all_ads = []
    synced_at = None
    for c in caches:
        if synced_at is None or (c.get("synced_at") and c["synced_at"] > synced_at):
            synced_at = c.get("synced_at")
        for ad in (c.get("ads") or []):
            all_ads.append({**ad, "phone": c.get("phone")})

    if all_ads:
        preview_lines = []
        for ad in all_ads[:5]:
            mid = ad.get("msg_id")
            prev = escape_markdown((ad.get("preview") or "Media")[:70])
            media_tag = " 📎" if ad.get("has_media") else ""
            preview_lines.append(f"• `#{mid}`{media_tag}: _{prev}_")
        if len(all_ads) > 5:
            preview_lines.append(f"_+{len(all_ads) - 5} more — tap Remove Ad to browse all_")
        ads_block = "\n".join(preview_lines)
        sync_label = format_relative_time(synced_at)
    else:
        ads_block = (
            "⚪ No ads synced yet for this account.\n"
            "Tap *Set / Add Ad* to create a text or media ad right here, or *Sync Saved Ads* to load existing ones."
        )
        sync_label = format_relative_time(synced_at) if synced_at else "Never"

    text = (
        "📢 *Advertisement Manager*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Account:* `{escape_markdown(active_phone or '')}`\n"
        f"• *Active Ads:* `{len(all_ads)}` · *Synced:* {sync_label}\n\n"
        f"{ads_block}"
    )
    kb = get_ads_menu_keyboard(has_ads=bool(all_ads))
    rows = list(kb.inline_keyboard)
    rows.insert(1, [InlineKeyboardButton("📝 Saved Drafts", callback_data="ad_drafts")])
    switcher = build_account_switcher_row(sessions, active_phone, "ads")
    if switcher:
        rows.insert(0, switcher)
    await render_screen(update, text, reply_markup=InlineKeyboardMarkup(rows))


async def ads_sync_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    sessions = await get_all_user_sessions(user_id)
    phone = get_active_phone(context, sessions)
    if not phone:
        await safe_answer(query, "⚠️ Connect an account first.", show_alert=True)
        return

    act = await enqueue_bot_action(user_id, "show_ads", phone=phone)
    await safe_answer(query, "🔄 Syncing ads…")
    await wait_and_render_action(
        update, act["action_id"], user_id, title="Sync Saved Ads", back_cb="ads_menu", phone=phone
    )


async def ad_add_init_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Start guided ad creation accepting text, photo, video, GIF, or document."""
    query = update.callback_query
    user_id = update.effective_user.id
    sessions = await get_all_user_sessions(user_id)
    phone = get_active_phone(context, sessions)
    if not phone:
        await safe_answer(query, "⚠️ Connect an account first.", show_alert=True)
        return ConversationHandler.END

    await safe_answer(query)
    context.user_data.setdefault("ad_draft_sc", False)
    context.user_data.setdefault("ad_draft_rp", True)
    text = (
        "➕ *Create / Set Ad*\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"• *Account:* `{escape_markdown(phone)}`\n\n"
        "Send your ad directly in this chat:\n"
        "• Text message\n"
        "• Photo, Video, GIF, or Document (with optional caption)\n\n"
        "You will see a preview before saving."
    )
    await render_screen(update, text, reply_markup=get_cancel_keyboard("ads_menu"))
    return WAITING_AD_TEXT


async def receive_ad_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Receive draft text or media ad and display confirmation preview."""
    user_id = update.effective_user.id
    msg = update.message
    if not msg:
        return WAITING_AD_TEXT

    media_path = None
    media_label = None
    raw_text = (msg.text or msg.caption or "").strip()

    # Handle direct media uploads inside Main Bot
    tg_media = None
    ext = ""
    if msg.photo:
        tg_media = msg.photo[-1]
        ext = ".jpg"
        media_label = "Photo"
    elif msg.video:
        tg_media = msg.video
        ext = ".mp4"
        media_label = "Video"
    elif msg.animation:
        tg_media = msg.animation
        ext = ".mp4"
        media_label = "GIF/Animation"
    elif msg.document:
        tg_media = msg.document
        orig = getattr(msg.document, "file_name", "") or ""
        ext = os.path.splitext(orig)[1][:10] or ".bin"
        media_label = f"Document ({orig[:24]})" if orig else "Document"

    if tg_media is not None:
        file_size = getattr(tg_media, "file_size", 0) or 0
        if file_size > 20 * 1024 * 1024:
            await msg.reply_text("❌ File too large for bot upload (max 20 MB).", reply_markup=get_cancel_keyboard("ads_menu"))
            return WAITING_AD_TEXT
        os.makedirs(AD_MEDIA_DIR, exist_ok=True)
        tg_file = await tg_media.get_file()
        safe_ext = "".join(c for c in ext if c.isalnum() or c == ".") or ".bin"
        media_path = os.path.join(AD_MEDIA_DIR, f"{user_id}_{tg_file.file_unique_id}{safe_ext}")
        await tg_file.download_to_drive(custom_path=media_path)

    if not raw_text and not media_path:
        await msg.reply_text("❌ Send text, photo, video, GIF, or document for your ad.", reply_markup=get_cancel_keyboard("ads_menu"))
        return WAITING_AD_TEXT
    if len(raw_text) > 3500:
        if media_path:
            cleanup_staged_file(media_path, user_id, AD_MEDIA_DIR)
        await msg.reply_text("❌ Ad text/caption is too long (max 3500 chars).", reply_markup=get_cancel_keyboard("ads_menu"))
        return WAITING_AD_TEXT

    # Clean up any previous draft file
    old_media = context.user_data.get("ad_draft_media")
    if old_media and old_media != media_path:
        cleanup_staged_file(old_media, user_id, AD_MEDIA_DIR)

    context.user_data["ad_draft_text"] = raw_text
    context.user_data["ad_draft_media"] = media_path
    context.user_data["ad_draft_media_label"] = media_label
    sc = bool(context.user_data.get("ad_draft_sc", False))
    rp = bool(context.user_data.get("ad_draft_rp", True))

    preview = to_small_caps(raw_text) if (sc and raw_text) else raw_text
    media_line = f"📎 *Attachment:* {escape_markdown(media_label)}\n\n" if media_label else ""
    body = escape_markdown(preview[:1000]) if preview else "_(no caption)_"

    await msg.reply_text(
        f"👀 *Ad Preview*\n━━━━━━━━━━━━━━━━━━\n{media_line}{body}\n━━━━━━━━━━━━━━━━━━\nAdjust options or tap *Save*:",
        parse_mode="Markdown",
        reply_markup=get_ad_confirm_keyboard(small_caps=sc, replace=rp),
    )
    return ConversationHandler.END


async def ad_option_toggle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    opt = (query.data or "").split(":")[1] if ":" in (query.data or "") else ""
    draft = context.user_data.get("ad_draft_text")
    media_label = context.user_data.get("ad_draft_media_label")
    if draft is None and not media_label:
        await safe_answer(query, "Draft expired — please create again.", show_alert=True)
        await ads_menu_callback(update, context)
        return

    if opt == "sc":
        context.user_data["ad_draft_sc"] = not bool(context.user_data.get("ad_draft_sc", False))
    elif opt == "rp":
        context.user_data["ad_draft_rp"] = not bool(context.user_data.get("ad_draft_rp", True))

    await safe_answer(query)
    sc = bool(context.user_data.get("ad_draft_sc", False))
    rp = bool(context.user_data.get("ad_draft_rp", True))
    preview = to_small_caps(draft or "") if (sc and draft) else (draft or "")
    media_line = f"📎 *Attachment:* {escape_markdown(media_label)}\n\n" if media_label else ""
    body = escape_markdown(preview[:1000]) if preview else "_(no caption)_"

    await render_screen(
        update,
        f"👀 *Ad Preview*\n━━━━━━━━━━━━━━━━━━\n{media_line}{body}\n━━━━━━━━━━━━━━━━━━\nAdjust options or tap *Save*:",
        reply_markup=get_ad_confirm_keyboard(small_caps=sc, replace=rp),
    )


async def ad_confirm_save_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    draft = context.user_data.get("ad_draft_text") or ""
    media_path = context.user_data.get("ad_draft_media")
    if not draft and not media_path:
        await safe_answer(query, "No draft found — start again.", show_alert=True)
        await ads_menu_callback(update, context)
        return

    sessions = await get_all_user_sessions(user_id)
    phone = get_active_phone(context, sessions)
    if not phone:
        await safe_answer(query, "⚠️ Connect an account first.", show_alert=True)
        return

    sc = bool(context.user_data.get("ad_draft_sc", False))
    rp = bool(context.user_data.get("ad_draft_rp", True))
    payload = {"text": draft, "small_caps": sc, "replace": rp}
    if media_path:
        payload["media_path"] = media_path

    act = await enqueue_bot_action(user_id, "set_ad", phone=phone, payload=payload)
    # Clear references (bridge deletes the staged file once uploaded)
    context.user_data.pop("ad_draft_text", None)
    context.user_data.pop("ad_draft_media", None)
    context.user_data.pop("ad_draft_media_label", None)

    await safe_answer(query, "✅ Saving ad…")
    await wait_and_render_action(
        update, act["action_id"], user_id, title="Save Advertisement", back_cb="ads_menu", phone=phone
    )


async def ads_remove_list_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    await safe_answer(query)
    try:
        page = max(0, int((query.data or "ads_rm_list:0").split(":")[1]))
    except (ValueError, IndexError):
        page = 0

    sessions = await get_all_user_sessions(user_id)
    active_phone = get_active_phone(context, sessions)
    caches = await get_ads_preview_cache(user_id, phone=active_phone)
    ads = [ad for c in caches for ad in (c.get("ads") or [])]
    if not ads:
        await render_screen(
            update,
            "🗑 *Remove Ad*\n━━━━━━━━━━━━━━━━━━\n⚪ No synced ads for this account. Tap *Sync Saved Ads* first.",
            reply_markup=get_ads_menu_keyboard(has_ads=False),
        )
        return

    total_pages = max(1, (len(ads) + ADS_PER_PAGE - 1) // ADS_PER_PAGE)
    page = min(page, total_pages - 1)
    chunk = ads[page * ADS_PER_PAGE : (page + 1) * ADS_PER_PAGE]
    await render_screen(
        update,
        f"🗑 *Remove Ad* (`{len(ads)}` total)\n━━━━━━━━━━━━━━━━━━\nSelect an ad to remove from `{escape_markdown(active_phone or '')}`:",
        reply_markup=get_ads_remove_list_keyboard(chunk, page, total_pages),
    )


async def ad_remove_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    msg_id = (query.data or "").split(":")[1] if ":" in (query.data or "") else ""
    if not msg_id.isdigit():
        await safe_answer(query, "Invalid ad ID.", show_alert=True)
        return
    await safe_answer(query)
    await render_screen(
        update,
        f"🗑 *Delete Ad #{msg_id}?*\n━━━━━━━━━━━━━━━━━━\nDelete ad `#{msg_id}` from your active account?",
        reply_markup=get_confirm_keyboard(f"ad_rm_x:{msg_id}", "ads_rm_list:0", "✅ Delete", "❌ Cancel"),
    )


async def ad_remove_exec_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    msg_id = (query.data or "").split(":")[1] if ":" in (query.data or "") else ""
    if not msg_id.isdigit():
        await safe_answer(query, "Invalid ad ID.", show_alert=True)
        return
    mid = int(msg_id)
    sessions = await get_all_user_sessions(user_id)
    target_phone = get_active_phone(context, sessions)
    # Match exact owning phone from saved_ads_cache if available
    caches = await get_ads_preview_cache(user_id)
    for c in caches:
        if any(ad.get("msg_id") == mid for ad in (c.get("ads") or [])):
            target_phone = c.get("phone") or target_phone
            break
    if not target_phone:
        await safe_answer(query, "⚠️ Connect an account first.", show_alert=True)
        return

    act = await enqueue_bot_action(user_id, "remove_ad", phone=target_phone, payload={"msg_id": mid})
    await safe_answer(query, f"🗑 Removing #{mid}…")
    await wait_and_render_action(
        update, act["action_id"], user_id, title=f"Remove Ad #{mid}", back_cb="ads_menu", phone=target_phone
    )


async def ads_clear_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await safe_answer(update.callback_query)
    sessions = await get_all_user_sessions(update.effective_user.id)
    phone = get_active_phone(context, sessions)
    await render_screen(
        update,
        f"⚠️ *Clear All Saved Ads?*\n━━━━━━━━━━━━━━━━━━\nDelete all ad messages on `{escape_markdown(phone or 'active account')}`?",
        reply_markup=get_confirm_keyboard("ads_clear_x", "ads_menu", "✅ Clear Ads", "❌ Cancel"),
    )


async def ads_clear_exec_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    sessions = await get_all_user_sessions(user_id)
    phone = get_active_phone(context, sessions)
    if not phone:
        await safe_answer(query, "⚠️ Connect an account first.", show_alert=True)
        return
    act = await enqueue_bot_action(user_id, "clear_ads", phone=phone)
    await safe_answer(query, "🧹 Clearing ads…")
    await wait_and_render_action(
        update, act["action_id"], user_id, title="Clear Saved Ads", back_cb="ads_menu", phone=phone
    )


async def wipe_all_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await safe_answer(update.callback_query)
    sessions = await get_all_user_sessions(update.effective_user.id)
    phone = get_active_phone(context, sessions)
    await render_screen(
        update,
        f"🧨 *Wipe Groups & Ads?*\n━━━━━━━━━━━━━━━━━━\nRemoves *ALL* target groups and clears all saved ads on `{escape_markdown(phone or 'active account')}`.\n\nThis cannot be undone.",
        reply_markup=get_confirm_keyboard("wipe_all_x", "ads_menu", "✅ Confirm Wipe", "❌ Cancel"),
    )


async def wipe_all_exec_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    sessions = await get_all_user_sessions(user_id)
    phone = get_active_phone(context, sessions)
    if not phone:
        from models.group import clear_user_groups
        removed = await clear_user_groups(user_id)
        await safe_answer(query, f"Cleared {removed} group(s) (no session for ads).", show_alert=True)
        await ads_menu_callback(update, context)
        return

    act = await enqueue_bot_action(user_id, "clear_all", phone=phone)
    await safe_answer(query, "🧨 Wiping groups & ads…")
    await wait_and_render_action(
        update, act["action_id"], user_id, title="Full Wipe", back_cb="ads_menu", phone=phone
    )


# ── PERSISTENT AD DRAFTS (MongoDB-backed) ───────────────────────────────────

async def ad_drafts_list_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    await safe_answer(query)
    drafts = await list_ad_drafts(user_id)
    rows = []
    for d in drafts[:10]:
        rows.append([InlineKeyboardButton(f"📝 {d['title'][:28]}", callback_data=f"ad_dv:{d['draft_id']}")])
    rows.append([InlineKeyboardButton("➕ New Draft", callback_data="ad_dnew")])
    rows.append([InlineKeyboardButton("🔙 Ads Menu", callback_data="ads_menu"), InlineKeyboardButton("🏠 Home", callback_data="home")])
    text = f"📝 *Saved Ad Drafts* (`{len(drafts)}`)\n━━━━━━━━━━━━━━━━━━\n" + ("Tap a draft to preview, edit, publish, or delete:" if drafts else "⚪ No saved drafts yet.")
    await render_screen(update, text, reply_markup=InlineKeyboardMarkup(rows))


async def ad_draft_new_init_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await safe_answer(update.callback_query)
    context.user_data.pop("editing_draft_id", None)
    await render_screen(
        update,
        "📝 *New Ad Draft*\n━━━━━━━━━━━━━━━━━━\nSend the draft text you want to save:",
        reply_markup=get_cancel_keyboard("ad_drafts"),
    )
    return WAITING_DRAFT_TEXT


async def ad_draft_edit_init_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    did = (query.data or "").split(":")[1] if ":" in (query.data or "") else ""
    d = await get_ad_draft(user_id, did)
    if not d:
        await safe_answer(query, "Draft not found.", show_alert=True)
        return ConversationHandler.END
    context.user_data["editing_draft_id"] = did
    await safe_answer(query)
    await render_screen(
        update,
        f"✏️ *Edit Draft `{did}`*\n━━━━━━━━━━━━━━━━━━\nSend the updated text:",
        reply_markup=get_cancel_keyboard(f"ad_dv:{did}"),
    )
    return WAITING_DRAFT_TEXT


async def receive_draft_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    raw = (update.message.text or "").strip() if update.message else ""
    if not raw or len(raw) > 3500:
        await update.message.reply_text("❌ Send 1–3500 characters.", reply_markup=get_cancel_keyboard("ad_drafts"))
        return WAITING_DRAFT_TEXT
    edit_id = context.user_data.pop("editing_draft_id", None)
    if edit_id:
        await update_ad_draft(user_id, edit_id, raw)
        did = edit_id
        msg = f"✅ Updated draft `{did}`."
    else:
        d = await save_ad_draft(user_id, raw)
        did = d["draft_id"]
        msg = f"✅ Saved new draft `{did}`."
    await update.message.reply_text(
        msg,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("👀 Open Draft", callback_data=f"ad_dv:{did}")],
            [InlineKeyboardButton("📝 All Drafts", callback_data="ad_drafts")],
        ]),
    )
    return ConversationHandler.END


async def ad_draft_view_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    did = (query.data or "").split(":")[1] if ":" in (query.data or "") else ""
    d = await get_ad_draft(user_id, did)
    if not d:
        await safe_answer(query, "Draft not found.", show_alert=True)
        await ad_drafts_list_callback(update, context)
        return
    await safe_answer(query)
    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("🚀 Publish to Active Account", callback_data=f"ad_dpub:{did}")],
        [
            InlineKeyboardButton("✏️ Edit", callback_data=f"ad_ded:{did}"),
            InlineKeyboardButton("🗑 Delete", callback_data=f"ad_ddel:{did}"),
        ],
        [InlineKeyboardButton("🔙 Drafts", callback_data="ad_drafts"), InlineKeyboardButton("🏠 Home", callback_data="home")],
    ])
    await render_screen(
        update,
        f"📝 *Draft `{did}`*\n━━━━━━━━━━━━━━━━━━\n{escape_markdown(d['text'][:1500])}",
        reply_markup=kb,
    )


async def ad_draft_publish_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    did = (query.data or "").split(":")[1] if ":" in (query.data or "") else ""
    d = await get_ad_draft(user_id, did)
    if not d:
        await safe_answer(query, "Draft not found.", show_alert=True)
        return
    sessions = await get_all_user_sessions(user_id)
    phone = get_active_phone(context, sessions)
    if not phone:
        await safe_answer(query, "⚠️ Connect an account first.", show_alert=True)
        return
    act = await enqueue_bot_action(user_id, "set_ad", phone=phone, payload={"text": d["text"], "small_caps": d.get("small_caps", False), "replace": True})
    await safe_answer(query, "🚀 Publishing draft…")
    await wait_and_render_action(update, act["action_id"], user_id, title=f"Publish Draft {did}", back_cb="ad_drafts", phone=phone)


async def ad_draft_delete_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = update.effective_user.id
    did = (query.data or "").split(":")[1] if ":" in (query.data or "") else ""
    await delete_ad_draft(user_id, did)
    await safe_answer(query, "🗑 Draft deleted.", show_alert=True)
    await ad_drafts_list_callback(update, context)
