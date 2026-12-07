import asyncio
import csv
import html
import os
from datetime import date, datetime, timedelta

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputFile, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes, ConversationHandler

from .config import (
    ADMINS,
    CONTACT_METHODS,
    EXPORT_DIR,
    DEFAULT_ROLE_PERMISSIONS,
    PERMISSION_LABELS,
    get_duration_label,
    HAS_PANDAS,
    LOCAL_TZ,
    pd,
)
from .database import *
from .exports import cleanup_old_exports, export_files_make_paths, write_invoice_html
from .mailer import send_expiry_warning_email, send_invoice_email
from .keyboards import (
    kb_contact_methods,
    kb_duration_options,
    kb_main,
    kb_main_for_permissions,
    kb_member_services,
    kb_member_renew_amount_choice,
    kb_payment_methods,
    kb_price_options_helper,
    kb_service_purchase,
    kb_settings_menu,
    kb_team_services,
    kb_text_nav,
    kb_today_shortcuts,
    kb_view_menu,
    kb_withdraw_admins,
    kb_withdraw_menu,
)
from .services import create_member_subscription, renew_member_subscription
from .services.metrics import finance_snapshot, growth_ratio, member_counts_snapshot, service_rollups
from .states import *
from .utils import is_valid_email, safe_edit
from .validators import parse_non_negative_amount


def escape_html_text(value) -> str:
    return html.escape(str(value or ""))


def unpaid_tag(is_trial) -> str:
    return " (غير دافع)" if is_trial else ""


def unpaid_mark(is_trial) -> str:
    return " [غير دافع]" if is_trial else ""


PAGE_SIZE = 45
QUICK_VIEW_PAGE_SIZE = 8


def get_team_service_keys():
    return {service_key for service_key, _, _, _ in list_services(active_only=True, team_only=True)}


def build_settings_text() -> str:
    services = list_services(active_only=True)
    payment_methods = [name for name, *_ in list_payment_method_options(active_only=True)]
    users = list_bot_users(active_only=True)
    email_state = "مفعل" if email_notifications_enabled() else "موقوف"
    return (
        "<b>إعدادات البوت الحالية:</b>\n"
        f"- اسم المتجر: <b>{escape_html_text(get_store_name())}</b>\n"
        f"- السعر الافتراضي: <b>{format_currency(get_default_price())}</b>\n"
        f"- حد أعضاء الفريق: <b>{get_team_max_seats()}</b>\n"
        f"- أيام التنبيه: <b>{get_alert_lead_days()}</b>\n"
        f"- عملة العرض: <b>{escape_html_text(get_currency())}</b>\n"
        f"- الإرسال البريدي: <b>{email_state}</b>\n"
        f"- المدد المتاحة: <b>{', '.join(str(v) for v in get_duration_options())}</b>\n"
        f"- عدد الخدمات: <b>{len(services)}</b>\n"
        f"- عدد المحافظ: <b>{len(payment_methods)}</b>\n"
        f"- عدد المستخدمين النشطين: <b>{len(users)}</b>"
    )


def get_user_display_name(user) -> str:
    return (user.full_name or user.first_name or str(user.id)).strip()


def main_keyboard_for_user(user_id: int):
    return kb_main_for_permissions(lambda permission_key: has_permission(user_id, permission_key))


async def deny_permission(query_or_message, text: str = "ليس لديك صلاحية لهذا الخيار."):
    if hasattr(query_or_message, "answer"):
        await safe_edit(query_or_message, text, reply_markup=main_keyboard_for_user(query_or_message.from_user.id))
    else:
        await query_or_message.reply_text(text, reply_markup=main_keyboard_for_user(query_or_message.from_user.id))




def activity_action_label(action_key: str) -> str:
    mapping = {
        "team_added": "إضافة فريق",
        "team_deleted": "حذف فريق",
        "team_updated": "تعديل فريق",
        "member_added": "إضافة عضو",
        "member_deleted": "حذف عضو",
        "member_updated": "تعديل عضو",
        "withdraw_added": "إضافة سحب",
        "withdraw_updated": "تعديل سحب",
        "withdraw_deleted": "حذف سحب",
        "withdraw_restored": "استعادة سحب",
        "deposit_added": "توريد للنظام",
        "settings_updated": "تعديل إعداد",
        "user_added": "إضافة مستخدم",
        "user_role_updated": "تعديل رتبة مستخدم",
        "user_permission_updated": "تعديل صلاحية مستخدم",
        "user_status_updated": "تفعيل/إيقاف مستخدم",
        "team_restored": "استعادة فريق",
        "member_restored": "استعادة عضو",
    }
    return mapping.get(action_key, action_key)


def user_permissions_summary(user_id: int) -> str:
    permissions = set(get_user_permissions(user_id))
    if not permissions:
        return "لا توجد صلاحيات"
    labels = [PERMISSION_LABELS.get(key, key) for key in PERMISSION_LABELS if key in permissions]
    return "، ".join(labels)


def get_page_slice(items, page: int, page_size: int = PAGE_SIZE):
    total = len(items)
    total_pages = max(1, (total + page_size - 1) // page_size)
    page = max(0, min(page, total_pages - 1))
    start = page * page_size
    end = start + page_size
    return items[start:end], page, total_pages


def get_member_status_info(joined_iso: str, duration_days: int):
    try:
        joined_dt = date.fromisoformat(joined_iso)
        ends_at = joined_dt + timedelta(days=duration_days or 30)
        days_left = (ends_at - date.today()).days
        if days_left >= 0:
            return "نشط", f"متبقي {days_left} يوم", ends_at, days_left
        return "منتهي", f"منذ {abs(days_left)} يوم", ends_at, days_left
    except Exception:
        return "غير معروف", "تعذر احتساب المدة", None, None


def get_team_meta(team_id: int):
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT name, service_type FROM teams WHERE id=?", (team_id,))
    row = cur.fetchone()
    con.close()
    if not row:
        return "بدون فريق", ""
    return row[0] or "بدون فريق", row[1] or ""


def build_edit_member_markup():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("الاسم", callback_data="field_name"),
         InlineKeyboardButton("الإيميل", callback_data="field_email")],
        [InlineKeyboardButton("تاريخ الانضمام", callback_data="field_joined")],
        [InlineKeyboardButton("المبلغ/التصنيف", callback_data="field_amount")],
        [InlineKeyboardButton("طريقة الدفع", callback_data="field_payment")],
        [InlineKeyboardButton("طريقة التواصل", callback_data="field_contact")],
        [InlineKeyboardButton("🔁 تجديد الاشتراك", callback_data="member_renew")],
        [InlineKeyboardButton("رجوع", callback_data="back_edit_member_pick"),
         InlineKeyboardButton("الرئيسية", callback_data="go_home")],
    ])


def build_edit_member_text(member) -> str:
    mid, team_id, name, email, joined_iso, amount, pay, contact, role, is_trial, duration_days, invoice_number, _, _ = member
    contact_label = CONTACT_METHODS.get(contact or "", contact or "-")
    team_name, service_key = get_team_meta(team_id)
    service_label = get_service_label(service_key) if service_key else "-"
    status_label, status_detail, ends_at, _ = get_member_status_info(joined_iso, duration_days or 30)
    trial_tag = unpaid_tag(is_trial)
    ends_text = ends_at.isoformat() if ends_at else "-"
    amount_text = "FREE" if not amount else format_currency(amount)
    return (
        f"<b>تعديل العضو #{mid}</b>\n"
        f"الاسم: {escape_html_text(name)}{trial_tag}\n"
        f"الإيميل: {escape_html_text(email)}\n"
        f"رقم الفاتورة: {escape_html_text(invoice_number or '-')}\n"
        f"الفريق: #{team_id} {escape_html_text(team_name)}\n"
        f"الخدمة: {escape_html_text(service_label)}\n"
        f"تاريخ الانضمام: {escape_html_text(joined_iso)}\n"
        f"تاريخ الانتهاء: {escape_html_text(ends_text)}\n"
        f"حالة العضو: <b>{escape_html_text(status_label)}</b> ({escape_html_text(status_detail)})\n"
        f"المدة الحالية: {duration_days or 30} يوم\n"
        f"المبلغ: {escape_html_text(amount_text)}\n"
        f"طريقة الدفع: {escape_html_text(pay)}\n"
        f"الدور: {escape_html_text(role)}\n"
        f"التواصل: {escape_html_text(contact_label)}\n\n"
        "اختر الإجراء الذي تريد تنفيذه:"
    )


async def render_edit_member_summary(query, member_id: int):
    member = get_member(member_id)
    if not member:
        await safe_edit(query, "العضو غير موجود.", reply_markup=kb_main())
        return MAIN_MENU
    await safe_edit(
        query,
        build_edit_member_text(member),
        parse_mode=ParseMode.HTML,
        reply_markup=build_edit_member_markup(),
    )
    return EDIT_MEMBER_FIELD_CHOICE


def build_pagination_keyboard(page: int, total_pages: int, base_callback: str, back_callback: str):
    rows = []
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀️ السابق", callback_data=f"{base_callback}_{page - 1}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("▶️ التالي", callback_data=f"{base_callback}_{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([
        InlineKeyboardButton("رجوع", callback_data=back_callback),
        InlineKeyboardButton("الرئيسية", callback_data="go_home"),
    ])
    return InlineKeyboardMarkup(rows)


def build_search_result_keyboard(items, item_prefix: str, empty_back_callback: str, retry_callback: str):
    rows = [[InlineKeyboardButton(label, callback_data=f"{item_prefix}{item_id}")] for item_id, label in items]
    rows.append([
        InlineKeyboardButton("بحث جديد", callback_data=retry_callback),
        InlineKeyboardButton("رجوع", callback_data=empty_back_callback),
    ])
    rows.append([InlineKeyboardButton("الرئيسية", callback_data="go_home")])
    return InlineKeyboardMarkup(rows)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    message = update.effective_message
    if not can_access_bot(user.id):
        await message.reply_text(
            "❌ هذا البوت مخصّص للمستخدمين المصرح لهم فقط.\n\n"
            f"معرّف تيليجرام الخاص بك: <code>{user.id}</code>\n"
            "أرسل هذا الرقم إلى مدير المتجر ليضيفك إلى مستخدمي البوت.",
            parse_mode=ParseMode.HTML,
        )
        return ConversationHandler.END
    await message.reply_text(
        f"مرحبًا بك في لوحة إدارة {get_store_name()} ✅",
        reply_markup=main_keyboard_for_user(user.id),
    )
    return MAIN_MENU

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    return await start(update, context)

async def my_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    await update.message.reply_text(f"ID: <code>{user.id}</code>", parse_mode=ParseMode.HTML)

async def ping(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("pong ✅")

def build_member_renew_duration_markup():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("شهر", callback_data="memberrenew_30"),
         InlineKeyboardButton("3 شهور", callback_data="memberrenew_90")],
        [InlineKeyboardButton("6 شهور", callback_data="memberrenew_180"),
         InlineKeyboardButton("سنة", callback_data="memberrenew_365")],
        [InlineKeyboardButton("رجوع", callback_data="back_edit_member_fields"),
         InlineKeyboardButton("الرئيسية", callback_data="go_home")],
    ])


async def render_member_renew_duration_prompt(query):
    await safe_edit(
        query,
        "اختر مدة التجديد.\nفي البوت يبدأ التجديد تلقائيًا من اليوم، وإذا كان الاشتراك ما زال نشطًا فسيتم الاحتفاظ بالأيام المتبقية تلقائيًا. إذا كنت تحتاج تاريخ بداية مخصصًا فاستخدم لوحة الويب.",
        reply_markup=build_member_renew_duration_markup(),
    )
    return EDIT_MEMBER_RENEW_DURATION


async def render_member_renew_amount_prompt(query, selected_days: int, current_amount: float):
    duration_label = get_duration_label(selected_days)
    amount_label = "FREE" if not current_amount else format_currency(current_amount)
    await safe_edit(
        query,
        (
            f"مدة التجديد المختارة: <b>{escape_html_text(duration_label)}</b>\n"
            f"المبلغ الحالي للعضو: <b>{escape_html_text(amount_label)}</b>\n\n"
            "اختر مبلغ التجديد:"
        ),
        parse_mode=ParseMode.HTML,
        reply_markup=kb_member_renew_amount_choice(current_amount, back_callback="back_member_renew_duration"),
    )
    return EDIT_MEMBER_RENEW_AMOUNT_PICK


async def send_member_renewal_result(message_obj, result: dict):
    if not result["email_sent"]:
        await message_obj.reply_text(
            f"📧 لم يتم إرسال الفاتورة إلى البريد تلقائيًا.\nالبريد: {result['email']}\nالسبب: {result['email_status']}"
        )
    try:
        with open(result["invoice_path"], "rb") as invoice_file:
            await message_obj.reply_document(
                InputFile(invoice_file, filename=os.path.basename(result["invoice_path"])),
                caption=(
                    f"📄 <b>فاتورة تجديد الاشتراك</b>\n"
                    f"العضو: <b>{escape_html_text(result['name'])}</b>\n"
                    f"الخدمة: <b>{escape_html_text(result['service_label'])}</b>\n"
                    f"المدة المجددة: <b>{escape_html_text(result['renewed_label'])}</b>\n"
                    f"الانتهاء الجديد: <code>{result['new_ends_at'].isoformat()}</code>\n"
                    f"الإجمالي: <b>{escape_html_text(result['price_text'])}</b>"
                ),
                parse_mode=ParseMode.HTML,
            )
    except Exception:
        pass


async def edit_member_renew_duration(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    mid = context.user_data.get("edit_member_id")
    if not mid:
        await safe_edit(query, "لا يوجد عضو محدد.", reply_markup=kb_main())
        return MAIN_MENU
    if not query.data.startswith("memberrenew_"):
        await safe_edit(query, "خيار غير معروف.", reply_markup=kb_main())
        return MAIN_MENU
    member = get_member(mid)
    if not member:
        await safe_edit(query, "العضو غير موجود.", reply_markup=kb_main())
        return MAIN_MENU
    selected_days = int(query.data.replace("memberrenew_", ""))
    context.user_data["renew_selected_days"] = selected_days
    current_amount = float(member[5] or 0)
    return await render_member_renew_amount_prompt(query, selected_days, current_amount)


async def edit_member_renew_amount_pick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = query.from_user
    mid = context.user_data.get("edit_member_id")
    selected_days = context.user_data.get("renew_selected_days")
    if not mid or not selected_days:
        await safe_edit(query, "تعذر تحديد بيانات التجديد.", reply_markup=kb_main())
        return MAIN_MENU
    member = get_member(mid)
    if not member:
        await safe_edit(query, "العضو غير موجود.", reply_markup=kb_main())
        return MAIN_MENU

    if query.data == "memberrenew_amount_same":
        renewal_amount = float(member[5] or 0)
        result = perform_member_renewal(mid, int(selected_days), renewal_amount, user.id, get_user_display_name(user))
        await safe_edit(
            query,
            (
                f"✅ تم تجديد اشتراك العضو <b>{escape_html_text(result['name'])}</b> بنجاح.\n"
                f"المدة المضافة: <b>{escape_html_text(result['renewed_label'])}</b>\n"
                f"الأيام المتبقية المحتسبة: <b>{result['remaining_days']}</b>\n"
                f"تاريخ الانتهاء الجديد: <code>{result['new_ends_at'].isoformat()}</code>\n"
                f"مبلغ التجديد: <b>{escape_html_text(result['price_text'])}</b>\n"
                f"حالة البريد: <b>{'تم الإرسال' if result['email_sent'] else 'لم يتم الإرسال'}</b>"
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=kb_main(),
        )
        await send_member_renewal_result(query.message, result)
        context.user_data.pop("renew_selected_days", None)
        return MAIN_MENU
    if query.data == "memberrenew_amount_custom":
        await safe_edit(
            query,
            "أدخل مبلغ التجديد الجديد. يمكنك إدخال 0 إذا كان التجديد مجانيًا:",
            reply_markup=kb_text_nav("back_member_renew_amount_pick"),
        )
        return EDIT_MEMBER_RENEW_AMOUNT_CUSTOM

    await safe_edit(query, "خيار غير معروف.", reply_markup=kb_main())
    return MAIN_MENU


async def edit_member_renew_amount_custom(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    mid = context.user_data.get("edit_member_id")
    selected_days = context.user_data.get("renew_selected_days")
    if not mid or not selected_days:
        await update.message.reply_text("تعذر تحديد بيانات التجديد.", reply_markup=kb_main())
        return MAIN_MENU
    txt = (update.message.text or "").strip()
    try:
        renewal_amount = int(float(txt))
        if renewal_amount < 0:
            raise ValueError()
    except Exception:
        await update.message.reply_text("أدخل مبلغًا صحيحًا أكبر من أو يساوي 0.")
        return EDIT_MEMBER_RENEW_AMOUNT_CUSTOM

    try:
        result = perform_member_renewal(mid, int(selected_days), renewal_amount, user.id, get_user_display_name(user))
    except ValueError:
        await update.message.reply_text("العضو غير موجود.", reply_markup=kb_main())
        return MAIN_MENU

    await update.message.reply_text(
        (
            f"✅ تم تجديد اشتراك العضو <b>{escape_html_text(result['name'])}</b> بنجاح.\n"
            f"المدة المضافة: <b>{escape_html_text(result['renewed_label'])}</b>\n"
            f"الأيام المتبقية المحتسبة: <b>{result['remaining_days']}</b>\n"
            f"تاريخ الانتهاء الجديد: <code>{result['new_ends_at'].isoformat()}</code>\n"
            f"مبلغ التجديد: <b>{escape_html_text(result['price_text'])}</b>\n"
            f"حالة البريد: <b>{'تم الإرسال' if result['email_sent'] else 'لم يتم الإرسال'}</b>"
        ),
        parse_mode=ParseMode.HTML,
        reply_markup=kb_main(),
    )
    await send_member_renewal_result(update.message, result)
    context.user_data.pop("renew_selected_days", None)
    return MAIN_MENU

# ==========================================


def _stats_growth_label(value):
    if value is None:
        return "جديد"
    sign = "+" if value > 0 else ""
    return f"{sign}{value:.1f}%"


def perform_member_renewal(
    member_id: int,
    selected_days: int,
    renewal_amount: float,
    operator_id: int,
    operator_name: str,
):
    member = get_member(member_id)
    if not member:
        raise ValueError("member_not_found")

    team_id = int(member[1])
    team_name, service_key = get_team_meta(team_id)
    resolved_team_name = team_name or f"#{team_id}"
    service_label = get_service_label(service_key) if service_key else "-"
    result = renew_member_subscription(
        member_id=member_id,
        selected_days=int(selected_days),
        renewal_amount=float(renewal_amount or 0),
        operator_id=operator_id,
        operator_name=operator_name,
        team_name=resolved_team_name,
        service_label=service_label,
    )
    log_activity(
        operator_id,
        operator_name,
        "member_updated",
        "member",
        str(member_id),
        (
            f"renewed_days={int(selected_days)}, "
            f"renewal_amount={float(renewal_amount or 0):.2f}, "
            f"new_ends_at={result['new_ends_at'].isoformat()}"
        ),
    )
    return {
        **result,
        "service_label": service_label,
    }


# Router
# ==========================================

async def main_menu_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = query.from_user
    if not can_access_bot(user.id):
        await safe_edit(query, "الدخول مقصور على المستخدمين المصرح لهم.")
        return ConversationHandler.END

    data = query.data
    permission_routes = {
        "search_start": "search",
        "search_invoice_start": "search",
        "add_team": "teams_add",
        "add_member": "members_add",
        "view_menu": "view",
        "view_quick": "view",
        "export_all": "exports",
        "stats": "view",
        "withdraw_menu": "withdrawals_manage",
        "wd_add": "withdrawals_manage",
        "wd_deposit": "withdrawals_manage",
        "wd_list": "withdrawals_manage",
        "wd_edit_list": "withdrawals_manage",
        "wd_del_list": "withdrawals_manage",
        "wd_export": "withdrawals_manage",
        "list_teams": "view",
        "edit_team": "teams_edit",
        "edit_member": "members_edit",
        "edit_team_search_start": "teams_edit",
        "edit_member_search_start": "members_edit",
        "del_team_search_start": "teams_delete",
        "del_member_search_start": "members_delete",
        "del_team": "teams_delete",
        "del_member": "members_delete",
        "wd_search_list": "withdrawals_manage",
        "wd_search_edit": "withdrawals_manage",
        "wd_search_delete": "withdrawals_manage",
        "settings_menu": "settings_access",
    }
    required_permission = permission_routes.get(data)
    if required_permission and not has_permission(user.id, required_permission):
        await safe_edit(query, "ليس لديك صلاحية لهذا الخيار.", reply_markup=main_keyboard_for_user(user.id))
        return MAIN_MENU

    if data in {"back_main", "go_home"}:
        await safe_edit(query, "القائمة الرئيسية:", reply_markup=main_keyboard_for_user(user.id))
        return MAIN_MENU
    elif data == "back_view_menu":
        await safe_edit(query, "اختر طريقة العرض:", reply_markup=kb_view_menu(back_callback="go_home"))
        return MAIN_MENU
    elif data == "back_add_team_name":
        await safe_edit(query, "أدخل <b>اسم الفريق</b>:", parse_mode=ParseMode.HTML, reply_markup=kb_text_nav("go_home"))
        return ADD_TEAM_NAME
    elif data == "back_add_team_service":
        await safe_edit(
            query,
            "اختر <b>الخدمة</b> الخاصة بهذا الفريق:",
            reply_markup=kb_team_services(back_callback="back_add_team_name"),
            parse_mode=ParseMode.HTML
        )
        return ADD_TEAM_SERVICE
    elif data == "back_add_member_service":
        await safe_edit(
            query,
            "اختر <b>الخدمة</b> لهذا العضو:",
            reply_markup=kb_member_services(back_callback="go_home"),
            parse_mode=ParseMode.HTML
        )
        return ADD_MEMBER_SERVICE
    elif data == "back_add_member_name":
        service_key = context.user_data.get("member_service_key")
        service_label = get_service_label(service_key) if service_key else "الخدمة"
        if service_key and service_key in get_team_service_keys():
            teams = list_teams_by_service(service_key)
            buttons = [
                [InlineKeyboardButton(f"#{tid} — {name}", callback_data=f"member_team_{tid}")]
                for tid, name, *_ in teams
            ]
            buttons.append([
                InlineKeyboardButton(
                    "أخرى (متجر آخر / بدون فريق من قائمتك)",
                    callback_data=f"member_team_other_{service_key}"
                )
            ])
            buttons.append([
                InlineKeyboardButton("رجوع", callback_data="back_add_member_service"),
                InlineKeyboardButton("الرئيسية", callback_data="go_home"),
            ])
            await safe_edit(
                query,
                f"اختر الفريق لخدمة <b>{service_label}</b> أو اختر <b>أخرى</b>:",
                reply_markup=InlineKeyboardMarkup(buttons),
                parse_mode=ParseMode.HTML,
            )
            return ADD_MEMBER_TEAM
        await safe_edit(
            query,
            "اختر <b>الخدمة</b> لهذا العضو:",
            reply_markup=kb_member_services(back_callback="go_home"),
            parse_mode=ParseMode.HTML
        )
        return ADD_MEMBER_SERVICE
    elif data == "back_add_team_created":
        await safe_edit(query, "أدخل <b>تاريخ الإنشاء</b> (YYYY-MM-DD) أو اختر <code>Today</code>:", parse_mode=ParseMode.HTML, reply_markup=kb_today_shortcuts("today_team_created", back_callback="back_add_team_service"))
        return ADD_TEAM_CREATED
    elif data == "today_team_created":
        created = date.today()
        context.user_data["team_created"] = created
        service_key = context.user_data.get("team_service_key")
        await safe_edit(
            query,
            f"تاريخ الإنشاء: {created}\nنوع الخدمة: {service_key}\nاختر مدة صلاحية الفريق:",
            reply_markup=kb_duration_options("teamdur", back_callback="back_add_team_created")
        )
        return ADD_TEAM_DURATION
    elif data == "back_add_member_email":
        await safe_edit(query, "أدخل <b>الإيميل المُفعّل</b> (أي بريد إلكتروني):", parse_mode=ParseMode.HTML, reply_markup=kb_text_nav("back_add_member_name"))
        return ADD_MEMBER_EMAIL
    elif data == "back_add_member_joined":
        await safe_edit(query, "أدخل <b>تاريخ الانضمام</b> (YYYY-MM-DD) أو اختر <code>Today</code>:", parse_mode=ParseMode.HTML, reply_markup=kb_today_shortcuts("today_member_joined", back_callback="back_add_member_email"))
        return ADD_MEMBER_JOINED
    elif data == "today_member_joined":
        joined = date.today()
        context.user_data["member_joined"] = joined
        context.user_data["member_role"] = "Member"
        await safe_edit(query, "اختر مدة الاشتراك:", reply_markup=kb_duration_options("memberdur", back_callback="back_add_member_joined"))
        return ADD_MEMBER_DURATION
    elif data == "today_edit_team_created":
        tid = context.user_data.get("edit_team_id")
        if not tid:
            await safe_edit(query, "لا يوجد فريق محدد.", reply_markup=kb_main())
            return MAIN_MENU
        new_created = date.today()
        team = get_team(tid)
        if team and new_created > date.fromisoformat(team[3]):
            await safe_edit(query, "تاريخ الإنشاء لا يمكن أن يكون بعد تاريخ الانتهاء.")
            return EDIT_TEAM_SET_CREATED
        update_team_dates(tid, created_at=new_created)
        await safe_edit(query, f"✅ تم تعديل تاريخ الإنشاء للفريق #{tid} إلى <code>{new_created.isoformat()}</code>.", parse_mode=ParseMode.HTML, reply_markup=kb_main())
        return MAIN_MENU
    elif data == "today_edit_team_ends":
        tid = context.user_data.get("edit_team_id")
        if not tid:
            await safe_edit(query, "لا يوجد فريق محدد.", reply_markup=kb_main())
            return MAIN_MENU
        new_ends = date.today()
        team = get_team(tid)
        if team and new_ends < date.fromisoformat(team[2]):
            await safe_edit(query, "تاريخ الانتهاء لا يمكن أن يكون قبل تاريخ الإنشاء.")
            return EDIT_TEAM_SET_ENDS
        update_team_dates(tid, ends_at=new_ends)
        await safe_edit(query, f"✅ تم تعديل تاريخ الانتهاء للفريق #{tid} إلى <code>{new_ends.isoformat()}</code>.", parse_mode=ParseMode.HTML, reply_markup=kb_main())
        return MAIN_MENU
    elif data == "today_edit_member_joined":
        mid = context.user_data.get("edit_member_id")
        if not mid:
            await safe_edit(query, "لا يوجد عضو محدد.", reply_markup=kb_main())
            return MAIN_MENU
        joined = date.today()
        update_member(mid, joined_at=joined)
        await safe_edit(query, f"✅ تم تعديل تاريخ الانضمام إلى <code>{joined.isoformat()}</code>.", parse_mode=ParseMode.HTML, reply_markup=kb_main())
        return MAIN_MENU
    elif data == "back_add_member_duration":
        service_label = get_service_label(context.user_data.get("member_service_key")) if context.user_data.get("member_service_key") else "الخدمة"
        await safe_edit(
            query,
            f"اختر <b>مدة الاشتراك</b> لـ <b>{escape_html_text(service_label)}</b>:",
            reply_markup=kb_duration_options("memberdur", back_callback="back_add_member_joined"),
            parse_mode=ParseMode.HTML
        )
        return ADD_MEMBER_DURATION
    elif data == "back_add_member_amount":
        await safe_edit(query, "اختر قيمة الاشتراك:", reply_markup=kb_price_options_helper(back_callback="back_add_member_duration"))
        return ADD_MEMBER_AMOUNT
    elif data == "back_add_member_method":
        include_free = context.user_data.get("member_amount", 0) == 0
        await safe_edit(
            query,
            "اختر طريقة الدفع:",
            reply_markup=kb_payment_methods(include_free=include_free, back_callback="back_add_member_amount")
        )
        return ADD_MEMBER_METHOD
    elif data == "back_add_service_pick":
        await safe_edit(
            query,
            "اختر <b>الخدمة</b> التي قمت بشرائها من المورِّد:",
            reply_markup=kb_service_purchase(back_callback="go_home"),
            parse_mode=ParseMode.HTML
        )
        return ADD_SERVICE_PICK
    elif data == "back_edit_member_pick":
        team_id = context.user_data.get("edit_member_team_id")
        if not team_id:
            await safe_edit(query, "ظ„ط§ ظٹظˆط¬ط¯ ظپط±ظٹظ‚ ظ…ط­ط¯ط¯.", reply_markup=kb_main())
            return MAIN_MENU
        return await render_member_picker_page(query, int(team_id), 0, "edit")
    elif data == "back_edit_member_fields":
        mid = context.user_data.get("edit_member_id")
        if not mid:
            await safe_edit(query, "لا يوجد عضو محدد.", reply_markup=kb_main())
            return MAIN_MENU
        return await render_edit_member_summary(query, mid)
    elif data == "back_member_renew_duration":
        return await render_member_renew_duration_prompt(query)
    elif data == "back_member_renew_amount_pick":
        mid = context.user_data.get("edit_member_id")
        selected_days = context.user_data.get("renew_selected_days")
        if not mid or not selected_days:
            await safe_edit(query, "تعذر تحديد بيانات التجديد.", reply_markup=kb_main())
            return MAIN_MENU
        member = get_member(mid)
        if not member:
            await safe_edit(query, "العضو غير موجود.", reply_markup=kb_main())
            return MAIN_MENU
        current_amount = float(member[5] or 0)
        return await render_member_renew_amount_prompt(query, int(selected_days), current_amount)

    elif data == "back_delete_team_pick":
        return await render_team_picker_page(query, 0, "del_team")
    elif data == "back_team_action":
        tid = context.user_data.get("edit_team_id")
        if not tid:
            await safe_edit(query, "لا يوجد فريق محدد.", reply_markup=kb_main())
            return MAIN_MENU
        team = get_team(tid)
        if not team:
            await safe_edit(query, "الفريق غير موجود.", reply_markup=kb_main())
            return MAIN_MENU
        _, name, created_iso, ends_iso = team
        await safe_edit(
            query,
            f"<b>الفريق #{tid} — {escape_html_text(name)}</b>\n"
            f"تاريخ الإنشاء: <code>{created_iso}</code>\n"
            f"تاريخ الانتهاء: <code>{ends_iso}</code>\n"
            "اختر ما تريد تعديله:",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("تعديل تاريخ الانتهاء", callback_data="edit_ends")],
                [InlineKeyboardButton("تعديل تاريخ الإنشاء", callback_data="edit_created")],
                [InlineKeyboardButton("تجديد 29 يوم إضافية", callback_data="renew_29")],
                [InlineKeyboardButton("تفاصيل الفريق", callback_data="team_details")],
                [InlineKeyboardButton("رجوع", callback_data="page_edit_team_0"),
                 InlineKeyboardButton("الرئيسية", callback_data="go_home")],
            ]),
        )
        return TEAM_ACTION
    elif data == "back_withdraw_amount":
        await safe_edit(
            query,
            f"الرصيد الحالي: <b>{int(net_balance())} YER</b>\nأدخل مبلغ السحب:",
            parse_mode=ParseMode.HTML,
            reply_markup=kb_text_nav("withdraw_menu"),
        )
        return WITHDRAW_AMOUNT
    elif data == "back_withdraw_admin":
        await safe_edit(query, "اختر من قام بالسحب:", reply_markup=kb_withdraw_admins(back_callback="back_withdraw_amount"))
        return WITHDRAW_ADMIN
    elif data == "back_deposit_amount":
        await safe_edit(
            query,
            f"الرصيد الحالي: <b>{escape_html_text(format_currency(net_balance()))}</b>\nأدخل مبلغ التوريد:",
            parse_mode=ParseMode.HTML,
            reply_markup=kb_text_nav("withdraw_menu"),
        )
        return DEPOSIT_AMOUNT
    elif data == "back_deposit_note":
        amount = float(context.user_data.get("deposit_amount", 0))
        await safe_edit(
            query,
            f"مبلغ التوريد: <b>{escape_html_text(format_currency(amount))}</b>\nأدخل ملاحظة أو سبب التوريد:",
            parse_mode=ParseMode.HTML,
            reply_markup=kb_text_nav("back_deposit_amount"),
        )
        return DEPOSIT_NOTE
    elif data == "back_withdraw_edit_list":
        return await render_withdraw_edit_page(query, 0)
    elif data == "back_withdraw_edit_amount":
        wd_id = context.user_data.get("wd_edit_id")
        withdrawal = get_withdrawal(wd_id) if wd_id else None
        if not withdrawal:
            await safe_edit(query, "السحب غير موجود.", reply_markup=kb_withdraw_menu(back_callback="go_home"))
            return WITHDRAW_MENU
        _, amount, reason, admin_id, admin_name, created_at = withdrawal
        context.user_data["wd_edit_old_amount"] = float(amount)
        context.user_data["wd_edit_old_reason"] = reason
        await safe_edit(
            query,
            f"السحب الحالي:\nالمبلغ: <b>{int(amount)} YER</b>\nالسبب: {escape_html_text(reason)}\nبواسطة: {escape_html_text(admin_name)}\nالتاريخ: {created_at}\n\nأدخل المبلغ الجديد:",
            parse_mode=ParseMode.HTML,
            reply_markup=kb_text_nav("back_withdraw_edit_list"),
        )
        return WITHDRAW_EDIT_AMOUNT

    elif data == "search_start":
        await safe_edit(query, "🔍 <b>البحث الشامل</b>\n\nأدخل كلمة البحث (اسم العضو، الإيميل، اسم الفريق، الخدمة، أو رقم الفاتورة):", parse_mode=ParseMode.HTML, reply_markup=kb_text_nav("go_home"))
        return SEARCH_INPUT
    elif data == "search_invoice_start":
        await safe_edit(query, "🧾 <b>بحث برقم الفاتورة</b>\n\nأدخل رقم الفاتورة كاملًا، مثال:\n<code>INV-210-20260320175037</code>", parse_mode=ParseMode.HTML, reply_markup=kb_text_nav("go_home"))
        return SEARCH_INVOICE_INPUT

    elif data == "add_team":
        await safe_edit(query, "أدخل <b>اسم الفريق</b>:", parse_mode=ParseMode.HTML, reply_markup=kb_text_nav("go_home"))
        return ADD_TEAM_NAME

    elif data == "add_member":
        await safe_edit(
            query,
            "اختر <b>الخدمة</b> لهذا العضو:",
            reply_markup=kb_member_services(back_callback="go_home"),
            parse_mode=ParseMode.HTML
        )
        return ADD_MEMBER_SERVICE

    elif data == "add_service":
        await safe_edit(
            query,
            "اختر <b>الخدمة</b> التي قمت بشرائها من المورِّد:",
            reply_markup=kb_service_purchase(back_callback="go_home"),
            parse_mode=ParseMode.HTML
        )
        return ADD_SERVICE_PICK

    elif data == "view_menu":
        await safe_edit(query, "اختر طريقة العرض:", reply_markup=kb_view_menu(back_callback="go_home"))
        return MAIN_MENU

    elif data == "view_quick":
        await render_quick_view_page(query, 0)
        return MAIN_MENU

    elif data == "export_all":
        await export_all_handler(query, context)
        return MAIN_MENU

    elif data == "stats":
        text = await build_stats_text()
        await safe_edit(query, text, parse_mode=ParseMode.HTML, reply_markup=kb_main())
        return MAIN_MENU

    elif data == "withdraw_menu":
        await safe_edit(query, "قائمة السحوبات:", reply_markup=kb_withdraw_menu(back_callback="go_home"))
        return WITHDRAW_MENU

    elif data == "list_teams":
        await render_teams_page(query, 0)
        return MAIN_MENU

    elif data == "edit_team":
        return await render_team_picker_page(query, 0, "edit_team")

    elif data == "edit_member":
        return await render_team_picker_page(query, 0, "edit_member")

    elif data == "edit_team_search_start":
        await safe_edit(
            query,
            "أدخل اسم الفريق أو رقم الفريق أو نوع الخدمة للبحث:",
            reply_markup=kb_text_nav("page_edit_team_0"),
        )
        return EDIT_TEAM_SEARCH_INPUT

    elif data == "edit_member_search_start":
        await safe_edit(
            query,
            "أدخل اسم العضو أو الإيميل أو رقم العضو أو رقم الفاتورة للبحث:",
            reply_markup=kb_text_nav("page_edit_member_0"),
        )
        return EDIT_MEMBER_SEARCH_INPUT

    elif data == "del_team_search_start":
        await safe_edit(
            query,
            "أدخل اسم الفريق أو رقم الفريق أو نوع الخدمة للبحث:",
            reply_markup=kb_text_nav("page_del_team_0"),
        )
        return DELETE_TEAM_SEARCH_INPUT

    elif data == "del_member_search_start":
        await safe_edit(
            query,
            "أدخل اسم العضو أو الإيميل أو رقم العضو أو رقم الفاتورة للبحث:",
            reply_markup=kb_text_nav("page_del_member_0"),
        )
        return DELETE_MEMBER_SEARCH_INPUT

    elif data == "wd_search_list":
        context.user_data["withdraw_search_mode"] = "list"
        await safe_edit(
            query,
            "أدخل رقم السحب أو المبلغ أو السبب أو اسم المسؤول للبحث:",
            reply_markup=kb_text_nav("page_wdlist_0"),
        )
        return WITHDRAW_SEARCH_INPUT

    elif data == "wd_search_edit":
        context.user_data["withdraw_search_mode"] = "edit"
        await safe_edit(
            query,
            "أدخل رقم السحب أو المبلغ أو السبب أو اسم المسؤول للبحث:",
            reply_markup=kb_text_nav("page_wdedit_0"),
        )
        return WITHDRAW_SEARCH_INPUT

    elif data == "wd_search_delete":
        context.user_data["withdraw_search_mode"] = "delete"
        await safe_edit(
            query,
            "أدخل رقم السحب أو المبلغ أو السبب أو اسم المسؤول للبحث:",
            reply_markup=kb_text_nav("page_wddel_0"),
        )
        return WITHDRAW_SEARCH_INPUT

    elif data == "del_team":
        return await render_team_picker_page(query, 0, "del_team")

    elif data == "del_member":
        return await render_team_picker_page(query, 0, "del_member")

    elif data in ("wd_add", "wd_deposit", "wd_list", "wd_edit_list", "wd_del_list", "wd_export"):
        return await withdraw_menu_router(query, context, data)

    elif data.startswith("page_teams_"):
        await render_teams_page(query, int(data.rsplit("_", 1)[1]))
        return MAIN_MENU

    elif data.startswith("page_quick_"):
        await render_quick_view_page(query, int(data.rsplit("_", 1)[1]))
        return MAIN_MENU

    elif data.startswith("page_wdlist_"):
        await render_withdrawals_page(query, int(data.rsplit("_", 1)[1]))
        return WITHDRAW_MENU

    elif data.startswith("page_wddel_"):
        return await render_withdraw_delete_page(query, int(data.rsplit("_", 1)[1]))

    elif data.startswith("page_wdedit_"):
        return await render_withdraw_edit_page(query, int(data.rsplit("_", 1)[1]))

    elif data.startswith("page_edit_team_"):
        return await render_team_picker_page(query, int(data.rsplit("_", 1)[1]), "edit_team")

    elif data.startswith("page_edit_member_"):
        return await render_team_picker_page(query, int(data.rsplit("_", 1)[1]), "edit_member")

    elif data.startswith("page_del_team_"):
        return await render_team_picker_page(query, int(data.rsplit("_", 1)[1]), "del_team")

    elif data.startswith("page_del_member_"):
        return await render_team_picker_page(query, int(data.rsplit("_", 1)[1]), "del_member")

    elif data == "settings_menu":
        await safe_edit(query, build_settings_text(), parse_mode=ParseMode.HTML, reply_markup=kb_settings_menu(back_callback="go_home"))
        return SETTINGS_MENU

    elif data.startswith("settings_"):
        return await settings_menu_router(query, context, data)

    else:
        await safe_edit(query, "أمر غير معروف.", reply_markup=kb_main())
        return MAIN_MENU


async def settings_menu_router(query, context: ContextTypes.DEFAULT_TYPE, data: str):
    user = query.from_user
    if not has_permission(user.id, "settings_access"):
        await safe_edit(query, "ليس لديك صلاحية لدخول الإعدادات.", reply_markup=main_keyboard_for_user(user.id))
        return MAIN_MENU

    if data == "settings_menu" or data == "settings_view":
        await safe_edit(query, build_settings_text(), parse_mode=ParseMode.HTML, reply_markup=kb_settings_menu(back_callback="go_home"))
        return SETTINGS_MENU
    if data == "settings_email_toggle":
        new_value = not email_notifications_enabled()
        set_setting("email_enabled", "1" if new_value else "0")
        log_activity(user.id, get_user_display_name(user), "settings_updated", "setting", "email_enabled", f"email_enabled={int(new_value)}")
        state_text = "تم تشغيل" if new_value else "تم إيقاف"
        await safe_edit(query, f"✅ {state_text} الإرسال البريدي.", reply_markup=kb_settings_menu(back_callback="go_home"))
        return SETTINGS_MENU
    if data == "settings_add_service":
        await safe_edit(query, "أدخل اسم الخدمة الجديدة:", reply_markup=kb_text_nav("settings_menu"))
        return SETTINGS_ADD_SERVICE_NAME
    if data == "settings_add_wallet":
        await safe_edit(query, "أدخل اسم المحفظة أو طريقة الدفع الجديدة:", reply_markup=kb_text_nav("settings_menu"))
        return SETTINGS_ADD_WALLET
    if data == "settings_store_name":
        await safe_edit(query, "أدخل اسم المتجر الجديد:", reply_markup=kb_text_nav("settings_menu"))
        return SETTINGS_EDIT_STORE_NAME
    if data == "settings_default_price":
        await safe_edit(query, "أدخل السعر الافتراضي الجديد:", reply_markup=kb_text_nav("settings_menu"))
        return SETTINGS_EDIT_DEFAULT_PRICE
    if data == "settings_team_max":
        await safe_edit(query, "أدخل الحد الأقصى لأعضاء الفريق:", reply_markup=kb_text_nav("settings_menu"))
        return SETTINGS_EDIT_TEAM_MAX
    if data == "settings_alert_days":
        await safe_edit(query, "أدخل عدد الأيام قبل التنبيه:", reply_markup=kb_text_nav("settings_menu"))
        return SETTINGS_EDIT_ALERT_DAYS
    if data == "settings_currency":
        await safe_edit(query, "أدخل عملة العرض الجديدة، مثال: YER أو USD أو SAR", reply_markup=kb_text_nav("settings_menu"))
        return SETTINGS_EDIT_CURRENCY
    if data == "settings_reminder_text":
        await safe_edit(
            query,
            "أرسل نص رسالة التذكير الجديد.\n\nالمتغيرات المتاحة:\n"
            "{customer_name}\n{store_name}\n{service_label}\n{team_name}\n{invoice_number}\n{end_date}\n{days_left}",
            reply_markup=kb_text_nav("settings_menu"),
        )
        return SETTINGS_EDIT_REMINDER_TEXT
    if data == "settings_invoice_text":
        await safe_edit(
            query,
            "أرسل نص رسالة الفاتورة الجديد.\n\nالمتغيرات المتاحة:\n"
            "{customer_name}\n{store_name}\n{invoice_number}\n{invoice_date}\n{service_label}\n{duration_label}\n{end_date}\n{total_price}",
            reply_markup=kb_text_nav("settings_menu"),
        )
        return SETTINGS_EDIT_INVOICE_TEXT
    if data == "settings_users_menu":
        if not has_permission(user.id, "user_management"):
            await safe_edit(query, "ليس لديك صلاحية إدارة المستخدمين.", reply_markup=kb_settings_menu(back_callback="go_home"))
            return SETTINGS_MENU
        return await render_users_menu(query)
    if data == "settings_users_add":
        if not has_permission(user.id, "user_management"):
            await safe_edit(query, "ليس لديك صلاحية إدارة المستخدمين.", reply_markup=kb_settings_menu(back_callback="go_home"))
            return SETTINGS_MENU
        await safe_edit(query, "أدخل آيدي المستخدم الجديد:", reply_markup=kb_text_nav("settings_users_menu"))
        return SETTINGS_USER_ADD_ID
    if data in {"settings_new_user_role_admin", "settings_new_user_role_user"}:
        new_user_id = context.user_data.get("settings_new_user_id")
        new_user_name = context.user_data.get("settings_new_user_name")
        if not new_user_id or not new_user_name:
            await safe_edit(query, "بيانات المستخدم الجديد غير مكتملة.", reply_markup=kb_settings_menu(back_callback="go_home"))
            return SETTINGS_MENU
        role = "admin" if data.endswith("_admin") else "user"
        upsert_bot_user(int(new_user_id), new_user_name, role=role, is_active=True)
        log_activity(user.id, get_user_display_name(user), "user_added", "bot_user", str(new_user_id), f"name={new_user_name}, role={role}")
        context.user_data["settings_selected_user_id"] = int(new_user_id)
        return await render_user_action(query, int(new_user_id), "✅ تم إنشاء المستخدم بنجاح.")
    if data == "settings_users_list":
        if not has_permission(user.id, "user_management"):
            await safe_edit(query, "ليس لديك صلاحية إدارة المستخدمين.", reply_markup=kb_settings_menu(back_callback="go_home"))
            return SETTINGS_MENU
        return await render_users_picker(query, 0)
    if data.startswith("settings_users_page_"):
        return await render_users_picker(query, int(data.rsplit("_", 1)[1]))
    if data.startswith("settings_user_pick_"):
        selected_user_id = int(data.replace("settings_user_pick_", "", 1))
        context.user_data["settings_selected_user_id"] = selected_user_id
        return await render_user_action(query, selected_user_id)
    if data == "settings_user_make_admin":
        selected_user_id = context.user_data.get("settings_selected_user_id")
        if selected_user_id:
            set_user_role(int(selected_user_id), "admin")
            log_activity(user.id, get_user_display_name(user), "user_role_updated", "bot_user", str(selected_user_id), "role=admin")
            return await render_user_action(query, int(selected_user_id), "✅ تم تحويل المستخدم إلى أدمن كامل.")
    if data == "settings_user_make_user":
        selected_user_id = context.user_data.get("settings_selected_user_id")
        if selected_user_id:
            set_user_role(int(selected_user_id), "user")
            log_activity(user.id, get_user_display_name(user), "user_role_updated", "bot_user", str(selected_user_id), "role=user")
            return await render_user_action(query, int(selected_user_id), "✅ تم تحويل المستخدم إلى يوزر عادي.")
    if data == "settings_user_permissions":
        selected_user_id = context.user_data.get("settings_selected_user_id")
        if selected_user_id:
            return await render_user_permissions(query, int(selected_user_id))
    if data == "settings_user_toggle_active":
        selected_user_id = context.user_data.get("settings_selected_user_id")
        selected_user = get_bot_user(int(selected_user_id)) if selected_user_id else None
        if selected_user:
            new_state = not bool(selected_user[3])
            set_user_active(int(selected_user_id), new_state)
            log_activity(user.id, get_user_display_name(user), "user_status_updated", "bot_user", str(selected_user_id), f"is_active={int(new_state)}")
            return await render_user_action(query, int(selected_user_id), "✅ تم تحديث حالة المستخدم.")
    if data.startswith("settings_perm_toggle_"):
        permission_key = data.replace("settings_perm_toggle_", "", 1)
        selected_user_id = context.user_data.get("settings_selected_user_id")
        if selected_user_id and permission_key in PERMISSION_LABELS:
            current_permissions = set(get_user_permissions(int(selected_user_id)))
            new_allowed = permission_key not in current_permissions
            set_user_permission(int(selected_user_id), permission_key, new_allowed)
            log_activity(
                user.id,
                get_user_display_name(user),
                "user_permission_updated",
                "bot_user",
                str(selected_user_id),
                f"{permission_key}={'1' if new_allowed else '0'}",
            )
            return await render_user_permissions(query, int(selected_user_id), "✅ تم تحديث الصلاحية.")
    if data == "settings_activity_log":
        if not has_permission(user.id, "activity_view"):
            await safe_edit(query, "ليس لديك صلاحية عرض سجل النشاط.", reply_markup=kb_settings_menu(back_callback="go_home"))
            return SETTINGS_MENU
        return await render_activity_logs(query, 0)
    if data.startswith("settings_activity_page_"):
        return await render_activity_logs(query, int(data.rsplit("_", 1)[1]))
    if data == "settings_deleted_items":
        return await render_deleted_items(query, 0)
    if data == "settings_deleted_filter_member":
        return await render_deleted_items(query, 0, "member")
    if data == "settings_deleted_filter_team":
        return await render_deleted_items(query, 0, "team")
    if data == "settings_deleted_filter_withdrawal":
        return await render_deleted_items(query, 0, "withdrawal")
    if data == "settings_deleted_filter_deposit":
        return await render_deleted_items(query, 0, "deposit")
    if data.startswith("settings_deleted_page_"):
        payload = data.replace("settings_deleted_page_", "", 1)
        entity_type = ""
        if payload.endswith("_member"):
            payload = payload[:-7]
            entity_type = "member"
        elif payload.endswith("_team"):
            payload = payload[:-5]
            entity_type = "team"
        elif payload.endswith("_withdrawal"):
            payload = payload[:-11]
            entity_type = "withdrawal"
        elif payload.endswith("_deposit"):
            payload = payload[:-8]
            entity_type = "deposit"
        return await render_deleted_items(query, int(payload), entity_type)
    if data.startswith("settings_restore_deleted_"):
        deleted_item_id = int(data.replace("settings_restore_deleted_", "", 1))
        ok, message, entity_type, entity_id = restore_deleted_item(
            deleted_item_id,
            restored_by_id=user.id,
            restored_by_name=get_user_display_name(user),
        )
        if ok:
            action_key = {
                "member": "member_restored",
                "team": "team_restored",
                "withdrawal": "withdraw_restored",
                "deposit": "deposit_restored",
            }.get(entity_type, "settings_updated")
            log_activity(
                user.id,
                get_user_display_name(user),
                action_key,
                entity_type,
                str(entity_id or ""),
                f"deleted_item_id={deleted_item_id}",
            )
            return await render_deleted_items(query, 0, entity_type if entity_type in {"member", "team", "withdrawal", "deposit"} else "")
        await safe_edit(query, f"❌ {escape_html_text(message)}", reply_markup=kb_settings_menu(back_callback="go_home"))
        return SETTINGS_MENU
    if data == "settings_remove_service":
        services = list_services(active_only=True)
        if not services:
            await safe_edit(query, "لا توجد خدمات لإزالتها.", reply_markup=kb_settings_menu(back_callback="go_home"))
            return SETTINGS_MENU
        kb = [[InlineKeyboardButton(label, callback_data=f"settings_remove_service_{service_key}")]
              for service_key, label, *_ in services]
        kb.append([InlineKeyboardButton("رجوع", callback_data="settings_menu")])
        await safe_edit(query, "اختر الخدمة التي تريد تعطيلها:", reply_markup=InlineKeyboardMarkup(kb))
        return SETTINGS_REMOVE_SERVICE
    if data.startswith("settings_remove_service_"):
        service_key = data.replace("settings_remove_service_", "", 1)
        remove_service_option(service_key)
        log_activity(user.id, get_user_display_name(user), "settings_updated", "service", service_key, "removed")
        await safe_edit(query, "✅ تم تعطيل الخدمة.", reply_markup=kb_settings_menu(back_callback="go_home"))
        return SETTINGS_MENU
    if data == "settings_remove_wallet":
        methods = [name for name, *_ in list_payment_method_options(active_only=True)]
        if not methods:
            await safe_edit(query, "لا توجد محافظ لإزالتها.", reply_markup=kb_settings_menu(back_callback="go_home"))
            return SETTINGS_MENU
        context.user_data["settings_wallets"] = methods
        kb = [[InlineKeyboardButton(name, callback_data=f"settings_remove_wallet_{idx}")]
              for idx, name in enumerate(methods)]
        kb.append([InlineKeyboardButton("رجوع", callback_data="settings_menu")])
        await safe_edit(query, "اختر المحفظة التي تريد تعطيلها:", reply_markup=InlineKeyboardMarkup(kb))
        return SETTINGS_REMOVE_WALLET
    if data.startswith("settings_remove_wallet_"):
        idx = int(data.replace("settings_remove_wallet_", "", 1))
        wallets = context.user_data.get("settings_wallets", [])
        if 0 <= idx < len(wallets):
            remove_payment_method_option(wallets[idx])
            log_activity(user.id, get_user_display_name(user), "settings_updated", "payment_method", wallets[idx], "removed")
            await safe_edit(query, "✅ تم تعطيل المحفظة.", reply_markup=kb_settings_menu(back_callback="go_home"))
            return SETTINGS_MENU
    if data == "settings_service_type_team":
        service_label = context.user_data.get("settings_new_service_label")
        if not service_label:
            await safe_edit(query, "حدث خلل، أعد المحاولة من جديد.", reply_markup=kb_settings_menu(back_callback="go_home"))
            return SETTINGS_MENU
        add_service_option(service_label, is_team_service=True)
        log_activity(user.id, get_user_display_name(user), "settings_updated", "service", service_label, "added_team")
        await safe_edit(query, "✅ تمت إضافة الخدمة كخدمة فرق.", reply_markup=kb_settings_menu(back_callback="go_home"))
        return SETTINGS_MENU
    if data == "settings_service_type_general":
        service_label = context.user_data.get("settings_new_service_label")
        if not service_label:
            await safe_edit(query, "حدث خلل، أعد المحاولة من جديد.", reply_markup=kb_settings_menu(back_callback="go_home"))
            return SETTINGS_MENU
        add_service_option(service_label, is_team_service=False)
        log_activity(user.id, get_user_display_name(user), "settings_updated", "service", service_label, "added_general")
        await safe_edit(query, "✅ تمت إضافة الخدمة كخدمة عامة.", reply_markup=kb_settings_menu(back_callback="go_home"))
        return SETTINGS_MENU

    await safe_edit(query, "خيار إعدادات غير معروف.", reply_markup=kb_settings_menu(back_callback="go_home"))
    return SETTINGS_MENU


async def render_users_menu(query, notice: str = ""):
    text = "👤 <b>إدارة المستخدمين</b>\nاختر العملية المطلوبة:"
    if notice:
        text = f"{notice}\n\n{text}"
    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ إضافة مستخدم", callback_data="settings_users_add")],
        [InlineKeyboardButton("🛠 تعديل المستخدمين والصلاحيات", callback_data="settings_users_list")],
        [InlineKeyboardButton("رجوع", callback_data="settings_menu"),
         InlineKeyboardButton("الرئيسية", callback_data="go_home")],
    ])
    await safe_edit(query, text, parse_mode=ParseMode.HTML, reply_markup=markup)
    return SETTINGS_USERS_MENU


async def render_users_picker(query, page: int):
    users = list_bot_users(active_only=False)
    if not users:
        return await render_users_menu(query, "لا يوجد مستخدمون بعد.")
    page_items, page, total_pages = get_page_slice(users, page)
    rows = []
    for user_id, name, role, is_active, *_ in page_items:
        role_label = "أدمن" if role == "admin" else "يوزر"
        state_label = "نشط" if is_active else "موقوف"
        rows.append([InlineKeyboardButton(f"{name} | {role_label} | {state_label}", callback_data=f"settings_user_pick_{user_id}")])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀ السابق", callback_data=f"settings_users_page_{page - 1}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("▶ التالي", callback_data=f"settings_users_page_{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([
        InlineKeyboardButton("رجوع", callback_data="settings_users_menu"),
        InlineKeyboardButton("الرئيسية", callback_data="go_home"),
    ])
    await safe_edit(query, f"👤 <b>المستخدمون</b>\nالصفحة {page + 1}/{total_pages}", parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(rows))
    return SETTINGS_USER_PICK


async def render_user_action(query, user_id: int, notice: str = ""):
    row = get_bot_user(user_id)
    if not row:
        await safe_edit(query, "المستخدم غير موجود.", reply_markup=kb_settings_menu(back_callback="go_home"))
        return SETTINGS_MENU
    _, name, role, is_active, _, _ = row
    role_label = "أدمن كامل" if role == "admin" else "يوزر عادي"
    status_label = "نشط" if is_active else "موقوف"
    text = (
        f"<b>{escape_html_text(name)}</b>\n"
        f"ID: <code>{user_id}</code>\n"
        f"الرتبة: <b>{role_label}</b>\n"
        f"الحالة: <b>{status_label}</b>\n"
        f"الصلاحيات: {escape_html_text(user_permissions_summary(user_id))}"
    )
    if notice:
        text = f"{notice}\n\n{text}"
    markup = InlineKeyboardMarkup([
        [InlineKeyboardButton("👑 جعله أدمن", callback_data="settings_user_make_admin"),
         InlineKeyboardButton("👤 جعله يوزر", callback_data="settings_user_make_user")],
        [InlineKeyboardButton("🛡 تعديل الصلاحيات", callback_data="settings_user_permissions")],
        [InlineKeyboardButton("🔁 تفعيل/إيقاف", callback_data="settings_user_toggle_active")],
        [InlineKeyboardButton("رجوع", callback_data="settings_users_list"),
         InlineKeyboardButton("الرئيسية", callback_data="go_home")],
    ])
    await safe_edit(query, text, parse_mode=ParseMode.HTML, reply_markup=markup)
    return SETTINGS_USER_ACTION


async def render_user_permissions(query, user_id: int, notice: str = ""):
    user_row = get_bot_user(user_id)
    if not user_row:
        await safe_edit(query, "المستخدم غير موجود.", reply_markup=kb_settings_menu(back_callback="go_home"))
        return SETTINGS_MENU
    current_permissions = set(get_user_permissions(user_id))
    rows = []
    for permission_key, label in PERMISSION_LABELS.items():
        marker = "✅" if permission_key in current_permissions else "⬜"
        rows.append([InlineKeyboardButton(f"{marker} {label}", callback_data=f"settings_perm_toggle_{permission_key}")])
    rows.append([
        InlineKeyboardButton("رجوع", callback_data=f"settings_user_pick_{user_id}"),
        InlineKeyboardButton("الرئيسية", callback_data="go_home"),
    ])
    text = f"🛡 <b>صلاحيات {escape_html_text(user_row[1])}</b>\nاضغط على أي صلاحية لتفعيلها أو إيقافها."
    if notice:
        text = f"{notice}\n\n{text}"
    await safe_edit(query, text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(rows))
    return SETTINGS_USER_PERMISSION_MENU


async def render_activity_logs(query, page: int):
    rows = list_activity_logs(limit=500)
    if not rows:
        await safe_edit(query, "لا يوجد سجل نشاط بعد.", reply_markup=kb_settings_menu(back_callback="go_home"))
        return SETTINGS_MENU
    page_items, page, total_pages = get_page_slice(rows, page)
    lines = [f"🕘 <b>سجل النشاط</b>\nالصفحة {page + 1}/{total_pages}"]
    for log_id, user_id, user_name, action_key, entity_type, entity_id, details, created_at in page_items:
        lines.append(
            f"\n#{log_id} | {escape_html_text(activity_action_label(action_key))}\n"
            f"بواسطة: {escape_html_text(user_name or str(user_id or '-'))}\n"
            f"النوع: {escape_html_text(entity_type or '-')}\n"
            f"المعرف: {escape_html_text(entity_id or '-')}\n"
            f"التفاصيل: {escape_html_text(details or '-')}\n"
            f"الوقت: {escape_html_text(created_at)}"
        )
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀ السابق", callback_data=f"settings_activity_page_{page - 1}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("▶ التالي", callback_data=f"settings_activity_page_{page + 1}"))
    buttons = []
    if nav:
        buttons.append(nav)
    buttons.append([
        InlineKeyboardButton("رجوع", callback_data="settings_menu"),
        InlineKeyboardButton("الرئيسية", callback_data="go_home"),
    ])
    await safe_edit(query, "\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(buttons))
    return SETTINGS_ACTIVITY_LOG




async def render_deleted_items(query, page: int, entity_type: str = ""):
    rows = list_deleted_items(limit=500, entity_type=entity_type, include_restored=False)
    if not rows:
        await safe_edit(
            query,
            "🗑️ لا توجد عناصر في سلة المحذوفات حاليًا.",
            reply_markup=kb_settings_menu(back_callback="go_home"),
        )
        return SETTINGS_MENU

    page_items, page, total_pages = get_page_slice(rows, page)
    title = "🗑️ <b>سلة المحذوفات</b>"
    if entity_type == "member":
        title += "\nالفلتر: الأعضاء فقط"
    elif entity_type == "team":
        title += "\nالفلتر: الفرق فقط"
    elif entity_type == "withdrawal":
        title += "\nالفلتر: السحوبات فقط"
    title += f"\nالصفحة {page + 1}/{total_pages}"

    lines = [title]
    for item in page_items:
        entity_label = {
            "member": "عضو",
            "team": "فريق",
            "withdrawal": "سحب",
        }.get(item["entity_type"], item["entity_type"])
        deleted_by = item.get("deleted_by_name") or item.get("deleted_by_id") or "-"
        deleted_via = item.get("deleted_via") or "-"
        lines.append(
            f"\n#{item['id']} | {entity_label}\n"
            f"الاسم: {escape_html_text(item.get('display_name') or '-')}\n"
            f"المعرّف الأصلي: {escape_html_text(item.get('entity_id') or '-')}\n"
            f"حُذف بواسطة: {escape_html_text(deleted_by)}\n"
            f"من خلال: {escape_html_text(deleted_via)}\n"
            f"الوقت: {escape_html_text(item.get('deleted_at') or '-')}"
        )

    filter_row = [
        InlineKeyboardButton("الكل", callback_data="settings_deleted_items"),
        InlineKeyboardButton("الأعضاء", callback_data="settings_deleted_filter_member"),
        InlineKeyboardButton("الفرق", callback_data="settings_deleted_filter_team"),
        InlineKeyboardButton("السحوبات", callback_data="settings_deleted_filter_withdrawal"),
    ]
    buttons = [filter_row]

    for item in page_items:
        label = {
            "member": "استعادة العضو",
            "team": "استعادة الفريق",
            "withdrawal": "استعادة السحب",
        }.get(item["entity_type"], "استعادة العنصر")
        buttons.append([InlineKeyboardButton(f"♻️ {label} #{item['entity_id']}", callback_data=f"settings_restore_deleted_{item['id']}")])

    nav = []
    filter_suffix = f"_{entity_type}" if entity_type else ""
    if page > 0:
        nav.append(InlineKeyboardButton("◀ السابق", callback_data=f"settings_deleted_page_{page - 1}{filter_suffix}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("▶ التالي", callback_data=f"settings_deleted_page_{page + 1}{filter_suffix}"))
    if nav:
        buttons.append(nav)

    buttons.append([InlineKeyboardButton("رجوع", callback_data="settings_menu")])
    await safe_edit(query, "\n".join(lines), reply_markup=InlineKeyboardMarkup(buttons))
    return SETTINGS_DELETED_ITEMS


async def settings_add_service_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    label = (update.message.text or "").strip()
    if not label:
        await update.message.reply_text("أدخل اسم خدمة صحيح.")
        return SETTINGS_ADD_SERVICE_NAME
    context.user_data["settings_new_service_label"] = label
    await update.message.reply_text(
        "هل هذه الخدمة خاصة بالفرق أم عامة؟",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("خدمة فرق", callback_data="settings_service_type_team"),
             InlineKeyboardButton("خدمة عامة", callback_data="settings_service_type_general")],
            [InlineKeyboardButton("رجوع", callback_data="settings_menu")],
        ]),
    )
    return SETTINGS_ADD_SERVICE_TYPE


async def settings_add_wallet_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    wallet_name = (update.message.text or "").strip()
    if not wallet_name:
        await update.message.reply_text("أدخل اسم محفظة صحيح.")
        return SETTINGS_ADD_WALLET
    add_payment_method_option(wallet_name)
    log_activity(user.id, get_user_display_name(user), "settings_updated", "payment_method", wallet_name, "added")
    await update.message.reply_text("✅ تمت إضافة المحفظة.", reply_markup=kb_settings_menu(back_callback="go_home"))
    return SETTINGS_MENU


async def settings_edit_store_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    value = (update.message.text or "").strip()
    if not value:
        await update.message.reply_text("أدخل اسم متجر صحيح.")
        return SETTINGS_EDIT_STORE_NAME
    set_setting("store_name", value)
    log_activity(user.id, get_user_display_name(user), "settings_updated", "setting", "store_name", value)
    await update.message.reply_text("✅ تم تحديث اسم المتجر.", reply_markup=kb_settings_menu(back_callback="go_home"))
    return SETTINGS_MENU


async def settings_edit_default_price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    value = (update.message.text or "").strip()
    try:
        default_price = int(value)
        if default_price < 0:
            raise ValueError()
    except Exception:
        await update.message.reply_text("أدخل رقمًا صحيحًا أكبر من أو يساوي 0.")
        return SETTINGS_EDIT_DEFAULT_PRICE
    set_setting("default_price", str(default_price))
    log_activity(user.id, get_user_display_name(user), "settings_updated", "setting", "default_price", str(default_price))
    await update.message.reply_text("✅ تم تحديث السعر الافتراضي.", reply_markup=kb_settings_menu(back_callback="go_home"))
    return SETTINGS_MENU


async def settings_edit_team_max(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    value = (update.message.text or "").strip()
    try:
        team_max = int(value)
        if team_max <= 0:
            raise ValueError()
    except Exception:
        await update.message.reply_text("أدخل رقمًا صحيحًا أكبر من 0.")
        return SETTINGS_EDIT_TEAM_MAX
    set_setting("team_max_seats", str(team_max))
    log_activity(user.id, get_user_display_name(user), "settings_updated", "setting", "team_max_seats", str(team_max))
    await update.message.reply_text("✅ تم تحديث حد أعضاء الفريق.", reply_markup=kb_settings_menu(back_callback="go_home"))
    return SETTINGS_MENU


async def settings_edit_alert_days(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    value = (update.message.text or "").strip()
    try:
        alert_days = int(value)
        if alert_days < 0:
            raise ValueError()
    except Exception:
        await update.message.reply_text("أدخل رقمًا صحيحًا أكبر من أو يساوي 0.")
        return SETTINGS_EDIT_ALERT_DAYS
    set_setting("alert_lead_days", str(alert_days))
    log_activity(user.id, get_user_display_name(user), "settings_updated", "setting", "alert_lead_days", str(alert_days))
    await update.message.reply_text("✅ تم تحديث عدد أيام التنبيه.", reply_markup=kb_settings_menu(back_callback="go_home"))
    return SETTINGS_MENU


async def settings_edit_reminder_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    value = (update.message.text or "").strip()
    if not value:
        await update.message.reply_text("أدخل نصًا صحيحًا لرسالة التذكير.")
        return SETTINGS_EDIT_REMINDER_TEXT
    set_setting("reminder_template", value)
    log_activity(user.id, get_user_display_name(user), "settings_updated", "setting", "reminder_template", "updated")
    await update.message.reply_text("✅ تم تحديث نص رسالة التذكير.", reply_markup=kb_settings_menu(back_callback="go_home"))
    return SETTINGS_MENU


async def settings_edit_invoice_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    value = (update.message.text or "").strip()
    if not value:
        await update.message.reply_text("أدخل نصًا صحيحًا للفواتير.")
        return SETTINGS_EDIT_INVOICE_TEXT
    set_setting("invoice_template", value)
    log_activity(user.id, get_user_display_name(user), "settings_updated", "setting", "invoice_template", "updated")
    await update.message.reply_text("✅ تم تحديث نص الفاتورة.", reply_markup=kb_settings_menu(back_callback="go_home"))
    return SETTINGS_MENU


async def settings_edit_currency(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    value = (update.message.text or "").strip().upper()
    if not value or len(value) > 12:
        await update.message.reply_text("أدخل رمز عملة صحيح، مثل: YER أو USD.")
        return SETTINGS_EDIT_CURRENCY
    set_setting("currency", value)
    log_activity(user.id, get_user_display_name(user), "settings_updated", "setting", "currency", value)
    await update.message.reply_text("✅ تم تحديث عملة العرض.", reply_markup=kb_settings_menu(back_callback="go_home"))
    return SETTINGS_MENU


async def settings_user_add_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    value = (update.message.text or "").strip()
    if not value.isdigit():
        await update.message.reply_text("أدخل آيدي رقمي صحيح.")
        return SETTINGS_USER_ADD_ID
    context.user_data["settings_new_user_id"] = int(value)
    await update.message.reply_text("أدخل اسم المستخدم الجديد:", reply_markup=kb_text_nav("settings_users_menu"))
    return SETTINGS_USER_ADD_NAME


async def settings_user_add_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = (update.message.text or "").strip()
    if not name:
        await update.message.reply_text("أدخل اسمًا صحيحًا للمستخدم.")
        return SETTINGS_USER_ADD_NAME
    context.user_data["settings_new_user_name"] = name
    await update.message.reply_text(
        "اختر رتبة المستخدم:",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("أدمن كامل", callback_data="settings_new_user_role_admin"),
             InlineKeyboardButton("يوزر عادي", callback_data="settings_new_user_role_user")],
            [InlineKeyboardButton("رجوع", callback_data="settings_users_menu"),
             InlineKeyboardButton("الرئيسية", callback_data="go_home")],
        ]),
    )
    return SETTINGS_USER_ADD_ROLE

# ==========================================
# 🔍 دالة البحث (Search)
# ==========================================

async def search_perform(update: Update, context: ContextTypes.DEFAULT_TYPE):
    search_term = update.message.text.strip()
    if not search_term:
        await update.message.reply_text("الرجاء إدخال كلمة للبحث.", reply_markup=kb_main())
        return MAIN_MENU

    con = get_conn()
    cur = con.cursor()
    
    query = """
        SELECT 
            m.id, m.name, m.email, m.role, m.payment_method, m.contact_method,
            m.joined_at, m.amount, m.is_trial, m.duration_days, m.invoice_number,
            t.id, t.name, t.service_type
        FROM members m
        LEFT JOIN teams t ON m.team_id = t.id
        WHERE 
            m.name LIKE ? OR 
            m.email LIKE ? OR 
            t.name LIKE ? OR 
            t.service_type LIKE ? OR
            m.invoice_number LIKE ?
        ORDER BY m.id DESC
        LIMIT 20
    """
    pattern = f"%{search_term}%"
    cur.execute(query, (pattern, pattern, pattern, pattern, pattern))
    rows = cur.fetchall()
    con.close()

    if not rows:
        await update.message.reply_text(f"❌ لم يتم العثور على نتائج لـ: <b>{html.escape(search_term)}</b>", parse_mode=ParseMode.HTML, reply_markup=kb_main())
        return MAIN_MENU

    today = date.today()
    msg_lines = [f"🔍 <b>نتائج البحث عن: {html.escape(search_term)}</b>\n"]
    
    for mid, mname, memail, mrole, mpay, mcontact, mjoined, mamount, mtrial, mduration, invoice_number, tid, tname, tservice in rows:
        contact = CONTACT_METHODS.get(mcontact, mcontact or "-")
        trial_txt = unpaid_tag(mtrial)
        
        # حساب حالة الاشتراك
        try:
            joined_dt = date.fromisoformat(mjoined)
            expiry_dt = joined_dt + timedelta(days=mduration or 30)
            days_left = (expiry_dt - today).days
            
            if days_left >= 0:
                status_icon = "✅"
                status_text = f"نشط (متبقي {days_left} يوم)"
            else:
                status_icon = "❌"
                status_text = f"منتهي (منذ {abs(days_left)} يوم)"
        except:
            status_icon = "❓"
            status_text = "غير معروف"
            expiry_dt = "N/A"

        msg_lines.append(
            f"👤 <b>{html.escape(mname or '')}</b>{trial_txt} (ID: {mid})\n"
            f"   🧾 الفاتورة: <code>{html.escape(invoice_number or '-')}</code>\n"
            f"   📧 {html.escape(memail or '')}\n"
            f"   🏢 فريق: #{tid} {html.escape(tname or '')} ({tservice})\n"
            f"   {status_icon} <b>حالة الاشتراك: {status_text}</b>\n"
            f"   📅 الانتهاء: {expiry_dt}\n"
            f"   💰 المبلغ: {mamount} YER | 🗓 انضم: {mjoined}\n"
            f"   💳 دفع: {mpay} | 📱 تواصل: {contact}\n"
            f"   ----------------"
        )

    final_text = "\n".join(msg_lines)
    if len(final_text) > 4000:
        final_text = final_text[:4000] + "\n... (النتائج كثيرة جداً، حدد بحثك أكثر)"
    
    await update.message.reply_text(final_text, parse_mode=ParseMode.HTML, reply_markup=kb_main())
    return MAIN_MENU


async def search_invoice_perform(update: Update, context: ContextTypes.DEFAULT_TYPE):
    invoice_number = (update.message.text or "").strip()
    if not invoice_number:
        await update.message.reply_text("الرجاء إدخال رقم فاتورة صحيح.", reply_markup=kb_main())
        return MAIN_MENU

    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT
            m.id, m.name, m.email, m.role, m.payment_method, m.contact_method,
            m.joined_at, m.amount, m.is_trial, m.duration_days, m.invoice_number,
            t.id, t.name, t.service_type
        FROM members m
        LEFT JOIN teams t ON m.team_id = t.id
        WHERE m.invoice_number = ?
        LIMIT 1
        """,
        (invoice_number,),
    )
    row = cur.fetchone()
    con.close()

    if not row:
        await update.message.reply_text(
            f"❌ لم يتم العثور على فاتورة بهذا الرقم:\n<code>{html.escape(invoice_number)}</code>",
            parse_mode=ParseMode.HTML,
            reply_markup=kb_main(),
        )
        return MAIN_MENU

    mid, mname, memail, mrole, mpay, mcontact, mjoined, mamount, mtrial, mduration, invoice_no, tid, tname, tservice = row
    contact = CONTACT_METHODS.get(mcontact, mcontact or "-")
    trial_txt = unpaid_tag(mtrial)

    try:
        joined_dt = date.fromisoformat(mjoined)
        expiry_dt = joined_dt + timedelta(days=mduration or 30)
        days_left = (expiry_dt - date.today()).days
        if days_left >= 0:
            status_icon = "✅"
            status_text = f"نشط (متبقي {days_left} يوم)"
        else:
            status_icon = "❌"
            status_text = f"منتهي (منذ {abs(days_left)} يوم)"
    except Exception:
        status_icon = "❓"
        status_text = "غير معروف"
        expiry_dt = "-"

    result_text = (
        "🧾 <b>نتيجة البحث برقم الفاتورة</b>\n\n"
        f"رقم الفاتورة: <code>{html.escape(invoice_no or invoice_number)}</code>\n"
        f"العضو: <b>{html.escape(mname or '')}</b>{trial_txt}\n"
        f"رقم العضو: <code>{mid}</code>\n"
        f"الإيميل: <code>{html.escape(memail or '')}</code>\n"
        f"الفريق: <b>#{tid} {html.escape(tname or '')}</b>\n"
        f"الخدمة: <b>{html.escape(get_service_label(tservice or ''))}</b>\n"
        f"تاريخ الانضمام: {mjoined}\n"
        f"تاريخ الانتهاء: {expiry_dt}\n"
        f"{status_icon} <b>حالة الاشتراك: {status_text}</b>\n"
        f"المبلغ: <b>{mamount} YER</b>\n"
        f"طريقة الدفع: <b>{html.escape(mpay or '')}</b>\n"
        f"طريقة التواصل: <b>{html.escape(contact)}</b>\n"
        f"الدور: <b>{html.escape(mrole or '')}</b>"
    )
    await update.message.reply_text(result_text, parse_mode=ParseMode.HTML, reply_markup=kb_main())
    return MAIN_MENU

# ==========================================
# 📋 وظائف العرض والتصدير
# ==========================================

async def edit_team_search_perform(update: Update, context: ContextTypes.DEFAULT_TYPE):
    search_term = (update.message.text or "").strip()
    if not search_term:
        await update.message.reply_text(
            "أدخل اسم الفريق أو رقم الفريق أو نوع الخدمة.",
            reply_markup=kb_text_nav("page_edit_team_0"),
        )
        return EDIT_TEAM_SEARCH_INPUT

    con = get_conn()
    cur = con.cursor()
    pattern = f"%{search_term}%"
    cur.execute(
        """
        SELECT id, name, created_at, ends_at, COALESCE(service_type, '')
        FROM teams
        WHERE CAST(id AS TEXT)=? OR name LIKE ? OR COALESCE(service_type, '') LIKE ?
        ORDER BY id DESC
        LIMIT 45
        """,
        (search_term, pattern, pattern),
    )
    rows = cur.fetchall()
    con.close()

    if not rows:
        await update.message.reply_text(
            f"❌ لم يتم العثور على فرق مطابقة لـ: <b>{escape_html_text(search_term)}</b>",
            parse_mode=ParseMode.HTML,
            reply_markup=kb_text_nav("page_edit_team_0"),
        )
        return EDIT_TEAM_SEARCH_INPUT

    buttons = []
    for tid, name, created_at, ends_at, service_key in rows:
        service_label = get_service_label(service_key) if service_key else "-"
        buttons.append((tid, f"#{tid} — {name} ({service_label})"))

    await update.message.reply_text(
        f"🔎 <b>نتائج البحث عن الفرق</b>\nمطابقة: <b>{escape_html_text(search_term)}</b>\nاختر الفريق المطلوب:",
        parse_mode=ParseMode.HTML,
        reply_markup=build_search_result_keyboard(buttons, "editteam_", "page_edit_team_0", "edit_team_search_start"),
    )
    return TEAM_PICK


async def edit_member_search_perform(update: Update, context: ContextTypes.DEFAULT_TYPE):
    search_term = (update.message.text or "").strip()
    if not search_term:
        await update.message.reply_text(
            "أدخل اسم العضو أو الإيميل أو رقم العضو أو رقم الفاتورة.",
            reply_markup=kb_text_nav("page_edit_member_0"),
        )
        return EDIT_MEMBER_SEARCH_INPUT

    con = get_conn()
    cur = con.cursor()
    pattern = f"%{search_term}%"
    cur.execute(
        """
        SELECT
            m.id,
            m.name,
            m.email,
            COALESCE(m.invoice_number, ''),
            COALESCE(t.id, 0),
            COALESCE(t.name, ''),
            COALESCE(t.service_type, '')
        FROM members m
        LEFT JOIN teams t ON m.team_id = t.id
        WHERE CAST(m.id AS TEXT)=?
           OR m.name LIKE ?
           OR m.email LIKE ?
           OR COALESCE(m.invoice_number, '') LIKE ?
        ORDER BY m.id DESC
        LIMIT 45
        """,
        (search_term, pattern, pattern, pattern),
    )
    rows = cur.fetchall()
    con.close()

    if not rows:
        await update.message.reply_text(
            f"❌ لم يتم العثور على أعضاء مطابقين لـ: <b>{escape_html_text(search_term)}</b>",
            parse_mode=ParseMode.HTML,
            reply_markup=kb_text_nav("page_edit_member_0"),
        )
        return EDIT_MEMBER_SEARCH_INPUT

    buttons = []
    for mid, name, email, invoice_number, team_id, team_name, service_key in rows:
        service_label = get_service_label(service_key) if service_key else "-"
        label = f"#{mid} — {name} | {team_name or 'بدون فريق'} | {service_label}"
        buttons.append((mid, label[:60]))

    await update.message.reply_text(
        f"🔎 <b>نتائج البحث عن الأعضاء</b>\nمطابقة: <b>{escape_html_text(search_term)}</b>\nاختر العضو المطلوب:",
        parse_mode=ParseMode.HTML,
        reply_markup=build_search_result_keyboard(buttons, "editmem_", "page_edit_member_0", "edit_member_search_start"),
    )
    return EDIT_MEMBER_PICK_MEMBER


async def delete_team_search_perform(update: Update, context: ContextTypes.DEFAULT_TYPE):
    search_term = (update.message.text or "").strip()
    if not search_term:
        await update.message.reply_text(
            "أدخل اسم الفريق أو رقم الفريق أو نوع الخدمة.",
            reply_markup=kb_text_nav("page_del_team_0"),
        )
        return DELETE_TEAM_SEARCH_INPUT

    con = get_conn()
    cur = con.cursor()
    pattern = f"%{search_term}%"
    cur.execute(
        """
        SELECT id, name, COALESCE(service_type, '')
        FROM teams
        WHERE CAST(id AS TEXT)=? OR name LIKE ? OR COALESCE(service_type, '') LIKE ?
        ORDER BY id DESC
        LIMIT 45
        """,
        (search_term, pattern, pattern),
    )
    rows = cur.fetchall()
    con.close()

    if not rows:
        await update.message.reply_text(
            f"❌ لم يتم العثور على فرق مطابقة لـ: <b>{escape_html_text(search_term)}</b>",
            parse_mode=ParseMode.HTML,
            reply_markup=kb_text_nav("page_del_team_0"),
        )
        return DELETE_TEAM_SEARCH_INPUT

    buttons = []
    for tid, name, service_key in rows:
        service_label = get_service_label(service_key) if service_key else "-"
        buttons.append((tid, f"#{tid} — {name} ({service_label})"))

    await update.message.reply_text(
        f"🔎 <b>نتائج البحث عن الفرق</b>\nمطابقة: <b>{escape_html_text(search_term)}</b>\nاختر الفريق الذي تريد حذفه:",
        parse_mode=ParseMode.HTML,
        reply_markup=build_search_result_keyboard(buttons, "delteam_", "page_del_team_0", "del_team_search_start"),
    )
    return DELETE_TEAM_CONFIRM


async def delete_member_search_perform(update: Update, context: ContextTypes.DEFAULT_TYPE):
    search_term = (update.message.text or "").strip()
    if not search_term:
        await update.message.reply_text(
            "أدخل اسم العضو أو الإيميل أو رقم العضو أو رقم الفاتورة.",
            reply_markup=kb_text_nav("page_del_member_0"),
        )
        return DELETE_MEMBER_SEARCH_INPUT

    con = get_conn()
    cur = con.cursor()
    pattern = f"%{search_term}%"
    cur.execute(
        """
        SELECT
            m.id,
            m.name,
            COALESCE(t.name, ''),
            COALESCE(t.service_type, '')
        FROM members m
        LEFT JOIN teams t ON m.team_id = t.id
        WHERE CAST(m.id AS TEXT)=?
           OR m.name LIKE ?
           OR m.email LIKE ?
           OR COALESCE(m.invoice_number, '') LIKE ?
        ORDER BY m.id DESC
        LIMIT 45
        """,
        (search_term, pattern, pattern, pattern),
    )
    rows = cur.fetchall()
    con.close()

    if not rows:
        await update.message.reply_text(
            f"❌ لم يتم العثور على أعضاء مطابقين لـ: <b>{escape_html_text(search_term)}</b>",
            parse_mode=ParseMode.HTML,
            reply_markup=kb_text_nav("page_del_member_0"),
        )
        return DELETE_MEMBER_SEARCH_INPUT

    buttons = []
    for mid, name, team_name, service_key in rows:
        service_label = get_service_label(service_key) if service_key else "-"
        buttons.append((mid, f"#{mid} — {name} | {team_name or 'بدون فريق'} | {service_label}"[:60]))

    await update.message.reply_text(
        f"🔎 <b>نتائج البحث عن الأعضاء</b>\nمطابقة: <b>{escape_html_text(search_term)}</b>\nاختر العضو الذي تريد حذفه:",
        parse_mode=ParseMode.HTML,
        reply_markup=build_search_result_keyboard(buttons, "delmem_", "page_del_member_0", "del_member_search_start"),
    )
    return DELETE_MEMBER_PICK_MEMBER


async def withdraw_search_perform(update: Update, context: ContextTypes.DEFAULT_TYPE):
    search_term = (update.message.text or "").strip()
    mode = context.user_data.get("withdraw_search_mode", "list")
    back_callback = {
        "list": "page_wdlist_0",
        "edit": "page_wdedit_0",
        "delete": "page_wddel_0",
    }.get(mode, "withdraw_menu")
    retry_callback = {
        "list": "wd_search_list",
        "edit": "wd_search_edit",
        "delete": "wd_search_delete",
    }.get(mode, "withdraw_menu")

    if not search_term:
        await update.message.reply_text(
            "أدخل رقم السحب أو المبلغ أو السبب أو اسم المسؤول.",
            reply_markup=kb_text_nav(back_callback),
        )
        return WITHDRAW_SEARCH_INPUT

    con = get_conn()
    cur = con.cursor()
    pattern = f"%{search_term}%"
    cur.execute(
        """
        SELECT id, amount, reason, admin_name, created_at
        FROM withdrawals
        WHERE CAST(id AS TEXT)=?
           OR CAST(amount AS TEXT) LIKE ?
           OR reason LIKE ?
           OR admin_name LIKE ?
        ORDER BY id DESC
        LIMIT 45
        """,
        (search_term, pattern, pattern, pattern),
    )
    rows = cur.fetchall()
    con.close()

    if not rows:
        await update.message.reply_text(
            f"❌ لم يتم العثور على سحوبات مطابقة لـ: <b>{escape_html_text(search_term)}</b>",
            parse_mode=ParseMode.HTML,
            reply_markup=kb_text_nav(back_callback),
        )
        return WITHDRAW_SEARCH_INPUT

    if mode == "list":
        lines = [f"🔎 <b>نتائج البحث عن السحوبات</b>\nمطابقة: <b>{escape_html_text(search_term)}</b>\n"]
        for wd_id, amount, reason, admin_name, created_at in rows:
            lines.append(
                f"- #{wd_id} | {int(amount)} YER | {escape_html_text(reason)} | {escape_html_text(admin_name)} | {created_at}"
            )
        await update.message.reply_text(
            "\n".join(lines),
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("بحث جديد", callback_data="wd_search_list"),
                 InlineKeyboardButton("رجوع", callback_data="page_wdlist_0")],
                [InlineKeyboardButton("الرئيسية", callback_data="go_home")],
            ]),
        )
        return WITHDRAW_MENU

    prefix = "wd_edit_pick_" if mode == "edit" else "wd_del_confirm_"
    next_state = WITHDRAW_EDIT_LIST if mode == "edit" else WITHDRAW_DELETE_LIST
    buttons = []
    for wd_id, amount, reason, admin_name, created_at in rows:
        buttons.append((wd_id, f"#{wd_id} — {int(amount)} YER | {reason}"[:60]))

    await update.message.reply_text(
        f"🔎 <b>نتائج البحث عن السحوبات</b>\nمطابقة: <b>{escape_html_text(search_term)}</b>\nاختر السحب المطلوب:",
        parse_mode=ParseMode.HTML,
        reply_markup=build_search_result_keyboard(buttons, prefix, back_callback, retry_callback),
    )
    return next_state


def build_teams_list_text() -> str:
    teams = list_teams()
    if not teams:
        return "لا توجد فرق حاليًا."
    lines = []
    for tid, name, created_iso, ends_iso in teams:
        lines.append(f"#{tid} — {escape_html_text(name)} | {created_iso} → {ends_iso}")
    return "<b>قائمة الفرق:</b>\n" + "\n".join(lines)


async def render_teams_page(query, page: int):
    teams = list_teams()
    if not teams:
        await safe_edit(query, "لا توجد فرق حاليًا.", reply_markup=kb_main())
        return
    page_items, page, total_pages = get_page_slice(teams, page)
    lines = [f"<b>قائمة الفرق</b> - صفحة {page + 1}/{total_pages}"]
    for tid, name, created_iso, ends_iso in page_items:
        lines.append(f"#{tid} — {escape_html_text(name)} | {created_iso} → {ends_iso}")
    await safe_edit(
        query,
        "\n".join(lines),
        parse_mode=ParseMode.HTML,
        reply_markup=build_pagination_keyboard(page, total_pages, "page_teams", "go_home"),
    )


async def render_team_picker_page(query, page: int, mode: str):
    teams = list_teams()
    if not teams:
        await safe_edit(query, "لا توجد فرق.", reply_markup=kb_main())
        return MAIN_MENU
    page_items, page, total_pages = get_page_slice(teams, page)
    config = {
        "edit_team": ("اختر الفريق لتعديل تاريخه:", "editteam_", TEAM_PICK),
        "edit_member": ("اختر الفريق لتعديل عضو منه:", "pick_team_for_memberedit_", EDIT_MEMBER_PICK_TEAM),
        "del_team": ("اختر الفريق لحذفه (مع جميع أعضائه):", "delteam_", DELETE_TEAM_CONFIRM),
        "del_member": ("اختر الفريق لحذف عضو منه:", "pick_team_for_memberdel_", DELETE_MEMBER_PICK_TEAM),
    }
    title, item_prefix, state = config[mode]
    kb = [[InlineKeyboardButton(f"#{tid} — {name}", callback_data=f"{item_prefix}{tid}")]
          for tid, name, *_ in page_items]
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀️ السابق", callback_data=f"page_{mode}_{page - 1}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("▶️ التالي", callback_data=f"page_{mode}_{page + 1}"))
    if nav:
        kb.append(nav)
    if mode == "edit_team":
        kb.append([InlineKeyboardButton("🔎 بحث عن فريق", callback_data="edit_team_search_start")])
    elif mode == "edit_member":
        kb.append([InlineKeyboardButton("🔎 بحث عن عضو", callback_data="edit_member_search_start")])
    elif mode == "del_team":
        kb.append([InlineKeyboardButton("🔎 بحث عن فريق", callback_data="del_team_search_start")])
    elif mode == "del_member":
        kb.append([InlineKeyboardButton("🔎 بحث عن عضو", callback_data="del_member_search_start")])
    kb.append([
        InlineKeyboardButton("رجوع", callback_data="go_home"),
        InlineKeyboardButton("الرئيسية", callback_data="go_home"),
    ])
    await safe_edit(query, f"{title}\nالصفحة {page + 1}/{total_pages}", reply_markup=InlineKeyboardMarkup(kb))
    return state


async def render_member_picker_page(query, team_id: int, page: int, mode: str):
    members = list_members_by_team(team_id)
    if not members:
        await safe_edit(query, "لا يوجد أعضاء في هذا الفريق.", reply_markup=kb_main())
        return MAIN_MENU
    page_items, page, total_pages = get_page_slice(members, page)
    config = {
        "edit": ("اختر العضو لتعديله:", "editmem_", EDIT_MEMBER_PICK_MEMBER),
        "delete": ("اختر العضو لحذفه:", "delmem_", DELETE_MEMBER_PICK_MEMBER),
    }
    title, item_prefix, state = config[mode]
    kb = [[InlineKeyboardButton(f"#{mid} — {name}", callback_data=f"{item_prefix}{mid}")]
          for mid, name, *_ in page_items]
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀️ السابق", callback_data=f"page_members_{mode}_{team_id}_{page - 1}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("▶️ التالي", callback_data=f"page_members_{mode}_{team_id}_{page + 1}"))
    if nav:
        kb.append(nav)
    back_callback = f"page_edit_member_0" if mode == "edit" else f"page_del_member_0"
    kb.append([
        InlineKeyboardButton("رجوع", callback_data=back_callback),
        InlineKeyboardButton("الرئيسية", callback_data="go_home"),
    ])
    await safe_edit(query, f"{title}\nالصفحة {page + 1}/{total_pages}", reply_markup=InlineKeyboardMarkup(kb))
    return state


async def render_quick_view_page(query, page: int):
    teams = list_teams()
    if not teams:
        await safe_edit(query, "لا توجد فرق.", reply_markup=kb_main())
        return
    page_items, page, total_pages = get_page_slice(teams, page, QUICK_VIEW_PAGE_SIZE)
    today = date.today()
    blocks = [f"<b>العرض السريع</b> - صفحة {page + 1}/{total_pages}"]
    for tid, name, created_iso, ends_iso in page_items:
        safe_team_name = html.escape(name or "Unknown")
        ends_dt = date.fromisoformat(ends_iso)
        team_status = "منتهي" if today > ends_dt else "نشط"
        block = [f"\n<b>#{tid} • {safe_team_name}</b> ({team_status})", f"📅 {created_iso} → {ends_iso}"]
        mems = list_members_by_team(tid)
        if not mems:
            block.append("<i>(لا يوجد أعضاء)</i>")
        else:
            for mid, mname, email, joined, amount, pay, contact, role, is_trial, duration_days in mems:
                safe_mname = html.escape(mname or "Unknown")
                trial_mark = unpaid_mark(is_trial)
                block.append(
                    f"👤 <b>{safe_mname}</b>{trial_mark} | {escape_html_text(email)} | {joined} | {amount} | {escape_html_text(pay)} | {duration_days or 30} يوم"
                )
        blocks.append("\n".join(block))
    await safe_edit(
        query,
        "\n".join(blocks),
        parse_mode=ParseMode.HTML,
        reply_markup=build_pagination_keyboard(page, total_pages, "page_quick", "back_view_menu"),
    )


async def render_withdrawals_page(query, page: int):
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT amount, reason, admin_name, created_at FROM withdrawals ORDER BY id DESC")
    rows = cur.fetchall()
    con.close()
    if not rows:
        await safe_edit(query, "لا توجد سحوبات بعد.", reply_markup=kb_withdraw_menu())
        return
    page_items, page, total_pages = get_page_slice(rows, page)
    lines = [f"<b>قائمة السحوبات</b> - صفحة {page + 1}/{total_pages}"]
    for amt, reason, aname, created_iso in page_items:
        lines.append(f"- {int(amt)} YER | {escape_html_text(reason)} | {escape_html_text(aname)} | {created_iso}")
    await safe_edit(
        query,
        "\n".join(lines),
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([
            *build_pagination_keyboard(page, total_pages, "page_wdlist", "withdraw_menu").inline_keyboard[:-1],
            [InlineKeyboardButton("🔎 بحث في السحوبات", callback_data="wd_search_list")],
            build_pagination_keyboard(page, total_pages, "page_wdlist", "withdraw_menu").inline_keyboard[-1],
        ]),
    )


async def render_withdraw_delete_page(query, page: int):
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT id, amount, reason FROM withdrawals ORDER BY id DESC")
    rows = cur.fetchall()
    con.close()
    if not rows:
        await safe_edit(query, "لا توجد سحوبات لحذفها.", reply_markup=kb_withdraw_menu())
        return WITHDRAW_MENU
    page_items, page, total_pages = get_page_slice(rows, page)
    kb = []
    for wd_id, amt, reason in page_items:
        kb.append([InlineKeyboardButton(f"{int(amt)} YER - {reason}", callback_data=f"wd_del_confirm_{wd_id}")])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀️ السابق", callback_data=f"page_wddel_{page - 1}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("▶️ التالي", callback_data=f"page_wddel_{page + 1}"))
    if nav:
        kb.append(nav)
    kb.append([InlineKeyboardButton("🔎 بحث عن سحب", callback_data="wd_search_delete")])
    kb.append([
        InlineKeyboardButton("رجوع", callback_data="withdraw_menu"),
        InlineKeyboardButton("الرئيسية", callback_data="go_home"),
    ])
    await safe_edit(query, f"اختر السحب لاسترجاع المبلغ وحذفه:\nالصفحة {page + 1}/{total_pages}", reply_markup=InlineKeyboardMarkup(kb))
    return WITHDRAW_DELETE_LIST


async def render_withdraw_edit_page(query, page: int):
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT id, amount, reason FROM withdrawals ORDER BY id DESC")
    rows = cur.fetchall()
    con.close()
    if not rows:
        await safe_edit(query, "لا توجد سحوبات لتعديلها.", reply_markup=kb_withdraw_menu())
        return WITHDRAW_MENU
    page_items, page, total_pages = get_page_slice(rows, page)
    kb = []
    for wd_id, amt, reason in page_items:
        kb.append([InlineKeyboardButton(f"{int(amt)} YER - {reason}", callback_data=f"wd_edit_pick_{wd_id}")])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀️ السابق", callback_data=f"page_wdedit_{page - 1}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton("▶️ التالي", callback_data=f"page_wdedit_{page + 1}"))
    if nav:
        kb.append(nav)
    kb.append([InlineKeyboardButton("🔎 بحث عن سحب", callback_data="wd_search_edit")])
    kb.append([
        InlineKeyboardButton("رجوع", callback_data="withdraw_menu"),
        InlineKeyboardButton("الرئيسية", callback_data="go_home"),
    ])
    await safe_edit(query, f"اختر السحب الذي تريد تعديله:\nالصفحة {page + 1}/{total_pages}", reply_markup=InlineKeyboardMarkup(kb))
    return WITHDRAW_EDIT_LIST

async def show_quick_view(query, context):
    """عرض سريع لقائمة الفرق والأعضاء مع تقسيم الرسائل لتجنب الحظر"""
    teams = list_teams()
    if not teams:
        await safe_edit(query, "لا توجد فرق.", reply_markup=kb_main())
        return

    await query.message.reply_text("⏳ جاري تحميل القائمة الكاملة...", parse_mode=ParseMode.HTML)
    
    today = date.today()
    MAX_BUFFER_LEN = 3000  # حد آمن للرسالة
    
    response_buffer = ""
    
    for tid, name, created_iso, ends_iso in teams:
        safe_team_name = html.escape(name or "Unknown")
        ends_dt = date.fromisoformat(ends_iso)
        # حالة الفريق
        team_status = "منتهي" if today > ends_dt else "نشط"
        
        team_block = f"\n━━━━━━━━━━━━━━\n<b>#{tid} • {safe_team_name}</b> ({team_status})\n"
        team_block += f"📅 {created_iso} → {ends_iso}\n"
        
        mems = list_members_by_team(tid)
        if not mems:
            team_block += "<i>(لا يوجد أعضاء)</i>\n"
        else:
            for mid, mname, email, joined, amount, pay, contact, role, is_trial, duration_days in mems:
                safe_mname = html.escape(mname or "Unknown")
                trial_mark = unpaid_mark(is_trial)
                
                # حساب حالة اشتراك العضو (30 يوم من الانضمام كافتراضي)
                try:
                    joined_dt = date.fromisoformat(joined)
                    mem_expiry = joined_dt + timedelta(days=duration_days or 30)
                    days_diff = (mem_expiry - today).days
                    if days_diff >= 0:
                        mem_status = f"✅ {days_diff} يوم"
                    else:
                        mem_status = f"❌ منتهي"
                except:
                    mem_status = "❓"

                team_block += (
                    f"👤 <b>{safe_mname}</b>{trial_mark} ({mem_status})\n"
                    f"   📧 {escape_html_text(email)}\n"
                    f"   🗓 {joined} | 💰 {amount} | {escape_html_text(pay)}\n"
                )

        # إذا كانت الإضافة ستتجاوز الحد، أرسل وابدأ من جديد
        if len(response_buffer) + len(team_block) > MAX_BUFFER_LEN:
            try:
                await query.message.reply_text(response_buffer, parse_mode=ParseMode.HTML)
                response_buffer = "" 
                await asyncio.sleep(1.0) # انتظار بسيط
            except Exception as e:
                print(f"Error sending chunk: {e}")
        
        response_buffer += team_block

    # إرسال ما تبقى
    if response_buffer:
        try:
            await query.message.reply_text(response_buffer, parse_mode=ParseMode.HTML)
        except Exception as e:
            print(f"Error sending final chunk: {e}")

    await query.message.reply_text("--- نهاية القائمة ---", reply_markup=kb_main())

async def build_stats_text() -> str:
    today = date.today()
    month_start = today.replace(day=1)
    next_month_start = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
    prev_month_start = (month_start - timedelta(days=1)).replace(day=1)

    con = get_conn()
    cur = con.cursor()

    cur.execute("SELECT COUNT(*) FROM teams")
    num_teams = cur.fetchone()[0] or 0

    cur.execute("SELECT COUNT(*) FROM members")
    num_members = cur.fetchone()[0] or 0

    cur.execute("""
        SELECT m.joined_at, m.duration_days, m.amount, m.is_trial, t.service_type, t.ends_at
        FROM members m
        LEFT JOIN teams t ON m.team_id = t.id
    """)
    member_rows = cur.fetchall()

    cur.execute(
        """
        SELECT COALESCE(SUM(amount), 0)
        FROM members
        WHERE joined_at >= ? AND joined_at < ?
        """,
        (month_start.isoformat(), next_month_start.isoformat()),
    )
    new_sales_this_month = float(cur.fetchone()[0] or 0)

    cur.execute(
        """
        SELECT COALESCE(SUM(amount), 0)
        FROM members
        WHERE joined_at >= ? AND joined_at < ?
        """,
        (prev_month_start.isoformat(), month_start.isoformat()),
    )
    new_sales_prev_month = float(cur.fetchone()[0] or 0)

    cur.execute(
        """
        SELECT COALESCE(SUM(amount), 0)
        FROM withdrawals
        WHERE substr(created_at, 1, 10) >= ? AND substr(created_at, 1, 10) < ?
        """,
        (month_start.isoformat(), next_month_start.isoformat()),
    )
    wd_this_month = float(cur.fetchone()[0] or 0)

    cur.execute(
        """
        SELECT COALESCE(SUM(amount), 0)
        FROM withdrawals
        WHERE substr(created_at, 1, 10) >= ? AND substr(created_at, 1, 10) < ?
        """,
        (prev_month_start.isoformat(), month_start.isoformat()),
    )
    wd_prev_month = float(cur.fetchone()[0] or 0)
    renewals_this_month = income_entries_amount_between(month_start, next_month_start, "renewal")
    renewals_prev_month = income_entries_amount_between(prev_month_start, month_start, "renewal")
    deposits_this_month = income_entries_amount_between(month_start, next_month_start, "deposit")
    deposits_prev_month = income_entries_amount_between(prev_month_start, month_start, "deposit")
    income_this_month = new_sales_this_month + renewals_this_month
    income_prev_month = new_sales_prev_month + renewals_prev_month

    cur.execute(
        """
        SELECT t.service_type, COUNT(*) AS sold_count, COALESCE(SUM(m.amount), 0) AS revenue
        FROM members m
        LEFT JOIN teams t ON m.team_id = t.id
        GROUP BY t.service_type
        ORDER BY sold_count DESC, revenue DESC
        LIMIT 1
        """
    )
    top_service_row = cur.fetchone()

    cur.execute(
        """
        SELECT t.service_type, COALESCE(SUM(m.amount), 0) AS revenue
        FROM members m
        LEFT JOIN teams t ON m.team_id = t.id
        GROUP BY t.service_type
        ORDER BY revenue DESC
        LIMIT 1
        """
    )
    top_revenue_service_row = cur.fetchone()
    con.close()

    active_members = 0
    expired_members = 0
    expiring_soon_members = 0
    active_teams = 0
    expired_teams = 0
    trials_count = 0
    service_sales = {}

    for joined_at, duration_days, amount, is_trial, service_type, team_ends_at in member_rows:
        try:
            joined_date = date.fromisoformat(joined_at)
            expires_at = joined_date + timedelta(days=duration_days or 30)
        except Exception:
            continue
        if expires_at >= today:
            active_members += 1
        else:
            expired_members += 1
        if 0 <= (expires_at - today).days <= get_alert_lead_days():
            expiring_soon_members += 1
        if is_trial:
            trials_count += 1
        if service_type:
            stats = service_sales.setdefault(service_type, {"count": 0, "revenue": 0.0})
            stats["count"] += 1
            stats["revenue"] += float(amount or 0)

    for _tid, _name, _created_at, ends_at in list_teams():
        try:
            ends_date = date.fromisoformat(ends_at)
        except Exception:
            continue
        if ends_date >= today:
            active_teams += 1
        else:
            expired_teams += 1

    total_renewals = total_renewals_amount()
    total_deposits = total_deposits_amount()
    total_income = total_income_amount()
    total_wd = total_withdrawals_amount()
    balance = net_balance()
    net_this_month = income_this_month + deposits_this_month - wd_this_month
    net_prev_month = income_prev_month + deposits_prev_month - wd_prev_month

    def growth_text(current: float, previous: float) -> str:
        if previous == 0:
            if current == 0:
                return "0%"
            return "جديد"
        delta = ((current - previous) / previous) * 100
        sign = "+" if delta >= 0 else ""
        return f"{sign}{delta:.1f}%"

    def trend_icon(current: float, previous: float) -> str:
        if current > previous:
            return "📈"
        if current < previous:
            return "📉"
        return "➖"

    def mini_bar(value: float, max_value: float) -> str:
        if max_value <= 0:
            return "░░░░░"
        filled = max(1, round((value / max_value) * 5)) if value > 0 else 0
        return ("█" * filled) + ("░" * (5 - filled))

    top_service_label = "لا يوجد"
    top_service_extra = ""
    if top_service_row and top_service_row[0]:
        top_service_label = get_service_label(top_service_row[0])
        top_service_extra = f" - {int(top_service_row[1])} عملية"

    top_revenue_service_label = "لا يوجد"
    top_revenue_service_extra = ""
    if top_revenue_service_row and top_revenue_service_row[0]:
        top_revenue_service_label = get_service_label(top_revenue_service_row[0])
        top_revenue_service_extra = f" - {escape_html_text(format_currency(top_revenue_service_row[1]))}"

    top_services = sorted(
        service_sales.items(),
        key=lambda item: (item[1]["count"], item[1]["revenue"]),
        reverse=True,
    )[:3]
    max_top_count = max((stats["count"] for _, stats in top_services), default=0)
    top_services_lines = ["<b>🏆 أفضل 3 خدمات</b>"]
    if not top_services:
        top_services_lines.append("لا توجد بيانات خدمات بعد.")
    else:
        medals = ["🥇", "🥈", "🥉"]
        for idx, (service_key, stats) in enumerate(top_services):
            label = get_service_label(service_key)
            top_services_lines.append(
                f"{medals[idx]} {escape_html_text(label)} {mini_bar(stats['count'], max_top_count)} | "
                f"{int(stats['count'])} عملية | {escape_html_text(format_currency(stats['revenue']))}"
            )

    income_growth = growth_text(income_this_month, income_prev_month)
    net_growth = growth_text(net_this_month, net_prev_month)
    withdrawals_growth = growth_text(wd_this_month, wd_prev_month)

    return "\n".join([
        "<b>📊 الإحصائيات الذكية</b>",
        f"📅 <b>ملخص {month_start.strftime('%Y-%m')}</b>",
        "",
        "<b>💼 التشغيل</b>",
        f"• الفرق: <b>{num_teams}</b> | النشطة: <b>{active_teams}</b> | المنتهية: <b>{expired_teams}</b>",
        f"• العملاء: <b>{num_members}</b> | النشطون: <b>{active_members}</b> | المنتهون: <b>{expired_members}</b>",
        f"• القريبون من الانتهاء: <b>{expiring_soon_members}</b> | غير الدافعين: <b>{trials_count}</b>",
        "",
        "<b>💰 الأداء المالي</b>",
        f"• أرباح هذا الشهر: <b>{escape_html_text(format_currency(income_this_month))}</b> {trend_icon(income_this_month, income_prev_month)} ({income_growth})",
        f"• أرباح الشهر السابق: <b>{escape_html_text(format_currency(income_prev_month))}</b>",
        f"• تجديدات هذا الشهر: <b>{escape_html_text(format_currency(renewals_this_month))}</b>",
        f"• تجديدات الشهر السابق: <b>{escape_html_text(format_currency(renewals_prev_month))}</b>",
        f"• توريدات هذا الشهر: <b>{escape_html_text(format_currency(deposits_this_month))}</b>",
        f"• توريدات الشهر السابق: <b>{escape_html_text(format_currency(deposits_prev_month))}</b>",
        f"• صافي هذا الشهر: <b>{escape_html_text(format_currency(net_this_month))}</b> {trend_icon(net_this_month, net_prev_month)} ({net_growth})",
        f"• صافي الشهر السابق: <b>{escape_html_text(format_currency(net_prev_month))}</b>",
        f"• سحوبات هذا الشهر: <b>{escape_html_text(format_currency(wd_this_month))}</b> {trend_icon(wd_prev_month, wd_this_month)} ({withdrawals_growth})",
        f"• سحوبات الشهر السابق: <b>{escape_html_text(format_currency(wd_prev_month))}</b>",
        "",
        "<b>📦 الخدمات</b>",
        f"• أكثر خدمة مبيعًا: <b>{escape_html_text(top_service_label)}</b>{top_service_extra}",
        f"• أعلى خدمة دخلًا: <b>{escape_html_text(top_revenue_service_label)}</b>{top_revenue_service_extra}",
        *top_services_lines,
        "",
        "<b>🧾 الإجماليات</b>",
        f"• إجمالي المدفوعات: <b>{escape_html_text(format_currency(total_income))}</b>",
        f"• إجمالي التجديدات: <b>{escape_html_text(format_currency(total_renewals))}</b>",
        f"• إجمالي التوريدات: <b>{escape_html_text(format_currency(total_deposits))}</b>",
        f"• إجمالي السحوبات: <b>{escape_html_text(format_currency(total_wd))}</b>",
        f"• الرصيد الحالي: <b>{escape_html_text(format_currency(balance))}</b>",
    ])

async def export_all_handler(query, context: ContextTypes.DEFAULT_TYPE):
    """تصدير قاعدة البيانات كملف Excel"""
    if not HAS_PANDAS:
        await safe_edit(query, "❌ خطأ: مكتبة pandas أو openpyxl غير مثبتة.\npip install pandas openpyxl", reply_markup=kb_main())
        return

    cleanup_old_exports()
    
    ts = datetime.now(tz=LOCAL_TZ).strftime("%Y-%m-%d_%H-%M")
    xls_filename = f"AiZone_Members_{ts}.xlsx"
    xls_path = os.path.join(EXPORT_DIR, xls_filename)

    con = get_conn()
    try:
        sql_query = """
            SELECT 
                t.id AS 'Team ID',
                t.name AS 'Team Name',
                t.service_type AS 'Service',
                t.created_at AS 'Created Date',
                t.ends_at AS 'Ends Date',
                t.notes AS 'Team Notes',
                m.id AS 'Member ID',
                m.name AS 'Member Name',
                m.email AS 'Email',
                m.joined_at AS 'Joined Date',
                m.amount AS 'Price',
                m.payment_method AS 'Payment',
                m.contact_method AS 'Contact',
                m.role AS 'Role',
                CASE WHEN m.is_trial = 1 THEN 'Yes' ELSE 'No' END AS 'Is Unpaid'
            FROM teams t
            LEFT JOIN members m ON t.id = m.team_id
            ORDER BY t.id DESC, m.id ASC
        """
        
        df = pd.read_sql_query(sql_query, con)
        
        if df.empty:
            await safe_edit(query, "⚠️ لا توجد بيانات لتصديرها.", reply_markup=kb_main())
            return

        await query.message.reply_text("⏳ جاري إنشاء ملف Excel...", parse_mode=ParseMode.HTML)

        # حفظ الملف
        df.to_excel(xls_path, index=False)
        
        # إرسال الملف
        with open(xls_path, 'rb') as f:
            await query.message.reply_document(
                document=InputFile(f, filename=xls_filename),
                caption=f"📊 <b>ملف بيانات المتجر</b>\n📅 التاريخ: {ts}",
                parse_mode=ParseMode.HTML,
                reply_markup=kb_main()
            )

    except Exception as e:
        await safe_edit(query, f"❌ حدث خطأ أثناء التصدير: {e}", reply_markup=kb_main())
    finally:
        con.close()

# ==========================================
# ➕ إضافة فريق (Add Team)
# ==========================================

async def add_team_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    team_name = (update.message.text or "").strip()
    if not team_name:
        await update.message.reply_text("أدخل اسم فريق صحيح.")
        return ADD_TEAM_NAME
    context.user_data["team_name"] = team_name
    await update.message.reply_text(
        "اختر <b>نوع الخدمة</b> لهذا الفريق:",
        reply_markup=kb_team_services(back_callback="back_add_team_name"),
        parse_mode=ParseMode.HTML
    )
    return ADD_TEAM_SERVICE

async def add_team_service(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not query.data.startswith("team_service_"):
        await safe_edit(query, "اختر من الأزرار.", reply_markup=kb_team_services(back_callback="back_add_team_name"))
        return ADD_TEAM_SERVICE
    service_key = query.data.split("_", 2)[2]
    context.user_data["team_service_key"] = service_key
    await safe_edit(
        query,
        "أدخل <b>تاريخ الإنشاء</b> (YYYY-MM-DD) أو اختر <code>Today</code>:",
        parse_mode=ParseMode.HTML,
        reply_markup=kb_today_shortcuts("today_team_created", back_callback="back_add_team_service"),
    )
    return ADD_TEAM_CREATED

async def add_team_created(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = update.message.text.strip().lower()
    if txt == "today":
        created = date.today()
    else:
        try:
            created = datetime.strptime(txt, "%Y-%m-%d").date()
        except Exception:
            await update.message.reply_text("صيغة التاريخ غير صحيحة. مثال: 2025-08-27")
            return ADD_TEAM_CREATED
    context.user_data["team_created"] = created
    
    # === منطق المدد الديناميكي ===
    service_key = context.user_data.get("team_service_key")
    # جلب المدد المسموحة من القائمة، أو استخدام الافتراضي إذا لم توجد
    await update.message.reply_text(
        f"تاريخ الإنشاء: {created}\nنوع الخدمة: {service_key}\nاختر مدة صلاحية الفريق:",
        reply_markup=kb_duration_options("teamdur", back_callback="back_add_team_created")
    )
    return ADD_TEAM_DURATION

async def add_team_duration(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    created = context.user_data["team_created"]
    
    if data == "teamdur_custom":
        await safe_edit(query, "أدخل المدة المخصصة بالأيام، مثال: 45")
        return ADD_TEAM_DURATION_CUSTOM
    elif data.startswith("teamdur_"):
        try:
            days = int(data.split("_")[1])
            ends = created + timedelta(days=days)
            context.user_data["team_ends"] = ends
            context.user_data["team_duration_days"] = days
            label = get_duration_label(days)
            await safe_edit(query, f"تم اختيار المدة: {label}\nتاريخ الانتهاء: {ends}\n\nأدخل تكلفة شراء هذا الفريق من المورِّد (أو 0):")
            return ADD_TEAM_COST
        except:
            await safe_edit(query, "خطأ في اختيار المدة.")
            return ADD_TEAM_DURATION
    else:
        return ADD_TEAM_DURATION


async def add_team_duration_custom(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = (update.message.text or "").strip()
    try:
        days = int(txt)
        if days <= 0:
            raise ValueError()
    except Exception:
        await update.message.reply_text("أدخل عدد أيام صحيح أكبر من 0.")
        return ADD_TEAM_DURATION_CUSTOM
    created = context.user_data["team_created"]
    ends = created + timedelta(days=days)
    context.user_data["team_duration_days"] = days
    context.user_data["team_ends"] = ends
    await update.message.reply_text(
        f"تم اختيار مدة مخصصة: {days} يوم\nتاريخ الانتهاء: {ends}\n\nأدخل تكلفة شراء هذا الفريق من المورِّد (أو 0):"
    )
    return ADD_TEAM_COST

async def add_team_ends(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = update.message.text.strip().lower()
    try:
        ends = datetime.strptime(txt, "%Y-%m-%d").date()
    except Exception:
        await update.message.reply_text(
            "صيغة التاريخ غير صحيحة. مثال: 2025-09-25",
            parse_mode=ParseMode.HTML
        )
        return ADD_TEAM_ENDS
    created = context.user_data.get("team_created")
    if created and ends < created:
        await update.message.reply_text("تاريخ الانتهاء لا يمكن أن يكون قبل تاريخ الإنشاء.")
        return ADD_TEAM_ENDS
    context.user_data["team_ends"] = ends
    await update.message.reply_text(
        "أدخل <b>تكلفة شراء هذا الفريق من المورِّد</b> (رقم بالريال اليمني، أو اكتب 0 إذا لا يوجد):",
        parse_mode=ParseMode.HTML
    )
    return ADD_TEAM_COST

async def add_team_cost(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    txt = (update.message.text or "").strip()
    try:
        cost = float(txt)
        if cost < 0:
            raise ValueError()
    except Exception:
        await update.message.reply_text("أدخل رقم صالح (0 أو أكثر). مثال: 15000")
        return ADD_TEAM_COST

    name = context.user_data["team_name"]
    created = context.user_data["team_created"]
    ends = context.user_data["team_ends"]
    service_key = context.user_data.get("team_service_key")
    service_label = get_service_label(service_key) if service_key else "-"

    try:
        team_id = create_team_with_cost(
            name=name,
            created_at=created,
            ends_at=ends,
            notes="",
            service_type=service_key,
            team_cost=cost if cost > 0 else None,
            admin_id=user.id,
            admin_name=user.first_name or str(user.id),
        )
    except ValueError as exc:
        if str(exc) == "insufficient_balance":
            await update.message.reply_text("الرصيد الحالي لا يكفي لتكلفة إنشاء الفريق.")
            return ADD_TEAM_COST
        await update.message.reply_text("تعذر إنشاء الفريق الآن. حاول مرة أخرى.")
        return ADD_TEAM_COST

    if cost > 0:
        reason = f"شراء فريق {service_label} للفريق #{team_id} ({name})"
        log_activity(user.id, get_user_display_name(user), "withdraw_added", "withdrawal", str(team_id), reason)

    log_activity(
        user.id,
        get_user_display_name(user),
        "team_added",
        "team",
        str(team_id),
        f"name={name}, service={service_label}, cost={cost}",
    )

    msg = f"✅ تم إنشاء الفريق <code>#{team_id}</code>."
    if cost > 0:
        msg += f"\nوتم تسجيل سحب بقيمة <b>{escape_html_text(format_currency(cost))}</b> لشراء الفريق."

    await update.message.reply_text(msg, reply_markup=kb_main(), parse_mode=ParseMode.HTML)
    return MAIN_MENU

# ==========================================
# ➕ إضافة عضو (Add Member)
# ==========================================

async def add_member_service(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not query.data.startswith("member_service_"):
        await safe_edit(query, "اختر من الأزرار.", reply_markup=kb_member_services(back_callback="go_home"))
        return ADD_MEMBER_SERVICE

    service_key = query.data.split("_", 2)[2]
    context.user_data["member_service_key"] = service_key
    service_label = get_service_label(service_key)

    if service_key in get_team_service_keys():
        teams = list_teams_by_service(service_key)
        buttons = [
            [InlineKeyboardButton(f"#{tid} — {name}", callback_data=f"member_team_{tid}")]
            for tid, name, *_ in teams
        ]
        buttons.append([
            InlineKeyboardButton(
                "أخرى (متجر آخر / بدون فريق من قائمتك)",
                callback_data=f"member_team_other_{service_key}"
            )
        ])
        buttons.append([
            InlineKeyboardButton("رجوع", callback_data="back_add_member_service"),
            InlineKeyboardButton("الرئيسية", callback_data="go_home"),
        ])
        kb = InlineKeyboardMarkup(buttons)
        await safe_edit(
            query,
            f"اختر الفريق لخدمة <b>{service_label}</b> أو اختر <b>أخرى</b>:",
            reply_markup=kb,
            parse_mode=ParseMode.HTML
        )
        return ADD_MEMBER_TEAM
    else:
        tid = get_or_create_other_team(service_key)
        context.user_data["member_team_id"] = tid
        await safe_edit(
            query,
            f"سيتم ربط العضو بفريق داخلي افتراضي للخدمة <b>{service_label}</b>.\n\n"
            "أدخل <b>اسم العضو</b>:",
            parse_mode=ParseMode.HTML,
            reply_markup=kb_text_nav("back_add_member_service"),
        )
        return ADD_MEMBER_NAME

async def add_member_team_other(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not query.data.startswith("member_team_other_"):
        await safe_edit(query, "اختر من الأزرار.", reply_markup=kb_main())
        return MAIN_MENU

    service_key = query.data.split("_", 3)[3]
    context.user_data["member_service_key"] = service_key
    tid = get_or_create_other_team(service_key)
    context.user_data["member_team_id"] = tid

    await safe_edit(
        query,
        "أدخل <b>اسم العضو</b>:",
        parse_mode=ParseMode.HTML,
        reply_markup=kb_text_nav("back_add_member_name"),
    )
    return ADD_MEMBER_NAME

async def add_member_team(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    tid = int(query.data.split("_")[-1])
    total, admins, members = count_team_members(tid)
    team_max_seats = get_team_max_seats()
    if total >= team_max_seats:
        await safe_edit(query, f"❌ الفريق <code>#{tid}</code> ممتلئ (الحد الأقصى {team_max_seats}).", reply_markup=kb_main(), parse_mode=ParseMode.HTML)
        return MAIN_MENU
    context.user_data["member_team_id"] = tid
    await safe_edit(query, "أدخل <b>اسم العضو</b>:", parse_mode=ParseMode.HTML, reply_markup=kb_text_nav("back_add_member_name"))
    return ADD_MEMBER_NAME

async def add_member_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    member_name = (update.message.text or "").strip()
    if not member_name:
        await update.message.reply_text("أدخل اسم عضو صحيح.")
        return ADD_MEMBER_NAME
    context.user_data["member_name"] = member_name
    await update.message.reply_text("أدخل <b>الإيميل المُفعّل</b> (أي بريد إلكتروني):", parse_mode=ParseMode.HTML, reply_markup=kb_text_nav("back_add_member_name"))
    return ADD_MEMBER_EMAIL

async def add_member_email(update: Update, context: ContextTypes.DEFAULT_TYPE):
    email = (update.message.text or "").strip()
    if not is_valid_email(email):
        await update.message.reply_text("❌ بريد غير صالح. تأكّد من كتابة بريد إلكتروني صحيح (مثال: name@example.com)")
        return ADD_MEMBER_EMAIL
    context.user_data["member_email"] = email
    await update.message.reply_text(
        "أدخل <b>تاريخ الانضمام</b> (YYYY-MM-DD) أو اختر <code>Today</code>:",
        parse_mode=ParseMode.HTML,
        reply_markup=kb_today_shortcuts("today_member_joined", back_callback="back_add_member_email"),
    )
    return ADD_MEMBER_JOINED

async def add_member_joined(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = update.message.text.strip().lower()
    if txt == "today":
        joined = date.today()
    else:
        try:
            joined = datetime.strptime(txt, "%Y-%m-%d").date()
        except Exception:
            await update.message.reply_text("صيغة التاريخ غير صحيحة. مثال: 2025-08-27")
            return ADD_MEMBER_JOINED
    context.user_data["member_joined"] = joined
    
    context.user_data["member_role"] = "Member"
    await update.message.reply_text("اختر مدة الاشتراك:", reply_markup=kb_duration_options("memberdur", back_callback="back_add_member_joined"))
    return ADD_MEMBER_DURATION


async def add_member_duration(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    if data == "memberdur_custom":
        await safe_edit(query, "أدخل المدة المخصصة بالأيام، مثال: 45")
        return ADD_MEMBER_DURATION_CUSTOM
    if not data.startswith("memberdur_"):
        await safe_edit(query, "اختر من الأزرار.", reply_markup=kb_duration_options("memberdur", back_callback="back_add_member_joined"))
        return ADD_MEMBER_DURATION
    try:
        days = int(data.split("_")[1])
        if days <= 0:
            raise ValueError()
    except Exception:
        await safe_edit(query, "قيمة مدة غير صحيحة.", reply_markup=kb_duration_options("memberdur", back_callback="back_add_member_joined"))
        return ADD_MEMBER_DURATION
    context.user_data["member_duration_days"] = days
    await safe_edit(query, "اختر طريقة التسعير:", reply_markup=kb_price_options_helper(back_callback="back_add_member_duration"))
    return ADD_MEMBER_AMOUNT


async def add_member_duration_custom(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = (update.message.text or "").strip()
    try:
        days = int(txt)
        if days <= 0:
            raise ValueError()
    except Exception:
        await update.message.reply_text("أدخل عدد أيام صحيح أكبر من 0.")
        return ADD_MEMBER_DURATION_CUSTOM
    context.user_data["member_duration_days"] = days
    await update.message.reply_text("اختر طريقة التسعير:", reply_markup=kb_price_options_helper(back_callback="back_add_member_duration"))
    return ADD_MEMBER_AMOUNT

async def add_member_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if isinstance(update, Update) and update.callback_query:
        query = update.callback_query
        await query.answer()
        data = query.data
        if data == "price_free":
            context.user_data["member_amount"] = 0
            context.user_data["member_is_trial"] = 0
            return await ask_payment_method(query, context, include_free=True)
        elif data == "price_default":
            context.user_data["member_amount"] = get_default_price()
            context.user_data["member_is_trial"] = 0
            return await ask_payment_method(query, context, include_free=False)
        elif data == "price_custom":
            await safe_edit(query, "أدخل المبلغ المخصص (1000 - 25000):")
            return ADD_MEMBER_AMOUNT_CUSTOM
        elif data == "price_trial":
            context.user_data["member_amount"] = 0
            context.user_data["member_is_trial"] = 1
            context.user_data["member_payment_method"] = "FREE"
            await safe_edit(query, "اختر طريقة التواصل مع العضو:", reply_markup=kb_contact_methods(back_callback="back_add_member_amount"))
            return ADD_MEMBER_CONTACT
        else:
            await safe_edit(query, "خيار غير معروف.", reply_markup=kb_main())
            return MAIN_MENU
    else:
        await update.message.reply_text("اختر من الأزرار.", reply_markup=kb_price_options_helper(back_callback="back_add_member_duration"))
        return ADD_MEMBER_AMOUNT

async def add_member_amount_custom(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = update.message.text.strip()
    try:
        val = int(txt)
        # تعديل المدى من 1000 إلى 25000
        if not (1000 <= val <= 25000):
            raise ValueError()
    except Exception:
        await update.message.reply_text("أدخل رقم بين 1000 و 25000.")
        return ADD_MEMBER_AMOUNT_CUSTOM
    context.user_data["member_amount"] = val
    context.user_data["member_is_trial"] = 0
    await update.message.reply_text("اختر طريقة الدفع:", reply_markup=kb_payment_methods(include_free=False, back_callback="back_add_member_amount"))
    return ADD_MEMBER_METHOD

async def ask_payment_method(query, context, include_free: bool):
    await safe_edit(query, "اختر طريقة الدفع:", reply_markup=kb_payment_methods(include_free=include_free, back_callback="back_add_member_amount"))
    return ADD_MEMBER_METHOD

async def add_member_method(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    if not data.startswith("pay_"):
        include_free = context.user_data.get("member_amount", 0) == 0
        await safe_edit(query, "اختر من الأزرار.", reply_markup=kb_payment_methods(include_free=include_free, back_callback="back_add_member_amount"))
        return ADD_MEMBER_METHOD
    method = data.replace("pay_", "")
    context.user_data["member_payment_method"] = method
    await safe_edit(query, "اختر طريقة التواصل مع العضو:", reply_markup=kb_contact_methods(back_callback="back_add_member_method"))
    return ADD_MEMBER_CONTACT

async def add_member_contact(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = query.from_user
    data = query.data
    if not data.startswith("contact_"):
        back_callback = "back_add_member_amount" if context.user_data.get("member_is_trial") else "back_add_member_method"
        await safe_edit(query, "اختر من الأزرار.", reply_markup=kb_contact_methods(back_callback=back_callback))
        return ADD_MEMBER_CONTACT
    contact_key = data.replace("contact_", "")
    context.user_data["member_contact_method"] = contact_key

    team_id = context.user_data["member_team_id"]
    name = context.user_data["member_name"]
    email = context.user_data["member_email"]
    joined = context.user_data["member_joined"]
    amount = context.user_data["member_amount"]
    is_trial = context.user_data.get("member_is_trial", 0)
    duration_days = context.user_data.get("member_duration_days", 30)
    payment_method = context.user_data["member_payment_method"]
    role = context.user_data["member_role"]
    contact_method = context.user_data["member_contact_method"]
    member_id = add_member(
        team_id,
        name,
        email,
        joined,
        amount,
        payment_method,
        contact_method,
        role=role,
        is_trial=is_trial,
        duration_days=duration_days,
        initial_collected_amount=float(amount or 0) if float(amount or 0) > 0 and not is_trial else 0,
    )
    if float(amount or 0) > 0 and not is_trial:
        add_member_sale_entry(
            member_id=member_id,
            amount=float(amount or 0),
            payment_method=payment_method,
            created_at=None,
        )

    team = get_team(team_id)
    team_name = team[1] if team else "بدون فريق"
    service_key = context.user_data.get("member_service_key")
    service_label = get_service_label(service_key) if service_key else "-"
    contact_label = CONTACT_METHODS.get(contact_method or "", contact_method or "-")
    ends_at = joined + timedelta(days=duration_days or 30)
    invoice_number = f"INV-{member_id}-{datetime.now(tz=LOCAL_TZ).strftime('%Y%m%d%H%M%S')}"
    set_member_invoice_number(member_id, invoice_number)
    log_activity(
        user.id,
        get_user_display_name(user),
        "member_added",
        "member",
        str(member_id),
        f"name={name}, team_id={team_id}, service={service_label}, amount={amount}",
    )
    duration_label = get_duration_label(duration_days or 30)
    price_text = format_currency(amount) if amount else "FREE"
    payment_status_label = "غير دافع" if is_trial else "مدفوع"
    invoice_path = write_invoice_html(
        store_name=escape_html_text(get_store_name()),
        store_logo_path=get_store_logo_path(),
        store_email=escape_html_text(get_store_email()),
        store_phone=escape_html_text(get_contact_phone()),
        store_whatsapp=escape_html_text(get_contact_whatsapp()),
        invoice_number=invoice_number,
        invoice_date=datetime.now(tz=LOCAL_TZ).strftime("%Y-%m-%d"),
        invoice_kind_label="فاتورة اشتراك",
        member_name=escape_html_text(name),
        email=escape_html_text(email),
        contact_label=escape_html_text(contact_label),
        member_id=member_id,
        team_id=team_id,
        team_name=escape_html_text(team_name),
        service_label=escape_html_text(service_label),
        duration_label=escape_html_text(duration_label),
        joined_at=joined.isoformat(),
        ends_at=ends_at.isoformat(),
        price_text=escape_html_text(price_text),
        payment_method=escape_html_text(payment_method),
        invoice_footer=escape_html_text(get_invoice_footer()),
        payment_status_label=escape_html_text(payment_status_label),
    )
    email_sent, email_status = send_invoice_email(
        to_email=email,
        customer_name=name,
        invoice_number=invoice_number,
        invoice_date=datetime.now(tz=LOCAL_TZ).strftime("%Y-%m-%d"),
        service_label=service_label,
        duration_label=duration_label,
        end_date=ends_at.isoformat(),
        total_price=price_text,
        invoice_path=invoice_path,
        payment_status_label=payment_status_label,
    )

    await safe_edit(query, f"✅ تم إضافة العضو <b>{escape_html_text(name)}</b> (ID: <code>{member_id}</code>) للفريق <code>#{team_id}</code>.",
                    parse_mode=ParseMode.HTML, reply_markup=kb_main())
    try:
        with open(invoice_path, "rb") as invoice_file:
            await query.message.reply_document(
                InputFile(invoice_file, filename=os.path.basename(invoice_path)),
                caption=(
                    f"📄 <b>فاتورة العميل</b>\n"
                    f"العضو: <b>{escape_html_text(name)}</b>\n"
                    f"الخدمة: <b>{escape_html_text(service_label)}</b>\n"
                    f"الفريق: <code>#{team_id}</code>\n"
                    f"المدة: <b>{escape_html_text(duration_label)}</b>\n"
                    f"الإجمالي: <b>{escape_html_text(price_text)}</b>\n"
                    f"الإيميل: <b>{'تم الإرسال' if email_sent else 'لم يتم الإرسال'}</b>"
                ),
                parse_mode=ParseMode.HTML,
            )
    except Exception:
        await query.message.reply_text(
            f"📄 تم إنشاء فاتورة للعميل #{member_id} لكن تعذر إرسال الملف.\n"
            f"الفاتورة محفوظة داخل مجلد exports باسم:\n{os.path.basename(invoice_path)}"
        )
    if email_sent:
        await query.message.reply_text(
            f"📧 تم إرسال الفاتورة إلى بريد العميل:\n<code>{escape_html_text(email)}</code>",
            parse_mode=ParseMode.HTML,
        )
    else:
        await query.message.reply_text(
            f"📧 لم يتم إرسال الفاتورة إلى البريد تلقائيًا.\n"
            f"البريد: <code>{escape_html_text(email)}</code>\n"
            f"السبب: <code>{escape_html_text(email_status)}</code>",
            parse_mode=ParseMode.HTML,
        )
    return MAIN_MENU

# ==========================================
# 🗑️ الحذف (Teams/Members)
# ==========================================

async def delete_team_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    tid = int(query.data.replace("delteam_", ""))
    team = get_team(tid)
    if not team:
        await safe_edit(query, "الفريق غير موجود.", reply_markup=kb_main())
        return MAIN_MENU
    _, name, created_iso, ends_iso = team
    await safe_edit(query,
                    f"هل أنت متأكد من حذف الفريق <b>#{tid} — {escape_html_text(name)}</b> مع جميع أعضائه؟",
                    parse_mode=ParseMode.HTML,
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("✅ نعم، حذف", callback_data=f"confirm_del_team_{tid}")],
                        [InlineKeyboardButton("رجوع", callback_data="back_delete_team_pick"),
                         InlineKeyboardButton("الرئيسية", callback_data="go_home")],
                    ]))
    return DELETE_TEAM_CONFIRM

async def delete_team_do(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = query.from_user
    if not query.data.startswith("confirm_del_team_"):
        await safe_edit(query, "خيار غير معروف.", reply_markup=kb_main())
        return MAIN_MENU
    tid = int(query.data.replace("confirm_del_team_", ""))
    team = get_team(tid)
    deleted_item_id = delete_team(
        tid,
        deleted_by_id=user.id,
        deleted_by_name=get_user_display_name(user),
        deleted_via="bot",
    )
    log_activity(
        user.id,
        get_user_display_name(user),
        "team_deleted",
        "team",
        str(tid),
        f"name={(team[1] if team else '-')}, deleted_item_id={deleted_item_id or '-'}",
    )
    await safe_edit(
        query,
        f"✅ تم نقل الفريق <code>#{tid}</code> وكل أعضائه إلى سلة المحذوفات.\nيمكنك استعادته من <b>إعدادات البوت ← سلة المحذوفات</b>.",
        parse_mode=ParseMode.HTML,
        reply_markup=kb_main(),
    )
    cleanup_old_exports()
    return MAIN_MENU

async def delete_member_pick_team(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data.startswith("page_members_delete_"):
        _, _, _, team_id, page = query.data.split("_")
        return await render_member_picker_page(query, int(team_id), int(page), "delete")
    tid = int(query.data.replace("pick_team_for_memberdel_", ""))
    return await render_member_picker_page(query, tid, 0, "delete")

async def delete_member_do(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = query.from_user
    if not query.data.startswith("delmem_"):
        await safe_edit(query, "خيار غير معروف.", reply_markup=kb_main())
        return MAIN_MENU
    mid = int(query.data.replace("delmem_", ""))
    member = get_member(mid)
    deleted_item_id = delete_member(
        mid,
        deleted_by_id=user.id,
        deleted_by_name=get_user_display_name(user),
        deleted_via="bot",
    )
    log_activity(
        user.id,
        get_user_display_name(user),
        "member_deleted",
        "member",
        str(mid),
        f"name={(member[2] if member else '-')}, deleted_item_id={deleted_item_id or '-'}",
    )
    await safe_edit(
        query,
        f"✅ تم نقل العضو <code>#{mid}</code> إلى سلة المحذوفات.\nيمكنك استعادته من <b>إعدادات البوت ← سلة المحذوفات</b>.",
        parse_mode=ParseMode.HTML,
        reply_markup=kb_main(),
    )
    cleanup_old_exports()
    return MAIN_MENU

# ==========================================
# 🔄 التعديل (Edit Teams/Members)
# ==========================================

async def edit_team_pick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not query.data.startswith("editteam_"):
        await safe_edit(query, "خيار غير معروف.", reply_markup=kb_main())
        return MAIN_MENU
    tid = int(query.data.replace("editteam_", ""))
    team = get_team(tid)
    if not team:
        await safe_edit(query, "الفريق غير موجود.", reply_markup=kb_main())
        return MAIN_MENU
    context.user_data["edit_team_id"] = tid
    _, name, created_iso, ends_iso = team
    safe_team_name = escape_html_text(name)
    await safe_edit(query,
                    f"تعديل الفريق <b>#{tid} — {safe_team_name}</b>\n"
                    f"تاريخ الإنشاء: <code>{created_iso}</code>\n"
                    f"تاريخ الانتهاء: <code>{ends_iso}</code>\n"
                    "اختر ما تريد تعديله:",
                    parse_mode=ParseMode.HTML,
                    reply_markup=InlineKeyboardMarkup([
                        [InlineKeyboardButton("تعديل تاريخ الانتهاء", callback_data="edit_ends")],
                        [InlineKeyboardButton("تعديل تاريخ الإنشاء", callback_data="edit_created")],
                        [InlineKeyboardButton("تجديد 29 يوم إضافية", callback_data="renew_29")],
                        [InlineKeyboardButton("تفاصيل الفريق", callback_data="team_details")],
                        [InlineKeyboardButton("رجوع", callback_data="page_edit_team_0"),
                         InlineKeyboardButton("الرئيسية", callback_data="go_home")],
                    ]))
    return TEAM_ACTION

async def edit_team_action(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    tid = context.user_data.get("edit_team_id")
    if not tid:
        await safe_edit(query, "لا يوجد فريق محدد.", reply_markup=kb_main())
        return MAIN_MENU
    team = get_team(tid)
    if not team:
        await safe_edit(query, "الفريق غير موجود.", reply_markup=kb_main())
        return MAIN_MENU
    _, name, created_iso, ends_iso = team

    if data == "edit_created":
        await safe_edit(
            query,
            f"أدخل تاريخ الإنشاء الجديد للفريق <b>#{tid} — {escape_html_text(name)}</b> (YYYY-MM-DD) أو اختر <code>Today</code>:",
            parse_mode=ParseMode.HTML,
            reply_markup=kb_today_shortcuts("today_edit_team_created", back_callback="back_team_action"),
        )
        return EDIT_TEAM_SET_CREATED
    elif data == "edit_ends":
        await safe_edit(
            query,
            f"أدخل تاريخ الانتهاء الجديد للفريق <b>#{tid} — {escape_html_text(name)}</b> (YYYY-MM-DD) أو اختر <code>Today</code>:",
            parse_mode=ParseMode.HTML,
            reply_markup=kb_today_shortcuts("today_edit_team_ends", back_callback="back_team_action"),
        )
        return EDIT_TEAM_SET_ENDS
    elif data == "renew_29":
        old_ends = date.fromisoformat(ends_iso)
        new_ends = old_ends + timedelta(days=29)
        update_team_dates(tid, ends_at=new_ends)
        await safe_edit(query, f"✅ تم التجديد حتى <code>{new_ends.isoformat()}</code>.", parse_mode=ParseMode.HTML, reply_markup=kb_main())
        return MAIN_MENU
    elif data == "team_details":
        mems = list_members_by_team(tid)
        lines = [f"<b>تفاصيل الفريق #{tid} — {escape_html_text(name)}</b>",
                 f"تاريخ الإنشاء: <code>{created_iso}</code>",
                 f"تاريخ الانتهاء: <code>{ends_iso}</code>",
                 "",
                 "<b>الأعضاء:</b>"]
        if not mems:
            lines.append("لا يوجد أعضاء.")
        else:
            for mid, mname, email, joined, amount, pay, contact, role, is_trial, duration_days in mems:
                trial_tag = unpaid_tag(is_trial)
                contact_label = CONTACT_METHODS.get(contact or "", contact or "-")
                lines.append(
                    f"- #{mid} — {escape_html_text(mname)}{trial_tag} | {escape_html_text(email)} | {joined} | {amount} YER | {escape_html_text(pay)} | {escape_html_text(role)} | {escape_html_text(contact_label)} | {duration_days or 30} يوم"
                )
        await safe_edit(query, "\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=kb_main())
        return MAIN_MENU
    else:
        await safe_edit(query, "خيار غير معروف.", reply_markup=kb_main())
        return MAIN_MENU

async def edit_team_set_created(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    tid = context.user_data.get("edit_team_id")
    if not tid:
        await update.message.reply_text("لا يوجد فريق محدد.", reply_markup=kb_main())
        return MAIN_MENU
    txt = update.message.text.strip()
    try:
        new_created = datetime.strptime(txt, "%Y-%m-%d").date()
    except Exception:
        await update.message.reply_text("صيغة التاريخ غير صحيحة. مثال: 2025-08-27")
        return EDIT_TEAM_SET_CREATED
    team = get_team(tid)
    if team and new_created > date.fromisoformat(team[3]):
        await update.message.reply_text("تاريخ الإنشاء لا يمكن أن يكون بعد تاريخ الانتهاء.")
        return EDIT_TEAM_SET_CREATED
    update_team_dates(tid, created_at=new_created)
    log_activity(user.id, get_user_display_name(user), "team_updated", "team", str(tid), f"created_at={new_created.isoformat()}")
    await update.message.reply_text(f"✅ تم تعديل تاريخ الإنشاء للفريق #{tid}.", reply_markup=kb_main())
    return MAIN_MENU

async def edit_team_set_ends(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    tid = context.user_data.get("edit_team_id")
    if not tid:
        await update.message.reply_text("لا يوجد فريق محدد.", reply_markup=kb_main())
        return MAIN_MENU
    txt = update.message.text.strip()
    try:
        new_ends = datetime.strptime(txt, "%Y-%m-%d").date()
    except Exception:
        await update.message.reply_text("صيغة التاريخ غير صحيحة. مثال: 2025-09-25")
        return EDIT_TEAM_SET_ENDS
    team = get_team(tid)
    if team and new_ends < date.fromisoformat(team[2]):
        await update.message.reply_text("تاريخ الانتهاء لا يمكن أن يكون قبل تاريخ الإنشاء.")
        return EDIT_TEAM_SET_ENDS
    update_team_dates(tid, ends_at=new_ends)
    log_activity(user.id, get_user_display_name(user), "team_updated", "team", str(tid), f"ends_at={new_ends.isoformat()}")
    await update.message.reply_text(f"✅ تم تعديل تاريخ الانتهاء للفريق #{tid}.", reply_markup=kb_main())
    return MAIN_MENU

async def edit_member_pick_team(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data.startswith("page_members_edit_"):
        _, _, _, team_id, page = query.data.split("_")
        return await render_member_picker_page(query, int(team_id), int(page), "edit")
    if not query.data.startswith("pick_team_for_memberedit_"):
        await safe_edit(query, "خيار غير معروف.", reply_markup=kb_main())
        return MAIN_MENU
    tid = int(query.data.replace("pick_team_for_memberedit_", ""))
    context.user_data["edit_member_team_id"] = tid
    return await render_member_picker_page(query, tid, 0, "edit")

async def edit_member_pick_member(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not query.data.startswith("editmem_"):
        await safe_edit(query, "خيار غير معروف.", reply_markup=kb_main())
        return MAIN_MENU
    mid = int(query.data.replace("editmem_", ""))
    member = get_member(mid)
    if not member:
        await safe_edit(query, "العضو غير موجود.", reply_markup=kb_main())
        return MAIN_MENU
    context.user_data["edit_member_id"] = mid
    return await render_edit_member_summary(query, mid)

async def edit_member_field_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    mid = context.user_data.get("edit_member_id")
    if not mid:
        await safe_edit(query, "لا يوجد عضو محدد.", reply_markup=kb_main())
        return MAIN_MENU

    if data == "field_name":
        context.user_data["edit_field"] = "name"
        await safe_edit(query, "أدخل الاسم الجديد:", reply_markup=kb_text_nav("back_edit_member_fields"))
        return EDIT_MEMBER_INPUT
    elif data == "field_email":
        context.user_data["edit_field"] = "email"
        await safe_edit(query, "أدخل الإيميل الجديد (أي بريد إلكتروني):", reply_markup=kb_text_nav("back_edit_member_fields"))
        return EDIT_MEMBER_INPUT
    elif data == "field_joined":
        context.user_data["edit_field"] = "joined_at"
        await safe_edit(
            query,
            "أدخل تاريخ الانضمام الجديد (YYYY-MM-DD) أو اختر <code>Today</code>:",
            parse_mode=ParseMode.HTML,
            reply_markup=kb_today_shortcuts("today_edit_member_joined", back_callback="back_edit_member_fields"),
        )
        return EDIT_MEMBER_INPUT
    elif data == "field_amount":
        context.user_data["edit_field"] = "amount"
        await safe_edit(query, "اختر نوع التسعير الجديد:", reply_markup=kb_price_options_helper(back_callback="back_edit_member_fields"))
        return EDIT_MEMBER_AMOUNT_PICK
    elif data == "field_payment":
        context.user_data["edit_field"] = "payment_method"
        await safe_edit(query, "اختر طريقة الدفع الجديدة:", reply_markup=kb_payment_methods(include_free=True, back_callback="back_edit_member_fields"))
        return EDIT_MEMBER_PAYMENT_PICK
    elif data == "field_contact":
        context.user_data["edit_field"] = "contact_method"
        await safe_edit(query, "اختر طريقة التواصل الجديدة:", reply_markup=kb_contact_methods(back_callback="back_edit_member_fields"))
        return EDIT_MEMBER_CONTACT_PICK
    elif data == "member_renew":
        return await render_member_renew_duration_prompt(query)
    else:
        await safe_edit(query, "خيار غير معروف.", reply_markup=kb_main())
        return MAIN_MENU

async def edit_member_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    field = context.user_data.get("edit_field")
    mid = context.user_data.get("edit_member_id")
    if not mid or not field:
        await update.message.reply_text("لا يوجد عضو محدد.", reply_markup=kb_main())
        return MAIN_MENU
    val = (update.message.text or "").strip()
    if field == "name":
        if not val:
            await update.message.reply_text("أدخل اسمًا صحيحًا.")
            return EDIT_MEMBER_INPUT
        update_member(mid, name=val)
        log_activity(user.id, get_user_display_name(user), "member_updated", "member", str(mid), f"name={val}")
        await update.message.reply_text("✅ تم تعديل الاسم.", reply_markup=kb_main())
        return MAIN_MENU
    elif field == "email":
        if not is_valid_email(val):
            await update.message.reply_text("❌ بريد غير صالح. تأكّد من كتابة بريد إلكتروني صحيح (مثال: name@example.com)")
            return EDIT_MEMBER_INPUT
        update_member(mid, email=val)
        log_activity(user.id, get_user_display_name(user), "member_updated", "member", str(mid), f"email={val}")
        await update.message.reply_text("✅ تم تعديل الإيميل.", reply_markup=kb_main())
        return MAIN_MENU
    elif field == "joined_at":
        try:
            joined = datetime.strptime(val, "%Y-%m-%d").date()
        except Exception:
            await update.message.reply_text("صيغة التاريخ غير صحيحة. مثال: 2025-08-27")
            return EDIT_MEMBER_INPUT
        update_member(mid, joined_at=joined)
        log_activity(user.id, get_user_display_name(user), "member_updated", "member", str(mid), f"joined_at={joined.isoformat()}")
        await update.message.reply_text("✅ تم تعديل تاريخ الانضمام.", reply_markup=kb_main())
        return MAIN_MENU
    else:
        await update.message.reply_text("خيار غير معروف.", reply_markup=kb_main())
        return MAIN_MENU

async def edit_member_amount_pick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = query.from_user
    mid = context.user_data.get("edit_member_id")
    if not mid:
        await safe_edit(query, "لا يوجد عضو محدد.", reply_markup=kb_main())
        return MAIN_MENU
    data = query.data
    if data == "price_free":
        update_member(mid, is_trial=0)
        sync_member_sale_amount(mid, 0)
        log_activity(user.id, get_user_display_name(user), "member_updated", "member", str(mid), "amount=FREE")
        await safe_edit(query, "✅ تم تعديل المبلغ إلى FREE.", reply_markup=kb_main())
        return MAIN_MENU
    elif data == "price_default":
        default_price = get_default_price()
        update_member(mid, is_trial=0)
        sync_member_sale_amount(mid, default_price)
        log_activity(user.id, get_user_display_name(user), "member_updated", "member", str(mid), f"amount={default_price}")
        await safe_edit(query, f"✅ تم تعديل المبلغ إلى {default_price}.", reply_markup=kb_main())
        return MAIN_MENU
    elif data == "price_custom":
        await safe_edit(query, "أدخل المبلغ الجديد (1000 - 25000):", reply_markup=kb_text_nav("back_edit_member_fields"))
        return EDIT_MEMBER_AMOUNT_CUSTOM
    elif data == "price_trial":
        update_member(mid, is_trial=1, payment_method="FREE")
        sync_member_sale_amount(mid, 0)
        log_activity(user.id, get_user_display_name(user), "member_updated", "member", str(mid), "amount=UNPAID")
        await safe_edit(query, "✅ تم تعليم العضو كغير دافع (وتم ضبط الدفع إلى FREE).", reply_markup=kb_main())
        return MAIN_MENU
    else:
        await safe_edit(query, "خيار غير معروف.", reply_markup=kb_main())
        return MAIN_MENU

async def edit_member_amount_custom(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    mid = context.user_data.get("edit_member_id")
    if not mid:
        await update.message.reply_text("لا يوجد عضو محدد.", reply_markup=kb_main())
        return MAIN_MENU
    txt = update.message.text.strip()
    try:
        val = int(txt)
        if not (1000 <= val <= 25000):
            raise ValueError()
    except Exception:
        await update.message.reply_text("أدخل رقم بين 1000 و 25000.")
        return EDIT_MEMBER_AMOUNT_CUSTOM
    update_member(mid, is_trial=0)
    sync_member_sale_amount(mid, val)
    log_activity(user.id, get_user_display_name(user), "member_updated", "member", str(mid), f"amount={val}")
    await update.message.reply_text("✅ تم تعديل المبلغ.", reply_markup=kb_main())
    return MAIN_MENU

async def edit_member_payment_pick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = query.from_user
    mid = context.user_data.get("edit_member_id")
    if not mid:
        await safe_edit(query, "لا يوجد عضو محدد.", reply_markup=kb_main())
        return MAIN_MENU
    data = query.data
    if not data.startswith("pay_"):
        await safe_edit(query, "اختر من الأزرار.", reply_markup=kb_payment_methods(include_free=True, back_callback="back_edit_member_fields"))
        return EDIT_MEMBER_PAYMENT_PICK
    method = data.replace("pay_", "")
    update_member(mid, payment_method=method)
    log_activity(user.id, get_user_display_name(user), "member_updated", "member", str(mid), f"payment_method={method}")
    await safe_edit(query, "✅ تم تعديل طريقة الدفع.", reply_markup=kb_main())
    return MAIN_MENU

async def edit_member_contact_pick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = query.from_user
    mid = context.user_data.get("edit_member_id")
    if not mid:
        await safe_edit(query, "لا يوجد عضو محدد.", reply_markup=kb_main())
        return MAIN_MENU
    data = query.data
    if not data.startswith("contact_"):
        await safe_edit(query, "اختر من الأزرار.", reply_markup=kb_contact_methods(back_callback="back_edit_member_fields"))
        return EDIT_MEMBER_CONTACT_PICK
    contact_key = data.replace("contact_", "")
    update_member(mid, contact_method=contact_key)
    log_activity(user.id, get_user_display_name(user), "member_updated", "member", str(mid), f"contact_method={contact_key}")
    await safe_edit(query, "✅ تم تعديل طريقة التواصل.", reply_markup=kb_main())
    return MAIN_MENU

# ==========================================
# 💸 إدارة السحوبات (Withdrawals Logic)
# ==========================================

async def withdraw_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = (update.message.text or "").strip()
    try:
        amt = float(txt)
        if amt <= 0:
            raise ValueError()
        if amt > net_balance():
            await update.message.reply_text(f"❌ المبلغ يتجاوز الرصيد المتاح ({net_balance()} YER). أدخل مبلغ أقل.")
            return WITHDRAW_AMOUNT
    except Exception:
        await update.message.reply_text("أدخل رقم صالح (مثال: 10000).")
        return WITHDRAW_AMOUNT
    context.user_data["wd_amount"] = amt
    await update.message.reply_text("اختر من قام بالسحب:", reply_markup=kb_withdraw_admins(back_callback="back_withdraw_amount"))
    return WITHDRAW_ADMIN

async def withdraw_pick_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not query.data.startswith("wd_admin_"):
        await safe_edit(query, "اختر من الأزرار.", reply_markup=kb_withdraw_admins(back_callback="back_withdraw_amount"))
        return WITHDRAW_ADMIN
    aid_str = query.data.replace("wd_admin_", "")
    try:
        aid = int(aid_str)
    except:
        await safe_edit(query, "مُعرّف غير صالح.", reply_markup=kb_withdraw_admins(back_callback="back_withdraw_amount"))
        return WITHDRAW_ADMIN
    aname = next((n for i, n in list_admin_choices() if i == aid), str(aid))
    context.user_data["wd_admin_id"] = aid
    context.user_data["wd_admin_name"] = aname
    await safe_edit(query, "أدخل سبب السحب (مثال: إعلان في منصة):", reply_markup=kb_text_nav("back_withdraw_admin"))
    return WITHDRAW_REASON

async def withdraw_reason(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    reason = (update.message.text or "").strip()
    if not reason:
        await update.message.reply_text("أدخل سبب السحب.")
        return WITHDRAW_REASON
    amt = float(context.user_data.get("wd_amount", 0))
    aid = int(context.user_data.get("wd_admin_id", 0))
    aname = context.user_data.get("wd_admin_name")
    if amt <= 0 or not aname:
        await update.message.reply_text("حدث خلل في خطوات السحب، أعد المحاولة من جديد.", reply_markup=kb_withdraw_menu(back_callback="go_home"))
        return WITHDRAW_MENU
    add_withdrawal(amt, reason, aid, aname)
    log_activity(
        user.id,
        get_user_display_name(user),
        "withdraw_added",
        "withdrawal",
        str(aid),
        f"amount={amt}, reason={reason}",
    )
    await update.message.reply_text(
        f"✅ تم تسجيل سحب بقيمة <b>{int(amt)} YER</b> بواسطة <b>{aname}</b>.\nالرصيد المتبقي: <b>{net_balance()} YER</b>",
        parse_mode=ParseMode.HTML, reply_markup=kb_withdraw_menu(back_callback="go_home")
    )
    return WITHDRAW_MENU


async def deposit_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = (update.message.text or "").strip()
    try:
        amount = float(txt)
        if amount <= 0:
            raise ValueError()
    except Exception:
        await update.message.reply_text("أدخل مبلغ توريد صحيح، مثال: 10000.")
        return DEPOSIT_AMOUNT
    context.user_data["deposit_amount"] = amount
    await update.message.reply_text(
        f"مبلغ التوريد: <b>{escape_html_text(format_currency(amount))}</b>\nأدخل ملاحظة أو سبب التوريد:",
        parse_mode=ParseMode.HTML,
        reply_markup=kb_text_nav("back_deposit_amount"),
    )
    return DEPOSIT_NOTE


async def deposit_note(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    note = (update.message.text or "").strip()
    if not note:
        await update.message.reply_text("أدخل ملاحظة للتوريد.")
        return DEPOSIT_NOTE
    amount = float(context.user_data.get("deposit_amount", 0))
    if amount <= 0:
        await update.message.reply_text(
            "حدث خلل في مبلغ التوريد، أعد المحاولة من جديد.",
            reply_markup=kb_withdraw_menu(back_callback="go_home"),
        )
        return WITHDRAW_MENU
    operator_name = get_user_display_name(user)
    add_system_deposit(amount, note, user.id, operator_name)
    log_activity(
        user.id,
        operator_name,
        "deposit_added",
        "deposit",
        str(user.id),
        f"amount={amount}, note={note}",
    )
    await update.message.reply_text(
        (
            f"✅ تم تسجيل توريد للنظام بقيمة <b>{escape_html_text(format_currency(amount))}</b>.\n"
            f"الملاحظة: <b>{escape_html_text(note)}</b>\n"
            f"الرصيد الحالي: <b>{escape_html_text(format_currency(net_balance()))}</b>"
        ),
        parse_mode=ParseMode.HTML,
        reply_markup=kb_withdraw_menu(back_callback="go_home"),
    )
    context.user_data.pop("deposit_amount", None)
    return WITHDRAW_MENU

async def withdraw_menu_router(query, context: ContextTypes.DEFAULT_TYPE, data: str):
    """موجه قائمة السحوبات الفرعية"""
    if data == "wd_add":
        await safe_edit(query, f"الرصيد الحالي: <b>{int(net_balance())} YER</b>\nأدخل مبلغ السحب:", parse_mode=ParseMode.HTML, reply_markup=kb_text_nav("withdraw_menu"))
        return WITHDRAW_AMOUNT
    elif data == "wd_deposit":
        await safe_edit(
            query,
            f"الرصيد الحالي: <b>{escape_html_text(format_currency(net_balance()))}</b>\nأدخل مبلغ التوريد:",
            parse_mode=ParseMode.HTML,
            reply_markup=kb_text_nav("withdraw_menu"),
        )
        return DEPOSIT_AMOUNT
    
    elif data == "wd_list":
        await render_withdrawals_page(query, 0)
        return WITHDRAW_MENU

    elif data == "wd_edit_list":
        return await render_withdraw_edit_page(query, 0)

    elif data == "wd_del_list":
        return await render_withdraw_delete_page(query, 0)

    elif data == "wd_export":
        cleanup_old_exports()
        csv_path, xls_path = export_files_make_paths(prefix="withdrawals")
        con = get_conn()
        cur = con.cursor()
        cur.execute("SELECT amount, reason, admin_name, created_at FROM withdrawals ORDER BY id ASC")
        rows = cur.fetchall()
        con.close()
        if not rows:
            await safe_edit(query, "لا توجد سحوبات لتصديرها.", reply_markup=kb_withdraw_menu(back_callback="go_home"))
            return WITHDRAW_MENU
        import csv
        with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["amount", "reason", "admin_name", "created_at"])
            for row in rows:
                writer.writerow(row)
        try:
            import pandas as pd
            df = pd.read_csv(csv_path)
            df.to_excel(xls_path, index=False)
        except Exception:
            xls_path = None
        files_to_send = [csv_path] + ([xls_path] if xls_path else [])
        text = "✅ تم إنشاء ملف/ملفات السحوبات:\n" + "\n".join(os.path.basename(p) for p in files_to_send)
        await safe_edit(query, text, reply_markup=kb_withdraw_menu(back_callback="go_home"))
        for p in files_to_send:
            try:
                with open(p, 'rb') as f:
                    await query.message.reply_document(InputFile(f, filename=os.path.basename(p)))
            except:
                pass
        return WITHDRAW_MENU
    else:
        await safe_edit(query, "خيار غير معروف.", reply_markup=kb_withdraw_menu(back_callback="go_home"))
        return WITHDRAW_MENU

async def withdraw_delete_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """تنفيذ حذف السحب"""
    query = update.callback_query
    await query.answer()
    user = query.from_user

    if query.data == "withdraw_menu":
        await safe_edit(query, "قائمة السحوبات:", reply_markup=kb_withdraw_menu(back_callback="go_home"))
        return WITHDRAW_MENU
    
    if query.data.startswith("wd_del_confirm_"):
        wd_id = int(query.data.replace("wd_del_confirm_", ""))
        withdrawal = get_withdrawal(wd_id)
        deleted_item_id = delete_withdrawal(wd_id, user.id, get_user_display_name(user), "bot")
        log_activity(
            user.id,
            get_user_display_name(user),
            "withdraw_deleted",
            "withdrawal",
            str(wd_id),
            f"reason={(withdrawal[2] if withdrawal else '-')}, deleted_item_id={deleted_item_id or '-'}",
        )
        await safe_edit(query, f"✅ تم حذف السحب واسترجاع المبلغ للرصيد.\nالرصيد الحالي: {int(net_balance())}", reply_markup=kb_withdraw_menu(back_callback="go_home"))
        return WITHDRAW_MENU


async def withdraw_edit_pick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data.startswith("page_wdedit_"):
        return await render_withdraw_edit_page(query, int(query.data.rsplit("_", 1)[1]))
    if not query.data.startswith("wd_edit_pick_"):
        await safe_edit(query, "خيار غير معروف.", reply_markup=kb_withdraw_menu(back_callback="go_home"))
        return WITHDRAW_MENU
    wd_id = int(query.data.replace("wd_edit_pick_", ""))
    withdrawal = get_withdrawal(wd_id)
    if not withdrawal:
        await safe_edit(query, "السحب غير موجود.", reply_markup=kb_withdraw_menu(back_callback="go_home"))
        return WITHDRAW_MENU
    _, amount, reason, admin_id, admin_name, created_at = withdrawal
    context.user_data["wd_edit_id"] = wd_id
    context.user_data["wd_edit_old_amount"] = float(amount)
    context.user_data["wd_edit_old_reason"] = reason
    await safe_edit(
        query,
        f"السحب الحالي:\nالمبلغ: <b>{int(amount)} YER</b>\nالسبب: {escape_html_text(reason)}\nبواسطة: {escape_html_text(admin_name)}\nالتاريخ: {created_at}\n\nأدخل المبلغ الجديد:",
        parse_mode=ParseMode.HTML,
        reply_markup=kb_text_nav("back_withdraw_edit_list"),
    )
    return WITHDRAW_EDIT_AMOUNT


async def withdraw_edit_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = (update.message.text or "").strip()
    wd_id = context.user_data.get("wd_edit_id")
    old_amount = float(context.user_data.get("wd_edit_old_amount", 0))
    if not wd_id:
        await update.message.reply_text("حدث خلل في تعديل السحب.", reply_markup=kb_withdraw_menu(back_callback="go_home"))
        return WITHDRAW_MENU
    try:
        new_amount = float(txt)
        if new_amount <= 0:
            raise ValueError()
        max_allowed = net_balance() + old_amount
        if new_amount > max_allowed:
            await update.message.reply_text(f"المبلغ يتجاوز الرصيد المتاح بعد احتساب السحب الحالي ({int(max_allowed)} YER).")
            return WITHDRAW_EDIT_AMOUNT
    except Exception:
        await update.message.reply_text("أدخل رقمًا صالحًا أكبر من 0.")
        return WITHDRAW_EDIT_AMOUNT
    context.user_data["wd_edit_new_amount"] = new_amount
    await update.message.reply_text("أدخل السبب الجديد للسحب:", reply_markup=kb_text_nav("back_withdraw_edit_amount"))
    return WITHDRAW_EDIT_REASON


async def withdraw_edit_reason(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    reason = (update.message.text or "").strip()
    wd_id = context.user_data.get("wd_edit_id")
    new_amount = context.user_data.get("wd_edit_new_amount")
    if not wd_id or new_amount is None:
        await update.message.reply_text("حدث خلل في تعديل السحب.", reply_markup=kb_withdraw_menu(back_callback="go_home"))
        return WITHDRAW_MENU
    if not reason:
        await update.message.reply_text("أدخل سببًا صحيحًا.")
        return WITHDRAW_EDIT_REASON
    update_withdrawal(wd_id, amount=float(new_amount), reason=reason)
    log_activity(
        user.id,
        get_user_display_name(user),
        "withdraw_updated",
        "withdrawal",
        str(wd_id),
        f"amount={float(new_amount)}, reason={reason}",
    )
    await update.message.reply_text(
        f"✅ تم تعديل السحب #{wd_id}.\nالمبلغ الجديد: <b>{int(float(new_amount))} YER</b>\nالسبب الجديد: <b>{escape_html_text(reason)}</b>",
        parse_mode=ParseMode.HTML,
        reply_markup=kb_withdraw_menu(back_callback="go_home"),
    )
    return WITHDRAW_MENU

# ==========================================
# 🛍️ شراء خدمة (Service Purchase)
# ==========================================

async def add_service_pick(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if not query.data.startswith("service_purchase_"):
        await safe_edit(query, "اختر من الأزرار.", reply_markup=kb_service_purchase(back_callback="go_home"))
        return ADD_SERVICE_PICK

    service_key = query.data.split("_", 2)[2]
    context.user_data["purchase_service_key"] = service_key
    label = get_service_label(service_key)

    await safe_edit(
        query,
        f"اختر <b>مدة الخدمة</b> لـ <b>{label}</b>:",
        reply_markup=kb_duration_options("purchasedur", back_callback="back_add_service_pick"),
        parse_mode=ParseMode.HTML,
    )
    return ADD_SERVICE_DURATION


async def add_service_duration(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    if data == "purchasedur_custom":
        await safe_edit(query, "أدخل المدة المخصصة بالأيام، مثال: 45", reply_markup=kb_text_nav("back_add_service_pick"))
        return ADD_SERVICE_DURATION_CUSTOM
    if not data.startswith("purchasedur_"):
        await safe_edit(query, "اختر من الأزرار.", reply_markup=kb_duration_options("purchasedur", back_callback="back_add_service_pick"))
        return ADD_SERVICE_DURATION
    try:
        days = int(data.split("_")[1])
        if days <= 0:
            raise ValueError()
    except Exception:
        await safe_edit(query, "قيمة مدة غير صحيحة.", reply_markup=kb_duration_options("purchasedur", back_callback="back_add_service_pick"))
        return ADD_SERVICE_DURATION
    context.user_data["purchase_duration_days"] = days
    await safe_edit(query, "أدخل <b>سعر الاشتراك</b> بالريال اليمني:", parse_mode=ParseMode.HTML, reply_markup=kb_text_nav("back_add_service_pick"))
    return ADD_SERVICE_AMOUNT


async def add_service_duration_custom(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = (update.message.text or "").strip()
    try:
        days = int(txt)
        if days <= 0:
            raise ValueError()
    except Exception:
        await update.message.reply_text("أدخل عدد أيام صحيح أكبر من 0.")
        return ADD_SERVICE_DURATION_CUSTOM
    context.user_data["purchase_duration_days"] = days
    await update.message.reply_text("أدخل <b>سعر الاشتراك</b> بالريال اليمني:", parse_mode=ParseMode.HTML, reply_markup=kb_text_nav("back_add_service_pick"))
    return ADD_SERVICE_AMOUNT

async def add_service_amount(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = (update.message.text or "").strip()
    try:
        amt = float(txt)
        if amt <= 0:
            raise ValueError()
    except Exception:
        await update.message.reply_text("أدخل رقم صالح أكبر من 0 (مثال: 8000).")
        return ADD_SERVICE_AMOUNT

    context.user_data["purchase_amount"] = amt
    await update.message.reply_text(
        "أدخل ملاحظة أو وصف (مثال: اشتراك شهر واحد / مورد فلان)، أو اكتب - لتخطي:",
    )
    return ADD_SERVICE_NOTE

async def add_service_note(update: Update, context: ContextTypes.DEFAULT_TYPE):
    note = (update.message.text or "").strip()
    if note == "-":
        note = ""

    service_key = context.user_data.get("purchase_service_key")
    amt = float(context.user_data.get("purchase_amount", 0))
    duration_days = int(context.user_data.get("purchase_duration_days", 30))
    label = get_service_label(service_key)
    user = update.effective_user

    reason = f"شراء خدمة {label} لمدة {duration_days} يوم"
    if note:
        reason += f" ({note})"

    add_withdrawal(amt, reason, user.id, user.first_name or str(user.id))

    await update.message.reply_text(
        f"✅ تم تسجيل سحب بقيمة <b>{int(amt)} YER</b> لشراء خدمة <b>{label}</b>.",
        parse_mode=ParseMode.HTML,
        reply_markup=kb_main()
    )
    return MAIN_MENU

# ==========================================
# 🔔 التنبيهات (Alerts)
# ==========================================

def find_expiring_soon():
    today = date.today()
    lead = timedelta(days=get_alert_lead_days())
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT id, name, ends_at FROM teams")
    rows = cur.fetchall()
    con.close()
    expiring = []
    for tid, name, ends_iso in rows:
        try:
            ends = date.fromisoformat(ends_iso)
        except Exception:
            continue
        if today <= ends <= (today + lead):
            expiring.append((tid, name, ends.isoformat()))
    return expiring

def find_members_near_expiry():
    today = date.today()
    con = get_conn()
    cur = con.cursor()
    cur.execute("""
        SELECT m.id, m.name, m.email, m.joined_at, m.duration_days, t.name
        FROM members m
        LEFT JOIN teams t ON m.team_id = t.id
    """)
    rows = cur.fetchall()
    con.close()
    expiring_rows = []
    for mid, name, email, joined_at, duration_days, team_name in rows:
        try:
            joined_date = date.fromisoformat(joined_at)
        except Exception:
            continue
        ends_at = joined_date + timedelta(days=duration_days or 30)
        if today <= ends_at <= (today + timedelta(days=get_alert_lead_days())):
            expiring_rows.append((mid, name, email, joined_at, duration_days or 30, team_name, ends_at.isoformat()))
    return expiring_rows


def find_unpaid_members():
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT m.id, m.name, m.email, COALESCE(t.name, 'بدون فريق'), COALESCE(t.service_type, ''), COALESCE(m.amount, 0)
        FROM members m
        LEFT JOIN teams t ON m.team_id = t.id
        WHERE COALESCE(m.is_trial, 0) = 1
        ORDER BY m.id DESC
        """
    )
    rows = cur.fetchall()
    con.close()
    return rows


async def daily_alerts_job(context: ContextTypes.DEFAULT_TYPE):
    expiring_teams = find_expiring_soon()
    expiring_members = find_members_near_expiry()
    unpaid_members = find_unpaid_members()
    pending_customer_reminders = find_members_pending_expiry_notice()

    if not expiring_teams and not expiring_members and not unpaid_members and not pending_customer_reminders:
        return

    today = date.today()
    messages = []
    messages.append(f"🔔 <b>تنبيهات {get_store_name()} اليومية:</b>")

    if expiring_teams:
        messages.append(f"\n🏢 <b>فرق تنتهي صلاحيتها قريبًا:</b>")
        for tid, name, ends_iso in expiring_teams:
            messages.append(f"- فريق #{tid} {escape_html_text(name)} (ينتهي في {ends_iso})")

    if expiring_members:
        messages.append(f"\n👤 <b>أعضاء اقترب انتهاء اشتراكهم ({get_alert_lead_days()} يوم):</b>")
        for mid, mname, email, joined_iso, duration_days, tname, ends_iso in expiring_members:
            try:
                joined_date = date.fromisoformat(joined_iso)
            except Exception:
                continue
            days_passed = (today - joined_date).days
            days_left = duration_days - days_passed
            if days_left < 0: days_left = 0

            tname_display = tname if tname else "بدون فريق"
            messages.append(
                f"- <b>{escape_html_text(mname)}</b> (فريق: {escape_html_text(tname_display)})\n"
                f"    الإيميل: <code>{escape_html_text(email)}</code>\n"
                f"    انضم: {joined_iso} | ينتهي: {ends_iso} | متبقي: <b>{days_left} يوم</b>"
            )

    if unpaid_members:
        messages.append("\n💸 <b>الأعضاء غير الدافعين:</b>")
        for member_id, member_name, email, team_name, service_type, amount in unpaid_members:
            messages.append(
                f"- <b>{escape_html_text(member_name)}</b> (فريق: {escape_html_text(team_name)})\n"
                f"    الإيميل: <code>{escape_html_text(email)}</code>\n"
                f"    الخدمة: {escape_html_text(get_service_label(service_type or '') if service_type else '-')}\n"
                f"    القيمة الحالية: <b>{format_currency(amount)}</b>"
            )

    reminders_sent = 0
    reminder_failures = 0
    for member_id, member_name, email, team_name, service_type, invoice_number, ends_at, days_left, duration_days in pending_customer_reminders:
        if not is_valid_email(email):
            reminder_failures += 1
            continue
        ok, _ = send_expiry_warning_email(
            to_email=email,
            customer_name=member_name or "عميلنا العزيز",
            store_name=get_store_name(),
            service_label=get_service_label(service_type or "") if service_type else "اشتراكك",
            team_name=team_name or "بدون فريق",
            end_date=ends_at.isoformat(),
            days_left=days_left,
            invoice_number=invoice_number or "-",
        )
        if ok:
            mark_member_expiry_notice(member_id, ends_at)
            reminders_sent += 1
        else:
            reminder_failures += 1

    if reminders_sent or reminder_failures:
        messages.append(f"\n📧 <b>تنبيهات العملاء عبر البريد:</b>")
        if reminders_sent:
            messages.append(f"- تم إرسال <b>{reminders_sent}</b> تنبيه بريدي للعملاء.")
        if reminder_failures:
            messages.append(f"- تعذر إرسال <b>{reminder_failures}</b> تنبيه بريدي.")

    final_text = "\n".join(messages)

    for admin_id, _admin_name in list_admin_choices():
        try:
            await context.bot.send_message(chat_id=admin_id, text=final_text, parse_mode=ParseMode.HTML)
        except Exception as e:
            print(f"Failed to send alert to {admin_id}: {e}")

async def alert_now(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("الدخول مقصور على الإدارة.")
        return
    await daily_alerts_job(context)
    await update.message.reply_text("✅ تم إرسال التنبيهات اليومية، بما فيها الأعضاء غير الدافعين إن وُجدوا.")

# ==========================================
