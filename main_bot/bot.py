"""
Main Bot entry point for Spinify Ads Bot (Redesigned SaaS Control Panel).
"""

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ConversationHandler,
    ContextTypes,
    filters,
    TypeHandler,
)
import asyncio

from config import MAIN_BOT_TOKEN, OWNER_ID
from models.user import update_user_profile
from shared.bot_init import setup_logging, create_base_application, run_bot_gracefully
from shared.decorators import require_premium

# Core / Start / Dashboard / Embedded Login
from main_bot.handlers.start import start_handler, home_callback, check_channel_join_callback
from main_bot.handlers.login import (
    login_start_callback,
    receive_login_phone,
    login_send_otp_callback,
    login_otp_keypad_callback,
    receive_login_otp_text,
    receive_login_2fa_password,
    login_cancel_callback,
    WAITING_LOGIN_PHONE,
    WAITING_LOGIN_OTP,
    WAITING_LOGIN_2FA,
)
from main_bot.handlers.dashboard import (
    dashboard_callback,
    dashboard_command,
    add_account_callback,
    toggle_send_mode_callback,
    manage_gaps_callback,
    set_gap_callback,
    clean_groups_callback,
    toggle_pause_all_callback,
    groups_list_callback as legacy_groups_list_callback,
    saved_ads_callback as legacy_saved_ads_callback,
)

# Accounts
from main_bot.handlers.account import (
    pick_account_callback,
    select_account_callback,
    accounts_list_callback,
    manage_account_index_callback,
    manage_account_callback,
    account_pause_resume_callback,
    account_restart_callback,
    account_pfp_callback,
    account_pfp_upload_init_callback,
    receive_custom_pfp_photo,
    account_groups_shortcut_callback,
    disconnect_account_index_callback,
    confirm_disconnect_index_callback,
    disconnect_account_callback,
    confirm_disconnect_callback,
    WAITING_CUSTOM_PFP,
)

# Groups
from main_bot.handlers.groups import (
    groups_menu_callback,
    groups_list_callback,
    group_detail_callback,
    group_toggle_callback,
    group_remove_confirm_callback,
    group_remove_exec_callback,
    groups_pause_all_callback,
    groups_resume_all_callback,
    groups_rmpaused_confirm_callback,
    groups_rmpaused_exec_callback,
    groups_clear_confirm_callback,
    groups_clear_exec_callback,
    groups_export_callback,
    clean_groups_live_callback,
    group_add_init_callback,
    receive_group_url,
    group_import_init_callback,
    receive_import_urls,
    group_folder_menu_callback,
    group_folders_list_callback,
    group_folder_add_init_callback,
    receive_folder_target,
    group_search_init_callback,
    receive_group_search,
    WAITING_GROUP_URL,
    WAITING_IMPORT_URLS,
    WAITING_FOLDER_TARGET,
    WAITING_GROUP_SEARCH,
)

# Ads
from main_bot.handlers.ads import (
    ads_menu_callback,
    ads_sync_callback,
    ad_add_init_callback,
    receive_ad_text,
    ad_option_toggle_callback,
    ad_confirm_save_callback,
    ads_remove_list_callback,
    ad_remove_confirm_callback,
    ad_remove_exec_callback,
    ads_clear_confirm_callback,
    ads_clear_exec_callback,
    wipe_all_confirm_callback,
    wipe_all_exec_callback,
    ad_drafts_list_callback,
    ad_draft_new_init_callback,
    ad_draft_edit_init_callback,
    receive_draft_text,
    ad_draft_view_callback,
    ad_draft_publish_callback,
    ad_draft_delete_callback,
    WAITING_AD_TEXT,
    WAITING_DRAFT_TEXT,
)

# Settings
from main_bot.handlers.settings import (
    settings_menu_callback,
    set_interval_menu_callback,
    set_interval_value_callback,
    set_interval_custom_init_callback,
    receive_custom_interval,
    toggle_shuffle_callback,
    toggle_copymode_callback,
    set_sendmode_menu_callback,
    set_sendmode_value_callback,
    set_responder_menu_callback,
    responder_toggle_callback,
    responder_edit_init_callback,
    receive_responder_text,
    toggle_notifications_callback,
    toggle_mask_phones_callback,
    set_timezone_menu_callback,
    set_timezone_value_callback,
    reset_defaults_confirm_callback,
    reset_defaults_exec_callback,
    WAITING_CUSTOM_INTERVAL,
    WAITING_RESPONDER_TEXT,
)

# Activity & Status
from main_bot.handlers.activity import (
    activity_menu_callback,
    activity_stats_callback,
    activity_logs_callback,
    activity_health_callback,
    activity_check_confirm_callback,
    activity_check_exec_callback,
    activity_ping_callback,
    action_status_callback,
    analytics_callback,
    activity_events_callback,
)

# Plans, Redeem, Profile, Help, Support & Onboarding
from main_bot.handlers.plans import my_plan_callback, buy_plan_callback, my_plan_history_callback
from main_bot.handlers.support import (
    onboarding_callback,
    support_hub_callback,
    support_faq_callback,
    support_trouble_callback,
    ticket_new_init_callback,
    receive_ticket_subject,
    receive_ticket_body,
    ticket_list_callback,
    ticket_view_callback,
    WAITING_TICKET_SUBJECT,
    WAITING_TICKET_BODY,
)
from main_bot.handlers.admin_v2 import (
    admin_finance_callback,
    admin_payment_init_callback,
    receive_payment_input,
    admin_finance_export_callback,
    admin_tickets_callback,
    admin_ticket_view_callback,
    admin_ticket_status_callback,
    admin_ticket_reply_init_callback,
    receive_ticket_reply,
    admin_maintenance_callback,
    admin_maintenance_toggle_callback,
    admin_audit_callback,
    WAITING_TICKET_REPLY,
    WAITING_PAY_INPUT,
)
from main_bot.handlers.redeem import (
    redeem_code_callback,
    receive_redeem_code,
    redeem_command,
    WAITING_CODE,
)
from main_bot.handlers.profile import profile_callback
from main_bot.handlers.help import help_callback, help_command

# Admin
from main_bot.handlers.admin import (
    admin_callback,
    admin_command,
    stats_command,
    broadcast_command,
    admin_stats_callback,
    admin_broadcast_callback,
    broadcast_target_callback,
    receive_broadcast_message,
    gen_code_callback,
    generate_command,
    admin_users_callback,
    admin_users_list_callback,
    admin_user_search_init_callback,
    receive_user_search,
    admin_codes_menu_callback,
    admin_codes_list_callback,
    admin_code_delete_callback,
    admin_settings_menu_callback,
    admin_services_callback,
    admin_nightmode_callback,
    set_nightmode_callback,
    nightmode_command,
    admin_health_callback,
    admin_upgrade_init_callback,
    receive_upgrade_user_id,
    admin_upgrade_perform_callback,
    upgrade_command,
    admin_enforce_all_branding_callback,
    admin_set_all_pfp_callback,
    admin_pfp_pool_callback,
    admin_upload_photo_handler,
    setallpfp_command,
    free_command,
    WAITING_BROADCAST_MESSAGE,
    WAITING_UPGRADE_USER_ID,
    WAITING_USER_SEARCH,
)
from main_bot.handlers.admin_subscriptions import (
    admin_sub_menu_callback,
    admin_sub_list_callback,
    admin_sub_user_callback,
    admin_sub_tier_callback,
    admin_sub_delete_confirm_callback,
    admin_sub_action_callback,
    admin_sub_export_callback,
    admin_sub_free_init_callback,
    receive_custom_days,
    cmd_all_subscriptions,
    cmd_active_subscriptions,
    cmd_expired_subscriptions,
    cmd_expiring_users,
    cmd_subscription,
    WAITING_CUSTOM_DAYS,
)
from main_bot.utils.ui import safe_answer

logger = setup_logging()


def _common_fallbacks():
    """Shared exit buttons so users never get stuck in guided input flows."""
    return [
        CallbackQueryHandler(home_callback, pattern="^home$"),
        CallbackQueryHandler(dashboard_callback, pattern="^dashboard$"),
        CallbackQueryHandler(groups_menu_callback, pattern="^groups_menu$"),
        CallbackQueryHandler(group_folder_menu_callback, pattern="^grp_folder_menu$"),
        CallbackQueryHandler(ads_menu_callback, pattern="^ads_menu$"),
        CallbackQueryHandler(settings_menu_callback, pattern="^settings_menu$"),
        CallbackQueryHandler(set_interval_menu_callback, pattern="^set_interval_menu$"),
        CallbackQueryHandler(set_responder_menu_callback, pattern="^set_responder_menu$"),
        CallbackQueryHandler(my_plan_callback, pattern="^my_plan$"),
        CallbackQueryHandler(admin_callback, pattern="^admin$"),
        CallbackQueryHandler(admin_users_callback, pattern="^adm_users_menu$"),
        CommandHandler("start", start_handler),
        CommandHandler("dashboard", dashboard_command),
    ]


def create_application() -> Application:
    """Create and configure the Main Bot application."""
    application = create_base_application(MAIN_BOT_TOKEN)

    async def global_profile_capture(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_user and not update.effective_user.is_bot:
            u = update.effective_user
            try:
                await update_user_profile(u.id, u.username, u.first_name, u.last_name)
            except Exception:
                pass

    application.add_handler(TypeHandler(Update, global_profile_capture), group=-1)

    async def maintenance_gate(update: Update, context: ContextTypes.DEFAULT_TYPE):
        from telegram.ext import ApplicationHandlerStop
        user = update.effective_user
        if not user or user.id == OWNER_ID or user.is_bot:
            return
        try:
            from db.models import get_global_settings
            settings = await get_global_settings()
            if settings.get("maintenance_mode"):
                msg = settings.get("maintenance_message") or "Spinify Ads is undergoing brief maintenance. Please try again shortly."
                if update.callback_query:
                    await safe_answer(update.callback_query, f"🧰 {msg[:180]}", show_alert=True)
                elif update.message:
                    await update.message.reply_text(f"🧰 *Maintenance Mode*\n{msg}", parse_mode="Markdown")
                raise ApplicationHandlerStop()
        except ApplicationHandlerStop:
            raise
        except Exception:
            pass

    application.add_handler(TypeHandler(Update, maintenance_gate), group=-2)

    # ── Commands (Regular users are 100% button-driven: /start only; slash commands strictly OWNER_ID) ──
    owner_only = filters.User(user_id=OWNER_ID) if OWNER_ID else filters.User(user_id=-1)
    application.add_handler(CommandHandler("start", start_handler))
    application.add_handler(CommandHandler("dashboard", dashboard_command, filters=owner_only))
    application.add_handler(CommandHandler("help", help_command, filters=owner_only))
    application.add_handler(CommandHandler("redeem", redeem_command, filters=owner_only))
    application.add_handler(CommandHandler("admin", admin_command, filters=owner_only))
    application.add_handler(CommandHandler("stats", stats_command, filters=owner_only))
    application.add_handler(CommandHandler("broadcast", broadcast_command, filters=owner_only))
    application.add_handler(CommandHandler("generate", generate_command, filters=owner_only))
    application.add_handler(CommandHandler("nightmode", nightmode_command, filters=owner_only))
    application.add_handler(CommandHandler("upgrade", upgrade_command, filters=owner_only))
    application.add_handler(CommandHandler("setallpfp", setallpfp_command, filters=owner_only))
    application.add_handler(CommandHandler("free", free_command, filters=owner_only))
    application.add_handler(CommandHandler("all_subscriptions", cmd_all_subscriptions, filters=owner_only))
    application.add_handler(CommandHandler("active_subscriptions", cmd_active_subscriptions, filters=owner_only))
    application.add_handler(CommandHandler("expired_subscriptions", cmd_expired_subscriptions, filters=owner_only))
    application.add_handler(CommandHandler("expiring_users", cmd_expiring_users, filters=owner_only))
    application.add_handler(CommandHandler("subscription", cmd_subscription, filters=owner_only))

    # ── Embedded Account Login (Phone → OTP Keypad/Text → 2FA) ──────────────
    application.add_handler(ConversationHandler(
        entry_points=[CallbackQueryHandler(login_start_callback, pattern="^add_account$")],
        states={
            WAITING_LOGIN_PHONE: [
                MessageHandler((filters.TEXT & ~filters.COMMAND) | filters.CONTACT, receive_login_phone),
                CallbackQueryHandler(login_send_otp_callback, pattern="^mlogin_send_otp$"),
                CallbackQueryHandler(login_start_callback, pattern="^mlogin_edit_phone$"),
            ],
            WAITING_LOGIN_OTP: [
                CallbackQueryHandler(login_otp_keypad_callback, pattern="^mlotp:"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_login_otp_text),
            ],
            WAITING_LOGIN_2FA: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_login_2fa_password),
            ],
        },
        fallbacks=[
            CallbackQueryHandler(login_cancel_callback, pattern="^mlogin_cancel$"),
            *(_common_fallbacks()),
        ],
        per_user=True, per_chat=True, per_message=False,
    ))

    # ── Guided Input Conversations ──────────────────────────────────────────
    fallbacks = _common_fallbacks()

    application.add_handler(ConversationHandler(
        entry_points=[CallbackQueryHandler(redeem_code_callback, pattern="^redeem_code$")],
        states={WAITING_CODE: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_redeem_code)]},
        fallbacks=fallbacks, per_user=True, per_chat=True, per_message=False,
    ))
    application.add_handler(ConversationHandler(
        entry_points=[CallbackQueryHandler(group_add_init_callback, pattern="^grp_add_init$")],
        states={WAITING_GROUP_URL: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_group_url)]},
        fallbacks=fallbacks, per_user=True, per_chat=True, per_message=False,
    ))
    application.add_handler(ConversationHandler(
        entry_points=[CallbackQueryHandler(group_import_init_callback, pattern="^grp_import_init$")],
        states={WAITING_IMPORT_URLS: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_import_urls)]},
        fallbacks=fallbacks, per_user=True, per_chat=True, per_message=False,
    ))
    application.add_handler(ConversationHandler(
        entry_points=[CallbackQueryHandler(group_folder_add_init_callback, pattern="^grp_folder_add_init$")],
        states={WAITING_FOLDER_TARGET: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_folder_target)]},
        fallbacks=fallbacks, per_user=True, per_chat=True, per_message=False,
    ))
    application.add_handler(ConversationHandler(
        entry_points=[CallbackQueryHandler(ad_add_init_callback, pattern="^ad_add_init$")],
        states={
            WAITING_AD_TEXT: [
                MessageHandler(
                    (filters.TEXT & ~filters.COMMAND) | filters.PHOTO | filters.VIDEO | filters.ANIMATION | filters.Document.ALL,
                    receive_ad_text,
                )
            ]
        },
        fallbacks=fallbacks, per_user=True, per_chat=True, per_message=False,
    ))
    application.add_handler(ConversationHandler(
        entry_points=[CallbackQueryHandler(account_pfp_upload_init_callback, pattern="^acc_pfp_up:")],
        states={WAITING_CUSTOM_PFP: [MessageHandler(filters.PHOTO, receive_custom_pfp_photo)]},
        fallbacks=[CallbackQueryHandler(manage_account_index_callback, pattern="^manage_acc_i:"), *fallbacks],
        per_user=True, per_chat=True, per_message=False,
    ))
    application.add_handler(ConversationHandler(
        entry_points=[CallbackQueryHandler(admin_sub_free_init_callback, pattern="^adm_sub_free:")],
        states={WAITING_CUSTOM_DAYS: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_custom_days)]},
        fallbacks=[CallbackQueryHandler(admin_sub_user_callback, pattern="^adm_sub_u:"), *fallbacks],
        per_user=True, per_chat=True, per_message=False,
    ))
    application.add_handler(ConversationHandler(
        entry_points=[CallbackQueryHandler(group_search_init_callback, pattern="^grp_search_init$")],
        states={WAITING_GROUP_SEARCH: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_group_search)]},
        fallbacks=fallbacks, per_user=True, per_chat=True, per_message=False,
    ))
    application.add_handler(ConversationHandler(
        entry_points=[
            CallbackQueryHandler(ad_draft_new_init_callback, pattern="^ad_dnew$"),
            CallbackQueryHandler(ad_draft_edit_init_callback, pattern="^ad_ded:"),
        ],
        states={WAITING_DRAFT_TEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_draft_text)]},
        fallbacks=[CallbackQueryHandler(ad_drafts_list_callback, pattern="^ad_drafts$"), *fallbacks],
        per_user=True, per_chat=True, per_message=False,
    ))
    application.add_handler(ConversationHandler(
        entry_points=[CallbackQueryHandler(ticket_new_init_callback, pattern="^tkt_new$")],
        states={
            WAITING_TICKET_SUBJECT: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_ticket_subject)],
            WAITING_TICKET_BODY: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_ticket_body)],
        },
        fallbacks=[CallbackQueryHandler(support_hub_callback, pattern="^support_hub$"), *fallbacks],
        per_user=True, per_chat=True, per_message=False,
    ))
    application.add_handler(ConversationHandler(
        entry_points=[CallbackQueryHandler(admin_ticket_reply_init_callback, pattern="^adm_tkt_r:")],
        states={WAITING_TICKET_REPLY: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_ticket_reply)]},
        fallbacks=[CallbackQueryHandler(admin_tickets_callback, pattern="^adm_tkts:"), *fallbacks],
        per_user=True, per_chat=True, per_message=False,
    ))
    application.add_handler(ConversationHandler(
        entry_points=[CallbackQueryHandler(admin_payment_init_callback, pattern="^adm_pay_new$")],
        states={WAITING_PAY_INPUT: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_payment_input)]},
        fallbacks=[CallbackQueryHandler(admin_finance_callback, pattern="^adm_finance$"), *fallbacks],
        per_user=True, per_chat=True, per_message=False,
    ))
    application.add_handler(ConversationHandler(
        entry_points=[CallbackQueryHandler(set_interval_custom_init_callback, pattern="^set_int_custom$")],
        states={WAITING_CUSTOM_INTERVAL: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_custom_interval)]},
        fallbacks=fallbacks, per_user=True, per_chat=True, per_message=False,
    ))
    application.add_handler(ConversationHandler(
        entry_points=[CallbackQueryHandler(responder_edit_init_callback, pattern="^resp_edit_init$")],
        states={WAITING_RESPONDER_TEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_responder_text)]},
        fallbacks=fallbacks, per_user=True, per_chat=True, per_message=False,
    ))
    application.add_handler(ConversationHandler(
        entry_points=[CallbackQueryHandler(broadcast_target_callback, pattern="^broadcast:")],
        states={
            WAITING_BROADCAST_MESSAGE: [
                MessageHandler(
                    filters.TEXT | filters.PHOTO | filters.VIDEO | filters.ANIMATION |
                    filters.VOICE | filters.AUDIO | filters.Sticker.ALL |
                    filters.VIDEO_NOTE | filters.Document.ALL,
                    receive_broadcast_message,
                )
            ],
        },
        fallbacks=fallbacks, per_user=True, per_chat=True, per_message=False,
    ))
    application.add_handler(ConversationHandler(
        entry_points=[CallbackQueryHandler(admin_upgrade_init_callback, pattern="^admin_upgrade_init$")],
        states={WAITING_UPGRADE_USER_ID: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_upgrade_user_id)]},
        fallbacks=fallbacks, per_user=True, per_chat=True, per_message=False,
    ))
    application.add_handler(ConversationHandler(
        entry_points=[CallbackQueryHandler(admin_user_search_init_callback, pattern="^adm_u_search$")],
        states={WAITING_USER_SEARCH: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_user_search)]},
        fallbacks=fallbacks, per_user=True, per_chat=True, per_message=False,
    ))

    # ── Callback Query Handlers ─────────────────────────────────────────────
    async def noop_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await safe_answer(update.callback_query)

    handlers_config = [
        # Navigation & Core
        ("^home$", home_callback, False),
        ("^check_channel_join$", check_channel_join_callback, False),
        ("^dashboard$", dashboard_callback, False),
        ("^noop$", noop_callback, False),
        ("^ignore$", noop_callback, False),
        ("^profile$", profile_callback, False),
        ("^help($|:)", help_callback, False),
        ("^my_plan$", my_plan_callback, False),
        ("^buy_plan:", buy_plan_callback, False),
        ("^toggle_pause_all$", toggle_pause_all_callback, False),
        ("^toggle_send_mode$", toggle_send_mode_callback, True),
        # Accounts & Multi-Account Switcher
        ("^pick_acc:", pick_account_callback, False),
        ("^sel_acc:", select_account_callback, False),
        ("^accounts_list$", accounts_list_callback, False),
        ("^manage_acc_i:", manage_account_index_callback, False),
        ("^manage_account:", manage_account_callback, False),
        ("^acc_(pause|resume):", account_pause_resume_callback, False),
        ("^acc_restart:", account_restart_callback, False),
        ("^acc_pfp:", account_pfp_callback, False),
        ("^acc_groups:", account_groups_shortcut_callback, False),
        ("^disc_acc_i:", disconnect_account_index_callback, False),
        ("^conf_disc_i:", confirm_disconnect_index_callback, False),
        ("^disconnect_account:", disconnect_account_callback, False),
        ("^confirm_disconnect:", confirm_disconnect_callback, False),
        # Groups
        ("^groups_menu$", groups_menu_callback, False),
        ("^groups_list$", legacy_groups_list_callback, False),
        ("^grp_list:", groups_list_callback, False),
        ("^grp_v:", group_detail_callback, False),
        ("^grp_t:", group_toggle_callback, False),
        ("^grp_rm_c:", group_remove_confirm_callback, False),
        ("^grp_rm_x:", group_remove_exec_callback, False),
        ("^grp_pause_all$", groups_pause_all_callback, False),
        ("^grp_resume_all$", groups_resume_all_callback, False),
        ("^grp_rmpaused_c$", groups_rmpaused_confirm_callback, False),
        ("^grp_rmpaused_x$", groups_rmpaused_exec_callback, False),
        ("^grp_clear_c$", groups_clear_confirm_callback, False),
        ("^grp_clear_x$", groups_clear_exec_callback, False),
        ("^grp_export$", groups_export_callback, False),
        ("^clean_groups$", clean_groups_callback, False),
        ("^clean_groups_live$", clean_groups_live_callback, False),
        ("^grp_folder_menu$", group_folder_menu_callback, False),
        ("^grp_folders_list$", group_folders_list_callback, False),
        # Ads
        ("^ads_menu$", ads_menu_callback, False),
        ("^saved_ads$", legacy_saved_ads_callback, False),
        ("^ads_sync$", ads_sync_callback, False),
        ("^ad_opt:", ad_option_toggle_callback, False),
        ("^ad_confirm_save$", ad_confirm_save_callback, False),
        ("^ads_rm_list:", ads_remove_list_callback, False),
        ("^ad_rm_c:", ad_remove_confirm_callback, False),
        ("^ad_rm_x:", ad_remove_exec_callback, False),
        ("^ads_clear_c$", ads_clear_confirm_callback, False),
        ("^ads_clear_x$", ads_clear_exec_callback, False),
        ("^wipe_all_c$", wipe_all_confirm_callback, False),
        ("^wipe_all_x$", wipe_all_exec_callback, False),
        # Settings (Free can VIEW delay gaps & toggle default responder; edits are server-side gated)
        ("^settings_menu$", settings_menu_callback, False),
        ("^set_interval_menu$", set_interval_menu_callback, False),
        ("^set_int:", set_interval_value_callback, False),
        ("^manage_gaps$", manage_gaps_callback, False),
        ("^set_gap:", set_gap_callback, False),
        ("^toggle_shuffle$", toggle_shuffle_callback, False),
        ("^toggle_copymode$", toggle_copymode_callback, False),
        ("^set_sendmode_menu$", set_sendmode_menu_callback, False),
        ("^set_sm:", set_sendmode_value_callback, False),
        ("^set_responder_menu$", set_responder_menu_callback, False),
        ("^resp_toggle$", responder_toggle_callback, False),
        # Activity & Status
        ("^activity_menu$", activity_menu_callback, False),
        ("^act_stats$", activity_stats_callback, False),
        ("^act_logs:", activity_logs_callback, False),
        ("^act_health$", activity_health_callback, False),
        ("^act_check_c$", activity_check_confirm_callback, False),
        ("^act_check_x$", activity_check_exec_callback, False),
        ("^act_ping$", activity_ping_callback, False),
        ("^act_st:", action_status_callback, False),
        # Admin (all also enforce OWNER_ID inside handler)
        ("^admin$", admin_callback, False),
        ("^admin_stats$", admin_stats_callback, False),
        ("^admin_broadcast$", admin_broadcast_callback, False),
        ("^adm_users_menu$", admin_users_callback, False),
        ("^admin_users$", admin_users_callback, False),
        ("^adm_ul:", admin_users_list_callback, False),
        ("^adm_codes_menu$", admin_codes_menu_callback, False),
        ("^adm_cl:", admin_codes_list_callback, False),
        ("^adm_cd:", admin_code_delete_callback, False),
        ("^gen_code:", gen_code_callback, False),
        ("^admin_health($|:)", admin_health_callback, False),
        ("^adm_services$", admin_services_callback, False),
        ("^adm_settings_menu$", admin_settings_menu_callback, False),
        ("^admin_nightmode$", admin_nightmode_callback, False),
        ("^set_nightmode:", set_nightmode_callback, False),
        ("^adm_upgr:", admin_upgrade_perform_callback, False),
        ("^admin_enforce_all_branding$", admin_enforce_all_branding_callback, False),
        ("^admin_set_all_pfp$", admin_set_all_pfp_callback, False),
        ("^admin_pfp_pool$", admin_pfp_pool_callback, False),
        ("^adm_sub_menu$", admin_sub_menu_callback, False),
        ("^adm_sub_list:", admin_sub_list_callback, False),
        ("^adm_sub_u:", admin_sub_user_callback, False),
        ("^adm_sub_tier:", admin_sub_tier_callback, False),
        ("^adm_sub_delc:", admin_sub_delete_confirm_callback, False),
        ("^adm_sub_act:", admin_sub_action_callback, False),
        ("^adm_sub_export$", admin_sub_export_callback, False),
        # V2: Plans history, Drafts, Settings prefs, Analytics, Event Logs, Support & Onboarding
        ("^my_plan_hist$", my_plan_history_callback, False),
        ("^ad_drafts$", ad_drafts_list_callback, False),
        ("^ad_dv:", ad_draft_view_callback, False),
        ("^ad_dpub:", ad_draft_publish_callback, False),
        ("^ad_ddel:", ad_draft_delete_callback, False),
        ("^set_tog_notif$", toggle_notifications_callback, False),
        ("^set_tog_mask$", toggle_mask_phones_callback, False),
        ("^set_tz_menu$", set_timezone_menu_callback, False),
        ("^set_tz:", set_timezone_value_callback, False),
        ("^set_reset_c$", reset_defaults_confirm_callback, False),
        ("^set_reset_x$", reset_defaults_exec_callback, False),
        ("^act_an:", analytics_callback, False),
        ("^act_ev:", activity_events_callback, False),
        ("^onboard:", onboarding_callback, False),
        ("^support_hub$", support_hub_callback, False),
        ("^sup_faq$", support_faq_callback, False),
        ("^sup_trouble$", support_trouble_callback, False),
        ("^tkt_list:", ticket_list_callback, False),
        ("^tkt_v:", ticket_view_callback, False),
        # V2 Admin: Finance, Support Tickets, Maintenance, Audit Logs
        ("^adm_finance$", admin_finance_callback, False),
        ("^adm_fin_exp$", admin_finance_export_callback, False),
        ("^adm_tkts:", admin_tickets_callback, False),
        ("^adm_tkt_v:", admin_ticket_view_callback, False),
        ("^adm_tkt_s:", admin_ticket_status_callback, False),
        ("^adm_maint$", admin_maintenance_callback, False),
        ("^adm_maint_tog$", admin_maintenance_toggle_callback, False),
        ("^adm_audit:", admin_audit_callback, False),
    ]

    for pattern, callback, needs_premium in handlers_config:
        final_cb = require_premium(callback) if needs_premium else callback
        application.add_handler(CallbackQueryHandler(final_cb, pattern=pattern))

    # Owner-only photo upload handler for PFP pool
    application.add_handler(
        MessageHandler(filters.PHOTO & filters.User(user_id=OWNER_ID), admin_upload_photo_handler)
    )

    return application


async def main():
    """Start the Main Bot."""
    print("=" * 50)
    print("Spinify Ads Bot - Main Bot V4.0")
    print("=" * 50)
    application = create_application()
    await run_bot_gracefully(application, "Main Bot")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
