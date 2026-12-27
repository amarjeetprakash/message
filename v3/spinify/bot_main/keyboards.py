"""Reusable 2-column executive inline keyboards for Main Bot."""

from __future__ import annotations

from typing import List, Optional

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from spinify.core.config import get_settings
from spinify.core.security import mask_phone


def _back_home(back_cb: Optional[str] = None) -> List[InlineKeyboardButton]:
    row = []
    if back_cb:
        row.append(InlineKeyboardButton(text="⬅️ Back", callback_data=back_cb))
    row.append(InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"))
    return row


def _cta_button(spec: dict) -> InlineKeyboardButton:
    if "url" in spec:
        return InlineKeyboardButton(text=spec["text"], url=spec["url"])
    return InlineKeyboardButton(text=spec["text"], callback_data=spec["callback_data"])


def home_kb(is_admin: bool = False, primary_cta: Optional[dict] = None) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if primary_cta:
        b.row(_cta_button(primary_cta))
    b.row(
        InlineKeyboardButton(text="📊 Dashboard", callback_data="nav:dash"),
        InlineKeyboardButton(text="📱 My Accounts", callback_data="acct:list"),
    )
    b.row(
        InlineKeyboardButton(text="👥 My Groups", callback_data="grp:menu"),
        InlineKeyboardButton(text="📝 My Ads", callback_data="ad:menu"),
    )
    b.row(
        InlineKeyboardButton(text="⚙️ Settings", callback_data="set:menu"),
        InlineKeyboardButton(text="📈 Analytics", callback_data="act:menu"),
    )
    b.row(
        InlineKeyboardButton(text="💎 Billing", callback_data="bill:menu"),
        InlineKeyboardButton(text="🎁 Referrals", callback_data="bill:referrals"),
    )
    b.row(InlineKeyboardButton(text="🆘 Help & Support", callback_data="sup:menu"))
    if is_admin:
        b.row(InlineKeyboardButton(text="🛡 Admin Panel", callback_data="adm:menu"))
    return b.as_markup()


def dash_kb(
    primary_cta: Optional[dict] = None,
    sessions: Optional[List[dict]] = None,
    selected_phone: Optional[str] = None,
    mask: bool = True,
) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if primary_cta:
        b.row(_cta_button(primary_cta))
    # Quick account switcher strip when user has 2+ accounts
    if sessions and len(sessions) > 1:
        pills = []
        for idx, sess in enumerate(sessions[:3]):
            ph = sess.get("phone", "")
            mark = "★ " if ph == selected_phone else ""
            short = mask_phone(ph, mask)
            pills.append(InlineKeyboardButton(text=f"{mark}{short}", callback_data=f"nav:dash_sel:{idx}"))
        b.row(*pills)
    b.row(
        InlineKeyboardButton(text="🔄 Refresh", callback_data="nav:dash"),
        InlineKeyboardButton(text="📱 Accounts", callback_data="acct:list"),
    )
    b.row(
        InlineKeyboardButton(text="👥 Groups", callback_data="grp:menu"),
        InlineKeyboardButton(text="📈 Analytics", callback_data="act:menu"),
    )
    b.row(*_back_home())
    return b.as_markup()


def accounts_kb(sessions: List[dict], selected_phone: Optional[str], mask: bool = True) -> InlineKeyboardMarkup:
    s = get_settings()
    b = InlineKeyboardBuilder()
    for idx, sess in enumerate(sessions):
        ph = sess.get("phone", "")
        active_mark = "★ " if ph == selected_phone else ""
        dot = "⏸" if sess.get("paused") else ("🟢" if sess.get("connected") else "🔴")
        b.row(InlineKeyboardButton(text=f"{active_mark}{dot} {mask_phone(ph, mask)}", callback_data=f"acct:view:{idx}"))
    b.row(InlineKeyboardButton(text="➕ Connect Account (Login Bot)", url=f"https://t.me/{s.login_bot_username}"))
    b.row(*_back_home())
    return b.as_markup()


def account_detail_kb(idx: int, paused: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="★ Set Active", callback_data=f"acct:select:{idx}"),
        InlineKeyboardButton(text="▶️ Resume" if paused else "⏸ Pause", callback_data=f"acct:toggle:{idx}"),
    )
    b.row(
        InlineKeyboardButton(text="🌐 Set Proxy", callback_data=f"acct:proxy:{idx}"),
        InlineKeyboardButton(text="🖼 Set PFP", callback_data=f"acct:pfp:{idx}"),
    )
    b.row(
        InlineKeyboardButton(text="🔁 Restart Worker", callback_data=f"acct:restart:{idx}"),
        InlineKeyboardButton(text="🔌 Disconnect", callback_data=f"acct:disc:{idx}"),
    )
    b.row(*_back_home("acct:list"))
    return b.as_markup()


def groups_menu_kb(has_groups: bool = True) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if not has_groups:
        b.row(InlineKeyboardButton(text="📥 Add Your First Group", callback_data="grp:add"))
        b.row(InlineKeyboardButton(text="📋 Bulk Import Links", callback_data="grp:import"))
        b.row(*_back_home())
        return b.as_markup()
    b.row(
        InlineKeyboardButton(text="➕ Add Group", callback_data="grp:add"),
        InlineKeyboardButton(text="📥 Bulk Import", callback_data="grp:import"),
    )
    b.row(
        InlineKeyboardButton(text="📋 All Groups", callback_data="grp:list:all:0"),
        InlineKeyboardButton(text="🟢 Active", callback_data="grp:list:active:0"),
    )
    b.row(
        InlineKeyboardButton(text="⏸ Paused", callback_data="grp:list:paused:0"),
        InlineKeyboardButton(text="⚠️ Failed", callback_data="grp:list:fail:0"),
    )
    b.row(
        InlineKeyboardButton(text="🔍 Search", callback_data="grp:search"),
        InlineKeyboardButton(text="🧹 Clean Dead", callback_data="grp:clean"),
    )
    b.row(
        InlineKeyboardButton(text="▶️ Resume All", callback_data="grp:resume_all"),
        InlineKeyboardButton(text="⏸ Pause All", callback_data="grp:pause_all"),
    )
    b.row(
        InlineKeyboardButton(text="📤 Export .txt", callback_data="grp:export"),
        InlineKeyboardButton(text="🗑 Clear All", callback_data="grp:clear_confirm"),
    )
    b.row(*_back_home())
    return b.as_markup()


def ads_menu_kb(has_ads: bool = True) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    if not has_ads:
        b.row(InlineKeyboardButton(text="📝 Create Your First Ad", callback_data="ad:create"))
        b.row(
            InlineKeyboardButton(text="🔄 Sync Saved", callback_data="ad:sync"),
            InlineKeyboardButton(text="📄 Drafts", callback_data="ad:drafts"),
        )
        b.row(*_back_home())
        return b.as_markup()
    b.row(
        InlineKeyboardButton(text="➕ Create Ad", callback_data="ad:create"),
        InlineKeyboardButton(text="🔄 Sync Saved", callback_data="ad:sync"),
    )
    b.row(
        InlineKeyboardButton(text="📄 Saved Ads", callback_data="ad:saved"),
        InlineKeyboardButton(text="📝 Drafts", callback_data="ad:drafts"),
    )
    b.row(
        InlineKeyboardButton(text="🗑 Clear Ads", callback_data="ad:clear_confirm"),
        InlineKeyboardButton(text="💥 Wipe Groups+Ads", callback_data="ad:wipe_confirm"),
    )
    b.row(*_back_home())
    return b.as_markup()


def ad_options_kb(small_caps: bool, replace: bool) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text=f"Small Caps: {'ON' if small_caps else 'OFF'}", callback_data="ad:tog:sc"),
        InlineKeyboardButton(text=f"Mode: {'Replace' if replace else 'Append'}", callback_data="ad:tog:rep"),
    )
    b.row(
        InlineKeyboardButton(text="✅ Publish Ad", callback_data="ad:publish"),
        InlineKeyboardButton(text="✖️ Cancel", callback_data="ad:menu"),
    )
    return b.as_markup()


def settings_menu_kb(cfg: dict) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text=f"⏱ Interval: {cfg.get('interval_min', 15)}m", callback_data="set:interval"),
        InlineKeyboardButton(text=f"⌛ Gaps: {cfg.get('group_gap_sec', 25)}s/{cfg.get('message_gap_sec', 120)}s", callback_data="set:gaps"),
    )
    b.row(
        InlineKeyboardButton(text=f"📡 Mode: {str(cfg.get('send_mode', 'sequential')).title()}", callback_data="set:mode"),
        InlineKeyboardButton(text=f"🔀 Shuffle: {'ON' if cfg.get('shuffle_mode') else 'OFF'}", callback_data="set:tog:shuffle_mode"),
    )
    b.row(
        InlineKeyboardButton(text=f"📋 Copy Mode: {'ON' if cfg.get('copy_mode') else 'OFF'}", callback_data="set:tog:copy_mode"),
        InlineKeyboardButton(text=f"🔥 Warm-up: {'ON' if cfg.get('warmup_mode') else 'OFF'}", callback_data="set:tog:warmup_mode"),
    )
    b.row(
        InlineKeyboardButton(text=f"🤖 Auto-Reply: {'ON' if cfg.get('auto_reply_enabled') else 'OFF'}", callback_data="set:autoreply"),
        InlineKeyboardButton(text=f"🔔 Alerts: {'ON' if cfg.get('notifications_enabled', True) else 'OFF'}", callback_data="set:tog:notifications_enabled"),
    )
    b.row(
        InlineKeyboardButton(text=f"🙈 Mask Phone: {'ON' if cfg.get('mask_phone', True) else 'OFF'}", callback_data="set:tog:mask_phone"),
        InlineKeyboardButton(text=f"🌍 TZ: {str(cfg.get('timezone', 'Asia/Kolkata')).split('/')[-1]}", callback_data="set:tz"),
    )
    b.row(InlineKeyboardButton(text="♻️ Restore Defaults", callback_data="set:reset"))
    b.row(*_back_home())
    return b.as_markup()


def activity_menu_kb(hours: int = 24) -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text=("• 24h •" if hours == 24 else "24h"), callback_data="act:range:24"),
        InlineKeyboardButton(text=("• 7d •" if hours == 168 else "7d"), callback_data="act:range:168"),
        InlineKeyboardButton(text=("• 30d •" if hours == 720 else "30d"), callback_data="act:range:720"),
    )
    b.row(
        InlineKeyboardButton(text="📋 Events", callback_data="act:events"),
        InlineKeyboardButton(text="⚠️ Failed Logs", callback_data="act:fails"),
    )
    b.row(
        InlineKeyboardButton(text="🩺 Health Check", callback_data="act:health"),
        InlineKeyboardButton(text="🧪 Test Send", callback_data="act:test_send"),
    )
    b.row(InlineKeyboardButton(text="📡 Action Queue", callback_data="act:queue"))
    b.row(*_back_home())
    return b.as_markup()


def billing_menu_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="🛒 Upgrade Plan", callback_data="bill:plans"),
        InlineKeyboardButton(text="🎟 Redeem Code", callback_data="bill:redeem"),
    )
    b.row(
        InlineKeyboardButton(text="🎁 Referrals", callback_data="bill:referrals"),
        InlineKeyboardButton(text="🧾 History", callback_data="bill:history"),
    )
    b.row(*_back_home())
    return b.as_markup()


def plans_list_kb() -> InlineKeyboardMarkup:
    s = get_settings()
    b = InlineKeyboardBuilder()
    keys = list(s.plan_prices.keys())
    for i in range(0, len(keys), 2):
        row = []
        for k in keys[i : i + 2]:
            label = s.plan_labels.get(k, k)
            price = s.plan_prices[k]
            row.append(InlineKeyboardButton(text=f"{label} — ₹{price}", callback_data=f"bill:buy:{k}"))
        b.row(*row)
    b.row(*_back_home("bill:menu"))
    return b.as_markup()


def support_menu_kb() -> InlineKeyboardMarkup:
    s = get_settings()
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="🆕 New Ticket", callback_data="sup:new"),
        InlineKeyboardButton(text="📂 My Tickets", callback_data="sup:list"),
    )
    b.row(
        InlineKeyboardButton(text="📖 Quick Tour", callback_data="sup:tour"),
        InlineKeyboardButton(text="❓ FAQ", callback_data="sup:faq"),
    )
    b.row(InlineKeyboardButton(text=f"💬 Contact {s.support_handle}", url=s.support_url))
    b.row(*_back_home())
    return b.as_markup()


def admin_menu_kb() -> InlineKeyboardMarkup:
    b = InlineKeyboardBuilder()
    b.row(
        InlineKeyboardButton(text="👥 Users", callback_data="adm:users:all:0"),
        InlineKeyboardButton(text="💎 Subscriptions", callback_data="adm:subs:active:0"),
    )
    b.row(
        InlineKeyboardButton(text="💰 Payments", callback_data="adm:payments:pending:0"),
        InlineKeyboardButton(text="🎫 Tickets", callback_data="adm:tickets:open:0"),
    )
    b.row(
        InlineKeyboardButton(text="📈 Group Limits", callback_data="adm:limits"),
        InlineKeyboardButton(text="⚙️ Global Cfg", callback_data="adm:global"),
    )
    b.row(
        InlineKeyboardButton(text="🎟 Promo Codes", callback_data="adm:codes"),
        InlineKeyboardButton(text="📢 Broadcast", callback_data="adm:broadcast"),
    )
    b.row(
        InlineKeyboardButton(text="🩺 System Health", callback_data="adm:system"),
        InlineKeyboardButton(text="📜 Audit Logs", callback_data="adm:audit"),
    )
    b.row(
        InlineKeyboardButton(text="📤 Export CSV", callback_data="adm:export_csv"),
        InlineKeyboardButton(text="🏠 Home", callback_data="nav:home"),
    )
    return b.as_markup()
