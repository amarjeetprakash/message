"""
Redesigned inline keyboard builders for Main Bot (SaaS Control Panel).
All callback_data values are kept compact and strictly under Telegram's 64-byte limit.
"""

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from config import LOGIN_BOT_USERNAME, CHANNEL_USERNAME, SUPPORT_URL, LOG_CHANNEL_URL


# ══════════════════════════════════════════════════════════════════════════════
#  HOME & NAVIGATION
# ══════════════════════════════════════════════════════════════════════════════

def get_welcome_keyboard(is_owner: bool = False) -> InlineKeyboardMarkup:
    """Clean symmetrical 2-column grid Home menu."""
    keyboard = [
        [
            InlineKeyboardButton("📊 Dashboard", callback_data="dashboard"),
            InlineKeyboardButton("📱 Accounts", callback_data="accounts_list"),
        ],
        [
            InlineKeyboardButton("👥 Groups", callback_data="groups_menu"),
            InlineKeyboardButton("📢 Ads", callback_data="ads_menu"),
        ],
        [
            InlineKeyboardButton("⚙️ Settings", callback_data="settings_menu"),
            InlineKeyboardButton("📈 Activity", callback_data="activity_menu"),
        ],
        [
            InlineKeyboardButton("💎 Plan", callback_data="my_plan"),
            InlineKeyboardButton("👤 Profile", callback_data="profile"),
        ],
        [
            InlineKeyboardButton("❓ Help", callback_data="help:start"),
            InlineKeyboardButton("💬 Support", url=SUPPORT_URL),
        ],
    ]
    if is_owner:
        keyboard.append([
            InlineKeyboardButton("📣 Updates", url=LOG_CHANNEL_URL),
            InlineKeyboardButton("🛠 Admin", callback_data="admin"),
        ])
    else:
        keyboard.append([
            InlineKeyboardButton("📣 Updates", url=LOG_CHANNEL_URL),
        ])
    return InlineKeyboardMarkup(keyboard)


def get_dashboard_keyboard(is_premium: bool = False, has_connected: bool = False, all_paused: bool = False) -> InlineKeyboardMarkup:
    """Real-time Dashboard hub keyboard."""
    pause_label = "▶️ Resume All" if all_paused else "⏸ Pause All"
    top_row = [
        InlineKeyboardButton(pause_label, callback_data="toggle_pause_all"),
        InlineKeyboardButton("🔄 Refresh", callback_data="dashboard"),
    ]
    if not has_connected:
        top_row = [
            InlineKeyboardButton("➕ Add Account", callback_data="add_account"),
            InlineKeyboardButton("🔄 Refresh", callback_data="dashboard"),
        ]
    keyboard = [
        top_row,
        [
            InlineKeyboardButton("👥 Groups", callback_data="groups_menu"),
            InlineKeyboardButton("📢 Ads", callback_data="ads_menu"),
        ],
        [
            InlineKeyboardButton("⚙️ Settings", callback_data="settings_menu"),
            InlineKeyboardButton("📈 Activity", callback_data="activity_menu"),
        ],
        [
            InlineKeyboardButton("📱 Accounts", callback_data="accounts_list"),
            InlineKeyboardButton("💎 My Plan" if is_premium else "💎 Upgrade", callback_data="my_plan"),
        ],
        [
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ]
    return InlineKeyboardMarkup(keyboard)


# Legacy aliases preserved for backward compatibility
def get_premium_dashboard_keyboard() -> InlineKeyboardMarkup:
    return get_dashboard_keyboard(is_premium=True, has_connected=True)


def get_free_dashboard_keyboard() -> InlineKeyboardMarkup:
    return get_dashboard_keyboard(is_premium=False, has_connected=True)


def get_back_home_keyboard(back_cb: str = "dashboard", back_label: str = "🔙 Back") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(back_label, callback_data=back_cb),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


def get_home_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🏠 Home", callback_data="home")],
    ])


def get_cancel_keyboard(cancel_cb: str = "dashboard", label: str = "❌ Cancel") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(label, callback_data=cancel_cb)],
    ])


def get_confirm_keyboard(confirm_cb: str, cancel_cb: str, confirm_label: str = "✅ Confirm", cancel_label: str = "❌ Cancel") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(confirm_label, callback_data=confirm_cb),
            InlineKeyboardButton(cancel_label, callback_data=cancel_cb),
        ],
    ])


def get_action_status_keyboard(action_id: str, back_cb: str = "activity_menu") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔄 Refresh Status", callback_data=f"act_st:{action_id}"),
        ],
        [
            InlineKeyboardButton("🔙 Back", callback_data=back_cb),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


# ══════════════════════════════════════════════════════════════════════════════
#  ACCOUNT MANAGEMENT
# ══════════════════════════════════════════════════════════════════════════════

def get_add_account_keyboard() -> InlineKeyboardMarkup:
    login_clean = (LOGIN_BOT_USERNAME or "spinifyLoginbot").lstrip("@")
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🚀 Open Login Bot", url=f"https://t.me/{login_clean}")],
        [
            InlineKeyboardButton("📱 My Accounts", callback_data="accounts_list"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


def get_account_selection_keyboard(sessions: list) -> InlineKeyboardMarkup:
    keyboard = []
    for idx, s in enumerate(sessions):
        phone = s.get("phone", "Unknown")
        status = "🟢" if s.get("connected") else "🔴"
        score = s.get("health_score")
        badge = f" ({score}%)" if isinstance(score, (int, float)) else ""
        keyboard.append([
            InlineKeyboardButton(f"{status} {phone}{badge}", callback_data=f"manage_acc_i:{idx}")
        ])
    keyboard.append([
        InlineKeyboardButton("➕ Add Account", callback_data="add_account"),
        InlineKeyboardButton("🔄 Refresh", callback_data="accounts_list"),
    ])
    keyboard.append([
        InlineKeyboardButton("🏠 Home", callback_data="home"),
    ])
    return InlineKeyboardMarkup(keyboard)


def get_manage_account_keyboard(idx: int, has_active_groups: bool = True, is_paid: bool = False) -> InlineKeyboardMarkup:
    toggle_btn = (
        InlineKeyboardButton("⏸ Pause Groups", callback_data=f"acc_pause:{idx}")
        if has_active_groups
        else InlineKeyboardButton("▶️ Resume Groups", callback_data=f"acc_resume:{idx}")
    )
    keyboard = [
        [
            toggle_btn,
            InlineKeyboardButton("🔄 Restart Worker", callback_data=f"acc_restart:{idx}"),
        ],
        [
            InlineKeyboardButton("👥 Account Groups", callback_data=f"acc_groups:{idx}"),
            InlineKeyboardButton("🔄 Refresh", callback_data=f"manage_acc_i:{idx}"),
        ],
    ]
    if not is_paid:
        keyboard.append([
            InlineKeyboardButton("🖼 Update Promo PFP", callback_data=f"acc_pfp:{idx}"),
        ])
    keyboard.extend([
        [InlineKeyboardButton("🔌 Disconnect Account", callback_data=f"disc_acc_i:{idx}")],
        [
            InlineKeyboardButton("🔙 Accounts", callback_data="accounts_list"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])
    return InlineKeyboardMarkup(keyboard)


def get_confirm_disconnect_keyboard(target: str, is_index: bool = True) -> InlineKeyboardMarkup:
    confirm_cb = f"conf_disc_i:{target}" if is_index else f"confirm_disconnect:{target}"
    cancel_cb = f"manage_acc_i:{target}" if is_index else f"manage_account:{target}"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Yes, Disconnect", callback_data=confirm_cb)],
        [InlineKeyboardButton("❌ Cancel", callback_data=cancel_cb)],
    ])


# ══════════════════════════════════════════════════════════════════════════════
#  GROUP MANAGEMENT
# ══════════════════════════════════════════════════════════════════════════════

def get_groups_menu_keyboard(active_count: int = 0, paused_count: int = 0, is_premium: bool = False) -> InlineKeyboardMarkup:
    pause_btn = (
        InlineKeyboardButton("⏸ Pause All", callback_data="grp_pause_all")
        if active_count > 0
        else InlineKeyboardButton("▶️ Resume All", callback_data="grp_resume_all")
    )
    rm_paused_label = "🗑 Rm Paused" if is_premium else "🗑 Rm Paused 🔒"
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📋 Browse Groups", callback_data="grp_list:all:0"),
            InlineKeyboardButton("➕ Add Group", callback_data="grp_add_init"),
        ],
        [
            InlineKeyboardButton("📥 Bulk Import", callback_data="grp_import_init"),
            InlineKeyboardButton("📁 Folders", callback_data="grp_folder_menu"),
        ],
        [
            pause_btn,
            InlineKeyboardButton("🧹 Clean (DB)", callback_data="clean_groups"),
        ],
        [
            InlineKeyboardButton("🔍 Live Clean", callback_data="clean_groups_live"),
            InlineKeyboardButton(rm_paused_label, callback_data="grp_rmpaused_c"),
        ],
        [
            InlineKeyboardButton("📤 Export .txt", callback_data="grp_export"),
            InlineKeyboardButton("⚠️ Clear All", callback_data="grp_clear_c"),
        ],
        [
            InlineKeyboardButton("🔄 Refresh", callback_data="groups_menu"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


def get_groups_list_keyboard(groups: list, filter_type: str, page: int, total_pages: int) -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton(f"{'• ' if filter_type == 'all' else ''}All", callback_data="grp_list:all:0"),
            InlineKeyboardButton(f"{'• ' if filter_type == 'active' else ''}Active", callback_data="grp_list:active:0"),
            InlineKeyboardButton(f"{'• ' if filter_type == 'paused' else ''}Paused", callback_data="grp_list:paused:0"),
            InlineKeyboardButton(f"{'• ' if filter_type == 'failing' else ''}Fail", callback_data="grp_list:failing:0"),
        ]
    ]
    for idx, g in enumerate(groups):
        title = (g.get("chat_title") or "Group")[:28]
        icon = "🟢" if g.get("enabled", True) else ("⚠️" if g.get("first_fail_at") else "⏸")
        abs_idx = page * 8 + idx
        keyboard.append([
            InlineKeyboardButton(f"{icon} {title}", callback_data=f"grp_v:{filter_type}:{page}:{abs_idx}")
        ])

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀ Prev", callback_data=f"grp_list:{filter_type}:{page-1}"))
    nav.append(InlineKeyboardButton(f"{page+1}/{max(total_pages, 1)}", callback_data="noop"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("Next ▶", callback_data=f"grp_list:{filter_type}:{page+1}"))
    keyboard.append(nav)
    keyboard.append([
        InlineKeyboardButton("🔙 Groups", callback_data="groups_menu"),
        InlineKeyboardButton("🏠 Home", callback_data="home"),
    ])
    return InlineKeyboardMarkup(keyboard)


def get_group_detail_keyboard(chat_id: int, enabled: bool, filter_type: str = "all", page: int = 0) -> InlineKeyboardMarkup:
    toggle_label = "⏸ Pause Group" if enabled else "▶️ Resume Group"
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(toggle_label, callback_data=f"grp_t:{chat_id}:{filter_type}:{page}"),
            InlineKeyboardButton("🗑 Remove", callback_data=f"grp_rm_c:{chat_id}:{filter_type}:{page}"),
        ],
        [
            InlineKeyboardButton("🔙 Back to List", callback_data=f"grp_list:{filter_type}:{page}"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


def get_folder_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📋 List My Folders", callback_data="grp_folders_list")],
        [InlineKeyboardButton("➕ Join Folder / Addlist", callback_data="grp_folder_add_init")],
        [
            InlineKeyboardButton("🔙 Groups", callback_data="groups_menu"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


# ══════════════════════════════════════════════════════════════════════════════
#  ADVERTISEMENT MANAGEMENT
# ══════════════════════════════════════════════════════════════════════════════

def get_ads_menu_keyboard(has_ads: bool = False) -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton("🔄 Sync Saved Ads", callback_data="ads_sync"),
            InlineKeyboardButton("➕ Set / Add Ad", callback_data="ad_add_init"),
        ],
    ]
    if has_ads:
        keyboard.append([
            InlineKeyboardButton("🗑 Remove Ad", callback_data="ads_rm_list:0"),
            InlineKeyboardButton("⚠️ Clear All Ads", callback_data="ads_clear_c"),
        ])
    else:
        keyboard.append([
            InlineKeyboardButton("⚠️ Clear All Ads", callback_data="ads_clear_c"),
        ])
    keyboard.extend([
        [InlineKeyboardButton("🧨 Wipe Groups + Ads", callback_data="wipe_all_c")],
        [
            InlineKeyboardButton("🔄 Refresh", callback_data="ads_menu"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])
    return InlineKeyboardMarkup(keyboard)


def get_ad_confirm_keyboard(small_caps: bool, replace: bool) -> InlineKeyboardMarkup:
    sc_label = "✅ Small Caps: ON" if small_caps else "⬜ Small Caps: OFF"
    rp_label = "♻️ Replace Existing" if replace else "➕ Keep & Append"
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(sc_label, callback_data="ad_opt:sc"),
            InlineKeyboardButton(rp_label, callback_data="ad_opt:rp"),
        ],
        [
            InlineKeyboardButton("✅ Save Ad", callback_data="ad_confirm_save"),
        ],
        [
            InlineKeyboardButton("✏️ Edit Text", callback_data="ad_add_init"),
            InlineKeyboardButton("❌ Cancel", callback_data="ads_menu"),
        ],
    ])


def get_ads_remove_list_keyboard(ads: list, page: int, total_pages: int) -> InlineKeyboardMarkup:
    keyboard = []
    for ad in ads:
        msg_id = ad.get("msg_id")
        preview = (ad.get("preview") or "Media")[:26]
        keyboard.append([
            InlineKeyboardButton(f"🗑 #{msg_id} — {preview}", callback_data=f"ad_rm_c:{msg_id}")
        ])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀ Prev", callback_data=f"ads_rm_list:{page-1}"))
    nav.append(InlineKeyboardButton(f"{page+1}/{max(total_pages, 1)}", callback_data="noop"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("Next ▶", callback_data=f"ads_rm_list:{page+1}"))
    keyboard.append(nav)
    keyboard.append([
        InlineKeyboardButton("🔙 Ads Menu", callback_data="ads_menu"),
        InlineKeyboardButton("🏠 Home", callback_data="home"),
    ])
    return InlineKeyboardMarkup(keyboard)


# ══════════════════════════════════════════════════════════════════════════════
#  SETTINGS
# ══════════════════════════════════════════════════════════════════════════════

def get_settings_menu_keyboard(config: dict, is_premium: bool) -> InlineKeyboardMarkup:
    lock = "" if is_premium else " 🔒"
    shuffle_on = bool(config.get("shuffle_mode"))
    copy_on = bool(config.get("copy_mode"))
    reply_on = bool(config.get("auto_reply_enabled"))
    interval = config.get("interval_min", 15) if is_premium else 20
    send_mode = (config.get("send_mode") or "sequential").title() if is_premium else "Sequential"

    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(f"⏱ Interval ({interval}m){lock}", callback_data="set_interval_menu"),
            InlineKeyboardButton(f"⏳ Delay Gaps{lock}", callback_data="manage_gaps"),
        ],
        [
            InlineKeyboardButton(f"🔀 Shuffle: {'ON' if shuffle_on else 'OFF'}{lock}", callback_data="toggle_shuffle"),
            InlineKeyboardButton(f"📄 Copy: {'ON' if copy_on else 'OFF'}{lock}", callback_data="toggle_copymode"),
        ],
        [
            InlineKeyboardButton(f"🔄 Mode: {send_mode}{lock}", callback_data="set_sendmode_menu"),
        ],
        [
            InlineKeyboardButton(f"🤖 Auto-Responder: {'ON' if reply_on else 'OFF'}", callback_data="set_responder_menu"),
        ],
        [
            InlineKeyboardButton("🔄 Refresh", callback_data="settings_menu"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


def get_interval_keyboard(current: int, min_val: int = 15) -> InlineKeyboardMarkup:
    presets = [15, 20, 30, 45, 60, 120]
    presets = [p for p in presets if p >= min_val]
    rows = []
    for i in range(0, len(presets), 3):
        rows.append([
            InlineKeyboardButton(f"{'✅ ' if p == current else ''}{p}m", callback_data=f"set_int:{p}")
            for p in presets[i:i+3]
        ])
    rows.append([InlineKeyboardButton("✏️ Custom Minutes", callback_data="set_int_custom")])
    rows.append([
        InlineKeyboardButton("🔙 Settings", callback_data="settings_menu"),
        InlineKeyboardButton("🏠 Home", callback_data="home"),
    ])
    return InlineKeyboardMarkup(rows)


def get_manage_gaps_keyboard(group_gap: int = 25, msg_gap: int = 120, is_premium: bool = True) -> InlineKeyboardMarkup:
    if not is_premium:
        return InlineKeyboardMarkup([
            [InlineKeyboardButton("💎 Upgrade to Customize", callback_data="my_plan")],
            [
                InlineKeyboardButton("🔙 Settings", callback_data="settings_menu"),
                InlineKeyboardButton("🏠 Home", callback_data="home"),
            ],
        ])

    group_options = [15, 25, 40, 60]
    msg_options = [60, 120, 180, 240]
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("── Group Delay Gap ──", callback_data="noop")],
        [
            InlineKeyboardButton(f"{'✅ ' if g == group_gap else ''}{g}s", callback_data=f"set_gap:group:{g}")
            for g in group_options
        ],
        [InlineKeyboardButton("── Message Delay Gap ──", callback_data="noop")],
        [
            InlineKeyboardButton(f"{'✅ ' if m == msg_gap else ''}{m}s", callback_data=f"set_gap:msg:{m}")
            for m in msg_options
        ],
        [
            InlineKeyboardButton("🔙 Settings", callback_data="settings_menu"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


def get_sendmode_keyboard(current: str) -> InlineKeyboardMarkup:
    modes = [
        ("sequential", "Sequential"),
        ("cycle", "Cycle"),
        ("rotate", "Rotate"),
        ("random", "Random"),
        ("smart", "Smart"),
    ]
    rows = []
    for key, label in modes:
        mark = "✅ " if key == current else ""
        rows.append([InlineKeyboardButton(f"{mark}{label}", callback_data=f"set_sm:{key}")])
    rows.append([
        InlineKeyboardButton("🔙 Settings", callback_data="settings_menu"),
        InlineKeyboardButton("🏠 Home", callback_data="home"),
    ])
    return InlineKeyboardMarkup(rows)


def get_responder_keyboard(enabled: bool, is_premium: bool) -> InlineKeyboardMarkup:
    toggle_label = "⏸ Disable Responder" if enabled else "▶️ Enable Responder"
    edit_label = "✏️ Edit Reply Message" if is_premium else "✏️ Edit Reply Message 🔒"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(toggle_label, callback_data="resp_toggle")],
        [InlineKeyboardButton(edit_label, callback_data="resp_edit_init")],
        [
            InlineKeyboardButton("🔙 Settings", callback_data="settings_menu"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


# ══════════════════════════════════════════════════════════════════════════════
#  ACTIVITY & STATUS
# ══════════════════════════════════════════════════════════════════════════════

def get_activity_menu_keyboard(is_premium: bool = False) -> InlineKeyboardMarkup:
    lock = "" if is_premium else " 🔒"
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(f"📊 Detailed Stats{lock}", callback_data="act_stats"),
            InlineKeyboardButton("📋 Failed Logs", callback_data="act_logs:0"),
        ],
        [
            InlineKeyboardButton(f"🩺 Health Check{lock}", callback_data="act_health"),
            InlineKeyboardButton(f"🧪 Test Send{lock}", callback_data="act_check_c"),
        ],
        [
            InlineKeyboardButton("🏓 Worker Ping & Tasks", callback_data="act_ping"),
        ],
        [
            InlineKeyboardButton("🔄 Refresh", callback_data="activity_menu"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


def get_logs_keyboard(page: int, total_pages: int) -> InlineKeyboardMarkup:
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀ Prev", callback_data=f"act_logs:{page-1}"))
    nav.append(InlineKeyboardButton(f"{page+1}/{max(total_pages, 1)}", callback_data="noop"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("Next ▶", callback_data=f"act_logs:{page+1}"))
    return InlineKeyboardMarkup([
        nav,
        [
            InlineKeyboardButton("🔄 Refresh", callback_data=f"act_logs:{page}"),
            InlineKeyboardButton("🔙 Activity", callback_data="activity_menu"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


# ══════════════════════════════════════════════════════════════════════════════
#  PLANS, PROFILE, HELP
# ══════════════════════════════════════════════════════════════════════════════

def get_plan_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎁 3 Days • ₹49", callback_data="buy_plan:trial"),
            InlineKeyboardButton("💎 1 Week • ₹99", callback_data="buy_plan:week"),
        ],
        [
            InlineKeyboardButton("🏆 1 Month • ₹399", callback_data="buy_plan:month"),
            InlineKeyboardButton("🌟 3 Months • ₹799", callback_data="buy_plan:3month"),
        ],
        [
            InlineKeyboardButton("👑 6 Months • ₹1499", callback_data="buy_plan:6month"),
            InlineKeyboardButton("☄️ 1 Year • ₹2499", callback_data="buy_plan:1year"),
        ],
        [
            InlineKeyboardButton("🧾 Redeem Promo Code", callback_data="redeem_code"),
        ],
        [
            InlineKeyboardButton("💬 Contact Support", url=SUPPORT_URL),
        ],
        [
            InlineKeyboardButton("🔙 Dashboard", callback_data="dashboard"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


def get_subscription_required_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("💎 View Plans", callback_data="my_plan")],
        [InlineKeyboardButton("🧾 Redeem Promo Code", callback_data="redeem_code")],
        [
            InlineKeyboardButton("📢 Community", url=f"https://t.me/{CHANNEL_USERNAME.lstrip('@')}"),
            InlineKeyboardButton("💬 Support", url=SUPPORT_URL),
        ],
        [InlineKeyboardButton("🏠 Home", callback_data="home")],
    ])


def get_profile_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📱 Accounts", callback_data="accounts_list"),
            InlineKeyboardButton("💎 My Plan", callback_data="my_plan"),
        ],
        [
            InlineKeyboardButton("⚙️ Settings", callback_data="settings_menu"),
            InlineKeyboardButton("📈 Activity", callback_data="activity_menu"),
        ],
        [
            InlineKeyboardButton("🔙 Dashboard", callback_data="dashboard"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


def get_help_keyboard(active_tab: str = "start") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(f"{'• ' if active_tab == 'start' else ''}Quick Start", callback_data="help:start"),
            InlineKeyboardButton(f"{'• ' if active_tab == 'cmds' else ''}Menu Guide", callback_data="help:cmds"),
            InlineKeyboardButton(f"{'• ' if active_tab == 'safety' else ''}Safety", callback_data="help:safety"),
        ],
        [
            InlineKeyboardButton("🆘 Support Tickets", callback_data="support_hub"),
            InlineKeyboardButton("🧭 Onboarding", callback_data="onboard:1"),
        ],
        [
            InlineKeyboardButton("💬 Support", url=SUPPORT_URL),
            InlineKeyboardButton("📣 Updates", url=LOG_CHANNEL_URL),
        ],
        [
            InlineKeyboardButton("🔙 Dashboard", callback_data="dashboard"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


# ══════════════════════════════════════════════════════════════════════════════
#  ADMIN PANEL (Redesigned Categorized Hub)
# ══════════════════════════════════════════════════════════════════════════════

def get_admin_keyboard() -> InlineKeyboardMarkup:
    """Categorized Admin Panel V2 hub."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("👥 Users", callback_data="adm_users_menu"),
            InlineKeyboardButton("💳 Subscriptions", callback_data="adm_sub_menu"),
        ],
        [
            InlineKeyboardButton("💰 Finance", callback_data="adm_finance"),
            InlineKeyboardButton("🎫 Support Tickets", callback_data="adm_tkts:open:0"),
        ],
        [
            InlineKeyboardButton("🎟 Promo Codes", callback_data="adm_codes_menu"),
            InlineKeyboardButton("⚡ Quick Grant", callback_data="admin_upgrade_init"),
        ],
        [
            InlineKeyboardButton("🩺 System Health", callback_data="admin_health:all:0"),
            InlineKeyboardButton("📡 Services", callback_data="adm_services"),
        ],
        [
            InlineKeyboardButton("📊 Statistics", callback_data="admin_stats"),
            InlineKeyboardButton("🛡 Audit Logs", callback_data="adm_audit:0"),
        ],
        [
            InlineKeyboardButton("⚙️ App Settings", callback_data="adm_settings_menu"),
            InlineKeyboardButton("🧰 Maintenance", callback_data="adm_maint"),
        ],
        [
            InlineKeyboardButton("📢 Broadcast", callback_data="admin_broadcast"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


def get_admin_users_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("All Users", callback_data="adm_ul:all:0"),
            InlineKeyboardButton("Connected", callback_data="adm_ul:connected:0"),
        ],
        [
            InlineKeyboardButton("Premium", callback_data="adm_ul:premium:0"),
            InlineKeyboardButton("Free", callback_data="adm_ul:free:0"),
        ],
        [InlineKeyboardButton("🔍 Find User (ID / Name)", callback_data="adm_u_search")],
        [
            InlineKeyboardButton("🔙 Admin", callback_data="admin"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


def get_admin_users_list_keyboard(users: list, filter_type: str, page: int, total_pages: int) -> InlineKeyboardMarkup:
    keyboard = []
    for u in users:
        uid = u.get("user_id")
        name = (u.get("first_name") or u.get("username") or str(uid))[:20]
        conn = "🟢" if u.get("connected_count", 0) > 0 else "⚪"
        keyboard.append([
            InlineKeyboardButton(f"{conn} {name} ({uid})", callback_data=f"adm_sub_u:{uid}:{filter_type}:{page}")
        ])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀ Prev", callback_data=f"adm_ul:{filter_type}:{page-1}"))
    nav.append(InlineKeyboardButton(f"{page+1}/{max(total_pages, 1)}", callback_data="noop"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("Next ▶", callback_data=f"adm_ul:{filter_type}:{page+1}"))
    keyboard.append(nav)
    keyboard.append([
        InlineKeyboardButton("🔙 Users", callback_data="adm_users_menu"),
        InlineKeyboardButton("🛠 Admin", callback_data="admin"),
    ])
    return InlineKeyboardMarkup(keyboard)


def get_admin_codes_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎟 3d", callback_data="gen_code:trial"),
            InlineKeyboardButton("🎟 1w", callback_data="gen_code:week"),
            InlineKeyboardButton("🎟 1m", callback_data="gen_code:month"),
        ],
        [
            InlineKeyboardButton("🎟 3m", callback_data="gen_code:3month"),
            InlineKeyboardButton("🎟 6m", callback_data="gen_code:6month"),
            InlineKeyboardButton("🎟 1y", callback_data="gen_code:1year"),
        ],
        [
            InlineKeyboardButton("📋 Unused Codes", callback_data="adm_cl:unused:0"),
            InlineKeyboardButton("✅ Used Codes", callback_data="adm_cl:used:0"),
        ],
        [
            InlineKeyboardButton("🔙 Admin", callback_data="admin"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


def get_admin_codes_list_keyboard(codes: list, filter_type: str, page: int, total_pages: int) -> InlineKeyboardMarkup:
    keyboard = []
    if filter_type == "unused":
        for c in codes:
            code_val = c.get("code", "")
            tier = c.get("plan_type", "").upper()
            keyboard.append([
                InlineKeyboardButton(f"🗑 {code_val} ({tier})", callback_data=f"adm_cd:{code_val}:{page}")
            ])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀ Prev", callback_data=f"adm_cl:{filter_type}:{page-1}"))
    nav.append(InlineKeyboardButton(f"{page+1}/{max(total_pages, 1)}", callback_data="noop"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("Next ▶", callback_data=f"adm_cl:{filter_type}:{page+1}"))
    keyboard.append(nav)
    keyboard.append([
        InlineKeyboardButton("🔙 Promo Codes", callback_data="adm_codes_menu"),
        InlineKeyboardButton("🛠 Admin", callback_data="admin"),
    ])
    return InlineKeyboardMarkup(keyboard)


def get_admin_settings_keyboard(night_mode: str = "auto") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(f"🌙 Night Mode ({night_mode.upper()})", callback_data="admin_nightmode")],
        [InlineKeyboardButton("🔍 Enforce Branding (All)", callback_data="admin_enforce_all_branding")],
        [
            InlineKeyboardButton("📸 PFP Pool", callback_data="admin_pfp_pool"),
            InlineKeyboardButton("🖼 Apply PFP (All)", callback_data="admin_set_all_pfp"),
        ],
        [
            InlineKeyboardButton("🔙 Admin", callback_data="admin"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


def get_admin_health_keyboard(filter_type: str, page: int, total_pages: int) -> InlineKeyboardMarkup:
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀ Prev", callback_data=f"admin_health:{filter_type}:{page-1}"))
    nav.append(InlineKeyboardButton(f"{page+1}/{max(total_pages, 1)}", callback_data="noop"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("Next ▶", callback_data=f"admin_health:{filter_type}:{page+1}"))
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(f"{'• ' if filter_type == 'all' else ''}All Active", callback_data="admin_health:all:0"),
            InlineKeyboardButton(f"{'• ' if filter_type == 'issues' else ''}Issues", callback_data="admin_health:issues:0"),
        ],
        nav,
        [
            InlineKeyboardButton("🔄 Refresh", callback_data=f"admin_health:{filter_type}:{page}"),
            InlineKeyboardButton("🔙 Admin", callback_data="admin"),
        ],
    ])


def get_admin_upgrade_keyboard(target_user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🎁 3 Days", callback_data=f"adm_upgr:{target_user_id}:trial"),
            InlineKeyboardButton("💎 1 Week", callback_data=f"adm_upgr:{target_user_id}:week"),
        ],
        [
            InlineKeyboardButton("🏆 1 Month", callback_data=f"adm_upgr:{target_user_id}:month"),
            InlineKeyboardButton("🌟 3 Months", callback_data=f"adm_upgr:{target_user_id}:3month"),
        ],
        [
            InlineKeyboardButton("👑 6 Months", callback_data=f"adm_upgr:{target_user_id}:6month"),
            InlineKeyboardButton("☄️ 1 Year", callback_data=f"adm_upgr:{target_user_id}:1year"),
        ],
        [
            InlineKeyboardButton("🔙 Admin", callback_data="admin"),
        ],
    ])


def get_admin_pfp_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🖼 Apply Random PFP (Free Accounts)", callback_data="admin_set_all_pfp")],
        [
            InlineKeyboardButton("🔙 App Settings", callback_data="adm_settings_menu"),
            InlineKeyboardButton("🛠 Admin", callback_data="admin"),
        ],
    ])


def get_broadcast_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📢 All Users", callback_data="broadcast:all"),
            InlineKeyboardButton("🔗 Connected Only", callback_data="broadcast:connected"),
        ],
        [
            InlineKeyboardButton("💎 Premium Only", callback_data="broadcast:paid"),
        ],
        [
            InlineKeyboardButton("🔙 Admin", callback_data="admin"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


def get_night_mode_settings_keyboard(current: str = "auto") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(f"{'✅ ' if current == 'on' else ''}🔴 FORCE ON", callback_data="set_nightmode:on"),
            InlineKeyboardButton(f"{'✅ ' if current == 'off' else ''}🟢 FORCE OFF", callback_data="set_nightmode:off"),
        ],
        [
            InlineKeyboardButton(f"{'✅ ' if current == 'auto' else ''}⏳ AUTO (00–06 IST)", callback_data="set_nightmode:auto"),
        ],
        [
            InlineKeyboardButton("🔙 App Settings", callback_data="adm_settings_menu"),
            InlineKeyboardButton("🛠 Admin", callback_data="admin"),
        ],
    ])


def get_subscription_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("👥 All", callback_data="adm_sub_list:all:0"),
            InlineKeyboardButton("🟢 Active", callback_data="adm_sub_list:active:0"),
        ],
        [
            InlineKeyboardButton("🔴 Expired", callback_data="adm_sub_list:expired:0"),
            InlineKeyboardButton("⏳ Expiring (7d)", callback_data="adm_sub_list:expiring_soon:0"),
        ],
        [
            InlineKeyboardButton("💎 Lifetime", callback_data="adm_sub_list:lifetime:0"),
            InlineKeyboardButton("📥 Export CSV", callback_data="adm_sub_export"),
        ],
        [
            InlineKeyboardButton("🔙 Admin", callback_data="admin"),
            InlineKeyboardButton("🏠 Home", callback_data="home"),
        ],
    ])


def get_subscription_list_keyboard(filter_type: str, current_page: int, total_pages: int, users: list = None) -> InlineKeyboardMarkup:
    keyboard = []
    if users:
        for plan in users:
            uid = plan["user_id"]
            uinfo = plan.get("user_info") or {}
            name = (uinfo.get("first_name") or uinfo.get("username") or str(uid))[:20]
            keyboard.append([
                InlineKeyboardButton(f"🛠 {name} ({uid})", callback_data=f"adm_sub_u:{uid}:{filter_type}:{current_page}")
            ])
    nav_row = []
    if current_page > 0:
        nav_row.append(InlineKeyboardButton("◀ Prev", callback_data=f"adm_sub_list:{filter_type}:{current_page-1}"))
    nav_row.append(InlineKeyboardButton(f"{current_page+1}/{max(total_pages, 1)}", callback_data="noop"))
    if current_page < total_pages - 1:
        nav_row.append(InlineKeyboardButton("Next ▶", callback_data=f"adm_sub_list:{filter_type}:{current_page+1}"))
    keyboard.append(nav_row)
    keyboard.append([
        InlineKeyboardButton("🔙 Subscriptions", callback_data="adm_sub_menu"),
        InlineKeyboardButton("🛠 Admin", callback_data="admin"),
    ])
    return InlineKeyboardMarkup(keyboard)


def get_subscription_user_details_keyboard(user_id: int, filter_type: str = "all", page: int = 0) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("+3d", callback_data=f"adm_sub_act:{user_id}:extend:3:{filter_type}:{page}"),
            InlineKeyboardButton("+7d", callback_data=f"adm_sub_act:{user_id}:extend:7:{filter_type}:{page}"),
            InlineKeyboardButton("+30d", callback_data=f"adm_sub_act:{user_id}:extend:30:{filter_type}:{page}"),
        ],
        [
            InlineKeyboardButton("-7d", callback_data=f"adm_sub_act:{user_id}:reduce:7:{filter_type}:{page}"),
            InlineKeyboardButton("🛑 Expire", callback_data=f"adm_sub_act:{user_id}:expire:0:{filter_type}:{page}"),
            InlineKeyboardButton("🗑 Delete", callback_data=f"adm_sub_delc:{user_id}:{filter_type}:{page}"),
        ],
        [
            InlineKeyboardButton("⚡ Set Tier", callback_data=f"adm_sub_tier:{user_id}"),
        ],
        [
            InlineKeyboardButton("🔙 Back to List", callback_data=f"adm_sub_list:{filter_type}:{page}"),
            InlineKeyboardButton("🛠 Admin", callback_data="admin"),
        ],
    ])
