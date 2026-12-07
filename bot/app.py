from datetime import time

from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ConversationHandler,
    MessageHandler,
    filters,
)

from .config import BOT_PROCESS_KEY, BOT_STORE_KEY, BOT_TOKEN, CONTACT_KEYS, DEFAULT_STORE_KEY, LOCAL_TZ, PLATFORM_DSN
from .db_backend import resolve_bot_store_key
from .database import init_db
from .handlers import *  # noqa: F401,F403
from .runtime_context import set_current_store_key
from .states import *


def build_app() -> Application:
    init_db()
    if not BOT_TOKEN:
        raise RuntimeError(
            "BOT_TOKEN is not configured. Set BOT_TOKEN in the environment or .env before starting the bot."
        )
    app = Application.builder().token(BOT_TOKEN).build()

    conv = ConversationHandler(
        entry_points=[CommandHandler("start", start_command)],
        states={
            MAIN_MENU: [CallbackQueryHandler(main_menu_router)],
            SEARCH_INPUT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, search_perform),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            SEARCH_INVOICE_INPUT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, search_invoice_perform),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            EDIT_TEAM_SEARCH_INPUT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, edit_team_search_perform),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+|page_edit_team_\d+)$"),
            ],
            EDIT_MEMBER_SEARCH_INPUT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, edit_member_search_perform),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+|page_edit_member_\d+|edit_member_search_start)$"),
            ],
            DELETE_TEAM_SEARCH_INPUT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, delete_team_search_perform),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+|page_del_team_\d+|del_team_search_start)$"),
            ],
            DELETE_MEMBER_SEARCH_INPUT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, delete_member_search_perform),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+|page_del_member_\d+|del_member_search_start)$"),
            ],
            WITHDRAW_SEARCH_INPUT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, withdraw_search_perform),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+|wd_search_.+|withdraw_menu|page_wdlist_\d+|page_wddel_\d+|page_wdedit_\d+)$"),
            ],
            ADD_TEAM_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_team_name),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_TEAM_SERVICE: [
                CallbackQueryHandler(add_team_service, pattern=r"^team_service_"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_TEAM_CREATED: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_team_created),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+|today_.+)$"),
            ],
            ADD_TEAM_DURATION: [
                CallbackQueryHandler(add_team_duration, pattern=r"^teamdur_.+"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_TEAM_DURATION_CUSTOM: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_team_duration_custom),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_TEAM_ENDS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_team_ends),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_TEAM_COST: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_team_cost),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_MEMBER_SERVICE: [
                CallbackQueryHandler(add_member_service, pattern=r"^member_service_.+"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_MEMBER_TEAM: [
                CallbackQueryHandler(add_member_team, pattern=r"^member_team_\d+$"),
                CallbackQueryHandler(add_member_team_other, pattern=r"^member_team_other_.+"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_MEMBER_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_member_name),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_MEMBER_EMAIL: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_member_email),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_MEMBER_JOINED: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_member_joined),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+|today_.+)$"),
            ],
            ADD_MEMBER_DURATION: [
                CallbackQueryHandler(add_member_duration, pattern=r"^memberdur_.+"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_MEMBER_DURATION_CUSTOM: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_member_duration_custom),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_MEMBER_AMOUNT: [
                CallbackQueryHandler(add_member_amount, pattern=r"^(price_default|price_free|price_custom|price_trial)$"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_member_amount),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_MEMBER_AMOUNT_CUSTOM: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_member_amount_custom),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_MEMBER_METHOD: [
                CallbackQueryHandler(add_member_method, pattern=r"^pay_.+"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_MEMBER_CONTACT: [
                CallbackQueryHandler(add_member_contact, pattern=rf"^contact_({CONTACT_KEYS})$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            DELETE_TEAM_CONFIRM: [
                CallbackQueryHandler(delete_team_confirm, pattern=r"^delteam_"),
                CallbackQueryHandler(delete_team_do, pattern=r"^confirm_del_team_"),
                CallbackQueryHandler(main_menu_router, pattern=r"^page_del_team_\d+$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^del_team_search_start$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            DELETE_MEMBER_PICK_TEAM: [
                CallbackQueryHandler(delete_member_pick_team, pattern=r"^pick_team_for_memberdel_"),
                CallbackQueryHandler(main_menu_router, pattern=r"^page_del_member_\d+$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^del_member_search_start$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            DELETE_MEMBER_PICK_MEMBER: [
                CallbackQueryHandler(delete_member_do, pattern=r"^delmem_"),
                CallbackQueryHandler(delete_member_pick_team, pattern=r"^page_members_delete_\d+_\d+$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            TEAM_PICK: [
                CallbackQueryHandler(edit_team_pick, pattern=r"^editteam_"),
                CallbackQueryHandler(main_menu_router, pattern=r"^page_edit_team_\d+$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^edit_team_search_start$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            TEAM_ACTION: [
                CallbackQueryHandler(edit_team_action, pattern=r"^(edit_created|edit_ends|team_details|renew_29)$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            EDIT_TEAM_SET_CREATED: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, edit_team_set_created),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+|today_.+)$"),
            ],
            EDIT_TEAM_SET_ENDS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, edit_team_set_ends),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+|today_.+)$"),
            ],
            EDIT_MEMBER_PICK_TEAM: [
                CallbackQueryHandler(edit_member_pick_team, pattern=r"^pick_team_for_memberedit_"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(page_edit_member_\d+|edit_member_search_start)$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            EDIT_MEMBER_PICK_MEMBER: [
                CallbackQueryHandler(edit_member_pick_member, pattern=r"^editmem_"),
                CallbackQueryHandler(edit_member_pick_team, pattern=r"^page_members_edit_\d+_\d+$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(page_edit_member_\d+|edit_member_search_start)$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            EDIT_MEMBER_FIELD_CHOICE: [
                CallbackQueryHandler(edit_member_field_choice, pattern=r"^(field_name|field_email|field_joined|field_amount|field_payment|field_contact|member_renew)$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            EDIT_MEMBER_INPUT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, edit_member_input),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+|today_.+)$"),
            ],
            EDIT_MEMBER_AMOUNT_PICK: [
                CallbackQueryHandler(edit_member_amount_pick, pattern=r"^(price_default|price_free|price_custom|price_trial)$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            EDIT_MEMBER_AMOUNT_CUSTOM: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, edit_member_amount_custom),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            EDIT_MEMBER_PAYMENT_PICK: [
                CallbackQueryHandler(edit_member_payment_pick, pattern=r"^pay_.+"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            EDIT_MEMBER_CONTACT_PICK: [
                CallbackQueryHandler(edit_member_contact_pick, pattern=rf"^contact_({CONTACT_KEYS})$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            EDIT_MEMBER_RENEW_DURATION: [
                CallbackQueryHandler(edit_member_renew_duration, pattern=r"^memberrenew_(30|90|180|365)$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            EDIT_MEMBER_RENEW_AMOUNT_PICK: [
                CallbackQueryHandler(edit_member_renew_amount_pick, pattern=r"^memberrenew_amount_(same|custom)$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            EDIT_MEMBER_RENEW_AMOUNT_CUSTOM: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, edit_member_renew_amount_custom),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            WITHDRAW_MENU: [
                CallbackQueryHandler(main_menu_router, pattern=r"^(wd_add|wd_deposit|wd_list|wd_edit_list|wd_del_list|wd_export|wd_search_.+|page_wdlist_\d+|page_wddel_\d+|page_wdedit_\d+|go_home|back_.+)$"),
            ],
            WITHDRAW_AMOUNT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, withdraw_amount),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            WITHDRAW_ADMIN: [
                CallbackQueryHandler(withdraw_pick_admin, pattern=r"^wd_admin_\d+$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            WITHDRAW_REASON: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, withdraw_reason),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            DEPOSIT_AMOUNT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, deposit_amount),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            DEPOSIT_NOTE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, deposit_note),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            WITHDRAW_EDIT_LIST: [
                CallbackQueryHandler(withdraw_edit_pick, pattern=r"^wd_edit_pick_"),
                CallbackQueryHandler(withdraw_edit_pick, pattern=r"^page_wdedit_\d+$"),
                CallbackQueryHandler(withdraw_delete_confirm, pattern=r"^withdraw_menu$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^wd_search_edit$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            WITHDRAW_EDIT_AMOUNT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, withdraw_edit_amount),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            WITHDRAW_EDIT_REASON: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, withdraw_edit_reason),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            WITHDRAW_DELETE_LIST: [
                CallbackQueryHandler(withdraw_delete_confirm, pattern=r"^wd_del_confirm_"),
                CallbackQueryHandler(main_menu_router, pattern=r"^page_wddel_\d+$"),
                CallbackQueryHandler(withdraw_delete_confirm, pattern=r"^withdraw_menu$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^wd_search_delete$"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_SERVICE_PICK: [
                CallbackQueryHandler(add_service_pick, pattern=r"^service_purchase_.+"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_SERVICE_DURATION: [
                CallbackQueryHandler(add_service_duration, pattern=r"^purchasedur_.+"),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_SERVICE_DURATION_CUSTOM: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_service_duration_custom),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_SERVICE_AMOUNT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_service_amount),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            ADD_SERVICE_NOTE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_service_note),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+)$"),
            ],
            SETTINGS_MENU: [
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_ADD_SERVICE_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, settings_add_service_name),
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_ADD_SERVICE_TYPE: [
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_REMOVE_SERVICE: [
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_ADD_WALLET: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, settings_add_wallet_name),
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_REMOVE_WALLET: [
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_EDIT_STORE_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, settings_edit_store_name),
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_EDIT_DEFAULT_PRICE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, settings_edit_default_price),
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_EDIT_TEAM_MAX: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, settings_edit_team_max),
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_EDIT_ALERT_DAYS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, settings_edit_alert_days),
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_EDIT_REMINDER_TEXT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, settings_edit_reminder_text),
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_EDIT_INVOICE_TEXT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, settings_edit_invoice_text),
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_EDIT_CURRENCY: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, settings_edit_currency),
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_USERS_MENU: [
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_USER_ADD_ID: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, settings_user_add_id),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+|settings_.+)$"),
            ],
            SETTINGS_USER_ADD_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, settings_user_add_name),
                CallbackQueryHandler(main_menu_router, pattern=r"^(go_home|back_.+|settings_.+)$"),
            ],
            SETTINGS_USER_ADD_ROLE: [
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_USER_PICK: [
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_USER_ACTION: [
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_USER_PERMISSION_MENU: [
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_ACTIVITY_LOG: [
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
            SETTINGS_DELETED_ITEMS: [
                CallbackQueryHandler(main_menu_router, pattern=r"^(settings_.+|go_home|back_.+)$"),
            ],
        },
        fallbacks=[CommandHandler("start", start_command)],
        allow_reentry=True,
    )

    app.add_handler(conv)
    app.add_handler(CommandHandler("id", my_id))
    app.add_handler(CommandHandler("ping", ping))
    app.add_handler(CommandHandler("alert_now", alert_now))

    if app.job_queue:
        app.job_queue.run_daily(
            daily_alerts_job,
            time=time(hour=9, minute=0, tzinfo=LOCAL_TZ),
            name="daily_alerts_job",
        )

    return app


def main() -> None:
    set_current_store_key(resolve_bot_store_key(PLATFORM_DSN, BOT_PROCESS_KEY, BOT_STORE_KEY, DEFAULT_STORE_KEY))
    app = build_app()
    print("Bot is running...")
    app.run_polling()
