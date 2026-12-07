from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from .config import CONTACT_METHODS
from .database import (
    get_default_price,
    get_duration_options,
    list_admin_choices,
    list_payment_method_options,
    list_services,
)


def _nav_row(back_callback: str = "go_home", home_callback: str = "go_home"):
    return [
        InlineKeyboardButton("رجوع", callback_data=back_callback),
        InlineKeyboardButton("الرئيسية", callback_data=home_callback),
    ]


def kb_today_shortcuts(today_callback: str, back_callback: str = "go_home", home_callback: str = "go_home"):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Today", callback_data=today_callback)],
        _nav_row(back_callback, home_callback),
    ])


def kb_text_nav(back_callback: str = "go_home", home_callback: str = "go_home"):
    return InlineKeyboardMarkup([
        _nav_row(back_callback, home_callback),
    ])


def kb_main():
    return kb_main_for_permissions(None)


def kb_main_for_permissions(permission_checker=None):
    def allowed(permission_key: str) -> bool:
        return True if permission_checker is None else permission_checker(permission_key)

    rows = []
    if allowed("teams_add") or allowed("members_add"):
        row = []
        if allowed("teams_add"):
            row.append(InlineKeyboardButton("➕ إضافة فريق", callback_data="add_team"))
        if allowed("members_add"):
            row.append(InlineKeyboardButton("👥 إضافة عضو", callback_data="add_member"))
        if row:
            rows.append(row)
    if allowed("search"):
        rows.append([
            InlineKeyboardButton("🔍 بحث شامل", callback_data="search_start"),
            InlineKeyboardButton("🧾 بحث برقم الفاتورة", callback_data="search_invoice_start"),
        ])
    if allowed("view") or allowed("exports"):
        row = []
        if allowed("view"):
            row.append(InlineKeyboardButton("📖 العرض", callback_data="view_menu"))
            row.append(InlineKeyboardButton("📊 الإحصائيات", callback_data="stats"))
        if row:
            rows.append(row)
    if allowed("withdrawals_manage") or allowed("view"):
        row = []
        if allowed("withdrawals_manage"):
            row.append(InlineKeyboardButton("💸 السحوبات", callback_data="withdraw_menu"))
        if allowed("view"):
            row.append(InlineKeyboardButton("📋 قائمة الفرق", callback_data="list_teams"))
        if row:
            rows.append(row)
    if allowed("members_edit") or allowed("teams_edit"):
        row = []
        if allowed("members_edit"):
            row.append(InlineKeyboardButton("✍️ تعديل عضو", callback_data="edit_member"))
        if allowed("teams_edit"):
            row.append(InlineKeyboardButton("📝 تعديل فريق", callback_data="edit_team"))
        if row:
            rows.append(row)
    if allowed("teams_delete") or allowed("members_delete"):
        row = []
        if allowed("teams_delete"):
            row.append(InlineKeyboardButton("🗑 حذف فريق", callback_data="del_team"))
        if allowed("members_delete"):
            row.append(InlineKeyboardButton("🗑 حذف عضو", callback_data="del_member"))
        if row:
            rows.append(row)
    if allowed("settings_access"):
        rows.append([InlineKeyboardButton("⚙️ إعدادات البوت", callback_data="settings_menu")])
    return InlineKeyboardMarkup(rows or [[InlineKeyboardButton("📖 العرض", callback_data="view_menu")]])


def kb_team_services(back_callback: str = "go_home"):
    buttons = [
        InlineKeyboardButton(label, callback_data=f"team_service_{key}")
        for key, label, *_ in list_services(active_only=True, team_only=True)
    ]
    rows = [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    rows.append(_nav_row(back_callback))
    return InlineKeyboardMarkup(rows)


def kb_member_services(back_callback: str = "go_home"):
    buttons = [
        InlineKeyboardButton(label, callback_data=f"member_service_{key}")
        for key, label, *_ in list_services(active_only=True)
    ]
    rows = [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    rows.append(_nav_row(back_callback))
    return InlineKeyboardMarkup(rows)


def kb_service_purchase(back_callback: str = "go_home"):
    buttons = [
        InlineKeyboardButton(label, callback_data=f"service_purchase_{key}")
        for key, label, *_ in list_services(active_only=True)
    ]
    rows = [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    rows.append(_nav_row(back_callback))
    return InlineKeyboardMarkup(rows)


def kb_view_menu(back_callback: str = "go_home"):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📥 عرض سريع (للجوال)", callback_data="view_quick")],
        [InlineKeyboardButton("📤 تصدير Excel", callback_data="export_all")],
        [InlineKeyboardButton("🗑️ سلة المحذوفات", callback_data="settings_deleted_items")],
        _nav_row(back_callback),
    ])


def kb_payment_methods(include_free: bool = False, back_callback: str = "go_home"):
    methods = [name for name, *_ in list_payment_method_options(active_only=True)]
    if not include_free:
        methods = [method for method in methods if method != "FREE"]
    buttons = [InlineKeyboardButton(method, callback_data=f"pay_{method}") for method in methods]
    rows = [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    rows.append(_nav_row(back_callback))
    return InlineKeyboardMarkup(rows)


def kb_contact_methods(back_callback: str = "go_home"):
    buttons = [
        InlineKeyboardButton(label, callback_data=f"contact_{key}")
        for key, label in CONTACT_METHODS.items()
    ]
    rows = [buttons[i:i + 3] for i in range(0, len(buttons), 3)]
    rows.append(_nav_row(back_callback))
    return InlineKeyboardMarkup(rows)


def kb_withdraw_menu(back_callback: str = "go_home"):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ سحب جديد", callback_data="wd_add"),
         InlineKeyboardButton("💵 توريد فلوس", callback_data="wd_deposit")],
        [InlineKeyboardButton("📰 قائمة السحوبات", callback_data="wd_list")],
        [InlineKeyboardButton("✍️ تعديل سحب", callback_data="wd_edit_list")],
        [InlineKeyboardButton("♻️ استرجاع/حذف سحب", callback_data="wd_del_list")],
        [InlineKeyboardButton("📤 تصدير السحوبات", callback_data="wd_export")],
        _nav_row(back_callback),
    ])


def kb_withdraw_admins(back_callback: str = "go_home"):
    rows = [
        [InlineKeyboardButton(name, callback_data=f"wd_admin_{aid}")]
        for aid, name in list_admin_choices()
    ]
    rows.append(_nav_row(back_callback))
    return InlineKeyboardMarkup(rows)


def kb_price_options_helper(back_callback: str = "go_home"):
    default_price = get_default_price()
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("FREE", callback_data="price_free"),
         InlineKeyboardButton(f"سعر افتراضي ({default_price})", callback_data="price_default")],
        [InlineKeyboardButton("سعر مخصص", callback_data="price_custom"),
         InlineKeyboardButton("غير دافع", callback_data="price_trial")],
        _nav_row(back_callback),
    ])


def kb_duration_options(prefix: str, include_back: bool = True, back_callback: str = "go_home"):
    buttons = [
        InlineKeyboardButton(_duration_label(days), callback_data=f"{prefix}_{days}")
        for days in get_duration_options()
    ]
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    rows.append([InlineKeyboardButton("مدة مخصصة", callback_data=f"{prefix}_custom")])
    if include_back:
        rows.append(_nav_row(back_callback))
    return InlineKeyboardMarkup(rows)


def kb_member_renew_amount_choice(current_amount, back_callback: str = "back_member_renew_duration"):
    current_label = "FREE" if not current_amount else str(int(current_amount)) if float(current_amount).is_integer() else str(current_amount)
    rows = [
        [InlineKeyboardButton(f"نفس المبلغ ({current_label})", callback_data="memberrenew_amount_same")],
        [InlineKeyboardButton("مبلغ تجديد جديد", callback_data="memberrenew_amount_custom")],
        _nav_row(back_callback),
    ]
    return InlineKeyboardMarkup(rows)


def kb_settings_menu(back_callback: str = "go_home"):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ إضافة خدمة", callback_data="settings_add_service"),
         InlineKeyboardButton("➖ إزالة خدمة", callback_data="settings_remove_service")],
        [InlineKeyboardButton("➕ إضافة محفظة", callback_data="settings_add_wallet"),
         InlineKeyboardButton("➖ إزالة محفظة", callback_data="settings_remove_wallet")],
        [InlineKeyboardButton("🏷 تغيير اسم المتجر", callback_data="settings_store_name"),
         InlineKeyboardButton("💵 السعر الافتراضي", callback_data="settings_default_price")],
        [InlineKeyboardButton("👥 حد أعضاء الفريق", callback_data="settings_team_max"),
         InlineKeyboardButton("🔔 أيام التنبيه", callback_data="settings_alert_days")],
        [InlineKeyboardButton("📝 نص التذكير", callback_data="settings_reminder_text"),
         InlineKeyboardButton("🧾 نص الفاتورة", callback_data="settings_invoice_text")],
        [InlineKeyboardButton("📧 البريد: تشغيل/إيقاف", callback_data="settings_email_toggle"),
         InlineKeyboardButton("💱 عملة العرض", callback_data="settings_currency")],
        [InlineKeyboardButton("👤 إدارة المستخدمين", callback_data="settings_users_menu"),
         InlineKeyboardButton("🕘 سجل النشاط", callback_data="settings_activity_log")],
        [InlineKeyboardButton("📋 عرض الإعدادات", callback_data="settings_view")],
        _nav_row(back_callback),
    ])


def _duration_label(days: int) -> str:
    if days == 30:
        return "شهر"
    if days == 60:
        return "شهرين"
    if days == 90:
        return "3 شهور"
    if days == 180:
        return "6 شهور"
    if days == 365:
        return "سنة"
    if days == 1095:
        return "3 سنين"
    return f"{days} يوم"
