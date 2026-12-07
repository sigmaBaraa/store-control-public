import csv
import hashlib
import math
import os
import re
import html
import json
import secrets
import shutil
import smtplib
import sqlite3
import subprocess
import sys
import threading
import time
from io import BytesIO, StringIO
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlencode
from urllib import error as urllib_error, parse as urllib_parse, request as urllib_request

import pandas as pd
try:
    import psycopg
except Exception:  # pragma: no cover - production runtime provides psycopg
    psycopg = None
from fastapi import FastAPI, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import FileSystemBytecodeCache
from starlette.middleware.sessions import SessionMiddleware

BASE_DIR = Path(__file__).resolve().parent
UI_STYLES_PATH = BASE_DIR / "webpanel" / "static" / "styles.css"
USER_GUIDE_DOWNLOADS = {
    "docx": {
        "path": BASE_DIR / "user_guides" / "ai-zone-user-guide-ar.docx",
        "filename": "ai-zone-user-guide-ar.docx",
        "media_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    },
    "pdf": {
        "path": BASE_DIR / "user_guides" / "ai-zone-user-guide-ar.pdf",
        "filename": "ai-zone-user-guide-ar.pdf",
        "media_type": "application/pdf",
    },
}


def get_ui_asset_version() -> str:
    try:
        css_bytes = UI_STYLES_PATH.read_bytes().replace(b"\r\n", b"\n")
        return hashlib.sha256(css_bytes).hexdigest()[:12]
    except Exception:
        return "1"


def clean_mail_header_value(value: str) -> str:
    return " ".join(str(value or "").replace("\r", " ").replace("\n", " ").split()).strip()


def clean_mail_address(value: str) -> str:
    cleaned = clean_mail_header_value(value)
    if "," in cleaned:
        cleaned = cleaned.split(",", 1)[0].strip()
    if "<" in cleaned and ">" in cleaned:
        cleaned = cleaned.split("<", 1)[1].split(">", 1)[0].strip()
    return cleaned


def readable_email_delivery_error(status: object = "") -> str:
    raw_status = str(status or "").strip()
    normalized = raw_status.lower()
    if not email_notifications_enabled() or normalized == "email delivery disabled":
        return "إرسال البريد غير مفعّل لهذا المتجر من إعدادات البريد."
    if normalized == "missing subject":
        return "اكتب عنوان الرسالة أولًا."
    if normalized == "missing message body":
        return "اكتب نص الرسالة أولًا."
    if not email_delivery_is_configured() or normalized in {"smtp not configured", "unknown_error", "none"}:
        return "إعدادات SMTP غير مكتملة، لذلك لا يمكن للنظام الاتصال بخادم البريد. فعّل إرسال البريد وأكمل بيانات SMTP من الإعدادات ثم أعد المحاولة."
    if not raw_status:
        return "تعذر إرسال البريد بسبب خطأ غير معروف. راجع إعدادات البريد ثم أعد المحاولة."
    return raw_status

from bot.config import (
    ALERT_LEAD_DAYS,
    ALL_SERVICES,
    BASE_DIR,
    BOT_PROCESS_KEY,
    BOT_TOKEN,
    DB_PATH,
    DEFAULT_STORE_KEY,
    DEFAULT_CURRENCY,
    DEFAULT_DURATION_OPTIONS,
    DEFAULT_EMAIL_ENABLED,
    DEFAULT_INVOICE_TEMPLATE,
    DEFAULT_PRICE,
    DEFAULT_REMINDER_TEMPLATE,
    LEGACY_PERMISSION_MIGRATION_MAP,
    DEFAULT_ROLE_PERMISSIONS,
    EXPORT_DIR,
    LOCAL_TZ,
    PAYMENT_METHODS,
    PERMISSION_GROUPS,
    PERMISSION_LABELS,
    PLATFORM_DSN,
    SMTP_FROM_EMAIL,
    SMTP_FROM_NAME,
    SMTP_HOST,
    SMTP_PASSWORD,
    SMTP_PORT,
    SMTP_USERNAME,
    SMTP_USE_TLS,
    STORE_SECRET_BASE,
    TEAM_MAX_SEATS,
    TEAM_SERVICES,
    WEB_BOOTSTRAP_PASSWORD,
    WEB_BOOTSTRAP_USERNAME,
    WEB_BOOTSTRAP_USER_ID,
    WEB_SECRET_KEY,
    WEB_SESSION_SECURE,
    get_duration_label,
)
from bot.branding import normalize_store_logo_path, resolve_store_logo_file
from bot.db_backend import RuntimeDatabaseConfig, lookup_store_key_by_host, resolve_store_dsn
from bot.database import (
    authenticate_web_user,
    add_member,
    add_member_sale_entry,
    add_member_collected_amount,
    add_member_renewal_payment,
    add_contact_method_option,
    add_system_deposit,
    add_payment_method_option,
    add_service_option,
    add_team,
    add_withdrawal,
    create_team_with_cost,
    delete_deposit_entry,
    delete_member,
    delete_resend_invoice,
    soft_delete_resend_invoice,
    delete_team,
    delete_withdrawal,
    email_notifications_enabled,
    create_or_reuse_supplier,
    fetch_member_row,
    fetch_team_row,
    find_member_by_invoice_number,
    get_conn,
    get_or_create_other_team,
    get_currency,
    get_deposit_entry,
    get_default_price,
    get_duration_options,
    get_alert_lead_days,
    get_bot_user,
    get_contact_method_label,
    get_contact_phone,
    get_contact_whatsapp,
    get_customer_profile,
    get_member,
    get_invoice_footer,
    get_notification_email,
    get_sender_email,
    get_sender_name,
    get_supplier_profile,
    parse_telegram_authorized_ids,
    sync_telegram_authorized_ids,
    get_service_label,
    get_setting,
    get_store_email,
    get_store_use_global_email,
    get_store_smtp_host,
    get_store_smtp_password,
    get_store_smtp_port,
    get_store_smtp_use_tls,
    get_store_smtp_username,
    get_store_locale,
    get_store_name,
    get_store_timezone,
    get_team_max_seats,
    get_web_user_by_username,
    get_user_permissions,
    income_entries_amount_between,
    infer_activity_source_context,
    init_db,
    list_member_invoices,
    list_deleted_items,
    list_activity_logs,
    list_admin_choices,
    list_bot_users,
    list_contact_method_options,
    list_contact_method_usage_counts,
    list_customer_profiles,
    list_suppliers,
    list_payment_method_usage_counts,
    list_payment_method_options,
    list_service_usage_counts,
    list_services,
    log_activity,
    move_member_to_team,
    mark_member_expiry_notice,
    net_balance,
    query_activity_logs_page,
    query_deleted_items_page,
    query_finance_operations_page,
    query_members_page,
    query_teams_page,
    permanently_delete_deleted_item,
    record_invoice,
    remove_contact_method_option,
    remove_payment_method_option,
    remove_service_option,
    rename_payment_method_option,
    set_contact_method_option_active,
    set_payment_method_option_active,
    set_service_option_active,
    replace_user_permissions,
    restore_deleted_item,
    set_setting,
    set_member_invoice_number,
    set_web_access_enabled,
    set_web_credentials,
    set_web_password,
    set_web_password_reset_required,
    soft_delete_supplier,
    soft_delete_customer_profile,
    set_user_active,
    set_user_role,
    sync_member_sale_amount,
    total_deposits_amount,
    total_income_amount,
    total_sales_amount,
    total_renewals_amount,
    total_withdrawals_amount,
    upsert_bot_user,
    update_contact_method_option_label,
    update_customer_profile_name,
    update_member,
    update_supplier_profile,
    update_service_option_label,
    update_deposit_entry,
    update_withdrawal,
)
from bot.exports import write_invoice_html
from bot.runtime_context import (
    clear_runtime_context,
    enable_runtime_db_reuse,
    get_current_store_key,
    set_current_host,
    set_current_store_key,
)
from bot.mailer import (
    email_delivery_is_configured,
    resolved_email_delivery_config,
    send_custom_email,
    send_expiry_warning_email,
    send_invoice_email,
)
from bot.security import hash_password, normalize_web_username, verify_password
from bot.services import (
    create_member_subscription,
    renew_member_subscription as renew_member_subscription_service,
    resend_member_invoice as resend_member_invoice_service,
)
from bot.validators import (
    parse_duration_days,
    parse_non_negative_amount,
    parse_positive_amount,
    validate_contact_method,
    validate_email,
    validate_member_name,
    validate_payment_method,
    validate_web_username,
)
from web_runtime import install_web_runtime

_database_log_activity = log_activity


def log_activity(
    user_id: int,
    user_name: str,
    action_key: str,
    entity_type: str = "",
    entity_id: Optional[str] = None,
    details: str = "",
    source_context: str = "web",
):
    return _database_log_activity(user_id, user_name, action_key, entity_type, entity_id, details, source_context=source_context)


_members_add_impl = None
_member_edit_submit_impl = None
_member_renew_submit_impl = None
_member_resend_invoice_submit_impl = None
_member_send_expiry_reminder_submit_impl = None
_member_send_email_submit_impl = None
_member_delete_submit_impl = None
_member_cancel_submit_impl = None
_member_delete_invoice_submit_impl = None
_customer_edit_submit_impl = None
_customer_delete_submit_impl = None
_withdrawals_add_impl = None
_withdrawals_deposit_impl = None
_withdrawal_edit_submit_impl = None
_user_add_submit_impl = None

APP_TITLE = "AI ZONE Control Panel"
TEMPLATES_DIR = BASE_DIR / "webpanel" / "templates"
STATIC_DIR = BASE_DIR / "webpanel" / "static"
TEMPLATE_CACHE_DIR = BASE_DIR / ".jinja-cache"
PROVISIONING_DIR = BASE_DIR / "provisioning"
STORE_SCHEMA_PATH = PROVISIONING_DIR / "store_schema.sql"
STORE_RUNTIME_COMPAT_PATH = PROVISIONING_DIR / "store_runtime_compat.sql"
STORE_LOGO_UPLOAD_DIR = STATIC_DIR / "uploads" / "store-logos"
STORE_LOGO_MAX_BYTES = 2 * 1024 * 1024
STORE_LOGO_ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
STORE_LOGO_ALLOWED_CONTENT_TYPES = {"image/png", "image/jpeg", "image/jpg", "image/pjpeg", "image/webp"}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    ensure_platform_security_schema()
    bootstrap_platform_admin_passwords()
    yield


app = FastAPI(title=APP_TITLE, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
TEMPLATE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
templates.env.bytecode_cache = FileSystemBytecodeCache(str(TEMPLATE_CACHE_DIR), "%s.v2.cache")
templates.env.auto_reload = True
templates.env.cache_size = 400


def _normalize_store_logo_url(raw_value: str) -> str:
    return normalize_store_logo_path(raw_value)


def get_store_logo_url() -> str:
    return _normalize_store_logo_url(get_setting("store_logo_path", "") or "")


def _store_logo_magic_extension(content: bytes) -> str:
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if content.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return ".webp"
    return ""


def _store_logo_disk_path(logo_url: str) -> Optional[Path]:
    return resolve_store_logo_file(logo_url)


def save_store_logo_upload(request: Request, upload: UploadFile) -> str:
    filename = str(getattr(upload, "filename", "") or "").strip()
    if not filename:
        raise ValueError("يرجى اختيار ملف شعار صالح.")
    suffix = Path(filename).suffix.lower()
    if suffix and suffix not in STORE_LOGO_ALLOWED_EXTENSIONS:
        raise ValueError("صيغة الشعار غير مدعومة. استخدم PNG أو JPG أو JPEG أو WEBP.")
    content_type = str(getattr(upload, "content_type", "") or "").strip().lower()
    if content_type and content_type not in STORE_LOGO_ALLOWED_CONTENT_TYPES:
        raise ValueError("نوع ملف الشعار غير صالح.")
    binary = upload.file.read()
    if not binary:
        raise ValueError("ملف الشعار فارغ.")
    if len(binary) > STORE_LOGO_MAX_BYTES:
        raise ValueError("حجم الشعار كبير جدًا. الحد الأقصى 2MB.")
    detected_extension = _store_logo_magic_extension(binary)
    if not detected_extension:
        raise ValueError("تعذر التحقق من ملف الشعار. ارفع صورة PNG أو JPG أو WEBP أصلية.")
    STORE_LOGO_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    store_key = re.sub(r"[^a-zA-Z0-9_-]+", "-", getattr(request.state, "current_store_key", DEFAULT_STORE_KEY) or DEFAULT_STORE_KEY).strip("-") or DEFAULT_STORE_KEY
    file_name = f"{store_key}-{secrets.token_hex(8)}{detected_extension}"
    saved_path = STORE_LOGO_UPLOAD_DIR / file_name
    saved_path.write_bytes(binary)
    previous_logo_path = _store_logo_disk_path(get_setting("store_logo_path", "") or "")
    if previous_logo_path and previous_logo_path != saved_path:
        try:
            previous_logo_path.unlink()
        except FileNotFoundError:
            pass
        except Exception:
            pass
    return f"/static/uploads/store-logos/{file_name}"


def format_money(value: Any) -> str:
    try:
        number = float(value or 0)
    except Exception:
        number = 0.0
    currency = get_currency()
    absolute = abs(number)
    if absolute.is_integer():
        formatted = f"{int(absolute):,}"
    else:
        formatted = f"{absolute:,.2f}"
    suffix = f" -{formatted}" if number < 0 else f" {formatted}"
    return f"{currency}{suffix}"


def format_money_with_currency(value: Any, currency: str) -> str:
    try:
        number = float(value or 0)
    except Exception:
        number = 0.0
    absolute = abs(number)
    if absolute.is_integer():
        formatted = f"{int(absolute):,}"
    else:
        formatted = f"{absolute:,.2f}"
    suffix = f" -{formatted}" if number < 0 else f" {formatted}"
    return f"{currency}{suffix}"


def money_tone(value: Any) -> str:
    try:
        number = float(value or 0)
    except Exception:
        number = 0.0
    if number < 0:
        return "negative"
    if number > 0:
        return "positive"
    return "neutral"


def format_date_value(raw_value: Any) -> str:
    if not raw_value:
        return "-"
    if isinstance(raw_value, date):
        return raw_value.isoformat()
    text = str(raw_value)
    return text[:10] if len(text) >= 10 else text


def escape_html_text(value: Any) -> str:
    return html.escape(str(value or ""))


def repair_display_text(value: Any) -> str:
    text = str(value or "")
    if not text:
        return ""
    suspicious = "\ufffd" in text or "??" in text or any(marker in text for marker in ("ط", "ظ"))
    if not suspicious:
        return text
    original_arabic = sum(1 for ch in text if "\u0600" <= ch <= "\u06ff")
    for encoding in ("latin1", "cp1252"):
        try:
            repaired = text.encode(encoding).decode("utf-8")
        except Exception:
            continue
        repaired_arabic = sum(1 for ch in repaired if "\u0600" <= ch <= "\u06ff")
        if repaired and repaired_arabic > original_arabic:
            return repaired
    return text


async def _extract_csrf_token_from_cached_body(request: Request) -> str:
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/x-www-form-urlencoded" not in content_type and "multipart/form-data" not in content_type:
        return ""
    try:
        body = request.scope.get("_cached_csrf_body")
        if body is None:
            body = await request.body()
            request.scope["_cached_csrf_body"] = body
    except Exception:
        return ""
    if not body:
        return ""
    if "application/x-www-form-urlencoded" in content_type:
        try:
            parsed = parse_qs(body.decode("utf-8", errors="ignore"))
            return str((parsed.get("_csrf_token") or [""])[0] or "")
        except Exception:
            return ""
    try:
        match = re.search(br'name="_csrf_token"\r\n\r\n([^\r\n]+)', body)
    except Exception:
        match = None
    if not match:
        return ""
    try:
        return match.group(1).decode("utf-8", errors="ignore").strip()
    except Exception:
        return ""


_TTL_CACHE_LOCK = threading.Lock()
_TTL_CACHE: Dict[Tuple[Any, ...], Tuple[float, Any]] = {}


def _ttl_cache_get(key: Tuple[Any, ...], ttl_seconds: float) -> Any:
    now_ts = time.time()
    with _TTL_CACHE_LOCK:
        cached = _TTL_CACHE.get(key)
        if not cached:
            return None
        expires_at, value = cached
        if expires_at <= now_ts:
            _TTL_CACHE.pop(key, None)
            return None
        return value


def _ttl_cache_set(key: Tuple[Any, ...], value: Any, ttl_seconds: float) -> Any:
    with _TTL_CACHE_LOCK:
        _TTL_CACHE[key] = (time.time() + max(1.0, float(ttl_seconds)), value)
    return value


def _ttl_cache_clear(prefix: Optional[Tuple[Any, ...]] = None) -> None:
    with _TTL_CACHE_LOCK:
        if prefix is None:
            _TTL_CACHE.clear()
            return
        for key in list(_TTL_CACHE.keys()):
            if key[: len(prefix)] == prefix:
                _TTL_CACHE.pop(key, None)


CURRENCY_LABELS = {
    "YER": "الريال اليمني",
    "SAR": "الريال السعودي",
    "USD": "الدولار الأمريكي",
}

CURRENCY_RANKS = {
    "YER": 1,
    "SAR": 2,
    "USD": 3,
}

CURRENCY_PAIR_SETTINGS = {
    ("YER", "SAR"): "exchange_rate_yer_to_sar",
    ("SAR", "YER"): "exchange_rate_sar_to_yer",
    ("YER", "USD"): "exchange_rate_yer_to_usd",
    ("USD", "YER"): "exchange_rate_usd_to_yer",
    ("SAR", "USD"): "exchange_rate_sar_to_usd",
    ("USD", "SAR"): "exchange_rate_usd_to_sar",
}

RATE_SUMMARY_PAIRS = [
    ("YER", "SAR"),
    ("SAR", "YER"),
    ("YER", "USD"),
    ("USD", "YER"),
    ("SAR", "USD"),
    ("USD", "SAR"),
]


def get_currency_label(code: str) -> str:
    normalized = (code or DEFAULT_CURRENCY).strip().upper()
    return CURRENCY_LABELS.get(normalized, normalized or DEFAULT_CURRENCY)


def get_currency_pair_setting(source_currency: str, target_currency: str) -> Optional[str]:
    return CURRENCY_PAIR_SETTINGS.get(((source_currency or "").upper(), (target_currency or "").upper()))


def get_exchange_rate_value(source_currency: str, target_currency: str) -> str:
    setting_key = get_currency_pair_setting(source_currency, target_currency)
    if not setting_key:
        return ""
    return (get_setting(setting_key, "") or "").strip()


def get_currency_rate_mode(current_currency: str, target_currency: str) -> str:
    current_rank = CURRENCY_RANKS.get((current_currency or "").upper(), 0)
    target_rank = CURRENCY_RANKS.get((target_currency or "").upper(), 0)
    if target_rank > current_rank:
        return "current_per_target"
    return "target_per_current"


def build_currency_switch_targets(current_currency: str) -> List[Dict[str, str]]:
    current = (current_currency or DEFAULT_CURRENCY).strip().upper() or DEFAULT_CURRENCY
    items: List[Dict[str, str]] = []
    for code, label in CURRENCY_LABELS.items():
        if code == current:
            continue
        rate_mode = get_currency_rate_mode(current, code)
        if rate_mode == "current_per_target":
            question = f"أدخل كم يساوي 1 {label} بعملة {get_currency_label(current)}."
            helper = f"مثال: إذا كانت العملة الحالية {get_currency_label(current)} وتريد التحويل إلى {label}، فأدخل كم يساوي 1 {label} بعملة {get_currency_label(current)}."
            default_quote = get_exchange_rate_value(code, current)
        else:
            question = f"أدخل كم يساوي 1 {get_currency_label(current)} بعملة {label}."
            helper = f"مثال: إذا كانت العملة الحالية {get_currency_label(current)} وتريد التحويل إلى {label}، فأدخل كم يساوي 1 {get_currency_label(current)} بعملة {label}."
            default_quote = get_exchange_rate_value(current, code)
        items.append(
            {
                "code": code,
                "label": label,
                "quote_to_current": default_quote,
                "question": question,
                "helper": helper,
                "rate_mode": rate_mode,
            }
        )
    return items


def build_exchange_rate_cards() -> List[Dict[str, str]]:
    cards: List[Dict[str, str]] = []
    for source_currency, target_currency in RATE_SUMMARY_PAIRS:
        raw_value = get_exchange_rate_value(source_currency, target_currency)
        if not raw_value:
            continue
        cards.append(
            {
                "label": f"1 {get_currency_label(source_currency)} = {raw_value} {get_currency_label(target_currency)}",
                "value": raw_value,
            }
        )
    return cards


def parse_positive_decimal(value: str, field_label: str) -> Decimal:
    cleaned = str(value or "").strip().replace(",", "")
    if not cleaned:
        raise ValueError(f"أدخل {field_label} أولًا.")
    try:
        parsed = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"{field_label} غير صالح.") from exc
    if parsed <= 0:
        raise ValueError(f"{field_label} يجب أن يكون أكبر من صفر.")
    return parsed


def normalize_decimal_text(value: Decimal, *, places: str = "0.00000001") -> str:
    quantized = value.quantize(Decimal(places), rounding=ROUND_HALF_UP)
    text = format(quantized.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def normalize_money_text(value: Decimal) -> str:
    return normalize_decimal_text(value, places="0.01")


def set_exchange_rate_pair(source_currency: str, target_currency: str, value: Decimal) -> None:
    setting_key = get_currency_pair_setting(source_currency, target_currency)
    if not setting_key:
        return
    set_setting(setting_key, normalize_decimal_text(value))


def apply_currency_conversion(conn: Any, factor: Decimal) -> None:
    numeric_factor = float(factor)
    cursor = conn.cursor()
    cursor.execute(
        """
        UPDATE members
        SET amount = ROUND(CAST(COALESCE(amount, 0) * ? AS NUMERIC), 2),
            collected_amount = ROUND(CAST(COALESCE(collected_amount, 0) * ? AS NUMERIC), 2)
        """,
        (numeric_factor, numeric_factor),
    )
    cursor.execute(
        """
        UPDATE teams
        SET team_cost = CASE
            WHEN team_cost IS NULL THEN NULL
            ELSE ROUND(CAST(team_cost * ? AS NUMERIC), 2)
        END
        """,
        (numeric_factor,),
    )
    for table_name in ["withdrawals", "income_entries", "invoice_records"]:
        cursor.execute(
            f"UPDATE {table_name} SET amount = ROUND(CAST(COALESCE(amount, 0) * ? AS NUMERIC), 2)",
            (numeric_factor,),
        )


templates.env.filters["money"] = format_money
templates.env.filters["money_tone"] = money_tone
templates.env.filters["date_only"] = format_date_value


def now_local() -> datetime:
    return datetime.now(tz=LOCAL_TZ)


def parse_iso_date(raw_value: Optional[str]) -> Optional[date]:
    if not raw_value:
        return None
    try:
        return date.fromisoformat(str(raw_value)[:10])
    except Exception:
        return None


def flash(request: Request, kind: str, text: str) -> None:
    inline_context = ""
    try:
        inline_context = str(getattr(request.state, "inline_flash_context", "") or "").strip()
    except Exception:
        inline_context = ""
    if not inline_context:
        try:
            cached_form = getattr(request, "_form", None)
            if cached_form is not None:
                inline_context = str(cached_form.get("_inline_context") or "").strip()
        except Exception:
            inline_context = ""
    if not inline_context:
        try:
            inline_context = str(request.query_params.get("_inline_context") or "").strip()
        except Exception:
            inline_context = ""
    raw_kind = str(kind or "").strip().lower()
    if raw_kind in {"success", "info", "warning"}:
        normalized_kind = raw_kind
    else:
        normalized_kind = "error"
    request.session["flash_message"] = {
        "kind": normalized_kind,
        "text": text,
        "inline_context": inline_context,
    }


def set_inline_flash_context(request: Request, inline_context: str) -> None:
    normalized_context = str(inline_context or "").strip()
    if normalized_context:
        request.state.inline_flash_context = normalized_context


def pop_flash(request: Request) -> Optional[Dict[str, str]]:
    return request.session.pop("flash_message", None)


_RECENT_ACTION_LOCK = threading.Lock()
_RECENT_ACTIONS: Dict[str, float] = {}
_BULK_EMAIL_JOBS_LOCK = threading.Lock()
_BULK_EMAIL_JOBS: Dict[str, Dict[str, Any]] = {}


def begin_recent_action(action_key: str, fingerprint: str, *, window_seconds: float = 10.0) -> bool:
    """Return False when an identical action was submitted very recently."""
    now_ts = time.monotonic()
    cache_key = f"{action_key}:{fingerprint}"
    with _RECENT_ACTION_LOCK:
        expired_keys = [key for key, seen_at in _RECENT_ACTIONS.items() if now_ts - seen_at > window_seconds]
        for key in expired_keys:
            _RECENT_ACTIONS.pop(key, None)
        seen_at = _RECENT_ACTIONS.get(cache_key)
        if seen_at is not None and now_ts - seen_at <= window_seconds:
            return False
        _RECENT_ACTIONS[cache_key] = now_ts
    return True


def release_recent_action(action_key: str, fingerprint: str) -> None:
    cache_key = f"{action_key}:{fingerprint}"
    with _RECENT_ACTION_LOCK:
        _RECENT_ACTIONS.pop(cache_key, None)


def _bulk_email_job_token(job_fingerprint: str) -> str:
    return str(job_fingerprint or "").strip()[:16]


def _bulk_email_status_label(status: str, failed_count: int = 0) -> str:
    if status == "queued":
        return "قيد الإرسال"
    if status == "sent":
        return "اكتمل مع تعثر" if failed_count else "تم الإرسال"
    if status == "failed":
        return "فشل الإرسال"
    return "غير معروف"


def _bulk_email_status_tone(status: str, failed_count: int = 0) -> str:
    if status == "queued":
        return "info"
    if status == "sent":
        return "warning" if failed_count else "success"
    if status == "failed":
        return "danger"
    return "neutral"


def _bulk_email_activity_label(activity_key: str) -> str:
    return {
        "customers_bulk_email_queued": "جدولة بريد جماعي للعملاء",
        "customers_bulk_email_sent": "نتيجة البريد الجماعي للعملاء",
        "customers_bulk_email_failed": "فشل البريد الجماعي للعملاء",
    }.get(str(activity_key or "").strip(), str(activity_key or "").strip() or "-")


def _bulk_email_job_public_state(job: Dict[str, Any]) -> Dict[str, Any]:
    status = str(job.get("status") or "queued")
    sent_count = int(job.get("sent_count") or 0)
    failed_count = int(job.get("failed_count") or 0)
    first_failed_emails = list(job.get("first_failed_emails") or [])
    return {
        "token": str(job.get("token") or ""),
        "status": status,
        "status_label": _bulk_email_status_label(status, failed_count),
        "tone": _bulk_email_status_tone(status, failed_count),
        "recipients_count": int(job.get("recipients_count") or 0),
        "sent_count": sent_count,
        "failed_count": failed_count,
        "first_failed_emails": first_failed_emails,
        "subject": str(job.get("subject") or ""),
        "created_at": str(job.get("created_at") or ""),
        "updated_at": str(job.get("updated_at") or ""),
        "activity_key": str(job.get("activity_key") or ""),
        "activity_label": _bulk_email_activity_label(str(job.get("activity_key") or "")),
        "details": str(job.get("details") or ""),
        "is_finished": status in {"sent", "failed"},
    }


def remember_bulk_email_job(
    job_fingerprint: str,
    *,
    status: str,
    recipients_count: int,
    subject: str,
    sent_count: int = 0,
    failed_count: int = 0,
    first_failed_emails: Optional[List[str]] = None,
    activity_key: str = "",
    details: str = "",
) -> Dict[str, Any]:
    token = _bulk_email_job_token(job_fingerprint)
    now_label = now_local().strftime("%Y-%m-%d %H:%M:%S")
    with _BULK_EMAIL_JOBS_LOCK:
        expired_tokens = [
            item_token
            for item_token, item in _BULK_EMAIL_JOBS.items()
            if now_local() - item.get("updated_dt", now_local()) > timedelta(hours=6)
        ]
        for item_token in expired_tokens:
            _BULK_EMAIL_JOBS.pop(item_token, None)
        existing = dict(_BULK_EMAIL_JOBS.get(token) or {})
        created_at = existing.get("created_at") or now_label
        job = {
            **existing,
            "token": token,
            "status": status,
            "recipients_count": int(recipients_count or 0),
            "sent_count": int(sent_count or 0),
            "failed_count": int(failed_count or 0),
            "first_failed_emails": list(first_failed_emails or []),
            "subject": clean_mail_header_value(subject),
            "created_at": created_at,
            "updated_at": now_label,
            "updated_dt": now_local(),
            "activity_key": activity_key,
            "details": details,
        }
        _BULK_EMAIL_JOBS[token] = job
        return _bulk_email_job_public_state(job)


def get_bulk_email_job_state(job_token: str) -> Optional[Dict[str, Any]]:
    token = str(job_token or "").strip()[:16]
    if not token:
        return None
    with _BULK_EMAIL_JOBS_LOCK:
        job = _BULK_EMAIL_JOBS.get(token)
        if not job:
            return None
        return _bulk_email_job_public_state(dict(job))


def current_user(request: Request) -> Optional[str]:
    return request.session.get("web_user_name")


def current_user_id(request: Request) -> Optional[int]:
    raw_user_id = request.session.get("web_user_id")
    try:
        return int(raw_user_id) if raw_user_id is not None else None
    except Exception:
        return None


def current_user_permissions(request: Request) -> set[str]:
    permissions = request.session.get("web_permissions") or []
    normalized_permissions = set(normalize_permission_keys_for_web([str(item) for item in permissions]))
    if permissions and normalized_permissions != set(str(item) for item in permissions):
        request.session["web_permissions"] = sorted(normalized_permissions)
    return normalized_permissions


def current_user_password_reset_required(request: Request) -> bool:
    return bool(request.session.get("web_password_reset_required"))


def current_user_role(request: Request) -> str:
    return str(request.session.get("web_user_role") or "user")


def normalize_permission_keys_for_web(permission_keys: List[str]) -> List[str]:
    normalized: List[str] = []
    seen: set[str] = set()
    for raw_key in permission_keys or []:
        key = str(raw_key or "").strip()
        if not key:
            continue
        mapped_keys = ([key] if key in PERMISSION_LABELS else []) + list(LEGACY_PERMISSION_MIGRATION_MAP.get(key, []))
        for mapped_key in mapped_keys:
            if mapped_key in PERMISSION_LABELS and mapped_key not in seen:
                seen.add(mapped_key)
                normalized.append(mapped_key)
    return normalized


def resolve_required_permission_keys(permission_keys: List[str]) -> List[str]:
    resolved: List[str] = []
    seen: set[str] = set()
    for raw_key in permission_keys or []:
        key = str(raw_key or "").strip()
        if not key:
            continue
        mapped_keys = [key] if key in PERMISSION_LABELS else list(LEGACY_PERMISSION_MIGRATION_MAP.get(key, []))
        for mapped_key in mapped_keys:
            if mapped_key in PERMISSION_LABELS and mapped_key not in seen:
                seen.add(mapped_key)
                resolved.append(mapped_key)
    return resolved


def has_permission(request: Request, permission_key: str) -> bool:
    required_permissions = resolve_required_permission_keys([permission_key])
    if not required_permissions:
        return False
    if current_user_role(request) == "admin":
        return True
    return any(item in current_user_permissions(request) for item in required_permissions)


def has_any_permission(request: Request, permission_keys: List[str] | Tuple[str, ...]) -> bool:
    required_permissions = resolve_required_permission_keys(list(permission_keys))
    if not required_permissions:
        return False
    if current_user_role(request) == "admin":
        return True
    current_permissions = current_user_permissions(request)
    return any(item in current_permissions for item in required_permissions)


DASHBOARD_VIEW_PERMISSIONS: Tuple[str, ...] = (
    "members_view",
    "customers_view",
    "teams_view",
    "finance_view",
    "statistics_view",
    "notifications_view",
    "settings_view",
    "users_view",
    "activity_view",
    "trash_view",
)
SEARCH_VIEW_PERMISSIONS: Tuple[str, ...] = ("members_view", "teams_view")
PAGE_PERMISSION_DENIED_MESSAGE = "ليس لديك صلاحية الوصول إلى هذه الصفحة"
ACTION_PERMISSION_DENIED_MESSAGE = "ليس لديك صلاحية تنفيذ هذا الإجراء"
CSRF_FAILURE_MESSAGE = "انتهت صلاحية النموذج أو أن الطلب غير صالح. افتح الصفحة من جديد ثم أعد المحاولة."


def request_ip_address(request: Request) -> str:
    forwarded_for = request.headers.get("x-forwarded-for", "")
    if forwarded_for.strip():
        return forwarded_for.split(",")[0].strip()
    client = getattr(request, "client", None)
    if client and getattr(client, "host", None):
        return str(client.host)
    return ""


def require_auth(request: Request) -> Optional[RedirectResponse]:
    if current_user_id(request):
        return None
    flash(request, "error", "الرجاء تسجيل الدخول للمتابعة.")
    return RedirectResponse(url="/login", status_code=303)


def web_operator(request: Request) -> tuple[int, str]:
    user_id = current_user_id(request) or 0
    username = current_user(request) or "web-admin"
    return user_id, username


def can_access_dashboard(request: Request) -> bool:
    return has_any_permission(request, DASHBOARD_VIEW_PERMISSIONS)


def can_access_search(request: Request) -> bool:
    return has_any_permission(request, SEARCH_VIEW_PERMISSIONS)


def settings_permission_for_tab(tab: str) -> str:
    normalized_tab = (tab or "").strip().lower()
    return {
        "general": "settings_edit",
        "notifications": "mail_settings_edit",
        "telegram": "telegram_settings_edit",
        "templates": "mail_settings_edit",
        "services": "services_edit",
        "payments": "services_edit",
        "system": "settings_edit",
    }.get(normalized_tab, "settings_edit")


def is_read_only_settings_tab(request: Request, tab: str) -> bool:
    return not has_permission(request, settings_permission_for_tab(tab))


def best_accessible_path(request: Request) -> str:
    if current_user_password_reset_required(request):
        return "/settings?tab=general#account-security-card"
    for candidate in [
        "/",
        "/members",
        "/customers",
        "/teams",
        "/withdrawals",
        "/statistics",
        "/notifications",
        "/search",
        "/settings",
        "/users",
        "/activity",
        "/trash",
    ]:
        if path_is_accessible(request, candidate):
            return candidate
    return "/"


def permission_denied_page_response(
    request: Request,
    message: str = PAGE_PERMISSION_DENIED_MESSAGE,
    status_code: int = 403,
) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="permission_denied.html",
        context=base_context(
            request,
            "صلاحيات غير كافية",
            message=message,
            back_path=best_accessible_path(request),
        ),
        status_code=status_code,
    )


def permission_denied_action_response(
    request: Request,
    message: str = ACTION_PERMISSION_DENIED_MESSAGE,
) -> RedirectResponse:
    flash(request, "error", message)
    referer = (request.headers.get("referer") or "").strip()
    if referer.startswith("/"):
        target = referer
    else:
        parsed = urllib_parse.urlparse(referer) if referer else None
        target = parsed.path if parsed and parsed.path.startswith("/") else ""
        if parsed and parsed.query:
            target = f"{target}?{parsed.query}"
        if parsed and parsed.fragment:
            target = f"{target}#{parsed.fragment}"
    if not target or target == request.url.path:
        target = best_accessible_path(request)
    return RedirectResponse(url=target, status_code=303)


def csrf_failure_response(request: Request) -> Response:
    if current_user_id(request) is None:
        return RedirectResponse(url="/login", status_code=303)
    accept = (request.headers.get("accept") or "").lower()
    requested_with = (request.headers.get("x-requested-with") or "").lower()
    if "application/json" in accept or requested_with == "xmlhttprequest":
        return JSONResponse({"ok": False, "message": CSRF_FAILURE_MESSAGE}, status_code=403)
    return permission_denied_page_response(
        request,
        message=CSRF_FAILURE_MESSAGE,
        status_code=403,
    )


def require_permission(
    request: Request,
    permission_key: str,
    *,
    action: bool = False,
) -> Optional[Response]:
    auth_redirect = require_auth(request)
    if auth_redirect:
        return auth_redirect
    if has_permission(request, permission_key):
        return None
    if action:
        return permission_denied_action_response(request)
    return permission_denied_page_response(request)


def ensure_csrf_token(request: Request) -> str:
    token = request.session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        request.session["csrf_token"] = token
    return token


def lookup_store_host_status(host: str) -> Optional[Dict[str, str]]:
    normalized_host = (host or "").strip().lower()
    if not normalized_host or not PLATFORM_DSN or psycopg is None:
        return None
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT s.store_key, s.display_name, s.status
                FROM store_domains d
                JOIN stores s ON s.id = d.store_id
                WHERE lower(d.host) = %s
                  AND d.is_active = TRUE
                ORDER BY d.is_primary DESC, d.id DESC
                LIMIT 1
                """,
                (normalized_host,),
            )
            row = cur.fetchone()
    if not row:
        return None
    return {
        "store_key": str(row[0]).strip(),
        "display_name": str(row[1] or row[0]).strip(),
        "status": str(row[2] or "").strip().lower(),
    }


@app.middleware("http")
async def tenant_context_middleware(request: Request, call_next):
    host = (request.headers.get("host") or request.url.netloc or "").strip().lower()
    store_key = lookup_store_key_by_host(PLATFORM_DSN, host) if PLATFORM_DSN else None
    if not store_key:
        store_record = lookup_store_host_status(host)
        if store_record:
            status = store_record.get("status") or "inactive"
            display_name = store_record.get("display_name") or store_record.get("store_key") or "store"
            if status == "draft":
                return HTMLResponse(f"<html lang='ar' dir='rtl'><head><meta charset='utf-8'><title>Store Not Active</title></head><body style='font-family: sans-serif; padding: 40px;'><h2>Store {html.escape(display_name)} is not active yet</h2><p>This store is still in draft status. Activate it from Super Admin, then try again.</p></body></html>", status_code=403)
            if status == "suspended":
                return HTMLResponse(f"<html lang='ar' dir='rtl'><head><meta charset='utf-8'><title>Store Suspended</title></head><body style='font-family: sans-serif; padding: 40px;'><h2>Store {html.escape(display_name)} is suspended</h2><p>This store is suspended, so login is not available right now.</p></body></html>", status_code=403)
        store_key = DEFAULT_STORE_KEY
    set_current_host(host)
    set_current_store_key(store_key)
    enable_runtime_db_reuse(True)
    request.state.current_store_key = store_key
    request.state.current_host = host
    try:
        return await call_next(request)
    finally:
        clear_runtime_context()


@app.middleware("http")
async def csrf_middleware(request: Request, call_next):
    if request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
        if request.url.path != "/login":
            session_token = request.session.get("csrf_token")
            submitted_token = request.headers.get("x-csrf-token", "")
            if not submitted_token:
                submitted_token = await _extract_csrf_token_from_cached_body(request)
            if not session_token or not submitted_token or session_token != submitted_token:
                return csrf_failure_response(request)
    response = await call_next(request)
    return response


@app.middleware("http")
async def authz_middleware(request: Request, call_next):
    permission_spec = permission_for_request(request.url.path, request.method.upper())
    if permission_spec is None:
        return await call_next(request)
    user_id = current_user_id(request)
    if user_id is None:
        return RedirectResponse(url="/login", status_code=303)
    if current_user_password_reset_required(request) and request.url.path not in {"/account/password", "/settings"}:
        flash(request, "error", "يجب تغيير كلمة المرور قبل متابعة استخدام اللوحة.")
        return RedirectResponse(url="/settings?tab=general#account-security-card", status_code=303)
    if request_matches_permission_spec(request, permission_spec):
        return await call_next(request)
    if permission_spec["kind"] == "api":
        return JSONResponse(
            {"ok": False, "message": ACTION_PERMISSION_DENIED_MESSAGE, "items": [], "groups": {}},
            status_code=403,
        )
    if permission_spec["kind"] == "page":
        return permission_denied_page_response(request)
    if permission_spec["kind"] == "download":
        return permission_denied_action_response(request)
    return permission_denied_action_response(request)


app.add_middleware(
    SessionMiddleware,
    secret_key=WEB_SECRET_KEY or secrets.token_urlsafe(32),
    same_site="lax",
    https_only=WEB_SESSION_SECURE,
    max_age=60 * 60 * 10,
)


def permission_spec(kind: str, *permissions: str, mode: str = "all", checker: str = "") -> Dict[str, Any]:
    return {
        "kind": kind,
        "permissions": tuple(permissions),
        "mode": mode,
        "checker": checker,
    }


def request_matches_permission_spec(request: Request, spec: Dict[str, Any]) -> bool:
    checker = str(spec.get("checker") or "").strip()
    if checker == "dashboard":
        return can_access_dashboard(request)
    if checker == "search":
        return can_access_search(request)
    permissions = tuple(spec.get("permissions") or ())
    if not permissions:
        return True
    if spec.get("mode") == "any":
        return has_any_permission(request, permissions)
    return all(has_permission(request, permission_key) for permission_key in permissions)


def path_is_accessible(request: Request, path: str, method: str = "GET") -> bool:
    parsed = urllib_parse.urlparse(path or "")
    normalized_path = parsed.path or (path or "")
    spec = permission_for_request(normalized_path, method)
    if spec is None:
        return True
    if current_user_id(request) is None:
        return False
    if current_user_password_reset_required(request) and normalized_path == "/settings":
        return True
    return request_matches_permission_spec(request, spec)


def permission_for_request(path: str, method: str) -> Optional[Dict[str, Any]]:
    if path in {"/login", "/logout", "/health", "/account/password"} or path.startswith("/static/") or path.startswith("/platform-admin"):
        return None

    if method == "GET":
        if path == "/use-cases-guide":
            return permission_spec("page")
        if re.fullmatch(r"/use-cases-guide/download/(docx|pdf)", path):
            return permission_spec("download")
        if path == "/":
            return permission_spec("page", checker="dashboard")
        if path == "/search":
            return permission_spec("page", checker="search")
        if path == "/search/live":
            return permission_spec("api", checker="search")
        if path == "/members":
            return permission_spec("page", "members_view")
        if path == "/data-import":
            return permission_spec("page", "data_import")
        if path == "/customers":
            return permission_spec("page", "customers_view")
        if path == "/members/add":
            return permission_spec("page", "members_add")
        if re.fullmatch(r"/members/\d+", path) or re.fullmatch(r"/members/\d+/invoices", path):
            return permission_spec("page", "customers_view")
        if re.fullmatch(r"/members/\d+/edit", path):
            return permission_spec("page", "members_edit")
        if re.fullmatch(r"/members/\d+/renew", path):
            return permission_spec("page", "members_renew")
        if re.fullmatch(r"/customers/\d+", path):
            return permission_spec("page", "customers_view")
        if re.fullmatch(r"/customers/\d+/edit", path):
            return permission_spec("page", "customers_edit")
        if path == "/suppliers":
            return permission_spec("page", "suppliers_view")
        if path == "/suppliers/add":
            return permission_spec("page", "suppliers_add")
        if re.fullmatch(r"/suppliers/\d+", path):
            return permission_spec("page", "suppliers_view")
        if re.fullmatch(r"/suppliers/\d+/edit", path):
            return permission_spec("page", "suppliers_edit")
        if path == "/teams":
            return permission_spec("page", "teams_view")
        if path == "/teams/add":
            return permission_spec("page", "teams_add")
        if re.fullmatch(r"/teams/\d+", path):
            return permission_spec("page", "teams_view")
        if re.fullmatch(r"/teams/\d+/edit", path):
            return permission_spec("page", "teams_edit")
        if re.fullmatch(r"/teams/\d+/renew", path):
            return permission_spec("page", "teams_renew")
        if path == "/members/export.xlsx":
            return permission_spec("download", "data_export")
        if re.fullmatch(r"/members/\d+/customer-invoices/export", path):
            return permission_spec("download", "data_export")
        if path.startswith("/invoice-files/"):
            return permission_spec("download", "data_export")
        if path == "/teams/export.xlsx":
            return permission_spec("download", "data_export")
        if path == "/withdrawals":
            return permission_spec("page", "finance_view")
        if path == "/withdrawals/add":
            return permission_spec("page", "withdrawals_add")
        if path == "/withdrawals/deposit/new":
            return permission_spec("page", "deposits_add")
        if re.fullmatch(r"/withdrawals/\d+/edit", path):
            return permission_spec("page", "withdrawals_edit")
        if re.fullmatch(r"/withdrawals/deposits/\d+/edit", path):
            return permission_spec("page", "deposits_edit")
        if path == "/withdrawals/export.xlsx":
            return permission_spec("download", "finance_export")
        if path == "/notifications":
            return permission_spec("page", "notifications_view")
        if path == "/notifications/export.xlsx":
            return permission_spec("download", "data_export")
        if path == "/statistics":
            return permission_spec("page", "statistics_view")
        if path == "/settings":
            return permission_spec("page", "settings_view")
        if path == "/users":
            return permission_spec("page", "users_view")
        if path == "/activity":
            return permission_spec("page", "activity_view")
        if path == "/activity/export.xlsx":
            return permission_spec("download", "data_export")
        if path == "/trash":
            return permission_spec("page", "trash_view")
        return None

    if path == "/members/add":
        return permission_spec("action", "members_add")
    if path in {"/data-import/upload", "/data-import/preview", "/data-import/confirm"}:
        return permission_spec("action", "data_import")
    if re.fullmatch(r"/members/\d+/edit", path):
        return permission_spec("action", "members_edit")
    if re.fullmatch(r"/members/\d+/renew", path):
        return permission_spec("action", "members_renew")
    if re.fullmatch(r"/members/\d+/resend-invoice", path):
        return permission_spec("action", "invoice_resend")
    if re.fullmatch(r"/members/\d+/send-expiry-reminder", path):
        return permission_spec("action", "expiry_notice_resend")
    if re.fullmatch(r"/members/\d+/send-email", path):
        return permission_spec("action", "member_message_send")
    if path == "/customers/send-bulk-email":
        return permission_spec("action", "member_message_send")
    if re.fullmatch(r"/members/\d+/customer-invoices/[^/]+/delete", path):
        return permission_spec("action", "invoice_resend")
    if re.fullmatch(r"/members/\d+/cancel", path):
        return permission_spec("action", "members_delete")
    if re.fullmatch(r"/members/\d+/delete", path):
        return permission_spec("action", "members_delete")
    if re.fullmatch(r"/customers/\d+/edit", path):
        return permission_spec("action", "customers_edit")
    if re.fullmatch(r"/customers/\d+/delete", path):
        return permission_spec("action", "customers_delete")
    if path == "/suppliers/add":
        return permission_spec("action", "suppliers_add")
    if re.fullmatch(r"/suppliers/\d+/edit", path):
        return permission_spec("action", "suppliers_edit")
    if re.fullmatch(r"/suppliers/\d+/delete", path):
        return permission_spec("action", "suppliers_delete")

    if path == "/teams/add":
        return permission_spec("action", "teams_add")
    if re.fullmatch(r"/teams/\d+/edit", path):
        return permission_spec("action", "teams_edit")
    if re.fullmatch(r"/teams/\d+/renew", path):
        return permission_spec("action", "teams_renew")
    if re.fullmatch(r"/teams/\d+/delete", path):
        return permission_spec("action", "teams_delete")

    if path == "/withdrawals/add":
        return permission_spec("action", "withdrawals_add")
    if path == "/withdrawals/deposit":
        return permission_spec("action", "deposits_add")
    if re.fullmatch(r"/withdrawals/\d+/edit", path):
        return permission_spec("action", "withdrawals_edit")
    if re.fullmatch(r"/withdrawals/\d+/delete", path):
        return permission_spec("action", "withdrawals_delete")
    if re.fullmatch(r"/withdrawals/deposits/\d+/edit", path):
        return permission_spec("action", "deposits_edit")
    if re.fullmatch(r"/withdrawals/deposits/\d+/delete", path):
        return permission_spec("action", "deposits_delete")

    if path == "/notifications/mark-all-read" or path == "/notifications/cleanup":
        return permission_spec("action", "notifications_view")

    if path == "/settings/update":
        return None
    if path == "/settings/telegram-id/remove":
        return permission_spec("action", "telegram_settings_edit")
    if path.startswith("/settings/services/"):
        return permission_spec("action", "services_edit")
    if path.startswith("/settings/payment-methods/"):
        return permission_spec("action", "payment_methods_edit")
    if path.startswith("/settings/contact-methods/"):
        return permission_spec("action", "services_edit")

    if path == "/users/add":
        return permission_spec("action", "users_add")
    if re.fullmatch(r"/users/\d+/role", path) or re.fullmatch(r"/users/\d+/toggle", path) or re.fullmatch(r"/users/\d+/permissions", path) or re.fullmatch(r"/users/\d+/web-access", path):
        return permission_spec("action", "users_edit")
    if re.fullmatch(r"/users/\d+/delete", path):
        return permission_spec("action", "users_delete")

    if re.fullmatch(r"/trash/\d+/restore", path):
        return permission_spec("action", "trash_restore")
    if re.fullmatch(r"/trash/\d+/delete", path):
        return permission_spec("action", "trash_delete_permanent")

    return None


def month_range(day: date) -> tuple[date, date]:
    start = day.replace(day=1)
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return start, end


def growth_ratio(current: float, previous: float) -> Optional[float]:
    if previous == 0:
        return None if current == 0 else 100.0
    return ((current - previous) / previous) * 100.0


def page_links(current_page: int, total_pages: int, window: int = 2) -> List[int]:
    if total_pages <= 1:
        return [1]
    start = max(1, current_page - window)
    end = min(total_pages, current_page + window)
    return list(range(start, end + 1))


def compute_member_status(joined_at: Optional[str], duration_days: Optional[int]) -> Dict[str, Any]:
    joined_date = parse_iso_date(joined_at)
    days = int(duration_days or 30)
    if not joined_date:
        return {"label": "غير معروف", "class_name": "unknown", "ends_at": "-", "days_left": None}
    ends_at = joined_date + timedelta(days=days)
    days_left = (ends_at - now_local().date()).days
    if days_left < 0:
        label = "منتهي"
        class_name = "expired"
    elif days_left <= 3:
        label = "قريب الانتهاء"
        class_name = "warning"
    else:
        label = "نشط"
        class_name = "active"
    return {
        "label": label,
        "class_name": class_name,
        "ends_at": ends_at.isoformat(),
        "days_left": days_left,
        "logout_path": "/logout",
        "top_search_path": "/search",
        "topbar_kicker": APP_TITLE,
    }


def get_team_meta(team_id: int) -> tuple[str, str]:
    if not team_id:
        return "بدون فريق", ""
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT name, service_type FROM teams WHERE id=?", (team_id,))
    row = cur.fetchone()
    con.close()
    if not row:
        return "بدون فريق", ""
    return row[0] or "بدون فريق", row[1] or ""


def member_status_badge_class(days_left: Optional[int]) -> str:
    if days_left is None:
        return "unknown"
    if days_left < 0:
        return "expired"
    if days_left <= get_alert_lead_days():
        return "warning"
    return "active"


def perform_member_renewal(
    member_id: int,
    selected_days: int,
    renewal_amount: float,
    operator_id: int,
    operator_name: str,
    renewal_start_at: Optional[date] = None,
    payment_method: Optional[str] = None,
) -> Dict[str, Any]:
    member = get_member(member_id)
    if not member:
        raise ValueError("member_not_found")
    team_name, service_key = get_team_meta(member[1])
    if not service_key:
        service_key = (member[14] or "").strip()
    service_label = get_service_label(service_key) if service_key else "-"
    result = renew_member_subscription_service(
        member_id=member_id,
        selected_days=selected_days,
        renewal_amount=renewal_amount,
        operator_id=operator_id,
        operator_name=operator_name,
        team_name=team_name,
        service_label=service_label,
        renewal_start_at=renewal_start_at,
        payment_method=payment_method,
    )
    log_activity(
        operator_id,
        operator_name,
        "member_updated",
        "member",
        str(member_id),
        f"renewed={selected_days}, remaining_days={result['remaining_days']}, renewal_start_at={(renewal_start_at.isoformat() if renewal_start_at else 'auto')}, new_ends_at={result['new_ends_at'].isoformat()}, renewal_amount={max(float(renewal_amount or 0), 0.0)}",
    )
    return {**result, "service_label": service_label}


def service_options_map(active_only: bool = False) -> Dict[str, str]:
    return {row[0]: row[1] for row in list_services(active_only=active_only)}


def month_start(day: date) -> date:
    return day.replace(day=1)


def previous_month_start(day: date) -> date:
    first = month_start(day)
    return (first - timedelta(days=1)).replace(day=1)



def main_menu_items() -> List[Dict[str, Any]]:
    return [
        {"title": "الرئيسية", "path": "/", "icon": "home"},
        {"title": "المبيعات", "path": "/members", "icon": "members"},
        {"title": "العملاء", "path": "/customers", "icon": "customers"},
        {"title": "الموردين", "path": "/suppliers", "icon": "suppliers"},
        {"title": "الفرق", "path": "/teams", "icon": "teams"},
        {"title": "السحوبات والتوريد", "path": "/withdrawals", "icon": "finance"},
        {"title": "الإحصائيات", "path": "/statistics", "icon": "statistics"},
        {"title": "الإعدادات", "path": "/settings", "icon": "settings"},
        {"title": "المستخدمون", "path": "/users", "icon": "users"},
        {"title": "سلة المحذوفات", "path": "/trash", "icon": "trash"},
        {"title": "سجل النشاط", "path": "/activity", "icon": "activity"},
        {"title": "دليل الاستخدام", "path": "/use-cases-guide", "icon": "guide"},
    ]




def platform_menu_items() -> List[Dict[str, Any]]:
    return [
        {"title": "لوحة المنصة", "path": "/platform-admin", "icon": "dashboard"},
        {"title": "المتاجر", "path": "/platform-admin/stores", "icon": "stores"},
        {"title": "إضافة متجر", "path": "/platform-admin/stores/new", "icon": "create"},
        {"title": "الإدارة المالية", "path": "/platform-admin/finance", "icon": "finance"},
        {"title": "سجل المنصة", "path": "/platform-admin/audit", "icon": "audit"},
        {"title": "إعدادات المنصة", "path": "/platform-admin/settings", "icon": "settings"},
        {"title": "أمان المنصة", "path": "/platform-admin/account/password", "icon": "security"},
    ]




def quick_action_cards() -> List[Dict[str, str]]:
    return [
        {
            "title": "إضافة بيع",
            "subtitle": "إضافة اشتراك أو عملية بيع جديدة مع الفريق والمدة والدفع",
            "path": "/members/add",
        },
        {
            "title": "إضافة فريق",
            "subtitle": "إنشاء فريق جديد مع الخدمة والتواريخ",
            "path": "/teams/add",
        },
        {
            "title": "إضافة سحب",
            "subtitle": "تسجيل حركة سحب جديدة من الرصيد",
            "path": "/withdrawals/add",
        },
        {
            "title": "توريد فلوس",
            "subtitle": "إضافة توريد مالي مباشر للنظام",
            "path": "/withdrawals/deposit/new",
        },
        {
            "title": "بحث برقم الفاتورة",
            "subtitle": "الوصول السريع إلى البيع والعميل والفاتورة",
            "path": "/search?mode=invoice",
        },
        {
            "title": "الإحصائيات",
            "subtitle": "الأداء المالي والخدمات والعملاء",
            "path": "/statistics",
        },
    ]


def build_use_cases_guide(request: Request) -> List[Dict[str, Any]]:
    sections: List[Dict[str, Any]] = [
        {
            "title": "المبيعات والعملاء",
            "description": "خطوات تشغيل البيع اليومي، متابعة العملاء، التجديد، والاستيراد والتصدير.",
            "cases": [
                {
                    "title": "إضافة بيع",
                    "when": "عندما يدخل عميل جديد أو تريد تسجيل اشتراك جديد.",
                    "steps": [
                        "اضغط ابدأ الآن.",
                        "اختر الخدمة المناسبة.",
                        "اكتب اسم العميل وبيانات التواصل.",
                        "حدد تاريخ البداية والمدة.",
                        "اختر طريقة الدفع وسجل المبلغ.",
                        "اربط البيع بفريق أو اتركه بدون فريق حسب الحالة.",
                        "اضغط حفظ.",
                    ],
                    "after": "يظهر البيع في صفحة المبيعات، ويتم إنشاء فاتورة وسجل مالي إذا كان البيع مدفوعًا.",
                    "path": "/members/add",
                    "permissions": ["members_add"],
                },
                {
                    "title": "تجديد اشتراك",
                    "when": "عندما يطلب عميل تمديد نفس الاشتراك أو خدمة جديدة بعد الانتهاء.",
                    "steps": [
                        "افتح صفحة المبيعات.",
                        "ابحث عن العميل أو البيع.",
                        "افتح تفاصيل البيع.",
                        "اضغط تجديد.",
                        "حدد مدة التجديد والمبلغ وطريقة الدفع.",
                        "اضغط حفظ التجديد.",
                    ],
                    "after": "يتم تحديث تاريخ الانتهاء، وتظهر عملية التجديد في السجل والفواتير.",
                    "path": "/members",
                    "permissions": ["members_renew"],
                },
                {
                    "title": "إضافة عميل بدون فريق",
                    "when": "عندما يكون الاشتراك فرديًا ولا يحتاج إلى فريق جاهز.",
                    "steps": [
                        "افتح إضافة بيع.",
                        "اترك حقل الفريق فارغًا إذا لم يكن مطلوبًا.",
                        "أدخل بيانات العميل والخدمة.",
                        "أدخل السعر وتكلفة الشراء إن وجدت.",
                        "اختر طريقة الدفع والتواصل.",
                        "اضغط حفظ.",
                    ],
                    "after": "يتم إنشاء عميل وبيع مستقل بدون ربطه بفريق.",
                    "path": "/members/add",
                    "permissions": ["members_add"],
                },
                {
                    "title": "استخدام فريق في البيع",
                    "when": "عندما تبيع اشتراكًا ضمن فريق موجود وتريد ربط العميل به.",
                    "steps": [
                        "افتح إضافة بيع.",
                        "اختر الفريق المناسب من حقل الفريق.",
                        "تأكد من الخدمة والتواريخ.",
                        "أدخل بيانات العميل.",
                        "سجل المبلغ وطريقة الدفع.",
                        "اضغط حفظ.",
                    ],
                    "after": "يرتبط البيع بالفريق، وتظهر بيانات العميل ضمن تفاصيل الفريق.",
                    "path": "/members/add",
                    "permissions": ["members_add"],
                },
                {
                    "title": "التعامل مع عميل قديم",
                    "when": "عندما يعود عميل سابق وتريد إضافة اشتراك جديد له أو مراجعة فواتيره.",
                    "steps": [
                        "افتح صفحة العملاء.",
                        "ابحث باسم العميل أو رقم الفاتورة.",
                        "افتح تفاصيل العميل.",
                        "راجع الاشتراكات والفواتير القديمة.",
                        "استخدم إضافة بيع أو تجديد حسب الحالة.",
                    ],
                    "after": "تبقى بيانات العميل مجمعة في ملف واحد مع كل الاشتراكات المرتبطة به.",
                    "path": "/customers",
                    "permissions": ["customers_view"],
                },
                {
                    "title": "مراسلة عميل",
                    "when": "عندما تريد إرسال رسالة مباشرة أو رسالة جماعية للعملاء من داخل اللوحة.",
                    "steps": [
                        "افتح صفحة العملاء.",
                        "لرسالة جماعية اضغط رسالة جماعية.",
                        "لرسالة فردية افتح تفاصيل العميل.",
                        "اكتب الموضوع ونص الرسالة.",
                        "راجع المعاينة عند ظهورها.",
                        "اضغط إرسال.",
                    ],
                    "after": "يتم إرسال الرسالة حسب إعدادات البريد، وتظهر نتيجة الإرسال في الصفحة.",
                    "path": "/customers",
                    "permissions": ["member_message_send"],
                },
                {
                    "title": "استيراد بيانات",
                    "when": "عندما تنتقل من ملف Excel أو CSV وتريد إدخال بيانات قديمة دفعة واحدة.",
                    "steps": [
                        "افتح صفحة الاستيراد.",
                        "اضغط اختيار ملف وارفع ملف Excel أو CSV.",
                        "اضغط قراءة الملف.",
                        "راجع الأعمدة التي تعرف عليها النظام.",
                        "اربط كل عمود من ملفك بالحقل الصحيح في النظام.",
                        "راجع المعاينة قبل الحفظ.",
                        "صحح الصفوف التي يظهر بجانبها خطأ.",
                        "اختر الخيارات المناسبة مثل إنشاء فواتير إذا كانت متاحة.",
                        "اضغط تأكيد الاستيراد بعد انتهاء المراجعة.",
                    ],
                    "after": "تتم إضافة السجلات المقبولة فقط، وتبقى الأخطاء واضحة حتى لا تدخل بيانات غير صحيحة.",
                    "path": "/data-import",
                    "permissions": ["data_import"],
                },
                {
                    "title": "تصدير بيانات",
                    "when": "عندما تحتاج نسخة Excel للمبيعات أو الفرق أو تقارير أخرى.",
                    "steps": [
                        "افتح الصفحة التي تريد تصديرها.",
                        "استخدم البحث أو الفلاتر إذا أردت نطاقًا محددًا.",
                        "اضغط تصدير إكسل أو زر التصدير المتاح.",
                        "افتح الملف بعد التحميل وتأكد من البيانات.",
                    ],
                    "after": "تحصل على ملف يحتوي البيانات حسب الصفحة والفلاتر المستخدمة.",
                    "path": "/members",
                    "permissions": ["data_export"],
                },
            ],
        },
        {
            "title": "الفواتير",
            "description": "شرح إنشاء الفواتير وعرضها وإعادة إرسالها للعميل.",
            "cases": [
                {
                    "title": "طريقة عمل الفواتير في النظام",
                    "when": "عندما تريد فهم متى تظهر الفاتورة وما الذي تحتويه.",
                    "steps": [
                        "أضف بيعًا جديدًا أو جدد اشتراكًا.",
                        "تأكد من اسم العميل والخدمة والمبلغ.",
                        "احفظ العملية.",
                        "افتح تفاصيل العميل أو البيع.",
                        "راجع قسم الفواتير.",
                    ],
                    "after": "تنشأ الفاتورة تلقائيًا وتبقى مرتبطة بالعميل والبيع أو التجديد.",
                    "path": "/search?mode=invoice",
                    "permissions": ["members_view"],
                },
                {
                    "title": "عرض الفواتير",
                    "when": "عندما يطلب العميل رقم فاتورة أو تفاصيل دفع قديمة.",
                    "steps": [
                        "افتح البحث أو صفحة العملاء.",
                        "ابحث باسم العميل أو رقم الفاتورة.",
                        "افتح تفاصيل العميل.",
                        "انتقل إلى قسم الفواتير.",
                        "اضغط عرض التفاصيل عند الحاجة.",
                    ],
                    "after": "تظهر بيانات الفاتورة مثل الخدمة، المبلغ، طريقة الدفع، وتاريخ الإصدار.",
                    "path": "/search?mode=invoice",
                    "alternate_paths": ["/customers", "/members"],
                    "any_permissions": ["members_view", "customers_view"],
                },
                {
                    "title": "إعادة إرسال فاتورة",
                    "when": "عندما يحتاج العميل نسخة جديدة من فاتورة موجودة.",
                    "steps": [
                        "افتح تفاصيل العميل أو البيع.",
                        "انتقل إلى قسم الفواتير.",
                        "اختر الفاتورة المطلوبة.",
                        "اضغط إعادة إرسال إذا كان الزر متاحًا.",
                        "راجع رسالة النجاح أو الخطأ.",
                    ],
                    "after": "يحاول النظام إرسال الفاتورة عبر البريد حسب إعدادات المتجر.",
                    "path": "/members",
                    "permissions": ["invoice_resend"],
                },
            ],
        },
        {
            "title": "المالية",
            "description": "تسجيل السحوبات والتوريد ومراجعة أثرها على الرصيد.",
            "cases": [
                {
                    "title": "تسجيل سحب",
                    "when": "عندما تخرج مبلغًا من رصيد المتجر لأي سبب.",
                    "steps": [
                        "افتح صفحة السحوبات والتوريد.",
                        "اضغط إضافة سحب.",
                        "أدخل المبلغ.",
                        "اكتب السبب أو الملاحظة.",
                        "حدد التاريخ إذا كان مختلفًا.",
                        "اضغط حفظ.",
                    ],
                    "after": "ينقص الرصيد بحسب قيمة السحب ويظهر السجل في المالية.",
                    "path": "/withdrawals/add",
                    "permissions": ["withdrawals_add"],
                },
                {
                    "title": "تسجيل توريد",
                    "when": "عندما تدخل مبلغًا يدويًا إلى رصيد المتجر خارج بيع أو تجديد.",
                    "steps": [
                        "افتح صفحة السحوبات والتوريد.",
                        "اضغط توريد فلوس.",
                        "أدخل المبلغ.",
                        "اختر طريقة الدفع إن وجدت.",
                        "اكتب ملاحظة واضحة.",
                        "اضغط حفظ.",
                    ],
                    "after": "يزيد الرصيد كعملية توريد مستقلة ولا يتم خلطها مع مبيعات العملاء.",
                    "path": "/withdrawals/deposit/new",
                    "permissions": ["deposits_add"],
                },
                {
                    "title": "تعديل سحب أو توريد",
                    "when": "عندما تكتشف خطأ في مبلغ أو ملاحظة أو تاريخ عملية مالية.",
                    "steps": [
                        "افتح صفحة السحوبات والتوريد.",
                        "ابحث عن العملية.",
                        "اضغط تعديل.",
                        "صحح البيانات المطلوبة.",
                        "اضغط حفظ.",
                    ],
                    "after": "تتغير العملية في السجل، وينعكس أثرها على الحسابات المالية المعروضة.",
                    "path": "/withdrawals",
                    "any_permissions": ["withdrawals_edit", "deposits_edit"],
                },
                {
                    "title": "تصدير المالية",
                    "when": "عندما تحتاج تقريرًا خارجيًا للسحوبات والتوريد.",
                    "steps": [
                        "افتح صفحة السحوبات والتوريد.",
                        "اختر الفلاتر المطلوبة.",
                        "اضغط تصدير حسب المصدر.",
                        "افتح ملف Excel وراجعه.",
                    ],
                    "after": "تحصل على ملف مالي حسب الفلاتر الحالية.",
                    "path": "/withdrawals",
                    "permissions": ["finance_export"],
                },
            ],
        },
        {
            "title": "الموردين والفرق",
            "description": "تنظيم الموردين والفرق وربطهم بالمبيعات عند الحاجة.",
            "cases": [
                {
                    "title": "إضافة مورد",
                    "when": "عندما تريد حفظ مصدر شراء الخدمة أو بيانات الشخص الذي تتعامل معه.",
                    "steps": [
                        "افتح صفحة الموردين.",
                        "اضغط إضافة مورد.",
                        "اكتب اسم المورد وبيانات التواصل.",
                        "أضف ملاحظة مختصرة إذا لزم.",
                        "اضغط حفظ.",
                    ],
                    "after": "يظهر المورد في القائمة ويمكن ربطه بالمبيعات أو الفرق حسب الاستخدام.",
                    "path": "/suppliers/add",
                    "permissions": ["suppliers_add"],
                },
                {
                    "title": "إضافة فريق",
                    "when": "عندما تشتري فريقًا أو مجموعة اشتراكات وتريد إدارتها معًا.",
                    "steps": [
                        "افتح صفحة الفرق.",
                        "اضغط إضافة فريق.",
                        "أدخل اسم الفريق والخدمة.",
                        "حدد تاريخ البداية والانتهاء.",
                        "أدخل التكلفة والمورد إن وجد.",
                        "اضغط حفظ.",
                    ],
                    "after": "يظهر الفريق في صفحة الفرق ويمكن ربط المبيعات الجديدة به.",
                    "path": "/teams/add",
                    "permissions": ["teams_add"],
                },
                {
                    "title": "استخدام فريق جاهز",
                    "when": "عندما يكون الفريق موجودًا مسبقًا وتريد إضافة عميل إليه.",
                    "steps": [
                        "افتح صفحة الفرق وتأكد أن الفريق موجود ونشط.",
                        "افتح إضافة بيع.",
                        "اختر الفريق من القائمة.",
                        "أدخل بيانات العميل والمبلغ.",
                        "اضغط حفظ.",
                    ],
                    "after": "يظهر العميل ضمن مبيعات الفريق، وتبقى تفاصيل الفريق متاحة للمراجعة.",
                    "path": "/teams",
                    "any_permissions": ["teams_view", "members_add"],
                },
            ],
        },
        {
            "title": "الإعدادات",
            "description": "ضبط بيانات المتجر والبريد والبوت والقوائم المستخدمة في البيع.",
            "cases": [
                {
                    "title": "ضبط إعدادات البريد",
                    "when": "عندما تريد إرسال فواتير أو رسائل للعملاء من النظام.",
                    "field_notes": [
                        "تفعيل الإرسال البريدي: شغّله حتى يسمح النظام بإرسال الفواتير والتنبيهات والرسائل.",
                        "إيميل استقبال التنبيهات: البريد الذي تصله تنبيهات المتجر المهمة.",
                        "إيميل المرسل: البريد الذي يظهر للعميل كمرسل للفاتورة أو الرسالة.",
                        "خادم SMTP: إذا كان البريد Gmail فاستخدم smtp.gmail.com، وإذا كان بريدًا تجاريًا فاستخدم غالبًا mail.yourdomain.com مع استبدال yourdomain.com بدومين متجرك.",
                        "منفذ SMTP: استخدم غالبًا 587 عند تفعيل TLS، وقد تحتاج 465 إذا كان مزود البريد يطلب SSL.",
                        "اسم مستخدم SMTP: غالبًا يكون نفس الإيميل كاملًا مثل name@yourdomain.com.",
                        "كلمة مرور SMTP: إذا كان البريد Gmail فلا تستخدم كلمة مرور الحساب العادية؛ فعّل التحقق بخطوتين من حساب Google ثم ادخل إلى Security > App Passwords وانسخ كلمة المرور المولدة.",
                    ],
                    "steps": [
                        "افتح الإعدادات.",
                        "ادخل إلى تبويب البريد أو التنبيهات.",
                        "فعّل الإرسال البريدي.",
                        "أدخل إيميل المرسل وإيميل استقبال التنبيهات.",
                        "أدخل خادم SMTP والمنفذ واسم المستخدم.",
                        "أدخل كلمة مرور SMTP أو App Password إذا كان البريد Gmail.",
                        "احفظ الإعدادات.",
                        "جرّب الإرسال من رسالة عميل أو فاتورة.",
                    ],
                    "after": "يستخدم النظام هذه الإعدادات عند إرسال الفواتير والتنبيهات والرسائل.",
                    "path": "/settings?tab=notifications",
                    "permissions": ["mail_settings_edit"],
                },
                {
                    "title": "ضبط إعدادات البوت",
                    "when": "عندما تريد تشغيل بوت تيليجرام للمتجر أو تحديد من يستطيع استخدامه.",
                    "field_notes": [
                        "توكن البوت: كود تحصل عليه من BotFather عند إنشاء البوت في تيليجرام، ويتم لصقه كما هو.",
                        "Telegram ID المصرح له: رقم حساب تيليجرام للمستخدم المسموح له باستخدام البوت.",
                        "اسم مستخدم البوت: يظهر بعد حفظ التوكن إذا كان التوكن صحيحًا.",
                        "حالة الخدمة: توضح هل خدمة البوت تعمل أم تحتاج مراجعة.",
                        "التوكن المحفوظ: يظهر مخفيًا جزئيًا حتى تعرف أن هناك توكن محفوظ بدون كشفه كاملًا.",
                    ],
                    "steps": [
                        "افتح الإعدادات.",
                        "ادخل إلى تبويب بوت تيليجرام.",
                        "ألصق توكن البوت القادم من BotFather.",
                        "أدخل Telegram ID للمستخدم المسموح له.",
                        "اضغط حفظ.",
                        "راجع حالة البوت أعلى الصفحة.",
                    ],
                    "after": "يحفظ النظام التوكن والمستخدمين المصرح لهم، وتظهر حالة البوت لتعرف هل هو جاهز أم يحتاج مراجعة.",
                    "path": "/settings?tab=telegram",
                    "permissions": ["telegram_settings_edit"],
                },
                {
                    "title": "تعديل رسائل التنبيهات والفاتورة",
                    "when": "عندما تريد تغيير نص الرسائل التي تصل للعميل أو شكل نص الفاتورة.",
                    "steps": [
                        "افتح الإعدادات.",
                        "ادخل إلى تبويب الرسائل والقوالب.",
                        "عدّل نص تنبيه الانتهاء أو نص الفاتورة.",
                        "راجع النص قبل الحفظ.",
                        "اضغط حفظ.",
                    ],
                    "after": "تستخدم الرسائل والفواتير الجديدة النص الذي حفظته في الإعدادات.",
                    "path": "/settings?tab=templates",
                    "permissions": ["mail_settings_edit"],
                },
                {
                    "title": "إضافة خدمة / طريقة دفع / طريقة تواصل",
                    "when": "عندما تحتاج خيارًا جديدًا يظهر في نماذج البيع أو الفرق.",
                    "steps": [
                        "افتح الإعدادات.",
                        "ادخل إلى تبويب الخدمات.",
                        "افتح القسم المطلوب: الخدمات أو طرق الدفع أو طرق التواصل.",
                        "اكتب الاسم الجديد.",
                        "اضغط إضافة أو حفظ.",
                    ],
                    "after": "يظهر الخيار الجديد في النماذج المناسبة عند إضافة أو تعديل السجلات.",
                    "path": "/settings?tab=services",
                    "any_permissions": ["services_edit", "payment_methods_edit"],
                },
                {
                    "title": "ضبط هوية المتجر وبيانات التواصل",
                    "when": "عندما تريد تحديث اسم المتجر أو بيانات تظهر في الفاتورة.",
                    "steps": [
                        "افتح الإعدادات.",
                        "ادخل إلى الإعدادات العامة.",
                        "عدّل اسم المتجر وبيانات التواصل.",
                        "ارفع شعار المتجر إذا احتجت.",
                        "اضغط حفظ.",
                    ],
                    "after": "تظهر بيانات المتجر الجديدة في اللوحة والفواتير حسب الإعدادات المحفوظة.",
                    "path": "/settings?tab=general",
                    "permissions": ["settings_edit"],
                },
            ],
        },
        {
            "title": "المستخدمون والصلاحيات",
            "description": "إدارة من يستطيع الدخول وما الذي يمكنه تنفيذه داخل المتجر.",
            "cases": [
                {
                    "title": "تعديل صلاحيات مستخدم",
                    "when": "عندما تريد السماح لموظف بصفحات أو إجراءات محددة فقط.",
                    "steps": [
                        "افتح صفحة المستخدمون.",
                        "اختر المستخدم من القائمة.",
                        "افتح قسم الصلاحيات.",
                        "حدد الصلاحيات المطلوبة فقط.",
                        "اضغط حفظ.",
                    ],
                    "after": "تظهر أو تختفي الأزرار والصفحات للمستخدم حسب الصلاحيات الجديدة.",
                    "path": "/users",
                    "permissions": ["users_edit"],
                },
                {
                    "title": "إضافة مستخدم",
                    "when": "عندما ينضم موظف جديد وتريد منحه دخولًا للمتجر.",
                    "steps": [
                        "افتح صفحة المستخدمون.",
                        "اضغط إضافة مستخدم.",
                        "أدخل اسم المستخدم والبيانات المطلوبة.",
                        "حدد الدور أو الصلاحيات المناسبة.",
                        "اضغط حفظ.",
                    ],
                    "after": "يستطيع المستخدم الدخول حسب الصلاحيات التي منحتها له.",
                    "path": "/users",
                    "permissions": ["users_add"],
                },
            ],
        },
        {
            "title": "الحذف وسلة المحذوفات",
            "description": "ما الذي يحدث عند حذف العناصر وكيف تستعيدها عند الحاجة.",
            "cases": [
                {
                    "title": "حذف عميل وماذا يحدث بعده",
                    "when": "عندما تريد إزالة ملف عميل لم يعد مطلوبًا.",
                    "steps": [
                        "افتح صفحة العملاء.",
                        "ابحث عن العميل.",
                        "افتح تفاصيله أو قائمة إجراءاته.",
                        "اضغط حذف.",
                        "راجع رسالة التأكيد.",
                        "أكد الحذف.",
                    ],
                    "after": "ينتقل العميل إلى سلة المحذوفات إذا كان الحذف قابلًا للاستعادة، ولا يظهر ضمن القائمة النشطة.",
                    "path": "/customers",
                    "permissions": ["customers_delete"],
                },
                {
                    "title": "حذف بيع وماذا يحدث بعده",
                    "when": "عندما يكون سجل البيع خاطئًا أو لا يجب أن يبقى ضمن المبيعات.",
                    "steps": [
                        "افتح صفحة المبيعات.",
                        "ابحث عن البيع.",
                        "افتح تفاصيله.",
                        "اضغط حذف.",
                        "راجع التأثير قبل التأكيد.",
                        "أكد الحذف.",
                    ],
                    "after": "ينتقل سجل البيع إلى سلة المحذوفات إذا كان قابلًا للاستعادة، وتتم إزالة ظهوره من المبيعات النشطة.",
                    "path": "/members",
                    "permissions": ["members_delete"],
                },
                {
                    "title": "حذف فريق وماذا يحدث بعده",
                    "when": "عندما يكون الفريق غير مستخدم أو تم إدخاله بالخطأ.",
                    "steps": [
                        "افتح صفحة الفرق.",
                        "اختر الفريق.",
                        "راجع المبيعات المرتبطة به.",
                        "اضغط حذف إذا كان متاحًا.",
                        "أكد العملية.",
                    ],
                    "after": "ينتقل الفريق إلى سلة المحذوفات أو يتم منعه من الحذف إذا كان مرتبطًا ببيانات لا تسمح بذلك.",
                    "path": "/teams",
                    "permissions": ["teams_delete"],
                },
                {
                    "title": "حذف مورد وماذا يحدث بعده",
                    "when": "عندما لا تحتاج موردًا أو تم إدخاله بالخطأ.",
                    "steps": [
                        "افتح صفحة الموردين.",
                        "اختر المورد.",
                        "راجع ارتباطه بالمبيعات أو الفرق.",
                        "اضغط حذف إذا كان متاحًا.",
                        "أكد العملية.",
                    ],
                    "after": "ينتقل المورد إلى سلة المحذوفات أو يتم منع الحذف إذا كان مرتبطًا بسجلات مهمة.",
                    "path": "/suppliers",
                    "permissions": ["suppliers_delete"],
                },
                {
                    "title": "استعادة عنصر من سلة المحذوفات",
                    "when": "عندما تحذف عنصرًا بالخطأ وتريد إعادته للعمل.",
                    "steps": [
                        "افتح سلة المحذوفات.",
                        "ابحث عن العنصر.",
                        "راجع نوع العنصر وتاريخ الحذف.",
                        "اضغط استعادة.",
                        "أكد العملية.",
                    ],
                    "after": "يعود العنصر إلى مكانه المناسب إذا كانت الاستعادة متاحة.",
                    "path": "/trash",
                    "permissions": ["trash_restore"],
                },
            ],
        },
    ]

    enriched_sections: List[Dict[str, Any]] = []
    for section in sections:
        enriched_cases: List[Dict[str, Any]] = []
        for use_case in section["cases"]:
            path = str(use_case.get("path") or "")
            alternate_paths = [str(item or "") for item in use_case.get("alternate_paths") or [] if str(item or "").strip()]
            action_paths = [item for item in [path, *alternate_paths] if item]
            selected_path = path
            permissions = tuple(use_case.get("permissions") or ())
            any_permissions = tuple(use_case.get("any_permissions") or ())
            allowed = True
            if action_paths:
                allowed = False
                for candidate_path in action_paths:
                    if path_is_accessible(request, candidate_path):
                        selected_path = candidate_path
                        allowed = True
                        break
            if permissions:
                allowed = allowed and all(has_permission(request, permission_key) for permission_key in permissions)
            if any_permissions:
                allowed = allowed and has_any_permission(request, any_permissions)
            enriched_cases.append({**use_case, "path": selected_path, "allowed": allowed})
        enriched_sections.append({**section, "cases": enriched_cases, "count": len(enriched_cases)})
    return enriched_sections


def base_context(request: Request, title: str, **extra: Any) -> Dict[str, Any]:
    can_view_notifications = bool(current_user_id(request)) and has_permission(request, "notifications_view")
    notifications_count = unread_notifications_count(request) if can_view_notifications else 0
    role = request.session.get("web_user_role") or "user"
    current_path = request.url.path
    store_logo_url = get_store_logo_url()
    nav_items = [
        item
        for item in main_menu_items()
        if path_is_accessible(request, item["path"])
    ]
    nav_items = [
        {
            **item,
            "is_active": current_path == item["path"] or (item["path"] != "/" and current_path.startswith(item["path"] + "/")),
        }
        for item in nav_items
    ]
    context = {
        "request": request,
        "page_title": title,
        "store_name": get_store_name(),
        "store_logo_url": store_logo_url,
        "currency": get_currency(),
        "current_store_key": getattr(request.state, "current_store_key", DEFAULT_STORE_KEY),
        "current_host": getattr(request.state, "current_host", ""),
        "current_user": current_user(request),
        "current_user_role": role,
        "current_user_permissions": sorted(current_user_permissions(request)),
        "csrf_token": ensure_csrf_token(request),
        "current_path": current_path,
        "nav_items": nav_items,
        "flash_message": pop_flash(request),
        "notifications_count": notifications_count,
        "can_view_notifications": can_view_notifications,
        "notifications_path": "/notifications" if can_view_notifications else "",
        "today_iso": now_local().date().isoformat(),
        "top_search_placeholder": "بحث سريع بالاسم أو رقم الفاتورة أو الفريق",
        "top_search_path": "/search" if can_access_search(request) else "",
        "has_permission": lambda permission_key: has_permission(request, permission_key),
        "has_any_permission": lambda *permission_keys: has_any_permission(request, [key for key in permission_keys if key]),
        "path_is_accessible": lambda path, method="GET": path_is_accessible(request, path, method),
        "is_read_only_settings_tab": lambda tab: is_read_only_settings_tab(request, tab),
        "permission_groups": PERMISSION_GROUPS,
        "permission_labels": PERMISSION_LABELS,
        "ui_asset_version": get_ui_asset_version(),
    }
    context.update(extra)
    return context


def to_float(raw_value: str, default: float = 0.0) -> float:
    try:
        return float((raw_value or "").strip())
    except Exception:
        return default


def to_int(raw_value: str, default: int = 0) -> int:
    try:
        return int(float((raw_value or "").strip()))
    except Exception:
        return default


def resolve_member_team_id(team_value: Any, service_hint: str = "", fallback_service_key: str = "") -> int:
    raw_team = str(team_value or "").strip()
    if raw_team and raw_team not in {"__other__", "0"}:
        return to_int(raw_team, 0)
    if raw_team in {"", "0", "__other__"}:
        return 0
    return 0


def fetch_team_options() -> List[Dict[str, Any]]:
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT t.id, t.name, COALESCE(s.label, '-'), COALESCE(t.service_type, ''), COUNT(m.id)
        FROM teams t
        LEFT JOIN services s ON s.key = t.service_type
        LEFT JOIN members m ON m.team_id = t.id
        GROUP BY t.id, t.name, s.label, t.service_type
        ORDER BY t.id DESC
        """
    )
    rows = cur.fetchall()
    con.close()
    return [
        {
            "id": row[0],
            "name": row[1],
            "service_label": row[2],
            "service_key": row[3] or "",
            "members_count": row[4],
        }
        for row in rows
    ]


def supplier_contact_method_label(contact_method: Any) -> str:
    clean_value = str(contact_method or "").strip()
    if not clean_value:
        return "-"
    return get_contact_method_label(clean_value)


def supplier_contact_summary(supplier: Dict[str, Any]) -> str:
    contact_label = supplier_contact_method_label(supplier.get("contact_method"))
    contact_value = str(supplier.get("phone_or_username") or "").strip()
    if contact_value and contact_label != "-":
        return f"{contact_label} - {contact_value}"
    if contact_value:
        return contact_value
    return contact_label


def fetch_supplier_options() -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for supplier in list_suppliers(include_deleted=False):
        items.append(
            {
                "id": int(supplier.get("id") or 0),
                "name": str(supplier.get("name") or "").strip(),
                "contact_method": str(supplier.get("contact_method") or "").strip(),
                "contact_method_label": supplier_contact_method_label(supplier.get("contact_method")),
                "phone_or_username": str(supplier.get("phone_or_username") or "").strip(),
                "contact_summary": supplier_contact_summary(supplier),
            }
        )
    return items


def resolve_supplier_selection(selected_supplier_id: Any, new_supplier_name: Any, *, require_value: bool = False) -> Optional[int]:
    new_name = str(new_supplier_name or "").strip()
    if new_name:
        return create_or_reuse_supplier(new_name)
    supplier_id = to_int(str(selected_supplier_id or "").strip(), 0)
    if supplier_id > 0:
        supplier = get_supplier_profile(supplier_id)
        if supplier:
            return int(supplier.get("id") or 0)
        raise ValueError("supplier_not_found")
    if require_value:
        raise ValueError("supplier_required")
    return None


def resolve_member_purchase_costs(
    team_id: Any,
    team_cost: Any,
    purchase_cost: Any,
    team_member_count: Any = None,
) -> Tuple[float, str]:
    if team_id:
        try:
            members_count = int(team_member_count or 0)
        except (TypeError, ValueError):
            members_count = 0
        members_count = max(members_count, 1)
        return round(float(team_cost or 0) / members_count, 2), "team"
    return float(purchase_cost or 0), "member"


def is_truthy_trial_flag(value: Any) -> bool:
    normalized = str(value or "").strip().lower()
    if normalized in {"", "0", "false", "no", "off"}:
        return False
    return bool(value)


MEMBER_UNPAID_STATUS_VALUES = {
    "1",
    "true",
    "yes",
    "y",
    "on",
    "نعم",
    "trial",
    "unpaid",
    "free",
    "غير مدفوع",
    "غير دافع",
    "تجريبي",
    "مجاني",
}
MEMBER_PAID_STATUS_VALUES = {"0", "false", "no", "n", "off", "paid", "مدفوع", "دافع", "لا"}
IMPORT_PAID_STATUS_TRUE_VALUES = {"1", "true", "yes", "y", "paid", "مدفوع", "نعم", "دافع"}
IMPORT_PAID_STATUS_FALSE_VALUES = {
    "0",
    "false",
    "no",
    "n",
    "unpaid",
    "trial",
    "free",
    "غير مدفوع",
    "غير دافع",
    "تجريبي",
    "مجاني",
    "لا",
}


def normalize_member_payment_status_filter(value: Any) -> str:
    normalized = str(value or "").strip().lower()
    if normalized in MEMBER_UNPAID_STATUS_VALUES:
        return "unpaid"
    if normalized in MEMBER_PAID_STATUS_VALUES:
        return "paid"
    return ""


def member_payment_status_label(is_trial: Any) -> str:
    return "غير دافع" if is_truthy_trial_flag(is_trial) else "مدفوع"


def parse_member_unpaid_status(value: Any) -> Optional[bool]:
    normalized = str(value or "").strip().lower()
    if not normalized:
        return None
    if normalized in MEMBER_UNPAID_STATUS_VALUES:
        return True
    if normalized in MEMBER_PAID_STATUS_VALUES:
        return False
    return None


def parse_member_paid_status(value: Any) -> Optional[bool]:
    normalized = str(value or "").strip().lower()
    if not normalized:
        return None
    if normalized in IMPORT_PAID_STATUS_TRUE_VALUES:
        return True
    if normalized in IMPORT_PAID_STATUS_FALSE_VALUES:
        return False
    return None


def calculate_member_estimated_profit(amount: Any, effective_purchase_cost: Any, is_trial: Any = False) -> float:
    sale_amount = 0.0 if is_truthy_trial_flag(is_trial) else float(amount or 0)
    return round(sale_amount - float(effective_purchase_cost or 0), 2)


def apply_member_estimated_profit(record: Dict[str, Any]) -> None:
    record["estimated_profit"] = calculate_member_estimated_profit(
        record.get("amount"),
        record.get("effective_purchase_cost"),
        record.get("is_trial"),
    )


def normalize_customer_name(value: Any) -> str:
    return str(value or "").strip().lower()


def _member_dict_from_row(row: Tuple[Any, ...], contact_labels: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    status = compute_member_status(row[3], row[9])
    effective_purchase_cost, purchase_cost_source = resolve_member_purchase_costs(row[12], row[16], row[17], row[18])
    contact_method = row[6] or ""
    direct_supplier_id = int(row[19] or 0)
    direct_supplier_name = repair_display_text(row[20]) or ""
    team_supplier_id = int(row[21] or 0)
    team_supplier_name = repair_display_text(row[22]) or ""
    effective_supplier_id = direct_supplier_id or team_supplier_id
    effective_supplier_name = direct_supplier_name or team_supplier_name
    return {
        "id": row[0],
        "name": row[1],
        "email": row[2],
        "joined_at": row[3],
        "amount": row[4],
        "payment_method": row[5] or "-",
        "contact_method": row[6] or "-",
        "contact_label": (contact_labels or {}).get(contact_method) or get_contact_method_label(contact_method),
        "role": row[7] or "-",
        "is_trial": bool(row[8]),
        "duration_days": row[9] or 30,
        "invoice_number": row[10] or "-",
        "customer_id": row[11] or 0,
        "team_id": row[12],
        "team_name": repair_display_text(row[13]) or "بدون فريق",
        "service_label": repair_display_text(row[14]) or "-",
        "service_key": row[15] or "",
        "team_cost": row[16] or 0,
        "purchase_cost": row[17] or 0,
        "team_member_count": int(row[18] or 0),
        "effective_purchase_cost": effective_purchase_cost,
        "purchase_cost_source": purchase_cost_source,
        "purchase_cost_source_label": "حصة تكلفة الفريق" if purchase_cost_source == "team" else "سعر شراء فردي",
        "estimated_profit": calculate_member_estimated_profit(row[4], effective_purchase_cost, row[8]),
        "direct_supplier_id": direct_supplier_id,
        "direct_supplier_name": direct_supplier_name,
        "team_supplier_id": team_supplier_id,
        "team_supplier_name": team_supplier_name,
        "effective_supplier_id": effective_supplier_id,
        "effective_supplier_name": effective_supplier_name,
        "supplier_source": "member" if direct_supplier_id else ("team" if team_supplier_id else ""),
        "supplier_source_label": "مباشر" if direct_supplier_id else ("من الفريق" if team_supplier_id else "-"),
        "status": status,
    }


def fetch_members(limit: int = 1000) -> List[Dict[str, Any]]:
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT
            m.id,
            m.name,
            m.email,
            m.joined_at,
            m.amount,
            m.payment_method,
            m.contact_method,
            m.role,
            m.is_trial,
            m.duration_days,
            m.invoice_number,
            COALESCE(m.customer_id, 0),
            t.id,
            t.name,
            COALESCE(s.label, '-'),
            COALESCE(m.service_key, t.service_type, ''),
            COALESCE(t.team_cost, 0),
            COALESCE(m.purchase_cost, 0),
            COALESCE(tmc.member_count, 0),
            COALESCE(m.supplier_id, 0),
            COALESCE(ms.name, ''),
            COALESCE(t.supplier_id, 0),
            COALESCE(ts.name, '')
        FROM members m
        LEFT JOIN teams t ON t.id = m.team_id
        LEFT JOIN services s ON s.key = COALESCE(m.service_key, t.service_type)
        LEFT JOIN suppliers ms ON ms.id = m.supplier_id
        LEFT JOIN suppliers ts ON ts.id = t.supplier_id
        LEFT JOIN (
            SELECT team_id, COUNT(*) AS member_count
            FROM members
            WHERE team_id IS NOT NULL
            GROUP BY team_id
        ) tmc ON tmc.team_id = t.id
        ORDER BY m.id DESC
        LIMIT ?
        """,
        (limit,),
    )
    rows = cur.fetchall()
    con.close()
    contact_labels = {key: label for key, label, _is_active in list_contact_method_options(active_only=False)}
    return [_member_dict_from_row(row, contact_labels) for row in rows]

def fetch_members_by_customer_name(customer_name: str) -> List[Dict[str, Any]]:
    normalized_name = normalize_customer_name(customer_name)
    if not normalized_name:
        return []
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT
            m.id,
            m.name,
            m.email,
            m.joined_at,
            m.amount,
            m.payment_method,
            m.contact_method,
            m.role,
            m.is_trial,
            m.duration_days,
            m.invoice_number,
            COALESCE(m.customer_id, 0),
            t.id,
            t.name,
            COALESCE(s.label, '-'),
            COALESCE(m.service_key, t.service_type, ''),
            COALESCE(t.team_cost, 0),
            COALESCE(m.purchase_cost, 0),
            COALESCE(tmc.member_count, 0),
            COALESCE(m.supplier_id, 0),
            COALESCE(ms.name, ''),
            COALESCE(t.supplier_id, 0),
            COALESCE(ts.name, '')
        FROM members m
        LEFT JOIN teams t ON t.id = m.team_id
        LEFT JOIN services s ON s.key = COALESCE(m.service_key, t.service_type)
        LEFT JOIN suppliers ms ON ms.id = m.supplier_id
        LEFT JOIN suppliers ts ON ts.id = t.supplier_id
        LEFT JOIN (
            SELECT team_id, COUNT(*) AS member_count
            FROM members
            WHERE team_id IS NOT NULL
            GROUP BY team_id
        ) tmc ON tmc.team_id = t.id
        WHERE LOWER(TRIM(COALESCE(m.name, ''))) = ?
        ORDER BY m.joined_at DESC, m.id DESC
        """,
        (normalized_name,),
    )
    rows = cur.fetchall()
    con.close()
    contact_labels = {key: label for key, label, _is_active in list_contact_method_options(active_only=False)}
    return [_member_dict_from_row(row, contact_labels) for row in rows]


def fetch_members_by_customer_id(customer_id: int) -> List[Dict[str, Any]]:
    if int(customer_id or 0) <= 0:
        return []
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT
            m.id,
            m.name,
            m.email,
            m.joined_at,
            m.amount,
            m.payment_method,
            m.contact_method,
            m.role,
            m.is_trial,
            m.duration_days,
            m.invoice_number,
            COALESCE(m.customer_id, 0),
            t.id,
            t.name,
            COALESCE(s.label, '-'),
            COALESCE(m.service_key, t.service_type, ''),
            COALESCE(t.team_cost, 0),
            COALESCE(m.purchase_cost, 0),
            COALESCE(tmc.member_count, 0),
            COALESCE(m.supplier_id, 0),
            COALESCE(ms.name, ''),
            COALESCE(t.supplier_id, 0),
            COALESCE(ts.name, '')
        FROM members m
        LEFT JOIN teams t ON t.id = m.team_id
        LEFT JOIN services s ON s.key = COALESCE(m.service_key, t.service_type)
        LEFT JOIN suppliers ms ON ms.id = m.supplier_id
        LEFT JOIN suppliers ts ON ts.id = t.supplier_id
        LEFT JOIN (
            SELECT team_id, COUNT(*) AS member_count
            FROM members
            WHERE team_id IS NOT NULL
            GROUP BY team_id
        ) tmc ON tmc.team_id = t.id
        WHERE COALESCE(m.customer_id, 0) = ?
        ORDER BY m.joined_at DESC, m.id DESC
        """,
        (int(customer_id),),
    )
    rows = cur.fetchall()
    con.close()
    contact_labels = {key: label for key, label, _is_active in list_contact_method_options(active_only=False)}
    return [_member_dict_from_row(row, contact_labels) for row in rows]


def summarize_existing_customer_group(customer_name: str, *, exclude_member_id: Optional[int] = None) -> Dict[str, Any]:
    members = fetch_members_by_customer_name(customer_name)
    if exclude_member_id is not None:
        members = [member for member in members if int(member["id"]) != int(exclude_member_id)]
    service_labels = sorted(
        {
            str(member.get("service_label") or "-")
            for member in members
            if str(member.get("service_label") or "-").strip()
        }
    )
    return {
        "normalized_name": normalize_customer_name(customer_name),
        "exists": bool(members),
        "customer_name": (members[0]["name"] if members else str(customer_name or "").strip()),
        "subscriptions_count": len(members),
        "service_labels": service_labels,
        "members": members,
    }


def fetch_member_for_edit(member_id: int) -> Optional[Dict[str, Any]]:
    for member in fetch_members(limit=5000):
        if member["id"] == member_id:
            return member
    return None


def fetch_member_detail(member_id: int) -> Optional[Dict[str, Any]]:
    member = fetch_member_for_edit(member_id)
    if not member:
        return None
    detail = dict(member)
    service_key = member.get("service_key") or ""
    if member.get("team_id"):
        team_name, team_service_key = get_team_meta(member["team_id"])
        if not service_key:
            service_key = team_service_key
    else:
        team_name = "بدون فريق"
    service_label = member["service_label"] or service_options_map().get(service_key, "-")
    effective_purchase_cost, purchase_cost_source = resolve_member_purchase_costs(
        member.get("team_id"),
        member.get("team_cost"),
        member.get("purchase_cost"),
        member.get("team_member_count"),
    )
    detail["team_name"] = team_name
    detail["service_key"] = service_key
    detail["service_label"] = service_label
    detail["effective_purchase_cost"] = effective_purchase_cost
    detail["purchase_cost_source"] = purchase_cost_source
    detail["purchase_cost_source_label"] = "حصة تكلفة الفريق" if purchase_cost_source == "team" else "سعر شراء فردي"
    apply_member_estimated_profit(detail)
    detail["available_durations"] = get_duration_options()
    detail["today"] = now_local().date().isoformat()
    supplier_id = int(detail.get("effective_supplier_id") or 0)
    if supplier_id > 0:
        supplier = get_supplier_profile(supplier_id, include_deleted=True)
        if supplier:
            detail["supplier"] = {
                **supplier,
                "contact_method_label": supplier_contact_method_label(supplier.get("contact_method")),
                "contact_summary": supplier_contact_summary(supplier),
            }
        else:
            detail["supplier"] = None
    else:
        detail["supplier"] = None
    return detail


def fetch_teams(limit: int = 100) -> List[Dict[str, Any]]:
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT
            t.id, t.name, t.created_at, t.ends_at, COALESCE(t.notes, ''), t.team_cost,
            COALESCE(s.label, '-'), COALESCE(t.service_type, ''),
            COUNT(m.id) AS members_count,
            COALESCE(t.supplier_id, 0),
            COALESCE(sp.name, '')
        FROM teams t
        LEFT JOIN members m ON m.team_id = t.id
        LEFT JOIN services s ON s.key = t.service_type
        LEFT JOIN suppliers sp ON sp.id = t.supplier_id
        GROUP BY t.id, t.name, t.created_at, t.ends_at, t.notes, t.team_cost, s.label, t.service_type, t.supplier_id, sp.name
        ORDER BY t.id DESC
        LIMIT ?
        """,
        (limit,),
    )
    rows = cur.fetchall()
    con.close()
    return [_team_dict_from_row(row) for row in rows]


def _team_dict_from_row(row: Tuple[Any, ...]) -> Dict[str, Any]:
    today = now_local().date()
    ends_at = parse_iso_date(row[3])
    days_left = (ends_at - today).days if ends_at else None
    return {
        "id": row[0],
        "name": row[1],
        "created_at": row[2],
        "ends_at": row[3],
        "notes": row[4],
        "team_cost": row[5],
        "service_label": row[6],
        "service_type": row[7],
        "members_count": row[8],
        "supplier_id": int(row[9] or 0),
        "supplier_name": repair_display_text(row[10]) or "",
        "status_class": member_status_badge_class(days_left),
        "status_label": "نشط" if days_left is not None and days_left >= 0 else "منتهي",
        "days_left": days_left,
    }


def fetch_expiring_teams(limit: int = 5000) -> List[Dict[str, Any]]:
    today_iso = now_local().date().isoformat()
    alert_days = get_alert_lead_days()
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT
            t.id, t.name, t.created_at, t.ends_at, COALESCE(t.notes, ''), t.team_cost,
            COALESCE(s.label, '-'), COALESCE(t.service_type, ''),
            COUNT(m.id) AS members_count,
            COALESCE(t.supplier_id, 0),
            COALESCE(sp.name, '')
        FROM teams t
        LEFT JOIN members m ON m.team_id = t.id
        LEFT JOIN services s ON s.key = t.service_type
        LEFT JOIN suppliers sp ON sp.id = t.supplier_id
        WHERE date(t.ends_at) >= ?
          AND (julianday(date(t.ends_at)) - julianday(?)) <= ?
        GROUP BY t.id, t.name, t.created_at, t.ends_at, t.notes, t.team_cost, s.label, t.service_type, t.supplier_id, sp.name
        ORDER BY t.id DESC
        LIMIT ?
        """,
        (today_iso, today_iso, alert_days, limit),
    )
    rows = cur.fetchall()
    con.close()
    return [_team_dict_from_row(row) for row in rows]


def fetch_team_for_edit(team_id: int) -> Optional[Dict[str, Any]]:
    row = fetch_team_row(team_id)
    return _team_dict_from_row(row) if row else None


def fetch_team_detail(team_id: int) -> Optional[Dict[str, Any]]:
    action_fingerprint = ""
    team = fetch_team_for_edit(team_id)
    if not team:
        return None
    members = [member for member in fetch_members(limit=5000) if member["team_id"] == team_id]
    detail = dict(team)
    detail["members"] = members
    detail["active_members"] = sum(1 for member in members if member["status"]["class_name"] == "active")
    detail["expired_members"] = sum(1 for member in members if member["status"]["class_name"] == "expired")
    detail["total_profit"] = round(sum(float(member.get("estimated_profit") or 0) for member in members), 2)
    supplier_id = int(detail.get("supplier_id") or 0)
    if supplier_id > 0:
        supplier = get_supplier_profile(supplier_id, include_deleted=True)
        if supplier:
            detail["supplier"] = {
                **supplier,
                "contact_method_label": supplier_contact_method_label(supplier.get("contact_method")),
                "contact_summary": supplier_contact_summary(supplier),
            }
        else:
            detail["supplier"] = None
    else:
        detail["supplier"] = None
    return detail


def fetch_withdrawals(limit: int = 100) -> List[Dict[str, Any]]:
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT id, amount, reason, admin_id, admin_name, created_at
        FROM withdrawals
        ORDER BY id DESC
        LIMIT ?
        """,
        (limit,),
    )
    rows = cur.fetchall()
    con.close()
    return [
        {
            "id": row[0],
            "amount": row[1],
            "reason": row[2],
            "admin_id": row[3],
            "admin_name": row[4],
            "created_at": row[5],
        }
        for row in rows
    ]


def fetch_finance_operations(limit: int = 1000) -> List[Dict[str, Any]]:
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT op_id, raw_id, kind, kind_label, amount, note, admin_id, admin_name, created_at, can_edit, can_delete, source_type
        FROM (
            SELECT
                'w' || CAST(id AS TEXT) AS op_id,
                id AS raw_id,
                'withdrawal' AS kind,
                'سحب' AS kind_label,
                amount,
                reason AS note,
                admin_id,
                admin_name,
                created_at,
                1 AS can_edit,
                1 AS can_delete,
                'withdrawal' AS source_type
        FROM withdrawals
        UNION ALL
        SELECT
            'i' || CAST(ie.id AS TEXT) AS op_id,
            ie.id AS raw_id,
            CASE ie.source_type
                WHEN 'sale' THEN 'sale'
                WHEN 'renewal' THEN 'renewal'
                WHEN 'deposit' THEN 'deposit'
                ELSE COALESCE(NULLIF(TRIM(ie.source_type), ''), 'income')
            END AS kind,
            CASE ie.source_type
                WHEN 'sale' THEN 'توريد بيع'
                WHEN 'renewal' THEN 'توريد تجديد'
                WHEN 'deposit' THEN 'توريد يدوي'
                ELSE 'توريد'
            END AS kind_label,
            ie.amount,
            CASE
                WHEN ie.source_type = 'sale' THEN 'بيع ' || COALESCE(NULLIF(s.label, ''), NULLIF(m.service_key, ''), '-') || ' للعضو #' || COALESCE(CAST(ie.member_id AS TEXT), '-') || ' (' || COALESCE(NULLIF(m.name, ''), '-') || ')'
                WHEN ie.source_type = 'renewal' THEN 'تجديد ' || COALESCE(NULLIF(s.label, ''), NULLIF(m.service_key, ''), '-') || ' للعضو #' || COALESCE(CAST(ie.member_id AS TEXT), '-') || ' (' || COALESCE(NULLIF(m.name, ''), '-') || ')'
                WHEN ie.source_type = 'deposit' THEN COALESCE(NULLIF(TRIM(ie.note), ''), 'توريد يدوي')
                ELSE COALESCE(NULLIF(TRIM(ie.note), ''), ie.source_type, 'توريد')
            END AS note,
            ie.admin_id,
            COALESCE(NULLIF(ie.admin_name, ''), 'النظام') AS admin_name,
            ie.created_at,
            CASE WHEN ie.source_type = 'deposit' THEN 1 ELSE 0 END AS can_edit,
            0 AS can_delete,
            COALESCE(NULLIF(TRIM(ie.source_type), ''), 'income') AS source_type
            FROM income_entries ie
            LEFT JOIN members m ON m.id = ie.member_id
            LEFT JOIN services s ON s.key = m.service_key
            WHERE COALESCE(ie.amount, 0) > 0
        ) ops
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (limit,),
    )
    operations = [
        {
            "id": row[0],
            "raw_id": row[1],
            "kind": row[2],
            "kind_label": row[3],
            "amount": float(row[4] or 0),
            "note": row[5] or "-",
            "admin_id": row[6],
            "admin_name": row[7],
            "created_at": row[8],
            "can_edit": bool(row[9]),
            "can_delete": bool(row[10]),
            "source_type": row[11] or row[2],
        }
        for row in cur.fetchall()
    ]
    con.close()
    return operations


def build_finance_daily_series(current_month: date, next_month: date) -> Dict[str, Any]:
    arabic_months = {
        1: "يناير",
        2: "فبراير",
        3: "مارس",
        4: "أبريل",
        5: "مايو",
        6: "يونيو",
        7: "يوليو",
        8: "أغسطس",
        9: "سبتمبر",
        10: "أكتوبر",
        11: "نوفمبر",
        12: "ديسمبر",
    }
    con = get_conn()
    cur = con.cursor()
    window_start = current_month
    window_end = next_month

    def _has_entries(start_day: date, end_day: date) -> bool:
        cur.execute(
            """
            SELECT 1
            FROM income_entries
            WHERE created_at >= ? AND created_at < ? AND source_type IN ('sale', 'renewal', 'deposit')
            LIMIT 1
            """,
            (start_day.isoformat(), end_day.isoformat()),
        )
        if cur.fetchone():
            return True
        cur.execute(
            """
            SELECT 1
            FROM withdrawals
            WHERE created_at >= ? AND created_at < ?
            LIMIT 1
            """,
            (start_day.isoformat(), end_day.isoformat()),
        )
        return cur.fetchone() is not None

    if not _has_entries(window_start, window_end):
        cur.execute(
            """
            SELECT MAX(created_at) FROM (
                SELECT created_at FROM income_entries WHERE source_type IN ('sale', 'renewal', 'deposit')
                UNION ALL
                SELECT created_at FROM withdrawals
            )
            """
        )
        latest_raw = cur.fetchone()[0]
        latest_day = parse_iso_date(latest_raw)
        if latest_day:
            window_end = latest_day + timedelta(days=1)
            window_start = latest_day - timedelta(days=29)

    day_span = max(1, (window_end - window_start).days)
    dates = [window_start + timedelta(days=offset) for offset in range(day_span)]
    labels = [f"{day.day}/{day.month}" for day in dates]
    sales_map = {day.isoformat(): 0.0 for day in dates}
    renewals_map = {day.isoformat(): 0.0 for day in dates}
    deposits_map = {day.isoformat(): 0.0 for day in dates}
    withdrawals_map = {day.isoformat(): 0.0 for day in dates}

    cur.execute(
        """
        SELECT created_at, amount, source_type
        FROM income_entries
        WHERE created_at >= ? AND created_at < ? AND source_type IN ('sale', 'renewal', 'deposit')
        ORDER BY created_at ASC
        """,
        (window_start.isoformat(), window_end.isoformat()),
    )
    for row in cur.fetchall():
        created_day = parse_iso_date(row[0])
        if not created_day:
            continue
        key = created_day.isoformat()
        amount = float(row[1] or 0)
        if key not in sales_map:
            continue
        if row[2] == "sale":
            sales_map[key] += amount
        elif row[2] == "renewal":
            renewals_map[key] += amount
        elif row[2] == "deposit":
            deposits_map[key] += amount

    cur.execute(
        """
        SELECT created_at, amount
        FROM withdrawals
        WHERE created_at >= ? AND created_at < ?
        ORDER BY created_at ASC
        """,
        (window_start.isoformat(), window_end.isoformat()),
    )
    for row in cur.fetchall():
        created_day = parse_iso_date(row[0])
        if not created_day:
            continue
        key = created_day.isoformat()
        if key in withdrawals_map:
            withdrawals_map[key] += float(row[1] or 0)

    con.close()

    sales = [round(sales_map[day.isoformat()], 2) for day in dates]
    renewals = [round(renewals_map[day.isoformat()], 2) for day in dates]
    deposits = [round(deposits_map[day.isoformat()], 2) for day in dates]
    withdrawals = [round(withdrawals_map[day.isoformat()], 2) for day in dates]
    net = [round(sales[i] + renewals[i] + deposits[i] - withdrawals[i], 2) for i in range(len(dates))]
    has_data = any(value != 0 for value in sales + renewals + deposits + withdrawals + net)
    if has_data and (window_start != current_month or window_end != next_month):
        month_label = f"آخر 30 يومًا حتى {dates[-1].day} {arabic_months.get(dates[-1].month, dates[-1].month)} {dates[-1].year}"
    else:
        month_label = f"{arabic_months.get(window_start.month, window_start.month)} {window_start.year}"

    return {
        "dates": labels,
        "labels": labels,
        "sales": sales,
        "renewals": renewals,
        "deposits": deposits,
        "withdrawals": withdrawals,
        "net": net,
        "has_data": has_data,
        "month_label": month_label,
    }


def fetch_withdrawal_for_edit(withdrawal_id: int) -> Optional[Dict[str, Any]]:
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        "SELECT id, amount, reason, admin_id, admin_name, created_at FROM withdrawals WHERE id=?",
        (withdrawal_id,),
    )
    row = cur.fetchone()
    con.close()
    if not row:
        return None
    return {
        "id": row[0],
        "amount": row[1],
        "reason": row[2],
        "admin_id": row[3],
        "admin_name": row[4],
        "created_at": row[5],
    }


def fetch_deposit_for_edit(deposit_id: int) -> Optional[Dict[str, Any]]:
    row = get_deposit_entry(deposit_id)
    if not row:
        return None
    return {
        "id": row[0],
        "amount": row[1],
        "note": row[2] or "",
        "admin_id": row[3],
        "admin_name": row[4] or "",
        "created_at": row[5],
    }


MEMBER_SORT_OPTIONS = [
    {"value": "newest", "label": "الأحدث"},
    {"value": "oldest", "label": "الأقدم"},
    {"value": "name_asc", "label": "الاسم من أ إلى ي"},
    {"value": "name_desc", "label": "الاسم من ي إلى أ"},
    {"value": "amount_high", "label": "الأعلى مبلغًا"},
    {"value": "amount_low", "label": "الأقل مبلغًا"},
    {"value": "ending_soon", "label": "الأقرب انتهاءً"},
]

TEAM_SORT_OPTIONS = [
    {"value": "newest", "label": "الأحدث"},
    {"value": "oldest", "label": "الأقدم"},
    {"value": "name_asc", "label": "الاسم من أ إلى ي"},
    {"value": "name_desc", "label": "الاسم من ي إلى أ"},
    {"value": "members_high", "label": "الأكثر أعضاءً"},
    {"value": "cost_high", "label": "الأعلى تكلفة"},
    {"value": "ending_soon", "label": "الأقرب انتهاءً"},
]

SUPPLIER_SORT_OPTIONS = [
    {"value": "newest", "label": "الأحدث"},
    {"value": "oldest", "label": "الأقدم"},
    {"value": "name_asc", "label": "الاسم من أ إلى ي"},
    {"value": "name_desc", "label": "الاسم من ي إلى أ"},
    {"value": "sales_high", "label": "الأكثر مبيعات"},
    {"value": "cost_high", "label": "الأعلى تكلفة"},
    {"value": "latest_activity", "label": "آخر نشاط"},
]

WITHDRAWAL_SORT_OPTIONS = [
    {"value": "newest", "label": "الأحدث"},
    {"value": "oldest", "label": "الأقدم"},
    {"value": "amount_high", "label": "الأعلى مبلغًا"},
    {"value": "amount_low", "label": "الأقل مبلغًا"},
]

FINANCE_OPERATION_TYPE_OPTIONS = [
    {"value": "withdrawal", "label": "سحب"},
    {"value": "deposit", "label": "توريد يدوي"},
    {"value": "sale", "label": "توريد بيع"},
    {"value": "renewal", "label": "توريد تجديد"},
]
FINANCE_OPERATION_TYPE_LABELS = {item["value"]: item["label"] for item in FINANCE_OPERATION_TYPE_OPTIONS}

ACTIVITY_SORT_OPTIONS = [
    {"value": "newest", "label": "الأحدث"},
    {"value": "oldest", "label": "الأقدم"},
    {"value": "user_asc", "label": "المستخدم تصاعديًا"},
    {"value": "action_asc", "label": "الإجراء تصاعديًا"},
]

TRASH_SORT_OPTIONS = [
    {"value": "newest", "label": "الأحدث حذفًا"},
    {"value": "oldest", "label": "الأقدم حذفًا"},
    {"value": "name_asc", "label": "الاسم من أ إلى ي"},
    {"value": "type_asc", "label": "النوع تصاعديًا"},
]

USER_SORT_OPTIONS = [
    {"value": "name_asc", "label": "الاسم من أ إلى ي"},
    {"value": "name_desc", "label": "الاسم من ي إلى أ"},
    {"value": "newest", "label": "الأحدث إضافة"},
    {"value": "oldest", "label": "الأقدم إضافة"},
    {"value": "role_asc", "label": "حسب الدور"},
    {"value": "active_first", "label": "النشط أولًا"},
]

CUSTOMER_SORT_OPTIONS = [
    {"value": "latest_activity", "label": "آخر نشاط"},
    {"value": "name_asc", "label": "الاسم من أ إلى ي"},
    {"value": "name_desc", "label": "الاسم من ي إلى أ"},
    {"value": "profit_high", "label": "الربح الأعلى"},
    {"value": "profit_low", "label": "الربح الأقل"},
    {"value": "subscriptions_high", "label": "الأكثر اشتراكات"},
]


def normalize_sort_choice(value: str, options: List[Dict[str, str]], default: str) -> str:
    allowed = {option["value"] for option in options}
    return value if value in allowed else default


def parse_sort_date(value: Any, *, fallback: date) -> date:
    parsed = parse_iso_date(str(value or ""))
    return parsed or fallback


def fetch_filtered_members(
    *,
    team_id: str = "",
    service_key: str = "",
    status: str = "",
    is_trial: str = "",
    search_text: str = "",
    sort_by: str = "newest",
    page: int = 1,
    per_page: int = 25,
) -> Dict[str, Any]:
    members = fetch_members(limit=1000)
    service_options = {row[0]: row[1] for row in list_services(active_only=False)}
    payment_status_filter = normalize_member_payment_status_filter(is_trial)
    search_value = search_text.strip().lower()
    filtered = []
    for member in members:
        if team_id and str(member["team_id"]) != str(team_id):
            continue
        if service_key:
            expected_label = service_options.get(service_key, "")
            if expected_label and member["service_label"] != expected_label:
                continue
        if status and member["status"]["class_name"] != status:
            continue
        if payment_status_filter == "unpaid" and not member["is_trial"]:
            continue
        if payment_status_filter == "paid" and member["is_trial"]:
            continue
        if search_value:
            haystack = " ".join(
                [
                    str(member["id"]),
                    member["name"],
                    member["email"],
                    member["team_name"],
                    member["service_label"],
                    member.get("effective_supplier_name") or "",
                    member["invoice_number"],
                ]
            ).lower()
            if search_value not in haystack:
                continue
        filtered.append(member)
    sort_by = normalize_sort_choice(sort_by, MEMBER_SORT_OPTIONS, "newest")
    if sort_by == "oldest":
        filtered.sort(key=lambda item: int(item["id"]))
    elif sort_by == "name_asc":
        filtered.sort(key=lambda item: ((item.get("name") or "").strip().lower(), int(item["id"])))
    elif sort_by == "name_desc":
        filtered.sort(key=lambda item: ((item.get("name") or "").strip().lower(), int(item["id"])), reverse=True)
    elif sort_by == "amount_high":
        filtered.sort(key=lambda item: (float(item.get("amount") or 0), int(item["id"])), reverse=True)
    elif sort_by == "amount_low":
        filtered.sort(key=lambda item: (float(item.get("amount") or 0), int(item["id"])))
    elif sort_by == "ending_soon":
        filtered.sort(
            key=lambda item: (
                parse_iso_date(item.get("status", {}).get("ends_at")) or date.max,
                int(item["id"]),
            )
        )
    else:
        sort_by = "newest"
        filtered.sort(key=lambda item: int(item["id"]), reverse=True)
    total = len(filtered)
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(max(page, 1), pages)
    start = max(page - 1, 0) * per_page
    end = start + per_page
    return {
        "items": filtered[start:end],
        "total": total,
        "pages": pages,
        "page": page,
        "page_links": page_links(page, pages),
        "sort_by": sort_by,
    }


def collect_member_email_recipients(limit: int = 5000) -> Dict[str, Any]:
    email_map: Dict[str, Dict[str, Any]] = {}
    missing_entries: List[Dict[str, Any]] = []
    invalid_entries: List[Dict[str, Any]] = []
    duplicate_entries: List[Dict[str, Any]] = []
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT m.id, m.name, m.email
        FROM members m
        JOIN customer_profiles cp ON cp.id = m.customer_id
        WHERE COALESCE(cp.is_deleted, 0)=0
        ORDER BY m.id DESC
        LIMIT ?
        """,
        (limit,),
    )
    rows = cur.fetchall()
    con.close()
    for row in rows:
        member_id = int(row[0] or 0)
        member_name = str(row[1] or "").strip()
        raw_email = str(row[2] or "").strip()
        source_entry = {
            "member_id": member_id,
            "member_name": member_name,
            "raw_email": raw_email,
        }
        if not raw_email:
            missing_entries.append(source_entry)
            continue
        try:
            clean_email = validate_email(raw_email).strip().lower()
        except Exception:
            invalid_entries.append(source_entry)
            continue
        if clean_email in email_map:
            duplicate_entries.append(
                {
                    **source_entry,
                    "email": clean_email,
                    "duplicate_of_member_id": email_map[clean_email]["member_id"],
                }
            )
            continue
        email_map[clean_email] = {
            **source_entry,
            "email": clean_email,
        }
    valid_recipients = sorted(email_map.values(), key=lambda item: item["email"])
    emails = [item["email"] for item in valid_recipients]
    fingerprint = hashlib.sha256("\n".join(emails).encode("utf-8")).hexdigest()
    return {
        "source_table": "members joined customer_profiles",
        "source_column": "email",
        "source_order": "id DESC",
        "limit": limit,
        "rows_scanned": len(rows),
        "emails": emails,
        "valid_recipients": valid_recipients,
        "count": len(emails),
        "missing_count": len(missing_entries),
        "invalid_count": len(invalid_entries),
        "duplicate_count": len(duplicate_entries),
        "missing_entries": missing_entries,
        "invalid_entries": invalid_entries,
        "duplicate_entries": duplicate_entries,
        "fingerprint": fingerprint,
    }


def bulk_email_recipient_fingerprint(emails: List[str]) -> str:
    normalized_emails = sorted({str(email or "").strip().lower() for email in emails if str(email or "").strip()})
    return hashlib.sha256("\n".join(normalized_emails).encode("utf-8")).hexdigest()


def collect_preview_email_recipients(raw_recipients: str) -> Dict[str, Any]:
    tokens = [item.strip() for item in re.split(r"[\s,;،]+", str(raw_recipients or "")) if item.strip()]
    email_map: Dict[str, Dict[str, Any]] = {}
    invalid_entries: List[Dict[str, Any]] = []
    duplicate_entries: List[Dict[str, Any]] = []
    for index, raw_email in enumerate(tokens, start=1):
        try:
            clean_email = validate_email(raw_email).strip().lower()
        except ValueError:
            invalid_entries.append(
                {
                    "member_id": index,
                    "member_name": "",
                    "raw_email": raw_email,
                }
            )
            continue
        if clean_email in email_map:
            duplicate_entries.append(
                {
                    "member_id": index,
                    "member_name": "",
                    "raw_email": raw_email,
                    "email": clean_email,
                    "duplicate_of_member_id": email_map[clean_email]["member_id"],
                }
            )
            continue
        email_map[clean_email] = {
            "member_id": index,
            "member_name": "",
            "raw_email": raw_email,
            "email": clean_email,
        }
    valid_recipients = sorted(email_map.values(), key=lambda item: item["email"])
    emails = [item["email"] for item in valid_recipients]
    return {
        "source_table": "preview recipients",
        "source_column": "recipient_emails",
        "source_order": "editable preview",
        "limit": None,
        "rows_scanned": len(tokens),
        "emails": emails,
        "valid_recipients": valid_recipients,
        "count": len(emails),
        "missing_count": 0,
        "invalid_count": len(invalid_entries),
        "duplicate_count": len(duplicate_entries),
        "missing_entries": [],
        "invalid_entries": invalid_entries,
        "duplicate_entries": duplicate_entries,
        "fingerprint": bulk_email_recipient_fingerprint(emails),
    }


def customer_bulk_email_job_fingerprint(operator_id: int, subject: str, message_body: str, recipients: Dict[str, Any]) -> str:
    payload = json.dumps(
        {
            "operator_id": int(operator_id or 0),
            "subject": subject,
            "message_body": message_body,
            "recipient_fingerprint": recipients.get("fingerprint") or "",
            "emails": recipients.get("emails") or [],
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def send_customer_bulk_email_job(
    operator_id: int,
    operator_name: str,
    subject: str,
    message_body: str,
    emails: List[str],
    recipients_summary: Dict[str, Any],
    job_fingerprint: str,
) -> None:
    sent_count = 0
    failed: List[Tuple[str, str]] = []
    recipients_count = len(emails)
    try:
        for email_address in emails:
            ok, mail_status = send_custom_email(
                to_email=email_address,
                subject=subject,
                text_body=message_body,
            )
            if ok:
                sent_count += 1
            else:
                failed.append((email_address, mail_status))
        details = (
            f"job={job_fingerprint[:16]}, sent={sent_count}, failed={len(failed)}, recipients={len(emails)}, "
            f"duplicates={recipients_summary.get('duplicate_count', 0)}, "
            f"missing={recipients_summary.get('missing_count', 0)}, "
            f"invalid={recipients_summary.get('invalid_count', 0)}, "
            f"source={recipients_summary.get('source_table', 'members')}.{recipients_summary.get('source_column', 'email')}, "
            f"subject={clean_mail_header_value(subject)}"
        )
        first_failed_emails = [email for email, _status in failed[:3]]
        if failed:
            first_failures = "|".join(first_failed_emails)
            details += f", first_failed={first_failures}"
        log_activity(operator_id, operator_name, "customers_bulk_email_sent", "customer", None, details)
        remember_bulk_email_job(
            job_fingerprint,
            status="sent",
            recipients_count=recipients_count,
            subject=subject,
            sent_count=sent_count,
            failed_count=len(failed),
            first_failed_emails=first_failed_emails,
            activity_key="customers_bulk_email_sent",
            details=details,
        )
    except Exception as exc:
        first_failed_emails = [email for email, _status in failed[:3]]
        details = (
            f"job={job_fingerprint[:16]}, sent={sent_count}, failed={len(failed)}, "
            f"recipients={recipients_count}, first_failed={'|'.join(first_failed_emails)}, "
            f"error={type(exc).__name__}: {exc}"
        )
        log_activity(
            operator_id,
            operator_name,
            "customers_bulk_email_failed",
            "customer",
            None,
            details,
        )
        remember_bulk_email_job(
            job_fingerprint,
            status="failed",
            recipients_count=recipients_count,
            subject=subject,
            sent_count=sent_count,
            failed_count=len(failed),
            first_failed_emails=first_failed_emails,
            activity_key="customers_bulk_email_failed",
            details=details,
        )


def fetch_paginated_customers(
    *,
    search_text: str = "",
    sort_by: str = "latest_activity",
    page: int = 1,
    per_page: int = 25,
) -> Dict[str, Any]:
    members = fetch_members(limit=5000)
    invoice_files = _scan_invoice_files()
    invoices_by_member = list_member_invoices_map([int(member.get("id") or 0) for member in members])
    active_profiles = {
        int(profile.get("id") or 0): profile
        for profile in list_customer_profiles(include_deleted=False)
        if int(profile.get("id") or 0) > 0
    }
    currency = get_currency()
    grouped_members: Dict[str, List[Dict[str, Any]]] = {}
    primary_customer_by_group: Dict[str, int] = {}

    for member in members:
        customer_id = int(member.get("customer_id") or 0)
        if customer_id <= 0 or customer_id not in active_profiles:
            continue
        profile = active_profiles.get(customer_id) or {}
        normalized_name = normalize_customer_name(profile.get("name") or member.get("name") or "")
        group_key = f"name:{normalized_name}" if normalized_name else f"customer:{customer_id}"
        grouped_members.setdefault(group_key, []).append(member)
        current_primary = primary_customer_by_group.get(group_key)
        if current_primary is None or customer_id < current_primary:
            primary_customer_by_group[group_key] = customer_id

    filtered: List[Dict[str, Any]] = []
    search_value = (search_text or "").strip().lower()
    for group_key, customer_members in grouped_members.items():
        primary_customer_id = int(primary_customer_by_group.get(group_key) or 0)
        profile = active_profiles.get(primary_customer_id)
        if not profile:
            continue
        customer_members = sorted(customer_members, key=lambda item: int(item.get("id") or 0), reverse=True)
        customer_group = build_customer_group(
            customer_members,
            customer_profile=profile,
            selected_member_id=int(customer_members[0]["id"]),
            invoice_files=invoice_files,
            invoices_by_member=invoices_by_member,
            currency=currency,
        )
        if not customer_group:
            continue
        customer_name = str(profile.get("name") or customer_group.get("customer_name") or "").strip()
        if search_value:
            haystack = " ".join(
                [
                    customer_name,
                    str(customer_group.get("services_label") or ""),
                    str(customer_group.get("latest_invoice_number") or ""),
                    " ".join(str(email or "") for email in customer_group.get("emails") or []),
                ]
            ).lower()
            if search_value not in haystack:
                continue
        customer_group["customer_id"] = primary_customer_id
        customer_group["customer_name"] = customer_name
        customer_group["representative_member_id"] = int(customer_group["selected_subscription"]["id"])
        filtered.append(customer_group)
    sort_by = normalize_sort_choice(sort_by, CUSTOMER_SORT_OPTIONS, "latest_activity")
    if sort_by == "name_asc":
        filtered.sort(key=lambda item: ((item.get("customer_name") or "").strip().lower(), int(item.get("customer_id") or 0)))
    elif sort_by == "name_desc":
        filtered.sort(key=lambda item: ((item.get("customer_name") or "").strip().lower(), int(item.get("customer_id") or 0)), reverse=True)
    elif sort_by == "profit_high":
        filtered.sort(key=lambda item: (float(item.get("total_profit") or 0), int(item.get("customer_id") or 0)), reverse=True)
    elif sort_by == "profit_low":
        filtered.sort(key=lambda item: (float(item.get("total_profit") or 0), int(item.get("customer_id") or 0)))
    elif sort_by == "subscriptions_high":
        filtered.sort(key=lambda item: (int(item.get("subscriptions_count") or 0), int(item.get("customer_id") or 0)), reverse=True)
    else:
        sort_by = "latest_activity"
        filtered.sort(
            key=lambda item: (
                item.get("latest_activity_at") or datetime.min.replace(tzinfo=LOCAL_TZ),
                int(item.get("customer_id") or 0),
            ),
            reverse=True,
        )
    total = len(filtered)
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(max(page, 1), pages)
    start = max(page - 1, 0) * per_page
    end = start + per_page
    return {
        "items": filtered[start:end],
        "total": total,
        "pages": pages,
        "page": page,
        "page_links": page_links(page, pages),
        "sort_by": sort_by,
    }

def fetch_paginated_teams(
    *,
    service_key: str = "",
    status: str = "",
    search_text: str = "",
    sort_by: str = "newest",
    page: int = 1,
    per_page: int = 25,
) -> Dict[str, Any]:
    teams = fetch_teams(limit=1000)
    filtered = []
    search_value = search_text.strip().lower()
    for team in teams:
        if service_key and team["service_type"] != service_key:
            continue
        if status and team["status_class"] != status:
            continue
        if search_value:
            haystack = " ".join(
                [str(team["id"]), team["name"], team["service_label"], team.get("supplier_name") or "", team["notes"] or ""]
            ).lower()
            if search_value not in haystack:
                continue
        filtered.append(team)
    sort_by = normalize_sort_choice(sort_by, TEAM_SORT_OPTIONS, "newest")
    if sort_by == "oldest":
        filtered.sort(key=lambda item: int(item["id"]))
    elif sort_by == "name_asc":
        filtered.sort(key=lambda item: ((item.get("name") or "").strip().lower(), int(item["id"])))
    elif sort_by == "name_desc":
        filtered.sort(key=lambda item: ((item.get("name") or "").strip().lower(), int(item["id"])), reverse=True)
    elif sort_by == "members_high":
        filtered.sort(key=lambda item: (int(item.get("members_count") or 0), int(item["id"])), reverse=True)
    elif sort_by == "cost_high":
        filtered.sort(key=lambda item: (float(item.get("team_cost") or 0), int(item["id"])), reverse=True)
    elif sort_by == "ending_soon":
        filtered.sort(key=lambda item: (parse_sort_date(item.get("ends_at"), fallback=date.max), int(item["id"])))
    else:
        filtered.sort(key=lambda item: int(item["id"]), reverse=True)
    total = len(filtered)
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(max(page, 1), pages)
    start = max(page - 1, 0) * per_page
    end = start + per_page
    return {
        "items": filtered[start:end],
        "total": total,
        "pages": pages,
        "page": page,
        "page_links": page_links(page, pages),
        "sort_by": sort_by,
    }


def build_supplier_snapshots(*, include_deleted: bool = False) -> List[Dict[str, Any]]:
    suppliers = list_suppliers(include_deleted=include_deleted)
    teams = fetch_teams(limit=5000)
    members = fetch_members(limit=5000)
    customer_profiles_by_id = {
        int(profile.get("id") or 0): profile
        for profile in list_customer_profiles(include_deleted=True)
    }
    teams_by_supplier: Dict[int, List[Dict[str, Any]]] = {}
    for team in teams:
        supplier_id = int(team.get("supplier_id") or 0)
        if supplier_id <= 0:
            continue
        teams_by_supplier.setdefault(supplier_id, []).append(team)
    members_by_supplier: Dict[int, List[Dict[str, Any]]] = {}
    for member in members:
        supplier_id = int(member.get("effective_supplier_id") or 0)
        if supplier_id <= 0:
            continue
        members_by_supplier.setdefault(supplier_id, []).append(member)

    snapshots: List[Dict[str, Any]] = []
    for supplier in suppliers:
        supplier_id = int(supplier.get("id") or 0)
        linked_teams = list(teams_by_supplier.get(supplier_id) or [])
        linked_members = list(members_by_supplier.get(supplier_id) or [])
        customer_ids = sorted(
            {
                int(member.get("customer_id") or 0)
                for member in linked_members
                if int(member.get("customer_id") or 0) > 0
            }
        )
        linked_customers: List[Dict[str, Any]] = []
        for customer_id in customer_ids:
            profile = customer_profiles_by_id.get(customer_id) or {}
            customer_name = str(profile.get("name") or "").strip()
            if not customer_name:
                sample_member = next(
                    (member for member in linked_members if int(member.get("customer_id") or 0) == customer_id),
                    None,
                )
                customer_name = str(sample_member.get("name") or "") if sample_member else f"#{customer_id}"
            linked_customers.append(
                {
                    "id": customer_id,
                    "name": customer_name,
                }
            )
        direct_purchase_cost = sum(
            float(member.get("purchase_cost") or 0)
            for member in linked_members
            if not member.get("team_id") and int(member.get("direct_supplier_id") or 0) == supplier_id
        )
        direct_purchase_count = sum(
            1
            for member in linked_members
            if not member.get("team_id")
            and int(member.get("direct_supplier_id") or 0) == supplier_id
            and float(member.get("purchase_cost") or 0) > 0
        )
        team_purchase_cost = sum(float(team.get("team_cost") or 0) for team in linked_teams)
        purchases_count = len(linked_teams) + direct_purchase_count
        latest_activity_date: Optional[date] = None
        activity_dates = [
            parse_iso_date(str(team.get("created_at") or ""))
            for team in linked_teams
        ] + [
            parse_iso_date(str(member.get("joined_at") or ""))
            for member in linked_members
        ]
        valid_dates = [item for item in activity_dates if item]
        if valid_dates:
            latest_activity_date = max(valid_dates)
        snapshots.append(
            {
                "id": supplier_id,
                "name": str(supplier.get("name") or "").strip(),
                "phone_or_username": str(supplier.get("phone_or_username") or "").strip(),
                "contact_method": str(supplier.get("contact_method") or "").strip(),
                "contact_method_label": supplier_contact_method_label(supplier.get("contact_method")),
                "contact_summary": supplier_contact_summary(supplier),
                "notes": str(supplier.get("notes") or "").strip(),
                "is_deleted": bool(supplier.get("is_deleted")),
                "created_at": str(supplier.get("created_at") or ""),
                "updated_at": str(supplier.get("updated_at") or ""),
                "deleted_at": str(supplier.get("deleted_at") or ""),
                "linked_sales_count": len(linked_members),
                "linked_teams_count": len(linked_teams),
                "purchases_count": purchases_count,
                "linked_customers_count": len(linked_customers),
                "total_purchase_cost": round(team_purchase_cost + direct_purchase_cost, 2),
                "latest_activity_at": latest_activity_date,
                "latest_activity_label": latest_activity_date.isoformat() if latest_activity_date else "-",
                "members": linked_members,
                "teams": linked_teams,
                "customers": linked_customers,
            }
        )
    return snapshots


def fetch_supplier_detail(supplier_id: int) -> Optional[Dict[str, Any]]:
    snapshot = next(
        (item for item in build_supplier_snapshots(include_deleted=True) if int(item.get("id") or 0) == int(supplier_id)),
        None,
    )
    if not snapshot:
        return None
    recent_activity: List[Dict[str, Any]] = []
    for team in snapshot["teams"]:
        recent_activity.append(
            {
                "kind": "team",
                "label": f"فريق #{team['id']} - {team['name']}",
                "date": team.get("created_at") or "",
                "href": f"/teams/{team['id']}#selected-team-card",
            }
        )
    for member in snapshot["members"]:
        recent_activity.append(
            {
                "kind": "sale",
                "label": f"بيع #{member['id']} - {member['name']}",
                "date": member.get("joined_at") or "",
                "href": f"/members?selected_member_id={member['id']}#selected-member-card",
            }
        )
    recent_activity.sort(key=lambda item: str(item.get("date") or ""), reverse=True)
    detail = dict(snapshot)
    detail["recent_activity"] = recent_activity[:12]
    return detail


def fetch_paginated_suppliers(
    *,
    search_text: str = "",
    sort_by: str = "latest_activity",
    page: int = 1,
    per_page: int = 25,
) -> Dict[str, Any]:
    suppliers = build_supplier_snapshots(include_deleted=False)
    filtered: List[Dict[str, Any]] = []
    search_value = (search_text or "").strip().lower()
    for supplier in suppliers:
        if search_value:
            haystack = " ".join(
                [
                    str(supplier.get("id") or ""),
                    str(supplier.get("name") or ""),
                    str(supplier.get("contact_method_label") or ""),
                    str(supplier.get("phone_or_username") or ""),
                    str(supplier.get("contact_summary") or ""),
                ]
            ).lower()
            if search_value not in haystack:
                continue
        filtered.append(supplier)
    sort_by = normalize_sort_choice(sort_by, SUPPLIER_SORT_OPTIONS, "latest_activity")
    if sort_by == "oldest":
        filtered.sort(key=lambda item: int(item.get("id") or 0))
    elif sort_by == "name_asc":
        filtered.sort(key=lambda item: ((item.get("name") or "").strip().lower(), int(item.get("id") or 0)))
    elif sort_by == "name_desc":
        filtered.sort(key=lambda item: ((item.get("name") or "").strip().lower(), int(item.get("id") or 0)), reverse=True)
    elif sort_by == "sales_high":
        filtered.sort(key=lambda item: (int(item.get("linked_sales_count") or 0), int(item.get("id") or 0)), reverse=True)
    elif sort_by == "cost_high":
        filtered.sort(key=lambda item: (float(item.get("total_purchase_cost") or 0), int(item.get("id") or 0)), reverse=True)
    elif sort_by == "latest_activity":
        filtered.sort(
            key=lambda item: (
                item.get("latest_activity_at") or date.min,
                int(item.get("id") or 0),
            ),
            reverse=True,
        )
    else:
        filtered.sort(key=lambda item: int(item.get("id") or 0), reverse=True)
    total = len(filtered)
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(max(page, 1), pages)
    start = max(page - 1, 0) * per_page
    end = start + per_page
    return {
        "items": filtered[start:end],
        "total": total,
        "pages": pages,
        "page": page,
        "page_links": page_links(page, pages),
        "sort_by": sort_by,
    }

def fetch_paginated_withdrawals(
    *,
    op_type: str = "",
    search_text: str = "",
    sort_by: str = "newest",
    page: int = 1,
    per_page: int = 25,
) -> Dict[str, Any]:
    operations = fetch_finance_operations(limit=2000)
    filtered = []
    search_value = search_text.strip().lower()
    for item in operations:
        if op_type and item["kind"] != op_type:
            continue
        if search_value:
            haystack = " ".join(
                [item["id"], str(item["amount"]), item["note"], str(item["admin_id"]), item["admin_name"]]
            ).lower()
            if search_value not in haystack:
                continue
        filtered.append(item)
    sort_by = normalize_sort_choice(sort_by, WITHDRAWAL_SORT_OPTIONS, "newest")
    if sort_by == "oldest":
        filtered.sort(key=lambda item: (str(item.get("created_at") or ""), str(item.get("id") or "")))
    elif sort_by == "amount_high":
        filtered.sort(key=lambda item: (float(item.get("amount") or 0), str(item.get("created_at") or ""), str(item.get("id") or "")), reverse=True)
    elif sort_by == "amount_low":
        filtered.sort(key=lambda item: (float(item.get("amount") or 0), str(item.get("created_at") or ""), str(item.get("id") or "")))
    else:
        filtered.sort(key=lambda item: (str(item.get("created_at") or ""), str(item.get("id") or "")), reverse=True)
    total = len(filtered)
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(max(page, 1), pages)
    start = max(page - 1, 0) * per_page
    end = start + per_page
    return {
        "items": filtered[start:end],
        "total": total,
        "pages": pages,
        "page": page,
        "page_links": page_links(page, pages),
        "sort_by": sort_by,
    }


def admin_name_by_id(admin_id: int) -> str:
    for admin in admin_choices():
        if int(admin["user_id"]) == int(admin_id):
            return admin["name"]
    return str(admin_id)


def renew_member_subscription(member_id: int, extra_days: int) -> None:
    row = get_member(member_id)
    if not row:
        return
    joined_date = parse_iso_date(row[4])
    current_duration = int(row[10] or 30)
    if not joined_date:
        joined_date = now_local().date()
    current_end = joined_date + timedelta(days=current_duration)
    today = now_local().date()
    if current_end < today:
        update_member(member_id, joined_at=today, duration_days=extra_days)
        return
    update_member(member_id, duration_days=current_duration + extra_days)


def fetch_expiry_reminders(limit: int = 8) -> List[Dict[str, Any]]:
    reminders = []
    for member in fetch_members(limit=5000):
        days_left = member["status"]["days_left"]
        if days_left is None:
            continue
        if 0 <= days_left <= get_alert_lead_days():
            reminders.append(member)
    reminders.sort(key=lambda item: item["status"]["days_left"])
    return reminders[:limit]


def fetch_recent_activity(limit: int = 8) -> List[Dict[str, Any]]:
    return [
        {
            "id": row[0],
            "user_id": row[1],
            "user_name": row[2] or "-",
            "action_key": row[3],
            "entity_type": row[4] or "-",
            "entity_id": row[5] or "-",
            "details": row[6] or "-",
            "created_at": row[7],
        }
        for row in list_activity_logs(limit=limit)
    ]


def notification_read_ids(request: Request) -> set[str]:
    raw = request.session.get("read_notifications") or []
    return {str(item) for item in raw}


def notification_hidden_ids(request: Request) -> set[str]:
    raw = request.session.get("hidden_notifications") or []
    return {str(item) for item in raw}


def store_notification_state(request: Request, *, read_ids: Optional[set[str]] = None, hidden_ids: Optional[set[str]] = None) -> None:
    if read_ids is not None:
        request.session["read_notifications"] = sorted(read_ids)
    if hidden_ids is not None:
        request.session["hidden_notifications"] = sorted(hidden_ids)


def build_notifications() -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    now_dt = now_local()

    for member in fetch_expiry_reminders(limit=24):
        days_left = member["status"]["days_left"]
        created_at = now_dt - timedelta(minutes=max(0, 10 - min(days_left or 0, 10)))
        items.append(
            {
                "id": f"expiry-member-{member['id']}",
                "kind": "expiry",
                "kind_label": "تنبيه انتهاء",
                "title": f"اشتراك العضو {member['name']} يقترب من الانتهاء",
                "summary": f"ينتهي خلال {days_left} يوم • {member['service_label']}",
                "details": f"العضو #{member['id']} ضمن الفريق {member['team_name']} وسينتهي اشتراكه بتاريخ {member['status']['ends_at']}.",
                "created_at": created_at,
                "created_at_label": created_at.strftime("%Y-%m-%d %H:%M"),
                "href": f"/members?selected_member_id={member['id']}#selected-member-card",
                "source_type": "member",
                "tone": "warning",
            }
        )

    for team in fetch_expiring_teams(limit=5000):
        days_left = team.get("days_left")
        if days_left is None or days_left < 0 or days_left > get_alert_lead_days():
            continue
        created_at = now_dt - timedelta(minutes=max(0, 12 - min(days_left, 12)))
        items.append(
            {
                "id": f"expiry-team-{team['id']}",
                "kind": "expiry",
                "kind_label": "تنبيه فريق",
                "title": f"الفريق {team['name']} على وشك الانتهاء",
                "summary": f"ينتهي خلال {days_left} يوم • {team['service_label']}",
                "details": f"الفريق #{team['id']} سينتهي بتاريخ {team['ends_at']} ويضم {team['members_count']} عضوًا.",
                "created_at": created_at,
                "created_at_label": created_at.strftime("%Y-%m-%d %H:%M"),
                "href": f"/teams/{team['id']}#selected-team-card",
                "source_type": "team",
                "tone": "warning",
            }
        )

    for item in fetch_finance_operations(limit=20):
        created_at = now_local()
        parsed = parse_iso_date(item.get("created_at"))
        if parsed:
            created_at = datetime.combine(parsed, datetime.min.time(), tzinfo=LOCAL_TZ)
        is_deposit = item["kind"] == "deposit"
        items.append(
            {
                "id": f"finance-{item['id']}",
                "kind": "finance",
                "kind_label": "مالي",
                "title": "تم تسجيل توريد جديد" if is_deposit else "تم تسجيل سحب جديد",
                "summary": f"{item['amount'] and format_money(item['amount']) or format_money(0)} • {item['admin_name'] or '-'}",
                "details": f"{item['note']} — المسؤول: {item['admin_name'] or '-'} — التاريخ: {item['created_at']}",
                "created_at": created_at,
                "created_at_label": created_at.strftime("%Y-%m-%d %H:%M"),
                "href": "/withdrawals#withdrawals-list-card",
                "source_type": item["kind"],
                "tone": "success" if is_deposit else "danger",
            }
        )

    important_actions = {
        "member_deleted": ("إجراء مهم", "danger"),
        "team_deleted": ("إجراء مهم", "danger"),
        "settings_updated": ("إشعار نظام", "info"),
        "deposit_added": ("إشعار مالي", "success"),
        "withdraw_deleted": ("إشعار مالي", "danger"),
        "member_financial_corrected": ("تصحيح مالي", "warning"),
        "member_updated": ("إجراء مهم", "info"),
        "team_updated": ("إجراء مهم", "info"),
        "customers_bulk_email_queued": ("بريد العملاء", "info"),
        "customers_bulk_email_sent": ("بريد العملاء", "success"),
        "customers_bulk_email_failed": ("بريد العملاء", "danger"),
    }
    important_action_titles = {
        "customers_bulk_email_queued": "جدولة بريد جماعي للعملاء",
        "customers_bulk_email_sent": "نتيجة البريد الجماعي للعملاء",
        "customers_bulk_email_failed": "فشل البريد الجماعي للعملاء",
    }
    for row in list_activity_logs(limit=40):
        action_key = row[3]
        if action_key not in important_actions:
            continue
        kind_label, tone = important_actions[action_key]
        created_at = now_local()
        parsed = parse_iso_date(row[7])
        if parsed:
            created_at = datetime.combine(parsed, datetime.min.time(), tzinfo=LOCAL_TZ)
        items.append(
            {
                "id": f"activity-{row[0]}",
                "kind": "system" if "settings" in action_key else "action",
                "kind_label": kind_label,
                "title": important_action_titles.get(action_key, f"{action_key.replace('_', ' ')}"),
                "summary": f"{row[2] or '-'} • {row[4] or '-'}",
                "details": row[6] or "-",
                "created_at": created_at,
                "created_at_label": created_at.strftime("%Y-%m-%d %H:%M"),
                "href": "/activity",
                "source_type": row[4] or "-",
                "tone": tone,
            }
        )

    items.sort(key=lambda item: item["created_at"], reverse=True)
    return items


def fetch_notifications_data(request: Request, *, kind: str = "", q: str = "") -> Dict[str, Any]:
    valid_kinds = {"", "expiry", "finance", "system", "action"}
    if kind not in valid_kinds:
        kind = ""
    read_ids = notification_read_ids(request)
    hidden_ids = notification_hidden_ids(request)
    query = (q or "").strip().lower()
    all_items = []
    for item in build_notifications():
        if item["id"] in hidden_ids:
            continue
        item = dict(item)
        item["is_read"] = item["id"] in read_ids
        item["status_label"] = "مقروء" if item["is_read"] else "جديد"
        all_items.append(item)

    filtered = []
    for item in all_items:
        if kind and item["kind"] != kind:
            continue
        if query:
            haystack = " ".join([item["title"], item["summary"], item["details"], item["kind_label"]]).lower()
            if query not in haystack:
                continue
        filtered.append(item)

    unread_total = sum(1 for item in all_items if not item["is_read"])
    return {
        "notifications": filtered,
        "notifications_total": len(filtered),
        "notifications_unread": unread_total,
        "selected_notification_kind": kind,
        "selected_notification_query": q,
        "notification_kind_options": [
            ("", "كل الإشعارات"),
            ("expiry", "تنبيهات الانتهاء"),
            ("finance", "الإشعارات المالية"),
            ("system", "إشعارات النظام"),
            ("action", "الإجراءات المهمة"),
        ],
    }


def unread_notifications_count(request: Request) -> int:
    data = fetch_notifications_data(request)
    return int(data["notifications_unread"])


def fetch_invoice_result(invoice_number: str) -> Optional[Dict[str, Any]]:
    query = (invoice_number or "").strip()
    if not query:
        return None
    member_id = find_member_by_invoice_number(query)
    if not member_id:
        return None
    detail = fetch_member_detail(int(member_id))
    if detail:
        detail["matched_invoice_number"] = query
    return detail


def invoice_number_datetime(invoice_number: str) -> Optional[datetime]:
    match = re.fullmatch(r"INV-\d+-(\d{14}|\d{20})", (invoice_number or "").strip())
    if not match:
        return None
    try:
        timestamp = match.group(1)
        if len(timestamp) == 20:
            return datetime.strptime(timestamp, "%Y%m%d%H%M%S%f").replace(tzinfo=LOCAL_TZ)
        return datetime.strptime(timestamp, "%Y%m%d%H%M%S").replace(tzinfo=LOCAL_TZ)
    except Exception:
        return None


def invoice_kind_label(invoice_kind: str) -> str:
    normalized = str(invoice_kind or "").strip().lower()
    return {
        "sale": "فاتورة اشتراك",
        "renewal": "فاتورة تجديد",
        "resend": "إعادة إرسال",
        "current": "الفاتورة الحالية",
    }.get(normalized, normalized or "-")


def invoice_source_context_label(source_context: str) -> str:
    normalized = str(source_context or "").strip().lower()
    if normalized == "historical_import":
        return "فاتورة تاريخية"
    return {
        "member_created": "إضافة اشتراك",
        "member_renewed": "تجديد اشتراك",
        "member_invoice_resend": "إعادة إرسال فاتورة",
    }.get(normalized, normalized or "سجل الفواتير")


def _scan_invoice_files() -> Dict[str, str]:
    invoice_files: Dict[str, str] = {}
    export_dir = Path(EXPORT_DIR)
    invoice_pattern = re.compile(r"INV-\d+-(?:\d{14}|\d{20})")
    if not export_dir.exists():
        return invoice_files
    for invoice_file in export_dir.glob("invoice_*.html"):
        try:
            content = invoice_file.read_text(encoding="utf-8")
        except Exception:
            continue
        for invoice_number in set(invoice_pattern.findall(content)):
            invoice_files.setdefault(invoice_number, invoice_file.name)
    return invoice_files


def list_member_invoices_map(member_ids: List[int]) -> Dict[int, List[Dict[str, Any]]]:
    normalized_ids = sorted({int(member_id or 0) for member_id in member_ids if int(member_id or 0) > 0})
    if not normalized_ids:
        return {}
    placeholders = ",".join("?" for _ in normalized_ids)
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        f"""
        SELECT
            id,
            member_id,
            invoice_number,
            invoice_kind,
            amount,
            payment_method,
            duration_days,
            period_start,
            period_end,
            email_to,
            file_name,
            source_context,
            sent_email,
            created_at
        FROM invoice_records
        WHERE member_id IN ({placeholders})
        ORDER BY member_id, created_at DESC, id DESC
        """,
        tuple(normalized_ids),
    )
    columns = [column[0] for column in cur.description]
    rows = cur.fetchall()
    con.close()
    grouped: Dict[int, List[Dict[str, Any]]] = {member_id: [] for member_id in normalized_ids}
    for row in rows:
        item = dict(zip(columns, row))
        grouped.setdefault(int(item.get("member_id") or 0), []).append(item)
    return grouped


def fetch_customer_invoices(
    member_records: List[Dict[str, Any]],
    *,
    invoice_files: Optional[Dict[str, str]] = None,
    invoices_by_member: Optional[Dict[int, List[Dict[str, Any]]]] = None,
    currency: Optional[str] = None,
) -> List[Dict[str, Any]]:
    invoices: Dict[str, Dict[str, Any]] = {}
    invoice_files = invoice_files if invoice_files is not None else _scan_invoice_files()
    currency = currency or get_currency()

    def ensure_invoice(
        invoice_number: str,
        *,
        member: Dict[str, Any],
        source_label: str = "",
        invoice_kind: str = "",
        amount: Any = None,
        payment_method: str = "",
        duration_days: Any = None,
        period_start: Any = "",
        period_end: Any = "",
        email_to: str = "",
        file_name: str = "",
        created_at: Any = None,
        is_current: bool = False,
    ) -> None:
        normalized_invoice = str(invoice_number or "").strip()
        if not normalized_invoice or normalized_invoice == "-":
            return
        created_dt = created_at if isinstance(created_at, datetime) else parse_platform_date(str(created_at or "")) or invoice_number_datetime(normalized_invoice)
        current_file_name = str(file_name or "").strip() or invoice_files.get(normalized_invoice, "")
        source_key = str(source_label or invoice_kind or "").strip().lower()
        current_amount = float(member.get("amount") if amount in (None, "") else amount or 0)
        if "????? ??????" in str(source_label or "") or "?????? ??????" in str(invoice_kind or "") or source_key in {"member_created", "sale"}:
            current_amount = float(member.get("amount") or 0)
        record = invoices.get(normalized_invoice) or {
            "invoice_number": normalized_invoice,
            "member_id": member["id"],
            "member_name": repair_display_text(member["name"]),
            "customer_name": repair_display_text(member["name"]),
            "service_label": repair_display_text(member.get("service_label")) or "-",
            "team_name": repair_display_text(member.get("team_name")) or "\u0628\u062f\u0648\u0646 \u0641\u0631\u064a\u0642",
            "joined_at_label": format_date_value(member.get("joined_at")),
            "ends_at_label": format_date_value(member.get("status", {}).get("ends_at")),
            "member_status_label": str((member.get("status") or {}).get("label") or "-"),
            "member_status_tone": str((member.get("status") or {}).get("class_name") or "warning"),
            "amount": round(current_amount, 2),
            "amount_label": format_money_with_currency(current_amount, currency),
            "payment_method": repair_display_text(payment_method or member.get("payment_method")) or "-",
            "email_to": email_to or member.get("email") or "-",
            "duration_days": duration_days or member.get("duration_days") or 0,
            "period_start": format_date_value(period_start or member.get("joined_at")),
            "period_end": format_date_value(period_end or member.get("status", {}).get("ends_at")),
            "cost_details_label": "\u0633\u0639\u0631 \u0627\u0644\u0634\u0631\u0627\u0621" if not member.get("team_id") and float(member.get("effective_purchase_cost") or 0) > 0 else ("\u0633\u0639\u0631 \u0627\u0644\u0627\u0634\u062a\u0631\u0627\u0643" if not member.get("team_id") else ""),
            "cost_details_value": format_money_with_currency(float(member.get("effective_purchase_cost") or 0), currency) if not member.get("team_id") and float(member.get("effective_purchase_cost") or 0) > 0 else (format_money_with_currency(current_amount, currency) if not member.get("team_id") else ""),
            "invoice_kind_label": repair_display_text(invoice_kind) or "\u0641\u0627\u062a\u0648\u0631\u0629",
            "invoice_kind_key": str(invoice_kind or "").strip().lower(),
            "source_label": repair_display_text(source_label) or "\u0633\u062c\u0644 \u0627\u0644\u0641\u0648\u0627\u062a\u064a\u0631",
            "source_context_key": "",
            "can_delete_resend": False,
            "payment_status_label": member_payment_status_label(member.get("is_trial")),
            "created_at": created_dt,
            "created_at_label": format_platform_datetime(created_dt) if created_dt else "-",
            "file_name": "",
            "file_url": "",
            "is_current": False,
            "is_selected": False,
            "status_label": "\u0628\u062f\u0648\u0646 \u0645\u0644\u0641",
            "status_tone": "warning",
        }
        if created_dt and (record.get("created_at") is None or created_dt > record["created_at"]):
            record["created_at"] = created_dt
            record["created_at_label"] = format_platform_datetime(created_dt)
        if current_file_name:
            record["file_name"] = current_file_name
            record["file_url"] = f"/invoice-files/{current_file_name}"
        if source_label:
            record["source_label"] = repair_display_text(source_label)
        if invoice_kind:
            record["invoice_kind_label"] = repair_display_text(invoice_kind)
            record["invoice_kind_key"] = str(invoice_kind or "").strip().lower()
        record["is_current"] = bool(record.get("is_current") or is_current)
        if record["is_current"]:
            record["joined_at_label"] = format_date_value(member.get("joined_at"))
            record["ends_at_label"] = format_date_value(member.get("status", {}).get("ends_at"))
            record["member_status_label"] = str((member.get("status") or {}).get("label") or "-")
            record["member_status_tone"] = str((member.get("status") or {}).get("class_name") or "warning")
            record["duration_days"] = member.get("duration_days") or record.get("duration_days") or 0
            record["period_start"] = format_date_value(member.get("joined_at"))
            record["period_end"] = format_date_value(member.get("status", {}).get("ends_at"))
            record["status_label"] = "\u0627\u0644\u062d\u0627\u0644\u064a\u0629"
            record["status_tone"] = "active"
        elif record.get("file_url"):
            record["status_label"] = "\u0645\u062d\u0641\u0648\u0638\u0629"
            record["status_tone"] = "success"
        invoices[normalized_invoice] = record

    if invoices_by_member is None:
        invoices_by_member = list_member_invoices_map([int(member["id"]) for member in member_records])

    for member in member_records:
        for invoice in invoices_by_member.get(int(member["id"]), []):
            source_context_key = str(invoice.get("source_context") or "").strip().lower()
            invoice_kind_key = str(invoice.get("invoice_kind") or "").strip().lower()
            ensure_invoice(
                str(invoice.get("invoice_number") or ""),
                member=member,
                source_label=invoice_source_context_label(source_context_key),
                invoice_kind=invoice_kind_label(invoice_kind_key),
                amount=invoice.get("amount"),
                payment_method=str(invoice.get("payment_method") or ""),
                duration_days=invoice.get("duration_days"),
                period_start=invoice.get("period_start"),
                period_end=invoice.get("period_end"),
                email_to=str(invoice.get("email_to") or ""),
                file_name=str(invoice.get("file_name") or ""),
                created_at=invoice.get("created_at"),
            )
            normalized_invoice = str(invoice.get("invoice_number") or "").strip()
            if normalized_invoice and normalized_invoice in invoices:
                invoices[normalized_invoice]["source_context_key"] = source_context_key
                invoices[normalized_invoice]["invoice_kind_key"] = invoice_kind_key
                invoices[normalized_invoice]["can_delete_resend"] = (
                    invoice_kind_key == "resend" or source_context_key == "member_invoice_resend"
                )
        current_invoice = str(member.get("invoice_number") or "").strip()
        if current_invoice and current_invoice != "-":
            current_invoice_exists = current_invoice in invoices
            ensure_invoice(
                current_invoice,
                member=member,
                source_label="" if current_invoice_exists else "الفاتورة الحالية",
                invoice_kind="" if current_invoice_exists else invoice_kind_label("current"),
                amount=member.get("amount"),
                payment_method=str(member.get("payment_method") or ""),
                duration_days=member.get("duration_days"),
                period_start=member.get("joined_at"),
                period_end=member.get("status", {}).get("ends_at"),
                email_to=str(member.get("email") or ""),
                is_current=True,
            )

    return sorted(
        invoices.values(),
        key=lambda item: item.get("created_at") or datetime.min.replace(tzinfo=LOCAL_TZ),
        reverse=True,
    )


def fetch_member_invoice_modal_data(
    member: Dict[str, Any],
    *,
    invoice_files: Optional[Dict[str, str]] = None,
    invoices_by_member: Optional[Dict[int, List[Dict[str, Any]]]] = None,
    currency: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    invoices = fetch_customer_invoices([member], invoice_files=invoice_files, invoices_by_member=invoices_by_member, currency=currency)
    if not invoices:
        return None
    invoice_number = str(member.get("invoice_number") or "").strip()
    selected_invoice = next((invoice for invoice in invoices if invoice["invoice_number"] == invoice_number), None)
    return selected_invoice or invoices[0]


def build_customer_sales_records(customer_members: List[Dict[str, Any]], customer_invoices: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    members_by_id = {int(member["id"]): member for member in customer_members}
    invoices_by_member: Dict[int, List[Dict[str, Any]]] = {}

    for invoice in customer_invoices:
        invoices_by_member.setdefault(int(invoice.get("member_id") or 0), []).append(invoice)

    for member in customer_members:
        member_id = int(member["id"])
        member_invoices = invoices_by_member.get(member_id, [])
        sale_invoice = next(
            (
                invoice
                for invoice in reversed(member_invoices)
                if str(invoice.get("invoice_kind_key") or "").strip().lower() == "sale"
                or str(invoice.get("source_context_key") or "").strip().lower() == "member_created"
            ),
            None,
        )
        record = dict(member)
        record["member_id"] = member_id
        record["display_id"] = member_id
        record["record_label"] = "اشتراك"
        if sale_invoice:
            record["source_invoice_number"] = str(sale_invoice.get("invoice_number") or "")
            record["amount"] = float(member.get("amount") or 0)
            record["payment_method"] = member.get("payment_method") or sale_invoice.get("payment_method") or "-"
            record["service_label"] = sale_invoice.get("service_label") or member.get("service_label") or "-"
            record["team_name"] = sale_invoice.get("team_name") or member.get("team_name") or "بدون فريق"
            record["_sort_at"] = sale_invoice.get("created_at") if isinstance(sale_invoice.get("created_at"), datetime) else datetime.min.replace(tzinfo=LOCAL_TZ)
        else:
            record["source_invoice_number"] = str(member.get("invoice_number") or "")
            record["_sort_at"] = parse_platform_date(str(member.get("joined_at") or "")) or datetime.min.replace(tzinfo=LOCAL_TZ)
        apply_member_estimated_profit(record)
        records.append(record)

    for invoice in customer_invoices:
        invoice_kind_key = str(invoice.get("invoice_kind_key") or "").strip().lower()
        source_context_key = str(invoice.get("source_context_key") or "").strip().lower()
        if invoice_kind_key != "renewal" and source_context_key != "member_renewed":
            continue

        member_id = int(invoice.get("member_id") or 0)
        member = members_by_id.get(member_id)
        if not member:
            continue

        renewal_record = dict(member)
        renewal_record["id"] = f"{member_id}:renewal:{invoice.get('invoice_number') or ''}"
        renewal_record["member_id"] = member_id
        renewal_record["display_id"] = member_id
        renewal_record["record_label"] = invoice.get("source_label") or invoice.get("invoice_kind_label") or "تجديد"
        renewal_record["source_invoice_number"] = str(invoice.get("invoice_number") or "")
        renewal_amount = invoice.get("amount")
        renewal_record["amount"] = float(member.get("amount") if renewal_amount in (None, "") else renewal_amount or 0)
        renewal_record["payment_method"] = invoice.get("payment_method") or member.get("payment_method") or "-"
        renewal_record["duration_days"] = invoice.get("duration_days") or member.get("duration_days") or 0
        renewal_record["joined_at"] = invoice.get("period_start") or invoice.get("created_at_label") or member.get("joined_at")
        renewal_record["service_label"] = invoice.get("service_label") or member.get("service_label") or "-"
        renewal_record["team_name"] = invoice.get("team_name") or member.get("team_name") or "بدون فريق"
        renewal_record["status"] = compute_member_status(str(renewal_record["joined_at"] or ""), int(renewal_record["duration_days"] or 0))
        renewal_record["_sort_at"] = invoice.get("created_at") if isinstance(invoice.get("created_at"), datetime) else datetime.min.replace(tzinfo=LOCAL_TZ)
        apply_member_estimated_profit(renewal_record)
        records.append(renewal_record)

    return sorted(records, key=lambda item: item.get("_sort_at") or datetime.min.replace(tzinfo=LOCAL_TZ), reverse=True)


def build_customer_group(
    customer_members: List[Dict[str, Any]],
    *,
    customer_profile: Optional[Dict[str, Any]] = None,
    selected_member_id: int = 0,
    selected_invoice_number: str = "",
    invoice_files: Optional[Dict[str, str]] = None,
    invoices_by_member: Optional[Dict[int, List[Dict[str, Any]]]] = None,
    currency: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    if not customer_members:
        return None
    selected_subscription = next(
        (member for member in customer_members if int(member["id"]) == int(selected_member_id)),
        customer_members[0],
    )
    customer_invoices = fetch_customer_invoices(
        customer_members,
        invoice_files=invoice_files,
        invoices_by_member=invoices_by_member,
        currency=currency,
    )
    customer_sales_records = build_customer_sales_records(customer_members, customer_invoices)
    selected_invoice = None
    normalized_selected_invoice = str(selected_invoice_number or "").strip()
    if normalized_selected_invoice:
        selected_invoice = next((invoice for invoice in customer_invoices if invoice["invoice_number"] == normalized_selected_invoice), None)
    if selected_invoice is None and customer_invoices:
        selected_invoice = customer_invoices[0]
    if selected_invoice:
        for invoice in customer_invoices:
            invoice["is_selected"] = invoice["invoice_number"] == selected_invoice["invoice_number"]
    services = sorted({str(member.get("service_label") or "-") for member in customer_members if str(member.get("service_label") or "-").strip()})
    emails = sorted(
        {
            str(value).strip().lower()
            for value in (
                [member.get("email") for member in customer_members]
                + [invoice.get("email_to") for invoice in customer_invoices]
            )
            if str(value or "").strip()
        }
    )
    latest_purchase = None
    for member in customer_members:
        joined_dt = parse_platform_date(str(member.get("joined_at") or ""))
        if joined_dt and (latest_purchase is None or joined_dt > latest_purchase):
            latest_purchase = joined_dt
    latest_invoice_date = None
    for invoice in customer_invoices:
        created_dt = invoice.get("created_at")
        if isinstance(created_dt, datetime) and (latest_invoice_date is None or created_dt > latest_invoice_date):
            latest_invoice_date = created_dt
    latest_activity_dt = latest_invoice_date or latest_purchase
    customer_id_value = int((customer_profile or {}).get("id") or selected_subscription.get("customer_id") or 0)
    return {
        "customer_id": customer_id_value,
        "customer_name": selected_subscription["name"],
        "normalized_name": normalize_customer_name(selected_subscription["name"]),
        "is_deleted": bool(customer_profile and customer_profile.get("is_deleted")),
        "selected_subscription": selected_subscription,
        "subscriptions": customer_sales_records,
        "subscriptions_count": len(customer_sales_records),
        "services": services,
        "services_count": len(services),
        "services_label": "، ".join(services) if services else "-",
        "emails": emails,
        "emails_count": len(emails),
        "invoices": customer_invoices,
        "invoices_count": len(customer_invoices),
        "selected_invoice": selected_invoice,
        "total_amount": round(sum(float(record.get("amount") or 0) for record in customer_sales_records), 2),
        "total_profit": round(sum(float(record.get("estimated_profit") or 0) for record in customer_sales_records), 2),
        "latest_invoice_number": customer_invoices[0]["invoice_number"] if customer_invoices else "-",
        "latest_activity_at": latest_activity_dt,
        "latest_activity_label": latest_activity_dt.strftime("%Y-%m-%d %H:%M") if latest_activity_dt else "-",
    }


def fetch_customer_group(member_id: int, *, selected_invoice_number: str = "") -> Optional[Dict[str, Any]]:
    selected_member = fetch_member_detail(member_id)
    if not selected_member:
        return None
    customer_id = int(selected_member.get("customer_id") or 0)
    customer_profile = get_customer_profile(customer_id, include_deleted=True) if customer_id else None
    customer_members = fetch_members_by_customer_id(customer_id) if customer_id else []
    if not customer_members:
        customer_members = fetch_members_by_customer_name(str(selected_member.get("name") or ""))
    if not customer_members:
        customer_members = [selected_member]
    invoices_by_member = list_member_invoices_map([int(member.get("id") or 0) for member in customer_members])
    return build_customer_group(
        customer_members,
        customer_profile=customer_profile,
        selected_member_id=member_id,
        selected_invoice_number=selected_invoice_number,
        invoices_by_member=invoices_by_member,
    )


def fetch_customer_group_by_id(customer_id: int, *, selected_invoice_number: str = "") -> Optional[Dict[str, Any]]:
    customer_profile = get_customer_profile(customer_id, include_deleted=True)
    if not customer_profile:
        return None
    customer_members = fetch_members_by_customer_id(customer_id)
    if not customer_members:
        return None
    invoices_by_member = list_member_invoices_map([int(member.get("id") or 0) for member in customer_members])
    return build_customer_group(
        customer_members,
        customer_profile=customer_profile,
        selected_member_id=int(customer_members[0]["id"]),
        selected_invoice_number=selected_invoice_number,
        invoices_by_member=invoices_by_member,
    )


def fetch_customer_for_edit(customer_id: int) -> Optional[Dict[str, Any]]:
    customer_profile = get_customer_profile(customer_id, include_deleted=False)
    if not customer_profile:
        return None
    customer_group = fetch_customer_group_by_id(customer_id)
    if not customer_group:
        return None
    return {
        **customer_profile,
        "subscriptions_count": customer_group["subscriptions_count"],
        "services_count": customer_group["services_count"],
        "services_label": customer_group["services_label"],
        "total_amount": customer_group.get("total_amount", customer_group.get("total_profit", 0)),
        "total_profit": customer_group["total_profit"],
        "latest_activity_label": customer_group["latest_activity_label"],
    }


def customer_representative_member_id(customer_id: int) -> int:
    customer_group = fetch_customer_group_by_id(customer_id)
    if not customer_group:
        return 0
    selected_subscription = customer_group.get("selected_subscription") or {}
    try:
        return int(selected_subscription.get("id") or 0)
    except Exception:
        return 0


def fetch_member_invoices(member_id: int, current_invoice_number: str = "", member_amount: float = 0) -> List[Dict[str, Any]]:
    invoices: Dict[str, Dict[str, Any]] = {}
    invoice_pattern = re.compile(rf"INV-{member_id}-(\d{{14}})")
    export_dir = Path(EXPORT_DIR)

    def ensure_invoice(invoice_number: str, *, source_label: str, file_name: str = "") -> None:
        if not invoice_number or invoice_number == "-":
            return
        created_at = invoice_number_datetime(invoice_number)
        existing = invoices.get(invoice_number)
        record = existing or {
            "invoice_number": invoice_number,
            "created_at": created_at,
            "created_at_label": created_at.strftime("%Y-%m-%d %H:%M") if created_at else "-",
            "source_label": source_label,
            "amount": float(member_amount or 0),
            "amount_label": format_money(member_amount) if member_amount else "FREE",
            "file_name": "",
            "file_url": "",
            "is_current": False,
            "status_label": "قيد المتابعة",
            "status_tone": "warning",
        }
        if file_name:
            record["file_name"] = file_name
            record["file_url"] = f"/invoice-files/{file_name}"
            record["source_label"] = "ملف محفوظ"
        elif not record.get("source_label"):
            record["source_label"] = repair_display_text(source_label)
        if record.get("is_current"):
            record["status_label"] = "الحالية"
            record["status_tone"] = "active"
        elif record.get("file_url"):
            record["status_label"] = "محفوظة"
            record["status_tone"] = "success"
        else:
            record["status_label"] = "بدون ملف"
            record["status_tone"] = "warning"
        invoices[invoice_number] = record

    if export_dir.exists():
        for invoice_file in export_dir.glob("invoice_*.html"):
            try:
                content = invoice_file.read_text(encoding="utf-8")
            except Exception:
                continue
            for timestamp in set(invoice_pattern.findall(content)):
                ensure_invoice(f"INV-{member_id}-{timestamp}", source_label="سجل الفواتير", file_name=invoice_file.name)

    canonical_invoice_number = (current_invoice_number or "").strip()
    if canonical_invoice_number and canonical_invoice_number != "-":
        ensure_invoice(canonical_invoice_number, source_label="الفاتورة الحالية")
        invoices[canonical_invoice_number]["is_current"] = True
        invoices[canonical_invoice_number]["status_label"] = "الحالية"
        invoices[canonical_invoice_number]["status_tone"] = "active"

    return sorted(
        invoices.values(),
        key=lambda item: item["created_at"] or datetime.min.replace(tzinfo=LOCAL_TZ),
        reverse=True,
    )


def resend_member_invoice(member_id: int) -> tuple[bool, str]:
    member = fetch_member_detail(member_id)
    if not member:
        return False, "سجل البيع غير موجود."
    result = resend_member_invoice_service(
        member_id=member_id,
        team_name=member["team_name"],
        service_label=member["service_label"],
    )
    if result.get("email_sent"):
        return True, "تمت إعادة إرسال الفاتورة بنجاح."
    return False, f"تعذر إرسال البريد: {readable_email_delivery_error(result.get('email_status'))}"

def unpaid_members_summary_from_members(members: list[Dict[str, Any]]) -> Dict[str, Any]:
    unpaid_count = 0
    unpaid_amount = 0.0
    for member in members:
        amount = float(member.get("amount") or 0)
        collected = float(member.get("collected_amount") or 0)
        due_amount = max(amount - collected, 0.0)
        if due_amount <= 0:
            continue
        unpaid_count += 1
        unpaid_amount += due_amount
    return {"count": unpaid_count, "amount": unpaid_amount}

def fetch_dashboard_data() -> Dict[str, Any]:
    members = fetch_members(limit=5000)
    teams = fetch_teams(limit=5000)
    today = now_local().date()
    current_month, next_month = month_range(today)
    previous_month = previous_month_start(today)

    active_count = sum(1 for member in members if member["status"]["class_name"] == "active")
    expired_count = sum(1 for member in members if member["status"]["class_name"] == "expired")
    ending_soon_count = sum(
        1
        for member in members
        if member["status"]["days_left"] is not None and 0 <= member["status"]["days_left"] <= get_alert_lead_days()
    )
    trials_count = sum(1 for member in members if member["is_trial"])
    unpaid_summary = unpaid_members_summary_from_members(members)

    revenue_this_month = income_entries_amount_between(current_month, next_month, "renewal")
    revenue_last_month = income_entries_amount_between(previous_month, current_month, "renewal")
    deposits_this_month = income_entries_amount_between(current_month, next_month, "deposit")
    deposits_last_month = income_entries_amount_between(previous_month, current_month, "deposit")
    withdrawals_this_month = 0.0
    withdrawals_last_month = 0.0
    for item in fetch_withdrawals(limit=5000):
        created_day = parse_iso_date(item["created_at"])
        if not created_day:
            continue
        if current_month <= created_day < next_month:
            withdrawals_this_month += float(item["amount"] or 0)
        elif previous_month <= created_day < current_month:
            withdrawals_last_month += float(item["amount"] or 0)

    service_summary: Dict[str, Dict[str, float]] = {}
    for member in members:
        key = member["service_key"] or member["service_label"] or "غير محدد"
        label = member["service_label"] or key
        summary = service_summary.setdefault(key, {"label": label, "members": 0, "revenue": 0.0})
        summary["members"] += 1
        summary["revenue"] += 0.0 if member.get("is_trial") else float(member["amount"] or 0)
    top_services = sorted(service_summary.values(), key=lambda item: (item["members"], item["revenue"]), reverse=True)[:3]
    top_service = top_services[0] if top_services else None
    top_revenue_service = max(service_summary.values(), key=lambda item: item["revenue"], default=None)
    finance_chart = build_finance_daily_series(current_month, next_month)

    return {
        "stats": {
            "teams_count": len(teams),
            "members_count": len(members),
            "trials_count": trials_count,
            "active_count": active_count,
            "expired_count": expired_count,
            "ending_soon_count": ending_soon_count,
            "balance": net_balance(),
            "unpaid_balance": unpaid_summary["amount"],
            "unpaid_count": unpaid_summary["count"],
            "revenue_this_month": revenue_this_month,
            "revenue_last_month": revenue_last_month,
            "deposits_this_month": deposits_this_month,
            "deposits_last_month": deposits_last_month,
            "withdrawals_this_month": withdrawals_this_month,
            "withdrawals_last_month": withdrawals_last_month,
            "net_this_month": revenue_this_month + deposits_this_month - withdrawals_this_month,
        },
        "top_service": top_service,
        "top_revenue_service": top_revenue_service,
        "top_services": top_services,
        "finance_chart": finance_chart,
        "latest_members": members[:8],
        "latest_operations": fetch_finance_operations(limit=8),
        "quick_actions": quick_action_cards(),
        "recent_activity": fetch_recent_activity(limit=8),
        "expiry_reminders": fetch_expiry_reminders(limit=8),
    }


def fetch_statistics_data() -> Dict[str, Any]:
    members = fetch_members(limit=5000)
    teams = fetch_teams(limit=5000)
    today = now_local().date()
    current_month, next_month = month_range(today)
    previous_month = previous_month_start(today)

    sales_this_month = income_entries_amount_between(current_month, next_month, "sale")
    sales_last_month = income_entries_amount_between(previous_month, current_month, "sale")
    renewals_this_month = income_entries_amount_between(current_month, next_month, "renewal")
    renewals_last_month = income_entries_amount_between(previous_month, current_month, "renewal")
    deposits_this_month = income_entries_amount_between(current_month, next_month, "deposit")
    deposits_last_month = income_entries_amount_between(previous_month, current_month, "deposit")

    withdrawals_this_month = 0.0
    withdrawals_last_month = 0.0
    for item in fetch_withdrawals(limit=5000):
        created_day = parse_iso_date(item["created_at"])
        if not created_day:
            continue
        if current_month <= created_day < next_month:
            withdrawals_this_month += float(item["amount"] or 0)
        elif previous_month <= created_day < current_month:
            withdrawals_last_month += float(item["amount"] or 0)

    active_members = sum(1 for member in members if member["status"]["class_name"] == "active")
    expired_members = sum(1 for member in members if member["status"]["class_name"] == "expired")
    soon_members = sum(
        1
        for member in members
        if member["status"]["days_left"] is not None and 0 <= member["status"]["days_left"] <= get_alert_lead_days()
    )
    trials_count = sum(1 for member in members if member["is_trial"])
    active_teams = sum(1 for team in teams if team["status_class"] == "active")
    expired_teams = sum(1 for team in teams if team["status_class"] == "expired")

    services_map: Dict[str, Dict[str, float]] = {}
    for member in members:
        key = member["service_key"] or member["service_label"] or "غير محدد"
        label = member["service_label"] or key
        stats = services_map.setdefault(
            key,
            {
                "key": key,
                "filter_key": member["service_key"] or "",
                "label": label,
                "members": 0,
                "revenue": 0.0,
            },
        )
        stats["members"] += 1
        stats["revenue"] += 0.0 if member.get("is_trial") else float(member["amount"] or 0)

    services = sorted(services_map.values(), key=lambda item: (item["members"], item["revenue"]), reverse=True)
    finance_chart = build_finance_daily_series(current_month, next_month)

    return {
        "overview": {
            "teams_count": len(teams),
            "members_count": len(members),
            "active_teams": active_teams,
            "expired_teams": expired_teams,
            "active_members": active_members,
            "expired_members": expired_members,
            "soon_members": soon_members,
            "trials_count": trials_count,
            "sales_this_month": sales_this_month,
            "sales_last_month": sales_last_month,
            "renewals_this_month": renewals_this_month,
            "renewals_last_month": renewals_last_month,
            "deposits_this_month": deposits_this_month,
            "deposits_last_month": deposits_last_month,
            "withdrawals_this_month": withdrawals_this_month,
            "withdrawals_last_month": withdrawals_last_month,
            "net_this_month": sales_this_month + renewals_this_month + deposits_this_month - withdrawals_this_month,
            "net_last_month": sales_last_month + renewals_last_month + deposits_last_month - withdrawals_last_month,
            "growth": growth_ratio(
                sales_this_month + renewals_this_month + deposits_this_month - withdrawals_this_month,
                sales_last_month + renewals_last_month + deposits_last_month - withdrawals_last_month,
            ),
            "balance": net_balance(),
            "total_income": total_income_amount(),
            "total_sales": total_sales_amount(),
            "total_renewals": total_renewals_amount(),
            "total_deposits": total_deposits_amount(),
            "total_withdrawals": total_withdrawals_amount(),
        },
        "top_service": services[0] if services else None,
        "top_revenue_service": max(services, key=lambda item: item["revenue"], default=None),
        "top_services": services[:3],
        "services": services[:8],
        "finance_chart": finance_chart,
    }


def _read_env_key_values(path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    try:
        if not path.exists():
            return values
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    except Exception:
        return {}
    return values


def preferred_secret_base_dir() -> Path:
    configured = str(STORE_SECRET_BASE or "").strip()
    if configured:
        # A unix-style root path such as /root is not a useful default on Windows dev machines.
        if not (os.name == "nt" and configured.startswith("/")):
            return Path(configured)
    return BASE_DIR / "secrets"


def candidate_secret_paths(raw_path: str = "", fallback_name: str = "") -> List[Path]:
    candidates: List[Path] = []
    seen: set[str] = set()

    def add(path_value: Path) -> None:
        normalized = str(path_value)
        if normalized in seen:
            return
        seen.add(normalized)
        candidates.append(path_value)

    raw_text = str(raw_path or "").strip()
    if raw_text:
        raw_candidate = Path(raw_text)
        add(raw_candidate)
        if raw_candidate.name:
            add(preferred_secret_base_dir() / raw_candidate.name)
            add(BASE_DIR / "secrets" / raw_candidate.name)
            add(BASE_DIR / ".secrets" / raw_candidate.name)
    if fallback_name:
        add(preferred_secret_base_dir() / fallback_name)
        add(BASE_DIR / "secrets" / fallback_name)
        add(BASE_DIR / ".secrets" / fallback_name)
    return candidates


def resolve_existing_secret_path(raw_path: str = "", fallback_name: str = "") -> Path:
    for candidate in candidate_secret_paths(raw_path, fallback_name):
        try:
            if candidate.exists():
                return candidate
        except Exception:
            continue
    return Path(raw_path) if raw_path else (preferred_secret_base_dir() / fallback_name)


def read_env_values_from_candidates(raw_path: str = "", fallback_name: str = "") -> Tuple[Dict[str, str], Path]:
    resolved = resolve_existing_secret_path(raw_path, fallback_name)
    return _read_env_key_values(resolved), resolved


def default_store_bot_process_key(store_key: str) -> str:
    normalized = re.sub(r"[^a-z0-9-]+", "-", (store_key or "store").strip().lower().replace("_", "-")).strip("-")
    return f"{normalized or 'store'}-bot.service"


def store_bot_secret_path(store_key: str) -> Path:
    return preferred_secret_base_dir() / f"{store_key}_telegram.env"


def mask_secret(secret_value: str) -> str:
    raw = (secret_value or "").strip()
    if not raw:
        return ""
    if len(raw) <= 10:
        return "*" * len(raw)
    return f"{raw[:6]}...{raw[-4:]}"


def upsert_runtime_setting(setting_key: str, setting_value: str) -> None:
    current_store_key = (get_current_store_key() or DEFAULT_STORE_KEY).strip()
    runtime_dsn = resolve_store_dsn(
        RuntimeDatabaseConfig(
            sqlite_path=str(BASE_DIR / "aizoneTest.db"),
            platform_dsn=PLATFORM_DSN,
            direct_store_dsn="",
            default_store_key=DEFAULT_STORE_KEY,
        ),
        current_store_key,
    )
    if runtime_dsn and psycopg is not None:
        with psycopg.connect(runtime_dsn) as con:
            with con.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO bot_settings (key, value)
                    VALUES (%s, %s)
                    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
                    """,
                    (setting_key, setting_value),
                )
            con.commit()
        return
    set_setting(setting_key, setting_value)


def get_store_bot_binding(store_key: str) -> Optional[Dict[str, Any]]:
    if not store_key or not PLATFORM_DSN or psycopg is None:
        return None
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT b.process_key, b.binding_mode, b.is_active
                FROM store_bot_bindings b
                JOIN stores s ON s.id = b.store_id
                WHERE s.store_key = %s
                ORDER BY b.is_active DESC, b.id DESC
                LIMIT 1
                """,
                (store_key,),
            )
            row = cur.fetchone()
    if not row:
        return None
    return {
        "process_key": str(row[0]).strip(),
        "binding_mode": str(row[1]).strip(),
        "is_active": bool(row[2]),
    }


def resolve_store_bot_process_key(store_key: str) -> str:
    binding = get_store_bot_binding(store_key)
    if binding and binding.get("process_key"):
        return str(binding["process_key"])
    return default_store_bot_process_key(store_key)


def read_store_bot_runtime(store_key: str) -> Dict[str, Any]:
    process_key = resolve_store_bot_process_key(store_key)
    fallback_name = f"{store_key}_telegram.env"
    env_values, secret_path = read_env_values_from_candidates(str(store_bot_secret_path(store_key)), fallback_name)
    token = env_values.get("BOT_TOKEN", "").strip()
    if not token and process_key == (BOT_PROCESS_KEY or "ai-zone-bot.service").strip():
        token = str(BOT_TOKEN or "").strip()
    binding = get_store_bot_binding(store_key)
    service_state = "inactive"
    try:
        result = subprocess.run(["systemctl", "is-active", process_key], capture_output=True, text=True, check=False)
        service_state = (result.stdout or result.stderr or "inactive").strip() or "inactive"
    except Exception:
        service_state = "unknown"
    configured = bool(token)
    state_map = {"active": "تعمل", "activating": "قيد التشغيل", "inactive": "متوقفة", "failed": "فشلت", "unknown": "غير معروفة"}
    return {
        "store_key": store_key,
        "process_key": process_key,
        "binding": binding,
        "binding_active": bool(binding and binding.get("is_active")),
        "secret_path": str(secret_path),
        "token_masked": mask_secret(token),
        "configured": configured,
        "configured_label": "محفوظ" if token else "غير محفوظ",
        "service_state": service_state,
        "service_state_label": state_map.get(service_state, service_state or "غير معروفة"),
        "service_ok": service_state == "active",
        "bot_username": get_setting("telegram_bot_username", "") or "",
        "bot_name": get_setting("telegram_bot_name", "") or "",
        "bot_id": get_setting("telegram_bot_id", "") or "",
        "authorized_ids": get_setting("telegram_authorized_ids", "") or "",
        "authorized_ids_list": [str(value) for value in parse_telegram_authorized_ids(get_setting("telegram_authorized_ids", "") or "")],
    }
def validate_telegram_bot_token(token: str) -> Dict[str, str]:
    raw = (token or "").strip()
    if not raw or ":" not in raw:
        raise ValueError("Invalid bot token.")
    request = urllib_request.Request(
        f"https://api.telegram.org/bot{raw}/getMe",
        headers={"User-Agent": "AI-ZONE/1.0"},
    )
    try:
        with urllib_request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib_error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8", "replace"))
        except Exception as inner_exc:
            raise ValueError("Could not verify the token with Telegram.") from inner_exc
    except Exception as exc:
        raise ValueError("Could not reach Telegram to verify the token.") from exc
    if not payload.get("ok"):
        raise ValueError(str(payload.get("description") or "Telegram rejected the provided token."))
    result = payload.get("result") or {}
    return {
        "bot_id": str(result.get("id") or ""),
        "bot_username": str(result.get("username") or "").strip(),
        "bot_name": str(result.get("first_name") or "").strip(),
    }


def find_store_by_telegram_bot_username(bot_username: str, exclude_store_key: str = "") -> Optional[str]:
    username = (bot_username or "").strip().lower()
    if not username or not PLATFORM_DSN or psycopg is None:
        return None
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT s.store_key, c.secret_ref
                FROM stores s
                JOIN store_db_connections c ON c.store_id = s.id
                WHERE c.is_active = TRUE
                ORDER BY s.id ASC
                """
            )
            rows = cur.fetchall()
    for row in rows:
        store_key = str(row[0]).strip()
        if exclude_store_key and store_key == exclude_store_key:
            continue
        secret_ref = str(row[1]).strip()
        env_values, _resolved_path = read_env_values_from_candidates(secret_ref)
        dsn = env_values.get("POSTGRES_DSN", "").strip()
        if not dsn:
            continue
        try:
            with psycopg.connect(dsn) as store_con:
                with store_con.cursor() as cur:
                    cur.execute("SELECT value FROM bot_settings WHERE key = %s", ("telegram_bot_username",))
                    store_row = cur.fetchone()
        except Exception:
            continue
        if store_row and str(store_row[0] or "").strip().lower() == username:
            return store_key
    return None


def ensure_store_bot_binding(store_key: str, process_key: str) -> None:
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute("SELECT id FROM stores WHERE store_key = %s", (store_key,))
            row = cur.fetchone()
            if not row:
                raise RuntimeError("Store not found in the platform registry.")
            store_id = int(row[0])
            cur.execute("UPDATE store_bot_bindings SET is_active = FALSE WHERE store_id = %s AND process_key <> %s", (store_id, process_key))
            cur.execute(
                """
                INSERT INTO store_bot_bindings (store_id, process_key, binding_mode, is_active)
                VALUES (%s, %s, 'polling_process', TRUE)
                ON CONFLICT (process_key) DO UPDATE
                SET store_id = EXCLUDED.store_id,
                    binding_mode = EXCLUDED.binding_mode,
                    is_active = TRUE
                """,
                (store_id, process_key),
            )
        con.commit()


def configure_store_bot_service(store_key: str, process_key: str, bot_token: str) -> Dict[str, str]:
    env_path = store_bot_secret_path(store_key)
    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text(
        f"BOT_TOKEN={bot_token.strip()}\nBOT_PROCESS_KEY={process_key}\nBOT_STORE_KEY={store_key}\n",
        encoding="utf-8",
    )
    helper_path = "/usr/local/sbin/ai-zone-store-bot-service"
    helper_result = subprocess.run(
        ["sudo", "-n", helper_path, "install", store_key, process_key, str(env_path)],
        check=False,
        capture_output=True,
        text=True,
    )
    if helper_result.returncode != 0:
        raise RuntimeError((helper_result.stderr or helper_result.stdout or "systemd helper failed").strip())
    return {"process_key": process_key, "secret_path": str(env_path)}


def connect_store_telegram_bot(store_key: str, bot_token: str) -> Dict[str, str]:
    process_key = resolve_store_bot_process_key(store_key)
    bot_info = validate_telegram_bot_token(bot_token)
    existing_store = find_store_by_telegram_bot_username(bot_info.get("bot_username", ""), exclude_store_key=store_key)
    if existing_store:
        raise RuntimeError(f"This Telegram bot is already linked to another store: {existing_store}")
    ensure_store_bot_binding(store_key, process_key)
    artifacts = configure_store_bot_service(store_key, process_key, bot_token)
    upsert_runtime_setting("telegram_bot_username", bot_info.get("bot_username", ""))
    upsert_runtime_setting("telegram_bot_name", bot_info.get("bot_name", ""))
    upsert_runtime_setting("telegram_bot_id", bot_info.get("bot_id", ""))
    upsert_runtime_setting("telegram_bot_process_key", process_key)
    upsert_runtime_setting("telegram_bot_enabled", "1")
    return {
        "process_key": artifacts["process_key"],
        "secret_path": artifacts["secret_path"],
        "bot_username": bot_info.get("bot_username", ""),
        "bot_name": bot_info.get("bot_name", ""),
        "bot_id": bot_info.get("bot_id", ""),
    }



def store_delete_guardrails(detail: Dict[str, Any]) -> Optional[str]:
    store = detail.get("store") or {}
    if str(store.get("store_key") or "") == str(DEFAULT_STORE_KEY):
        return "The default store cannot be deleted."
    return None


def delete_platform_store(store_key: str, actor: str) -> None:
    detail = get_platform_store_detail(store_key)
    if not detail:
        raise RuntimeError("Store not found.")
    guardrail = store_delete_guardrails(detail)
    if guardrail:
        raise RuntimeError(guardrail)
    store = detail["store"]
    store_id = int(store["id"])
    connection = detail.get("connection") or {}
    secret_ref = str(connection.get("secret_ref") or "").strip()
    database_name = str(connection.get("database_name") or "").strip()
    db_username = str(connection.get("username") or "").strip()
    bot_binding = detail.get("bot_binding") or {}
    process_key = str(bot_binding.get("process_key") or "").strip()

    if process_key and process_key != 'ai-zone-bot.service':
        subprocess.run(['systemctl', 'stop', process_key], check=False, capture_output=True, text=True)
        subprocess.run(['systemctl', 'disable', process_key], check=False, capture_output=True, text=True)
        unit_path = Path('/etc/systemd/system') / process_key
        if unit_path.exists():
            unit_path.unlink()
        override_dir = Path('/etc/systemd/system') / f'{process_key}.d'
        if override_dir.exists():
            shutil.rmtree(override_dir, ignore_errors=True)
        subprocess.run(['systemctl', 'daemon-reload'], check=False, capture_output=True, text=True)

    telegram_secret = store_bot_secret_path(store_key)
    if telegram_secret.exists():
        telegram_secret.unlink()
    if secret_ref and Path(secret_ref).exists():
        Path(secret_ref).unlink()

    if database_name:
        run_postgres_admin_sql(f'DROP DATABASE IF EXISTS "{database_name}";')
    if db_username:
        run_postgres_admin_sql(f'DROP ROLE IF EXISTS "{db_username}";')

    with get_platform_conn() as con:
        with con.cursor() as cur:
            for table_name in [
                'store_bot_bindings', 'store_domains', 'store_db_connections', 'subscriptions',
                'provision_jobs', 'backups_registry', 'store_status_events', 'platform_audit_logs'
            ]:
                try:
                    cur.execute(f'DELETE FROM {table_name} WHERE store_id = %s', (store_id,))
                except Exception:
                    con.rollback()
            cur.execute('DELETE FROM stores WHERE id = %s', (store_id,))
        con.commit()
    record_platform_audit(actor, 'store_deleted', None, {'store_key': store_key, 'display_name': store.get('display_name')})


STORE_RESET_PRESERVED_SETTING_KEYS = [
    "store_email", "notification_email", "sender_email", "sender_name",
    "use_global_email", "smtp_host", "smtp_port", "smtp_username", "smtp_password", "smtp_use_tls",
    "email_enabled", "telegram_bot_username", "telegram_bot_name", "telegram_bot_id",
    "telegram_bot_process_key", "telegram_bot_enabled", "telegram_authorized_ids",
]


def store_reset_guardrails(detail: Dict[str, Any]) -> Optional[str]:
    if platform_local_mode_enabled():
        return "إعادة تعيين المتاجر متاحة فقط في وضع المنصة متعدد المتاجر."
    if psycopg is None:
        return "حزمة psycopg غير متاحة، لذلك لا يمكن إعادة تعيين قاعدة بيانات المتجر."
    if not detail.get("connection"):
        return "لا يوجد اتصال قاعدة بيانات مسجل لهذا المتجر."
    if not get_store_dsn_from_connection(detail.get("connection")):
        return "لا يمكن قراءة اتصال قاعدة بيانات المتجر من ملف السر."
    return None


def store_table_exists(cur, table_name: str) -> bool:
    cur.execute("SELECT to_regclass(%s)", (f"public.{table_name}",))
    return cur.fetchone()[0] is not None


def read_store_preserved_settings(cur) -> Dict[str, str]:
    if not store_table_exists(cur, "bot_settings"):
        return {}
    cur.execute("SELECT key, value FROM bot_settings WHERE key = ANY(%s)", (STORE_RESET_PRESERVED_SETTING_KEYS,))
    return {str(row[0]): str(row[1] or "") for row in cur.fetchall()}


def grant_admin_permissions(cur, user_id: int) -> None:
    if not store_table_exists(cur, "user_permissions"):
        return
    for permission_key in DEFAULT_ROLE_PERMISSIONS.get("admin", []):
        cur.execute(
            """
            INSERT INTO user_permissions (user_id, permission_key, is_allowed)
            VALUES (%s, %s, 1)
            ON CONFLICT (user_id, permission_key) DO UPDATE SET is_allowed = 1
            """,
            (user_id, permission_key),
        )


def insert_store_bootstrap_bot_user(cur, now_iso: str) -> None:
    if not store_table_exists(cur, "bot_users"):
        return
    bootstrap_user_id = int(WEB_BOOTSTRAP_USER_ID)
    cur.execute(
        """
        INSERT INTO bot_users (
            user_id, name, role, is_active, web_username, password_hash, web_enabled,
            failed_login_attempts, locked_until, created_at, updated_at,
            password_reset_required, password_changed_at
        )
        VALUES (%s, %s, 'admin', 1, NULL, NULL, 0, 0, NULL, %s, %s, 0, NULL)
        ON CONFLICT (user_id) DO UPDATE SET
            role = 'admin',
            is_active = 1,
            updated_at = EXCLUDED.updated_at
        """,
        (bootstrap_user_id, WEB_BOOTSTRAP_USERNAME or "Bootstrap Admin", now_iso, now_iso),
    )
    grant_admin_permissions(cur, bootstrap_user_id)


def insert_store_baseline_after_reset(cur, detail, preserved_settings, admin_user, temp_password) -> None:
    store = detail["store"]
    if store_table_exists(cur, "services"):
        team_service_keys = {service_key for service_key, _label in TEAM_SERVICES}
        for service_key, label in ALL_SERVICES:
            cur.execute(
                """
                INSERT INTO services (key, label, is_team_service, is_active)
                VALUES (%s, %s, %s, 1)
                ON CONFLICT (key) DO UPDATE SET
                    label = EXCLUDED.label,
                    is_team_service = EXCLUDED.is_team_service,
                    is_active = 1
                """,
                (service_key, label, 1 if service_key in team_service_keys else 0),
            )
    if store_table_exists(cur, "payment_methods"):
        for method in PAYMENT_METHODS:
            cur.execute(
                """
                INSERT INTO payment_methods (name, is_active)
                VALUES (%s, 1)
                ON CONFLICT (name) DO UPDATE SET is_active = 1
                """,
                (method,),
            )
    if store_table_exists(cur, "bot_settings"):
        default_settings = {
            "store_name": str(store.get("display_name") or "").strip(),
            "default_price": str(DEFAULT_PRICE),
            "team_max_seats": str(TEAM_MAX_SEATS),
            "alert_lead_days": str(ALERT_LEAD_DAYS),
            "duration_options": ",".join(str(value) for value in DEFAULT_DURATION_OPTIONS),
            "currency": str(store.get("currency_code") or DEFAULT_CURRENCY).strip().upper(),
            "email_enabled": "1" if DEFAULT_EMAIL_ENABLED else "0",
            "use_global_email": "0",
            "invoice_template": DEFAULT_INVOICE_TEMPLATE,
            "reminder_template": DEFAULT_REMINDER_TEMPLATE,
            "store_email": str(store.get("owner_email") or "").strip(),
            "notification_email": str(store.get("owner_email") or "").strip(),
            "sender_email": str(store.get("owner_email") or "").strip(),
            "sender_name": str(store.get("display_name") or "").strip(),
            "timezone_name": str(store.get("timezone_name") or "Asia/Aden").strip(),
            "locale_code": str(store.get("locale_code") or "ar_YE").strip(),
            "contact_phone": str(store.get("owner_phone") or "").strip(),
            "contact_whatsapp": str(store.get("owner_phone") or "").strip(),
            "invoice_footer": f"هذه رسالة فاتورة تلقائية صادرة من نظام {str(store.get('display_name') or '').strip()}.",
        }
        default_settings.update({key: value for key, value in preserved_settings.items() if value != ""})
        for key, value in default_settings.items():
            cur.execute(
                """
                INSERT INTO bot_settings (key, value)
                VALUES (%s, %s)
                ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
                """,
                (key, value),
            )
    now_iso = datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds")
    if admin_user and store_table_exists(cur, "bot_users"):
        admin_user_id = int(datetime.now(tz=LOCAL_TZ).strftime("%Y%m%d%H%M%S"))
        admin_name = str(admin_user.get("name") or store.get("owner_name") or store.get("display_name") or "Store Admin").strip()
        admin_username = str(admin_user.get("web_username") or f"{store.get('store_key')}_admin").strip().lower()
        cur.execute(
            """
            INSERT INTO bot_users (
                user_id, name, role, is_active, web_username, password_hash, web_enabled,
                failed_login_attempts, locked_until, created_at, updated_at,
                password_reset_required, password_changed_at
            )
            VALUES (%s, %s, 'admin', 1, %s, %s, 1, 0, NULL, %s, %s, 1, %s)
            """,
            (admin_user_id, admin_name, admin_username, hash_password(temp_password), now_iso, now_iso, now_iso),
        )
        grant_admin_permissions(cur, admin_user_id)
    insert_store_bootstrap_bot_user(cur, now_iso)


def reset_platform_store(store_key: str, actor: str) -> Dict[str, Any]:
    detail = get_platform_store_detail(store_key)
    if not detail:
        raise RuntimeError("المتجر غير موجود.")
    guardrail = store_reset_guardrails(detail)
    if guardrail:
        raise RuntimeError(guardrail)
    store_dsn = get_store_dsn_from_connection(detail.get("connection") or {})
    primary_admin = detail.get("primary_admin")
    temp_password = f"Reset{secrets.randbelow(900000)+100000}!Ai"
    truncated_tables: List[str] = []
    with psycopg.connect(store_dsn) as con:
        with con.cursor() as cur:
            preserved_settings = read_store_preserved_settings(cur)
            cur.execute(
                """
                SELECT quote_ident(tablename)
                FROM pg_tables
                WHERE schemaname = 'public'
                ORDER BY tablename
                """
            )
            table_names = [str(row[0]) for row in cur.fetchall()]
            if table_names:
                cur.execute("TRUNCATE TABLE " + ", ".join(f"public.{table_name}" for table_name in table_names) + " RESTART IDENTITY CASCADE")
                truncated_tables = [table_name.strip('"') for table_name in table_names]
            insert_store_baseline_after_reset(cur, detail, preserved_settings, primary_admin, temp_password)
        con.commit()
    _ttl_cache_clear()
    record_platform_audit(actor, "store_reset", detail["store"]["id"], {"store_key": store_key, "truncated_tables": truncated_tables, "preserved_settings": STORE_RESET_PRESERVED_SETTING_KEYS})
    result = {"truncated_tables": truncated_tables}
    if primary_admin:
        result["admin_username"] = str(primary_admin.get("web_username") or "")
        result["admin_password"] = temp_password
    return result


def fetch_settings_data(request: Request) -> Dict[str, Any]:
    current_store_key = getattr(request.state, "current_store_key", DEFAULT_STORE_KEY)
    telegram_runtime = read_store_bot_runtime(current_store_key)
    current_currency = get_currency()
    store_logo_url = get_store_logo_url()
    service_usage = list_service_usage_counts()
    payment_usage = list_payment_method_usage_counts()
    contact_usage = list_contact_method_usage_counts()
    resolved_mail = resolved_email_delivery_config()
    resolved_mail_source_label = "البريد العام للمنصة" if resolved_mail.get("source") == "global" else "بريد SMTP الخاص بالمتجر"
    email_enabled = email_notifications_enabled()
    smtp_configured = email_delivery_is_configured()
    email_delivery_ready = bool(email_enabled and smtp_configured)
    return {
        "settings": {
            "store_name": get_store_name(),
            "currency": current_currency,
            "currency_label": get_currency_label(current_currency),
            "currency_switch_targets": build_currency_switch_targets(current_currency),
            "exchange_rate_cards": build_exchange_rate_cards(),
            "store_email": get_store_email(),
            "notification_email": get_notification_email(),
            "sender_email": get_sender_email(),
            "use_global_email": get_store_use_global_email(),
            "resolved_sender_email": resolved_mail.get("from_email") or "",
            "resolved_sender_name": resolved_mail.get("from_name") or "",
            "resolved_smtp_host": resolved_mail.get("host") or "",
            "resolved_mail_source": resolved_mail.get("source") or "store",
            "resolved_mail_source_label": resolved_mail_source_label,
            "sender_name": get_sender_name(),
            "smtp_host": get_store_smtp_host(),
            "smtp_port": get_store_smtp_port(),
            "smtp_username": get_store_smtp_username(),
            "smtp_password": get_store_smtp_password(),
            "smtp_use_tls": get_store_smtp_use_tls() or "1",
            "exchange_rate_yer_to_sar": get_setting("exchange_rate_yer_to_sar", "") or "",
            "exchange_rate_sar_to_yer": get_setting("exchange_rate_sar_to_yer", "") or "",
            "exchange_rate_yer_to_usd": get_setting("exchange_rate_yer_to_usd", "") or "",
            "exchange_rate_usd_to_yer": get_setting("exchange_rate_usd_to_yer", "") or "",
            "smtp_use_tls": get_store_smtp_use_tls() or "1",
            "timezone_name": get_store_timezone(),
            "locale_code": get_store_locale(),
            "contact_phone": get_contact_phone(),
            "contact_whatsapp": get_contact_whatsapp(),
            "store_logo_url": store_logo_url,
            "store_logo_uploaded": bool(store_logo_url),
            "alert_lead_days": get_setting("alert_lead_days", str(get_alert_lead_days())) or str(get_alert_lead_days()),
            "default_price": get_setting("default_price", str(get_default_price())) or str(get_default_price()),
            "team_max_seats": get_setting("team_max_seats", str(get_team_max_seats())) or "0",
            "email_enabled": email_enabled,
            "smtp_configured": smtp_configured,
            "email_delivery_ready": email_delivery_ready,
            "invoice_template": get_setting("invoice_template", "") or "",
            "reminder_template": get_setting("reminder_template", "") or "",
            "invoice_footer": get_invoice_footer(),
            "duration_options": get_duration_options(),
            "telegram_authorized_ids": get_setting("telegram_authorized_ids", "") or "",
            "telegram_authorized_ids_list": [str(value) for value in parse_telegram_authorized_ids(get_setting("telegram_authorized_ids", "") or "")],
        },
        "telegram": telegram_runtime,
        "services": [
            {
                "key": row[0],
                "label": row[1],
                "is_team_service": bool(row[2]),
                "is_active": bool(row[3]),
                "usage_total": int(service_usage.get(row[0], {}).get("total", 0)),
                "teams_count": int(service_usage.get(row[0], {}).get("teams", 0)),
                "members_count": int(service_usage.get(row[0], {}).get("members", 0)),
                "can_delete": int(service_usage.get(row[0], {}).get("total", 0)) == 0,
            }
            for row in list_services(active_only=False)
        ],
        "payment_methods": [
            {
                "name": row[0],
                "inline_key": hashlib.sha1(str(row[0]).encode("utf-8")).hexdigest()[:16],
                "is_active": bool(row[1]),
                "usage_total": int(payment_usage.get(row[0], {}).get("total", 0)),
                "members_count": int(payment_usage.get(row[0], {}).get("members", 0)),
                "income_entries_count": int(payment_usage.get(row[0], {}).get("income_entries", 0)),
                "invoice_records_count": int(payment_usage.get(row[0], {}).get("invoice_records", 0)),
                "can_delete": int(payment_usage.get(row[0], {}).get("total", 0)) == 0,
            }
            for row in list_payment_method_options(active_only=False)
        ],
        "contact_methods": [
            {
                "key": row[0],
                "label": row[1],
                "is_active": bool(row[2]),
                "usage_total": int(contact_usage.get(row[0], {}).get("total", 0)),
                "members_count": int(contact_usage.get(row[0], {}).get("members", 0)),
                "can_delete": int(contact_usage.get(row[0], {}).get("total", 0)) == 0,
            }
            for row in list_contact_method_options(active_only=False)
        ],
        "system_info": {
            "email_enabled": email_enabled,
            "smtp_configured": smtp_configured,
            "email_delivery_ready": email_delivery_ready,
            "services_count": len(list_services(active_only=False)),
            "payment_methods_count": len(list_payment_method_options(active_only=False)),
            "contact_methods_count": len(list_contact_method_options(active_only=False)),
            "users_count": len(list_bot_users(active_only=False)),
            "durations": get_duration_options(),
            "sender_name": get_sender_name(),
            "resolved_sender_email": resolved_mail.get("from_email") or "",
            "resolved_mail_source_label": resolved_mail_source_label,
            "smtp_host": get_store_smtp_host(),
            "smtp_port": get_store_smtp_port(),
            "smtp_username": get_store_smtp_username(),
            "smtp_password": get_store_smtp_password(),
            "smtp_use_tls": get_store_smtp_use_tls() or "1",
            "sender_email": get_sender_email(),
            "store_timezone": get_store_timezone(),
            "store_locale": get_store_locale(),
            "telegram_process_key": telegram_runtime["process_key"],
            "telegram_service_state": telegram_runtime["service_state"],
        },
    }


def fetch_users_data(selected_user_id: Optional[int] = None, sort_by: str = "name_asc") -> Dict[str, Any]:
    selected_user = None
    selected_permissions: List[str] = []
    users = []
    for row in list_bot_users(active_only=False):
        permissions = get_user_permissions(row[0])
        user_data = {
            "user_id": row[0],
            "name": row[1],
            "role": row[2],
            "is_active": bool(row[3]),
            "web_username": row[4] or "",
            "web_enabled": bool(row[5]),
            "failed_login_attempts": int(row[6] or 0),
            "locked_until": row[7] or "",
            "created_at": row[8],
            "updated_at": row[9],
            "last_login_at": row[10] or "",
            "last_login_ip": row[11] or "",
            "password_reset_required": bool(row[12]),
            "password_changed_at": row[13] or "",
            "permissions_count": len(permissions),
            "permissions": permissions,
        }
        users.append(user_data)
        if selected_user_id and row[0] == selected_user_id:
            selected_user = user_data
            selected_permissions = permissions
    sort_by = normalize_sort_choice(sort_by, USER_SORT_OPTIONS, "name_asc")
    role_rank = {"admin": 0, "staff": 1, "user": 2}
    if sort_by == "name_desc":
        users.sort(key=lambda item: ((item.get("name") or "").strip().lower(), int(item["user_id"])), reverse=True)
    elif sort_by == "newest":
        users.sort(key=lambda item: (parse_sort_date(item.get("created_at"), fallback=date.min), int(item["user_id"])), reverse=True)
    elif sort_by == "oldest":
        users.sort(key=lambda item: (parse_sort_date(item.get("created_at"), fallback=date.max), int(item["user_id"])))
    elif sort_by == "role_asc":
        users.sort(key=lambda item: (role_rank.get(item.get("role") or "", 9), (item.get("name") or "").strip().lower(), int(item["user_id"])))
    elif sort_by == "active_first":
        users.sort(key=lambda item: (0 if item.get("is_active") else 1, (item.get("name") or "").strip().lower(), int(item["user_id"])))
    else:
        users.sort(key=lambda item: ((item.get("name") or "").strip().lower(), int(item["user_id"])))
    return {
        "users": users,
        "permissions_total": len(PERMISSION_LABELS),
        "permission_labels": PERMISSION_LABELS,
        "selected_user": selected_user,
        "selected_permissions": selected_permissions,
        "selected_sort_by": sort_by,
        "sort_options": USER_SORT_OPTIONS,
    }


def fetch_activity_data(
    *,
    action_filter: str = "",
    user_filter: str = "",
    source_filter: str = "",
    sort_by: str = "newest",
    page: int = 1,
    limit: int = 250,
) -> Dict[str, Any]:
    activity_action_labels = {
        "web_login_success": "تسجيل دخول ناجح",
        "web_login_failed": "فشل تسجيل الدخول",
        "web_logout": "تسجيل خروج",
        "member_added": "إضافة بيع",
        "member_updated": "تحديث بيع",
        "member_expiry_reminder_sent": "إعادة إرسال تنبيه انتهاء العضوية",
        "member_custom_email_sent": "إرسال رسالة بريد للعميل",
        "customers_bulk_email_queued": "جدولة بريد جماعي للعملاء",
        "customers_bulk_email_sent": "نتيجة البريد الجماعي للعملاء",
        "customers_bulk_email_failed": "فشل البريد الجماعي للعملاء",
        "member_deleted": "حذف بيع",
        "member_restored": "استعادة بيع",
        "customer_updated": "تحديث عميل",
        "customer_deleted": "حذف عميل",
        "team_added": "إضافة فريق",
        "team_updated": "تحديث فريق",
        "team_deleted": "حذف فريق",
        "team_restored": "استعادة فريق",
        "deposit_added": "إضافة توريد",
        "deposit_updated": "تحديث توريد",
        "deposit_restored": "استعادة توريد",
        "withdraw_added": "إضافة سحب",
        "withdraw_updated": "تحديث سحب",
        "withdraw_deleted": "حذف سحب",
        "withdraw_restored": "استعادة سحب",
        "settings_updated": "تحديث إعدادات",
        "general_settings_updated": "تحديث الإعدادات العامة",
        "notification_settings_updated": "تحديث إعدادات الإشعارات",
        "templates_updated": "تحديث القوالب",
        "telegram_settings_updated": "تحديث إعدادات تيليجرام",
        "telegram_bot_connected": "ربط بوت تيليجرام",
        "user_added": "إضافة مستخدم",
        "user_deleted": "حذف مستخدم",
        "user_restored": "استعادة مستخدم",
        "user_role_updated": "تحديث دور مستخدم",
        "user_status_updated": "تحديث حالة مستخدم",
        "user_permission_updated": "تحديث صلاحيات مستخدم",
        "trash_item_deleted": "حذف نهائي من السلة",
    }

    activity_action_labels.update(
        {
            "supplier_added": "إضافة مورد",
            "supplier_updated": "تحديث مورد",
            "supplier_deleted": "حذف مورد",
            "supplier_restored": "استعادة مورد",
        }
    )

    def activity_action_label(action_key: str) -> str:
        normalized = str(action_key or "").strip()
        if not normalized:
            return "حدث غير معروف"
        return activity_action_labels.get(normalized, normalized.replace("_", " "))

    def activity_source_label(item: Dict[str, Any]) -> str:
        entity_type = str(item.get("entity_type") or "").strip()
        if entity_type and entity_type != "-":
            return entity_type
        action_key_value = str(item.get("action_key") or "").strip().lower()
        if action_key_value.startswith("web_"):
            return "auth"
        if "settings" in action_key_value or "template" in action_key_value:
            return "settings"
        return "system"

    def activity_source_display_label(source_label: str) -> str:
        normalized = str(source_label or "").strip().lower()
        source_labels = {
            "auth": "المصادقة",
            "settings": "الإعدادات",
            "system": "النظام",
            "member": "المبيعات",
            "customer": "العملاء",
            "team": "الفرق",
            "deposit": "التوريد",
            "withdrawal": "السحوبات",
            "withdraw": "السحوبات",
            "user": "المستخدمون",
        }
        if normalized in source_labels:
            return source_labels[normalized]
        return normalized.replace("_", " ") if normalized else "-"

    def activity_context_value(source_context: str, action_key: str, details_text: str) -> str:
        return infer_activity_source_context(source_context, action_key, details_text)

    def activity_context_label(source_context: str) -> str:
        normalized = str(source_context or "").strip().lower()
        if normalized == "web":
            return "الويب"
        if normalized == "bot":
            return "البوت"
        return "غير محدد"

    def activity_metadata(details_text: str) -> Tuple[List[Dict[str, str]], str]:
        metadata: List[Dict[str, str]] = []
        if not details_text or details_text == "-":
            return metadata, "-"
        residual_parts: List[str] = []
        for raw_part in [segment.strip() for segment in str(details_text).split(",")]:
            if not raw_part:
                continue
            if "=" in raw_part:
                key, value = raw_part.split("=", 1)
                key = key.strip()
                value = value.strip()
                if key and value:
                    metadata.append({"key": key, "label": key.replace("_", " "), "value": value})
                    continue
            residual_parts.append(raw_part)
        return metadata, "، ".join(residual_parts) if residual_parts else str(details_text)

    logs = []
    for row in list_activity_logs(limit=limit, include_source_context=True):
        logs.append(
            {
                "id": row[0],
                "user_id": row[1],
                "user_name": row[2] or "-",
                "action_key": row[3],
                "entity_type": row[4] or "-",
                "entity_id": row[5] or "-",
                "details": row[6] or "-",
                "source_context": row[7] or "",
                "created_at": row[8],
            }
        )
    for item in logs:
        metadata_items, description_text = activity_metadata(item["details"])
        created_at_label = format_platform_datetime(item["created_at"])
        item["action_label"] = activity_action_label(item["action_key"])
        item["source_label"] = activity_source_label(item)
        item["source_display_label"] = activity_source_display_label(item["source_label"])
        item["source_context"] = activity_context_value(item.get("source_context", ""), item.get("action_key", ""), item.get("details", ""))
        item["source_context_label"] = activity_context_label(item.get("source_context", ""))
        item["created_at_label"] = created_at_label
        item["description_text"] = description_text
        item["metadata_items"] = metadata_items
        item["details_text"] = item["details"] or "-"
        item["time_label"] = created_at_label.split(" ", 1)[1] if " " in created_at_label else created_at_label
    source_filter = source_filter if source_filter in {"web", "bot"} else ""
    filtered = []
    for item in logs:
        if action_filter and item["action_key"] != action_filter:
            continue
        if user_filter and user_filter not in str(item["user_id"]):
            continue
        if source_filter and item["source_context"] != source_filter:
            continue
        filtered.append(item)
    sort_by = normalize_sort_choice(sort_by, ACTIVITY_SORT_OPTIONS, "newest")
    if sort_by == "oldest":
        filtered.sort(key=lambda item: (str(item.get("created_at") or ""), int(item["id"])))
    elif sort_by == "user_asc":
        filtered.sort(key=lambda item: (str(item.get("user_name") or "").strip().lower(), str(item.get("user_id") or ""), int(item["id"])))
    elif sort_by == "action_asc":
        filtered.sort(key=lambda item: (str(item.get("action_key") or "").strip().lower(), str(item.get("user_name") or "").strip().lower(), int(item["id"])))
    else:
        filtered.sort(key=lambda item: (str(item.get("created_at") or ""), int(item["id"])), reverse=True)
    total = len(filtered)
    pages = max(1, math.ceil(total / 30))
    page = min(max(page, 1), pages)
    start = (page - 1) * 30
    end = start + 30
    action_keys = sorted({item["action_key"] for item in logs}, key=activity_action_label)
    action_options = [
        {"value": action_key, "label": activity_action_label(action_key)}
        for action_key in action_keys
    ]
    user_options = sorted({str(item["user_id"]) for item in logs if item["user_id"] is not None})
    source_options = [
        {"value": "web", "label": activity_context_label("web")},
        {"value": "bot", "label": activity_context_label("bot")},
    ]
    return {
        "logs": filtered[start:end],
        "activity_total": total,
        "activity_pages": pages,
        "activity_page": page,
        "activity_links": page_links(page, pages),
        "action_options": action_options,
        "user_options": user_options,
        "source_options": source_options,
        "selected_action": action_filter,
        "selected_action_label": activity_action_label(action_filter) if action_filter else "",
        "selected_user_filter": user_filter,
        "selected_source_filter": source_filter,
        "selected_source_filter_label": activity_context_label(source_filter) if source_filter else "",
        "selected_sort_by": sort_by,
        "sort_options": ACTIVITY_SORT_OPTIONS,
    }


def fetch_trash_data(
    *,
    entity_type: str = "",
    deleted_via: str = "",
    deleted_by: str = "",
    search_text: str = "",
    sort_by: str = "newest",
    page: int = 1,
    limit: int = 500,
) -> Dict[str, Any]:
    items = list_deleted_items(limit=limit, entity_type=entity_type, include_restored=False)
    filtered_items = []
    via_counts: Dict[str, int] = {}
    deleted_by_counts: Dict[str, Dict[str, Any]] = {}
    search_value = (search_text or "").strip().lower()
    for item in items:
        via_value = str(item.get("deleted_via") or "").strip()
        if via_value:
            via_counts[via_value] = via_counts.get(via_value, 0) + 1
        deleted_by_value = str(item.get("deleted_by_name") or item.get("deleted_by_id") or "").strip()
        if deleted_by_value:
            bucket = deleted_by_counts.setdefault(
                deleted_by_value,
                {
                    "deleted_by_name": item.get("deleted_by_name") or "",
                    "deleted_by_id": item.get("deleted_by_id") or "",
                    "count": 0,
                },
            )
            bucket["count"] += 1
        if deleted_via and via_value != deleted_via:
            continue
        if deleted_by and deleted_by_value != deleted_by:
            continue
        if search_value:
            haystack = " ".join(
                [
                    str(item.get("display_name") or ""),
                    str(item.get("entity_id") or ""),
                    str(item.get("deleted_by_name") or ""),
                    str(item.get("deleted_by_id") or ""),
                    str(item.get("deleted_via") or ""),
                    str(item.get("entity_type") or ""),
                ]
            ).lower()
            if search_value not in haystack:
                continue
        filtered_items.append(item)
    sort_by = normalize_sort_choice(sort_by, TRASH_SORT_OPTIONS, "newest")
    if sort_by == "oldest":
        filtered_items.sort(key=lambda item: (str(item.get("deleted_at") or ""), int(item["id"])))
    elif sort_by == "name_asc":
        filtered_items.sort(key=lambda item: (str(item.get("display_name") or "").strip().lower(), int(item["id"])))
    elif sort_by == "type_asc":
        filtered_items.sort(key=lambda item: (str(item.get("entity_type") or "").strip().lower(), str(item.get("display_name") or "").strip().lower(), int(item["id"])))
    else:
        filtered_items.sort(key=lambda item: (str(item.get("deleted_at") or ""), int(item["id"])), reverse=True)
    total = len(filtered_items)
    pages = max(1, math.ceil(total / 20))
    page = min(max(page, 1), pages)
    start = (page - 1) * 20
    end = start + 20

    typed_counts = {
        "member": sum(1 for item in items if item["entity_type"] == "member"),
        "team": sum(1 for item in items if item["entity_type"] == "team"),
        "withdrawal": sum(1 for item in items if item["entity_type"] == "withdrawal"),
        "deposit": sum(1 for item in items if item["entity_type"] == "deposit"),
        "user": sum(1 for item in items if item["entity_type"] == "user"),
        "invoice_resend": sum(1 for item in items if item["entity_type"] == "invoice_resend"),
    }
    available_types = [
        {"value": value, "label": label, "count": typed_counts.get(value, 0)}
        for value, label in (
            ("member", "المبيعات"),
            ("team", "الفرق"),
            ("withdrawal", "السحوبات"),
            ("deposit", "التوريدات"),
        )
        if typed_counts.get(value, 0) or value == entity_type
    ]

    return {
        "trash_items": filtered_items[start:end],
        "trash_total": total,
        "trash_pages": pages,
        "trash_page": page,
        "trash_links": page_links(page, pages),
        "selected_trash_type": entity_type,
        "selected_deleted_via": deleted_via,
        "selected_deleted_by": deleted_by,
        "selected_search_text": search_text,
        "selected_sort_by": sort_by,
        "trash_counts": typed_counts,
        "trash_type_options": available_types,
        "trash_via_options": [
            {"value": value, "label": value, "count": count}
            for value, count in sorted(via_counts.items())
        ],
        "trash_deleted_by_options": sorted(
            deleted_by_counts.values(),
            key=lambda item: str(item.get("deleted_by_name") or item.get("deleted_by_id") or "").lower(),
        ),
        "sort_options": TRASH_SORT_OPTIONS,
    }


def run_search(query: str) -> Dict[str, List[Dict[str, Any]]]:
    search_term = f"%{query.strip()}%"
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT m.id, m.name, m.email, m.joined_at, m.duration_days, COALESCE(m.invoice_number, ''), t.name, COALESCE(s.label, '-')
        FROM members m
        LEFT JOIN teams t ON t.id = m.team_id
        LEFT JOIN services s ON s.key = t.service_type
        WHERE CAST(m.id AS TEXT) LIKE ? OR m.name LIKE ? OR m.email LIKE ? OR COALESCE(m.invoice_number, '') LIKE ?
        ORDER BY m.id DESC
        LIMIT 50
        """,
        (search_term, search_term, search_term, search_term),
    )
    member_rows = cur.fetchall()
    cur.execute(
        """
        SELECT t.id, t.name, t.created_at, t.ends_at, COALESCE(s.label, '-'), COUNT(m.id)
        FROM teams t
        LEFT JOIN members m ON m.team_id = t.id
        LEFT JOIN services s ON s.key = t.service_type
        WHERE CAST(t.id AS TEXT) LIKE ? OR t.name LIKE ? OR COALESCE(s.label, '') LIKE ?
        GROUP BY t.id, t.name, t.created_at, t.ends_at, s.label
        ORDER BY t.id DESC
        LIMIT 50
        """,
        (search_term, search_term, search_term),
    )
    team_rows = cur.fetchall()
    con.close()
    return {
        "members": [
            {
                "id": row[0],
                "name": row[1],
                "email": row[2],
                "joined_at": row[3],
                "status": compute_member_status(row[3], row[4]),
                "invoice_number": row[5] or "-",
                "team_name": row[6] or "-",
                "service_label": row[7] or "-",
            }
            for row in member_rows
        ],
        "teams": [
            {"id": row[0], "name": row[1], "created_at": row[2], "ends_at": row[3], "service_label": row[4], "members_count": row[5]}
            for row in team_rows
        ],
    }


def team_service_options() -> List[Dict[str, Any]]:
    return [{"key": row[0], "label": row[1]} for row in list_services(active_only=True, team_only=True)]


def all_service_options() -> List[Dict[str, Any]]:
    return [
        {"key": row[0], "label": row[1], "is_team_service": bool(row[2]), "is_active": bool(row[3])}
        for row in list_services(active_only=False)
    ]


def payment_method_options() -> List[str]:
    return [row[0] for row in list_payment_method_options(active_only=True)]


def admin_choices() -> List[Dict[str, Any]]:
    return [{"user_id": row[0], "name": row[1]} for row in list_admin_choices()]


def build_query_string(**params: Any) -> str:
    clean_params = {key: value for key, value in params.items() if value not in {"", None}}
    if not clean_params:
        return ""
    return "?" + urlencode(clean_params)


def build_url(path: str, **params: Any) -> str:
    return f"{path}{build_query_string(**params)}"


def normalize_context_return_to(return_to: str) -> str:
    value = str(return_to or "").strip()
    if not value or value.startswith("//"):
        return ""
    allowed_prefixes = ("/members", "/customers", "/suppliers", "/teams", "/search")
    if not value.startswith(allowed_prefixes):
        return ""
    return value


def excel_download_response(filename_prefix: str, rows: List[Dict[str, Any]]) -> StreamingResponse:
    output = BytesIO()
    dataset = rows or [{"message": "no_data"}]
    dataframe = pd.DataFrame(dataset)
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        dataframe.to_excel(writer, index=False, sheet_name="data")
    output.seek(0)
    filename = f"{filename_prefix}_{now_local().strftime('%Y%m%d_%H%M%S')}.xlsx"
    headers = {"Content-Disposition": f'attachment; filename=\"{filename}\"'}
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers=headers,
    )


HISTORICAL_IMPORT_MAX_ROWS = 5000
HISTORICAL_IMPORT_PREVIEW_TTL_SECONDS = 60 * 60
_historical_import_previews: Dict[str, Dict[str, Any]] = {}

HISTORICAL_IMPORT_FIELDS: List[Dict[str, Any]] = [
    {"key": "customer_name", "label": "اسم العميل", "required": True},
    {"key": "email", "label": "البريد الإلكتروني", "required": False},
    {"key": "service", "label": "الخدمة", "required": False},
    {"key": "team_id", "label": "معرف الفريق", "required": False},
    {"key": "team_name", "label": "اسم الفريق", "required": False},
    {"key": "supplier_name", "label": "المورد", "required": False},
    {"key": "contact_method", "label": "طريقة التواصل", "required": False},
    {"key": "joined_at", "label": "تاريخ البداية", "required": True},
    {"key": "ends_at", "label": "تاريخ الانتهاء", "required": False},
    {"key": "duration_days", "label": "مدة الاشتراك بالأيام", "required": False},
    {"key": "amount", "label": "مبلغ البيع", "required": False},
    {"key": "purchase_cost", "label": "تكلفة الشراء", "required": False},
    {"key": "payment_method", "label": "طريقة الدفع", "required": False},
    {"key": "invoice_number", "label": "رقم فاتورة/مرجع سابق", "required": False},
    {"key": "is_trial", "label": "حالة الدفع (غير دافع/مدفوع)", "required": False},
    {"key": "paid_status", "label": "حالة الدفع", "required": False},
    {"key": "notes", "label": "ملاحظات", "required": False},
]

HISTORICAL_IMPORT_ALIASES: Dict[str, Tuple[str, ...]] = {
    "customer_name": ("name", "customer", "customer_name", "client", "member", "اسم", "اسم العميل", "العميل", "المشترك"),
    "email": ("email", "mail", "e-mail", "البريد", "الايميل", "البريد الالكتروني", "البريد الإلكتروني"),
    "service": ("service", "service_key", "subscription", "plan", "الخدمة", "نوع الخدمة", "نوع الاشتراك", "الاشتراك"),
    "team_id": ("team_id", "team id", "معرف الفريق", "رقم الفريق"),
    "team_name": ("team", "team_name", "group", "الفريق", "اسم الفريق", "المجموعة"),
    "supplier_name": ("supplier", "supplier_name", "vendor", "المورد", "اسم المورد"),
    "contact_method": ("contact_method", "contact", "channel", "طريقة التواصل", "وسيلة التواصل"),
    "joined_at": ("joined_at", "start", "start_date", "subscription_start", "created_at", "تاريخ البداية", "بداية الاشتراك", "تاريخ الاشتراك"),
    "ends_at": ("ends_at", "end", "end_date", "expiry", "expire_at", "تاريخ الانتهاء", "نهاية الاشتراك", "انتهاء الاشتراك"),
    "duration_days": ("duration_days", "duration", "days", "مدة الاشتراك", "المدة", "الأيام", "ايام"),
    "amount": ("amount", "price", "sale_amount", "total", "المبلغ", "السعر", "قيمة الاشتراك", "قيمة البيع"),
    "purchase_cost": ("purchase_cost", "cost", "supplier_cost", "تكلفة الشراء", "التكلفة", "سعر الشراء"),
    "payment_method": ("payment_method", "payment", "paid_by", "method", "طريقة الدفع", "وسيلة الدفع"),
    "invoice_number": ("invoice_number", "invoice", "reference", "ref", "رقم الفاتورة", "الفاتورة", "المرجع"),
    "is_trial": ("is_trial", "trial", "unpaid", "free", "تجريبي", "غير دافع", "مجاني"),
    "paid_status": ("paid", "payment_status", "status", "حالة الدفع", "مدفوع", "الدفع"),
    "notes": ("notes", "note", "comment", "ملاحظات", "ملاحظة"),
}


def _cleanup_historical_import_previews() -> None:
    now = time.time()
    expired = [
        token
        for token, payload in _historical_import_previews.items()
        if now - float(payload.get("created_at_ts") or 0) > HISTORICAL_IMPORT_PREVIEW_TTL_SECONDS
    ]
    for token in expired:
        _historical_import_previews.pop(token, None)


def _normalize_import_header(value: Any) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[\s\-_./\\]+", "", text)
    return text


def _historical_import_auto_mapping(columns: List[str]) -> Dict[str, Any]:
    normalized_columns = {_normalize_import_header(column): column for column in columns}
    mapping: Dict[str, Any] = {}
    for field in HISTORICAL_IMPORT_FIELDS:
        field_key = field["key"]
        candidates = (field_key, *HISTORICAL_IMPORT_ALIASES.get(field_key, ()))
        selected = ""
        for alias in candidates:
            selected = normalized_columns.get(_normalize_import_header(alias), "")
            if selected:
                break
        mapping[field_key] = [selected] if field_key == "notes" and selected else selected
    return mapping


def _historical_import_options_from_form(form: Any) -> Dict[str, bool]:
    def checked(name: str) -> bool:
        if name not in form:
            return False
        return str(form.get(name) or "").strip().lower() in {"1", "true", "yes", "on"}

    return {
        "create_missing_services": checked("create_missing_services"),
        "create_missing_payment_methods": checked("create_missing_payment_methods"),
        "create_missing_contact_methods": checked("create_missing_contact_methods"),
        "create_missing_suppliers": checked("create_missing_suppliers"),
        "create_missing_teams": checked("create_missing_teams"),
        "skip_duplicates": checked("skip_duplicates"),
        "record_finance_entries": checked("record_finance_entries"),
        "create_historical_invoice_records": checked("create_historical_invoice_records"),
    }


def _historical_import_default_options() -> Dict[str, bool]:
    return {
        "create_missing_services": True,
        "create_missing_payment_methods": True,
        "create_missing_contact_methods": True,
        "create_missing_suppliers": True,
        "create_missing_teams": True,
        "skip_duplicates": True,
        "record_finance_entries": False,
        "create_historical_invoice_records": True,
    }


def _historical_import_mapping_from_form(form: Any, columns: List[str]) -> Dict[str, Any]:
    allowed = set(columns)
    mapping: Dict[str, Any] = {}
    for field in HISTORICAL_IMPORT_FIELDS:
        if field["key"] == "notes":
            raw_values = form.getlist("field__notes") if hasattr(form, "getlist") else []
            mapping["notes"] = [str(value).strip() for value in raw_values if str(value).strip() in allowed]
            continue
        raw_value = str(form.get(f"field__{field['key']}") or "").strip()
        mapping[field["key"]] = raw_value if raw_value in allowed else ""
    return mapping


def _read_historical_import_dataframe(upload: UploadFile) -> pd.DataFrame:
    filename = (upload.filename or "").strip().lower()
    content = upload.file.read()
    if not content:
        raise ValueError("empty_file")
    if filename.endswith((".xlsx", ".xls")):
        return pd.read_excel(BytesIO(content))
    if filename.endswith(".csv"):
        last_error: Optional[Exception] = None
        for encoding in ("utf-8-sig", "utf-8", "cp1256", "windows-1256"):
            try:
                return pd.read_csv(BytesIO(content), encoding=encoding)
            except Exception as exc:
                last_error = exc
        raise ValueError("invalid_csv") from last_error
    raise ValueError("unsupported_file")


def _cell_to_text(value: Any) -> str:
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except Exception:
        pass
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def _parse_import_date(value: Any) -> Optional[date]:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _cell_to_text(value)
    if not text:
        return None
    parsed = parse_iso_date(text[:10])
    if parsed:
        return parsed
    try:
        timestamp = pd.to_datetime(text, dayfirst=True, errors="coerce")
        if pd.isna(timestamp):
            return None
        return timestamp.date()
    except Exception:
        return None


def _normalize_number_text(value: Any) -> str:
    text = _cell_to_text(value)
    digits_map = str.maketrans({
        "\u0660": "0", "\u0661": "1", "\u0662": "2", "\u0663": "3", "\u0664": "4",
        "\u0665": "5", "\u0666": "6", "\u0667": "7", "\u0668": "8", "\u0669": "9",
        "\u06f0": "0", "\u06f1": "1", "\u06f2": "2", "\u06f3": "3", "\u06f4": "4",
        "\u06f5": "5", "\u06f6": "6", "\u06f7": "7", "\u06f8": "8", "\u06f9": "9",
    })
    text = text.translate(digits_map)
    text = text.replace(",", "").replace("\u060c", ".")
    text = re.sub(r"[^0-9.\-]", "", text)
    if text.count(".") > 1:
        head, *tail = text.split(".")
        text = head + "." + "".join(tail)
    return text


def _parse_import_amount(value: Any, default: float = 0.0) -> float:
    text = _normalize_number_text(value)
    if not text:
        return default
    try:
        amount = float(text)
    except Exception as exc:
        raise ValueError("invalid_amount") from exc
    if amount < 0:
        raise ValueError("invalid_amount")
    return round(amount, 2)


def _historical_import_catalogs() -> Dict[str, Any]:
    services: Dict[str, str] = {}
    for key, label, _is_team_service, _is_active in list_services(active_only=False):
        services[_normalize_import_header(key)] = key
        services[_normalize_import_header(label)] = key
    payments = {str(name or "").strip().lower(): str(name or "").strip() for name, _active in list_payment_method_options(active_only=False)}
    contacts: Dict[str, str] = {}
    for key, label, _active in list_contact_method_options(active_only=False):
        contacts[_normalize_import_header(key)] = key
        contacts[_normalize_import_header(label)] = key
    suppliers = {
        normalize_customer_name(item.get("name")): int(item.get("id") or 0)
        for item in list_suppliers(include_deleted=False)
    }
    teams: Dict[Tuple[str, str], int] = {}
    for item in fetch_team_options():
        teams[(normalize_customer_name(item.get("name")), str(item.get("service_key") or ""))] = int(item.get("id") or 0)
        teams[(normalize_customer_name(item.get("name")), "")] = int(item.get("id") or 0)
    return {"services": services, "payments": payments, "contacts": contacts, "suppliers": suppliers, "teams": teams}


def _historical_existing_invoices() -> set[str]:
    con = get_conn()
    cur = con.cursor()
    values: set[str] = set()
    cur.execute("SELECT invoice_number FROM members WHERE COALESCE(invoice_number, '') != ''")
    values.update(str(row[0] or "").strip() for row in cur.fetchall() if str(row[0] or "").strip())
    cur.execute("SELECT invoice_number FROM invoice_records WHERE COALESCE(invoice_number, '') != ''")
    values.update(str(row[0] or "").strip() for row in cur.fetchall() if str(row[0] or "").strip())
    con.close()
    return values


def _historical_existing_member_keys() -> set[Tuple[str, str, str, str, int]]:
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT
            m.name,
            COALESCE(m.email, ''),
            m.joined_at,
            COALESCE(m.service_key, COALESCE(t.service_type, '')),
            COALESCE(m.team_id, 0),
            COALESCE(m.amount, 0)
        FROM members m
        LEFT JOIN teams t ON t.id = m.team_id
        """
    )
    keys: set[Tuple[str, str, str, str, int]] = set()
    for name, email, joined_at, service_key, team_id, amount in cur.fetchall():
        amount_cents = int(round(float(amount or 0) * 100))
        keys.add((normalize_customer_name(name), str(email or "").strip().lower(), str(joined_at or "")[:10], str(service_key or ""), int(team_id or 0), amount_cents))
        keys.add((normalize_customer_name(name), "", str(joined_at or "")[:10], str(service_key or ""), int(team_id or 0), amount_cents))
    con.close()
    return keys


def _historical_import_cell(raw_row: Dict[str, Any], mapping: Dict[str, Any], field_key: str) -> Any:
    column = mapping.get(field_key) or ""
    if isinstance(column, list):
        column = column[0] if column else ""
    if not column:
        return None
    return raw_row.get(column)


def _historical_import_notes(raw_row: Dict[str, Any], mapping: Dict[str, Any]) -> str:
    columns = mapping.get("notes") or []
    if isinstance(columns, str):
        columns = [columns] if columns else []
    parts: List[str] = []
    for column in columns:
        text = _cell_to_text(raw_row.get(column))
        if text:
            parts.append(f"{column}: {text}")
    return " | ".join(parts)


def _historical_import_validate(
    payload: Dict[str, Any],
    mapping: Dict[str, Any],
    options: Dict[str, bool],
    *,
    commit: bool = False,
    request: Optional[Request] = None,
) -> Dict[str, Any]:
    raw_rows: List[Dict[str, Any]] = payload.get("rows") or []
    catalogs = _historical_import_catalogs()
    existing_invoices = _historical_existing_invoices()
    existing_member_keys = _historical_existing_member_keys()
    batch_invoices: set[str] = set()
    preview_rows: List[Dict[str, Any]] = []
    messages: List[Dict[str, Any]] = []
    created_member_ids: List[int] = []
    summary = {"total": len(raw_rows), "ready": 0, "errors": 0, "warnings": 0, "duplicates": 0, "created": 0, "skipped": 0}

    operator_id = operator_name = None
    if commit and request is not None:
        operator_id, operator_name = web_operator(request)

    for row_number, raw_row in enumerate(raw_rows, start=2):
        errors: List[str] = []
        warnings: List[str] = []
        name = _cell_to_text(_historical_import_cell(raw_row, mapping, "customer_name"))
        if not name:
            errors.append("اسم العميل مطلوب.")
        elif len(name) < 2:
            errors.append("اسم العميل قصير جدًا.")

        email_raw = _cell_to_text(_historical_import_cell(raw_row, mapping, "email"))
        email = ""
        if email_raw:
            try:
                email = validate_email(email_raw)
            except Exception:
                warnings.append("البريد الإلكتروني غير صالح وسيُترك فارغًا.")

        joined_at = _parse_import_date(_historical_import_cell(raw_row, mapping, "joined_at"))
        ends_at = _parse_import_date(_historical_import_cell(raw_row, mapping, "ends_at"))
        if not joined_at:
            errors.append("تاريخ البداية مطلوب أو غير صالح.")

        duration_days = 30
        duration_raw = _historical_import_cell(raw_row, mapping, "duration_days")
        if _cell_to_text(duration_raw):
            try:
                duration_days = parse_duration_days(_normalize_number_text(duration_raw))
            except Exception:
                errors.append("مدة الاشتراك غير صالحة.")
        elif joined_at and ends_at:
            duration_days = max((ends_at - joined_at).days, 1)
        else:
            warnings.append("لم يتم تحديد مدة الاشتراك؛ سيتم استخدام 30 يومًا.")
        if joined_at and not ends_at:
            ends_at = joined_at + timedelta(days=duration_days)

        try:
            amount = _parse_import_amount(_historical_import_cell(raw_row, mapping, "amount"), 0.0)
        except ValueError:
            amount = 0.0
            errors.append("مبلغ البيع غير صالح.")
        try:
            purchase_cost = _parse_import_amount(_historical_import_cell(raw_row, mapping, "purchase_cost"), 0.0)
        except ValueError:
            purchase_cost = 0.0
            errors.append("تكلفة الشراء غير صالحة.")

        service_raw = _cell_to_text(_historical_import_cell(raw_row, mapping, "service"))
        service_key = ""
        if service_raw:
            service_key = catalogs["services"].get(_normalize_import_header(service_raw), "")
            if not service_key:
                if options.get("create_missing_services"):
                    warnings.append(f"سيتم إنشاء خدمة جديدة: {service_raw}.")
                    if commit:
                        service_key = add_service_option(service_raw, False)
                        catalogs["services"][_normalize_import_header(service_raw)] = service_key
                else:
                    warnings.append(f"الخدمة غير موجودة ولن يتم ربطها: {service_raw}.")
        else:
            warnings.append("لم يتم تحديد الخدمة.")

        payment_raw = _cell_to_text(_historical_import_cell(raw_row, mapping, "payment_method")) or "غير محدد"
        payment_method = catalogs["payments"].get(payment_raw.lower(), payment_raw)
        if payment_method.lower() not in catalogs["payments"]:
            if options.get("create_missing_payment_methods"):
                warnings.append(f"سيتم إنشاء طريقة دفع جديدة: {payment_method}.")
                if commit:
                    add_payment_method_option(payment_method)
                    catalogs["payments"][payment_method.lower()] = payment_method
            else:
                warnings.append(f"طريقة الدفع غير موجودة: {payment_method}.")

        contact_raw = _cell_to_text(_historical_import_cell(raw_row, mapping, "contact_method"))
        contact_method = ""
        if contact_raw:
            contact_method = catalogs["contacts"].get(_normalize_import_header(contact_raw), "")
            if not contact_method:
                if options.get("create_missing_contact_methods"):
                    warnings.append(f"سيتم إنشاء طريقة تواصل جديدة: {contact_raw}.")
                    if commit:
                        contact_method = add_contact_method_option(contact_raw)
                        catalogs["contacts"][_normalize_import_header(contact_raw)] = contact_method
                else:
                    contact_method = contact_raw
                    warnings.append(f"طريقة التواصل غير موجودة وستُحفظ كنص: {contact_raw}.")

        supplier_raw = _cell_to_text(_historical_import_cell(raw_row, mapping, "supplier_name"))
        supplier_id: Optional[int] = None
        if supplier_raw:
            supplier_id = catalogs["suppliers"].get(normalize_customer_name(supplier_raw))
            if not supplier_id:
                if options.get("create_missing_suppliers"):
                    warnings.append(f"سيتم إنشاء مورد جديد: {supplier_raw}.")
                    if commit:
                        supplier_id = create_or_reuse_supplier(supplier_raw)
                        catalogs["suppliers"][normalize_customer_name(supplier_raw)] = supplier_id
                else:
                    warnings.append(f"المورد غير موجود ولن يتم ربطه: {supplier_raw}.")

        team_id = to_int(_cell_to_text(_historical_import_cell(raw_row, mapping, "team_id")), 0)
        historical_team_id = team_id
        team_name = _cell_to_text(_historical_import_cell(raw_row, mapping, "team_name"))
        if team_name:
            team_id = 0
            team_key = (normalize_customer_name(team_name), service_key)
            team_id = int(catalogs["teams"].get(team_key) or catalogs["teams"].get((normalize_customer_name(team_name), "")) or 0)
            if not team_id:
                if options.get("create_missing_teams") and joined_at and ends_at:
                    warnings.append(f"سيتم إنشاء فريق تاريخي: {team_name}.")
                    if commit:
                        team_id = add_team(
                            team_name,
                            joined_at,
                            ends_at,
                            notes="HISTORICAL_IMPORT",
                            service_type=service_key or None,
                            team_cost=purchase_cost or None,
                            supplier_id=supplier_id,
                        )
                        catalogs["teams"][(normalize_customer_name(team_name), service_key)] = team_id
                else:
                    warnings.append(f"الفريق غير موجود ولن يتم ربطه: {team_name}.")
        elif team_id:
            team = fetch_team_row(team_id)
            if not team:
                warnings.append(f"معرف الفريق التاريخي #{historical_team_id} غير موجود في النظام الحالي، ولن يتم ربط الصف بفريق.")
                team_id = 0

        invoice_number = _cell_to_text(_historical_import_cell(raw_row, mapping, "invoice_number"))
        if invoice_number:
            if invoice_number in existing_invoices or invoice_number in batch_invoices:
                errors.append(f"رقم الفاتورة/المرجع مكرر: {invoice_number}.")
            batch_invoices.add(invoice_number)

        trial_flag = 0
        trial_value = parse_member_unpaid_status(_historical_import_cell(raw_row, mapping, "is_trial"))
        paid_value = parse_member_paid_status(_historical_import_cell(raw_row, mapping, "paid_status"))
        if trial_value is True or paid_value is False:
            trial_flag = 1
        elif trial_value is False or paid_value is True:
            trial_flag = 0
        elif amount <= 0:
            trial_flag = 1

        duplicate = False
        if joined_at:
            amount_cents = int(round(float(amount or 0) * 100))
            duplicate_key = (normalize_customer_name(name), email.lower(), joined_at.isoformat(), service_key, int(team_id or 0), amount_cents)
            fallback_duplicate_key = (normalize_customer_name(name), "", joined_at.isoformat(), service_key, int(team_id or 0), amount_cents)
            duplicate = duplicate_key in existing_member_keys or fallback_duplicate_key in existing_member_keys
            if duplicate:
                summary["duplicates"] += 1
                if options.get("skip_duplicates"):
                    warnings.append("يوجد سجل مشابه وسيتم تخطيه عند التأكيد.")
                else:
                    warnings.append("يوجد سجل مشابه، وسيتم استيراده لأن خيار التخطي غير مفعل.")

        notes = _historical_import_notes(raw_row, mapping)
        row_status = "error" if errors else ("skipped" if duplicate and options.get("skip_duplicates") else "ready")
        if errors:
            summary["errors"] += 1
        elif row_status == "skipped":
            summary["skipped"] += 1
        else:
            summary["ready"] += 1
        if warnings:
            summary["warnings"] += 1

        for message in errors:
            messages.append({"row": row_number, "type": "error", "text": message})
        for message in warnings:
            messages.append({"row": row_number, "type": "warning", "text": message})

        mapped_row = {
            "row": row_number,
            "status": row_status,
            "customer_name": name,
            "email": email,
            "service_key": service_key,
            "service_label": get_service_label(service_key) if service_key else (service_raw or "-"),
            "team_id": team_id,
            "team_name": team_name,
            "supplier_id": supplier_id,
            "supplier_name": supplier_raw,
            "joined_at": joined_at.isoformat() if joined_at else "",
            "ends_at": ends_at.isoformat() if ends_at else "",
            "duration_days": duration_days,
            "amount": amount,
            "purchase_cost": purchase_cost,
            "payment_method": payment_method,
            "contact_method": contact_method,
            "invoice_number": invoice_number,
            "is_trial": trial_flag,
            "notes": notes,
        }
        preview_rows.append(mapped_row)

        if commit and row_status == "ready" and joined_at:
            collected_amount = amount if options.get("record_finance_entries") and amount > 0 and not trial_flag else 0
            member_id = add_member(
                team_id=team_id or None,
                service_key=service_key or None,
                name=name,
                email=email,
                joined_at=joined_at,
                amount=amount,
                payment_method=payment_method,
                contact_method=contact_method or None,
                role="Member",
                is_trial=trial_flag,
                duration_days=duration_days,
                initial_collected_amount=collected_amount,
                purchase_cost=purchase_cost if purchase_cost > 0 and not team_id else None,
                supplier_id=supplier_id if supplier_id and not team_id else None,
            )
            if collected_amount > 0:
                add_member_sale_entry(
                    member_id=member_id,
                    amount=collected_amount,
                    payment_method=payment_method,
                    created_at=f"{joined_at.isoformat()}T00:00:00",
                    note=f"historical_import,row={row_number}",
                    admin_id=operator_id,
                    admin_name=operator_name,
                )
            if invoice_number:
                set_member_invoice_number(member_id, invoice_number)
                if options.get("create_historical_invoice_records"):
                    record_invoice(
                        member_id=member_id,
                        invoice_number=invoice_number,
                        invoice_kind="sale",
                        amount=amount,
                        payment_method=payment_method,
                        duration_days=duration_days,
                        period_start=joined_at,
                        period_end=ends_at,
                        email_to=email,
                        file_name=None,
                        source_context="historical_import",
                        sent_email=False,
                    )
            existing_member_keys.add((normalize_customer_name(name), email.lower(), joined_at.isoformat(), service_key, int(team_id or 0), int(round(float(amount or 0) * 100))))
            if invoice_number:
                existing_invoices.add(invoice_number)
            created_member_ids.append(member_id)
            summary["created"] += 1
            if notes:
                log_activity(
                    operator_id or 0,
                    operator_name or "system",
                    "historical_import_note",
                    "member",
                    str(member_id),
                    f"row={row_number}, notes={notes[:500]}",
                )

    if commit and request is not None and summary["created"]:
        operator_id, operator_name = web_operator(request)
        log_activity(
            operator_id,
            operator_name,
            "historical_import_completed",
            "member",
            None,
            f"historical_import,count={summary['created']}, skipped={summary['skipped']}, warnings={summary['warnings']}",
        )

    return {
        "summary": summary,
        "messages": messages[:200],
        "preview_rows": preview_rows[:50],
        "created_member_ids": created_member_ids,
        "has_blocking_errors": summary["errors"] > 0,
    }


def _historical_import_template_context(
    request: Request,
    *,
    token: str = "",
    payload: Optional[Dict[str, Any]] = None,
    mapping: Optional[Dict[str, Any]] = None,
    options: Optional[Dict[str, bool]] = None,
    validation: Optional[Dict[str, Any]] = None,
    result: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    payload = payload or {}
    return {
        "import_fields": HISTORICAL_IMPORT_FIELDS,
        "import_token": token,
        "import_payload": payload,
        "import_columns": payload.get("columns") or [],
        "import_mapping": mapping or {},
        "import_options": options or _historical_import_default_options(),
        "import_validation": validation,
        "import_result": result,
    }


def members_page_context(
    *,
    page: int = 1,
    team_id: str = "",
    service_key: str = "",
    status: str = "",
    is_trial: str = "",
    search_text: str = "",
    sort_by: str = "newest",
    edit_member: Optional[Dict[str, Any]] = None,
    selected_member: Optional[Dict[str, Any]] = None,
    selected_invoice_number: str = "",
    return_to: str = "",
    add_member_page: bool = False,
) -> Dict[str, Any]:
    selected_payment_status = normalize_member_payment_status_filter(is_trial)
    needs_members_list = not edit_member and not selected_member and not add_member_page
    if needs_members_list:
        members_data = fetch_filtered_members(
            team_id=team_id,
            service_key=service_key,
            status=status,
            is_trial=selected_payment_status,
            search_text=search_text,
            sort_by=sort_by,
            page=page,
        )
    else:
        normalized_sort = normalize_sort_choice(sort_by, MEMBER_SORT_OPTIONS, "newest")
        members_data = {
            "items": [],
            "total": 0,
            "pages": 1,
            "page": max(page, 1),
            "page_links": [max(page, 1)],
            "sort_by": normalized_sort,
        }
    members_all_total = query_members_page(page=1, per_page=1)["total"] if needs_members_list else 0
    invoice_files = _scan_invoice_files() if members_data["items"] else {}
    invoices_by_member = list_member_invoices_map([int(member.get("id") or 0) for member in members_data["items"]]) if members_data["items"] else {}
    currency = get_currency() if members_data["items"] else None
    for member in members_data["items"]:
        member["invoice_modal"] = fetch_member_invoice_modal_data(
            member,
            invoice_files=invoice_files,
            invoices_by_member=invoices_by_member,
            currency=currency,
        )
    customer_group = fetch_customer_group(
        int(selected_member["id"]),
        selected_invoice_number=selected_invoice_number,
    ) if selected_member else None
    safe_return_to = normalize_context_return_to(return_to)
    selected_member_id = int(selected_member["id"]) if selected_member else 0
    selected_member_context_url = ""
    if selected_member_id:
        selected_member_context_url = "/members" + build_query_string(
            page=members_data["page"],
            team_id=team_id,
            service_key=service_key,
            status=status,
            is_trial=selected_payment_status,
            search_text=search_text,
            sort_by=members_data["sort_by"],
            selected_member_id=selected_member_id,
            selected_invoice_number=selected_invoice_number,
        ) + "#selected-member-card"
    return {
        "members": members_data["items"],
        "members_all_total": members_all_total,
        "members_total": members_data["total"],
        "members_pages": members_data["pages"],
        "members_page": members_data["page"],
        "members_links": members_data["page_links"],
        "teams": fetch_team_options(),
        "supplier_options": fetch_supplier_options(),
        "payment_methods": payment_method_options(),
        "contact_methods": [(key, label) for key, label, _is_active in list_contact_method_options(active_only=True)],
        "service_options": all_service_options(),
        "duration_options": get_duration_options(),
        "default_price": get_default_price(),
        "selected_team_id": team_id,
        "selected_service_key": service_key,
        "selected_status": status,
        "selected_is_trial": selected_payment_status,
        "selected_search_text": search_text,
        "selected_sort_by": members_data["sort_by"],
        "sort_options": MEMBER_SORT_OPTIONS,
        "members_query": build_query_string(
            page=members_data["page"],
            team_id=team_id,
            service_key=service_key,
            status=status,
            is_trial=selected_payment_status,
            search_text=search_text,
            sort_by=members_data["sort_by"],
        ),
        "edit_member": edit_member,
        "selected_member": selected_member,
        "selected_member_customer": customer_group,
        "selected_member_invoices": customer_group["invoices"] if customer_group else [],
        "selected_member_invoice": customer_group["selected_invoice"] if customer_group else None,
        "selected_invoice_number": selected_invoice_number,
        "detail_return_to": selected_member_context_url,
        "detail_context_return_to": safe_return_to,
        "detail_context_url": selected_member_context_url,
        "add_member_page": add_member_page,
        "current_balance": net_balance(),
    }


def customers_page_context(
    *,
    page: int = 1,
    search_text: str = "",
    sort_by: str = "latest_activity",
    selected_customer: Optional[Dict[str, Any]] = None,
    selected_invoice_number: str = "",
    return_to: str = "",
    edit_customer: Optional[Dict[str, Any]] = None,
    bulk_email_preview: Optional[Dict[str, Any]] = None,
    bulk_email_form: Optional[Dict[str, str]] = None,
    bulk_email_notice: Optional[Dict[str, str]] = None,
    bulk_email_job: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    needs_customers_list = not selected_customer and not edit_customer
    if needs_customers_list:
        customers_data = fetch_paginated_customers(
            page=page,
            search_text=search_text,
            sort_by=sort_by,
        )
    else:
        normalized_sort = normalize_sort_choice(sort_by, CUSTOMER_SORT_OPTIONS, "latest_activity")
        customers_data = {
            "items": [],
            "total": 0,
            "pages": 1,
            "page": max(page, 1),
            "page_links": [max(page, 1)],
            "sort_by": normalized_sort,
        }
    selected_customer_group = None
    if selected_customer:
        selected_customer_group = fetch_customer_group_by_id(int(selected_customer["id"]), selected_invoice_number=selected_invoice_number)
    bulk_email_recipients = collect_member_email_recipients() if not edit_customer and not selected_customer else {"count": 0, "missing_count": 0, "invalid_count": 0}
    safe_return_to = normalize_context_return_to(return_to)
    return {
        "customers": customers_data["items"],
        "customers_total": customers_data["total"],
        "customers_pages": customers_data["pages"],
        "customers_page": customers_data["page"],
        "customers_links": customers_data["page_links"],
        "customers_query": build_query_string(
            page=customers_data["page"],
            search_text=search_text,
            sort_by=customers_data["sort_by"],
        ),
        "selected_customer": selected_customer,
        "selected_customer_group": selected_customer_group,
        "selected_customer_invoices": selected_customer_group["invoices"] if selected_customer_group else [],
        "selected_customer_invoice": selected_customer_group["selected_invoice"] if selected_customer_group else None,
        "selected_invoice_number": selected_invoice_number,
        "detail_context_return_to": safe_return_to,
        "edit_customer": edit_customer,
        "selected_customer_search_text": search_text,
        "selected_sort_by": customers_data["sort_by"],
        "sort_options": CUSTOMER_SORT_OPTIONS,
        "bulk_email_recipients_count": bulk_email_recipients["count"],
        "bulk_email_missing_count": bulk_email_recipients["missing_count"],
        "bulk_email_invalid_count": bulk_email_recipients["invalid_count"],
        "bulk_email_duplicate_count": bulk_email_recipients.get("duplicate_count", 0),
        "bulk_email_preview": bulk_email_preview,
        "bulk_email_form": bulk_email_form or {"subject": "", "message_body": ""},
        "bulk_email_notice": bulk_email_notice,
        "bulk_email_job": bulk_email_job,
    }


def suppliers_page_context(
    *,
    page: int = 1,
    search_text: str = "",
    sort_by: str = "latest_activity",
    selected_supplier: Optional[Dict[str, Any]] = None,
    edit_supplier: Optional[Dict[str, Any]] = None,
    return_to: str = "",
    add_supplier_page: bool = False,
) -> Dict[str, Any]:
    needs_suppliers_list = not selected_supplier and not edit_supplier and not add_supplier_page
    if needs_suppliers_list:
        suppliers_data = fetch_paginated_suppliers(
            page=page,
            search_text=search_text,
            sort_by=sort_by,
        )
    else:
        normalized_sort = normalize_sort_choice(sort_by, SUPPLIER_SORT_OPTIONS, "latest_activity")
        suppliers_data = {
            "items": [],
            "total": 0,
            "pages": 1,
            "page": max(page, 1),
            "page_links": [max(page, 1)],
            "sort_by": normalized_sort,
        }
    safe_return_to = normalize_context_return_to(return_to)
    selected_supplier_context_url = ""
    if selected_supplier:
        selected_supplier_context_url = f"/suppliers/{int(selected_supplier['id'])}" + build_query_string(
            page=suppliers_data["page"],
            search_text=search_text,
            sort_by=suppliers_data["sort_by"],
        ) + "#selected-supplier-card"
    return {
        "suppliers": suppliers_data["items"],
        "suppliers_total": suppliers_data["total"],
        "suppliers_pages": suppliers_data["pages"],
        "suppliers_page": suppliers_data["page"],
        "suppliers_links": suppliers_data["page_links"],
        "suppliers_query": build_query_string(
            page=suppliers_data["page"],
            search_text=search_text,
            sort_by=suppliers_data["sort_by"],
        ),
        "selected_supplier": selected_supplier,
        "edit_supplier": edit_supplier,
        "detail_context_return_to": safe_return_to,
        "supplier_context_url": selected_supplier_context_url,
        "add_supplier_page": add_supplier_page,
        "selected_search_text": search_text,
        "selected_sort_by": suppliers_data["sort_by"],
        "sort_options": SUPPLIER_SORT_OPTIONS,
        "contact_methods": [(key, label) for key, label, _is_active in list_contact_method_options(active_only=True)],
    }


def teams_page_context(
    *,
    page: int = 1,
    service_key: str = "",
    status: str = "",
    search_text: str = "",
    sort_by: str = "newest",
    edit_team: Optional[Dict[str, Any]] = None,
    selected_team: Optional[Dict[str, Any]] = None,
    return_to: str = "",
    add_team_page: bool = False,
) -> Dict[str, Any]:
    teams_data = fetch_paginated_teams(page=page, service_key=service_key, status=status, search_text=search_text, sort_by=sort_by)
    safe_return_to = normalize_context_return_to(return_to)
    selected_team_base_url = ""
    selected_team_context_url = ""
    if selected_team:
        selected_team_base_url = f"/teams/{int(selected_team['id'])}" + build_query_string(
            page=teams_data["page"],
            service_key=service_key,
            status=status,
            search_text=search_text,
            sort_by=teams_data["sort_by"],
        )
        selected_team_context_url = selected_team_base_url + "#selected-team-card"
    return {
        "teams": teams_data["items"],
        "teams_total": teams_data["total"],
        "teams_pages": teams_data["pages"],
        "teams_page": teams_data["page"],
        "teams_links": teams_data["page_links"],
        "teams_query": build_query_string(page=teams_data["page"], service_key=service_key, status=status, search_text=search_text, sort_by=teams_data["sort_by"]),
        "services": team_service_options(),
        "supplier_options": fetch_supplier_options(),
        "edit_team": edit_team,
        "selected_team": selected_team,
        "detail_context_return_to": safe_return_to,
        "team_context_url": selected_team_context_url,
        "team_base_url": selected_team_base_url,
        "add_team_page": add_team_page,
        "selected_team_service": service_key,
        "selected_team_status": status,
        "selected_team_search_text": search_text,
        "selected_sort_by": teams_data["sort_by"],
        "sort_options": TEAM_SORT_OPTIONS,
        "current_balance": net_balance(),
    }


def withdrawals_page_context(
    *,
    page: int = 1,
    op_type: str = "",
    search_text: str = "",
    sort_by: str = "newest",
    edit_withdrawal: Optional[Dict[str, Any]] = None,
    edit_deposit: Optional[Dict[str, Any]] = None,
    add_withdrawal_page: bool = False,
    add_deposit_page: bool = False,
) -> Dict[str, Any]:
    withdrawals_data = fetch_paginated_withdrawals(page=page, op_type=op_type, search_text=search_text, sort_by=sort_by)
    return {
        "withdrawals": withdrawals_data["items"],
        "withdrawals_total": withdrawals_data["total"],
        "withdrawals_pages": withdrawals_data["pages"],
        "withdrawals_page": withdrawals_data["page"],
        "withdrawals_links": withdrawals_data["page_links"],
        "withdrawals_query": build_query_string(page=withdrawals_data["page"], op_type=op_type, search_text=search_text, sort_by=withdrawals_data["sort_by"]),
        "admins": admin_choices(),
        "edit_withdrawal": edit_withdrawal,
        "edit_deposit": edit_deposit,
        "add_withdrawal_page": add_withdrawal_page,
        "add_deposit_page": add_deposit_page,
        "selected_operation_type": op_type,
        "selected_operation_type_label": FINANCE_OPERATION_TYPE_LABELS.get(op_type, op_type),
        "operation_type_options": FINANCE_OPERATION_TYPE_OPTIONS,
        "selected_operation_search": search_text,
        "selected_sort_by": withdrawals_data["sort_by"],
        "sort_options": WITHDRAWAL_SORT_OPTIONS,
        "finance_summary": {
            "balance": net_balance(),
            "total_withdrawals": total_withdrawals_amount(),
            "total_deposits": total_deposits_amount(),
            "total_sales": total_sales_amount(),
            "total_renewals": total_renewals_amount(),
        },
    }


def render_template(request: Request, name: str, title: str, **context: Any) -> HTMLResponse:
    return templates.TemplateResponse(request=request, name=name, context=base_context(request, title, **context))


def get_platform_conn():
    if not PLATFORM_DSN:
        raise RuntimeError("PLATFORM_DSN is not configured")
    if psycopg is None:
        raise RuntimeError("psycopg is required for platform admin features")
    return psycopg.connect(PLATFORM_DSN)


def platform_local_mode_enabled() -> bool:
    return not bool((PLATFORM_DSN or "").strip())


def get_platform_sqlite_conn() -> sqlite3.Connection:
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def local_platform_now_iso() -> str:
    return now_local().isoformat(timespec="seconds")


def local_platform_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value in (None, "", 0, "0", "false", "False"):
        return False
    return True


def local_platform_primary_store() -> Dict[str, Any]:
    created_at = local_platform_now_iso()
    owner_email = get_store_email() or get_notification_email() or get_sender_email() or ""
    return {
        "id": 1,
        "store_key": DEFAULT_STORE_KEY,
        "slug": DEFAULT_STORE_KEY,
        "display_name": get_store_name() or APP_TITLE,
        "legal_name": get_store_name() or APP_TITLE,
        "status": "active",
        "currency_code": get_currency() or DEFAULT_CURRENCY,
        "owner_name": "",
        "owner_email": owner_email,
        "owner_phone": get_contact_phone() or get_contact_whatsapp() or "",
        "notes": "تشغيل محلي على SQLite",
        "created_at": created_at,
        "primary_host": "localhost",
        "plan_code": "founder",
        "subscription_status": "active",
        "recurring_fee": 0,
        "renews_at": "",
        "expires_at": "",
    }


def local_platform_snapshot(store: Dict[str, Any]) -> Dict[str, Any]:
    con = get_conn()
    try:
        cur = con.cursor()
        cur.execute("SELECT COUNT(*) FROM members")
        members_count = int(cur.fetchone()[0] or 0)
        cur.execute("SELECT COUNT(*) FROM teams")
        teams_count = int(cur.fetchone()[0] or 0)
        cur.execute("SELECT MAX(last_login_at) FROM bot_users WHERE COALESCE(web_enabled, 0) = 1")
        last_login_at = (cur.fetchone() or [None])[0]
    finally:
        con.close()
    email_enabled = email_notifications_enabled()
    resolved_mail = resolved_email_delivery_config()
    smtp_ready = bool(email_enabled and resolved_mail.get("configured"))
    mail_health = {
        "ok": smtp_ready,
        "label": "يعمل" if smtp_ready else "غير مهيأ",
        "details": (
            f"الإرسال مضبوط عبر {resolved_mail.get('host') or '-'} من {resolved_mail.get('from_email') or '-'}"
            if smtp_ready
            else "إعدادات البريد غير مكتملة في التشغيل المحلي."
        ),
        "configured": smtp_ready,
        "source": resolved_mail.get("source") or "store",
        "from_email": resolved_mail.get("from_email") or "",
        "failed_recently": False,
    }
    bot_enabled = local_platform_bool(get_setting("telegram_bot_enabled", "0"))
    bot_health = {
        "ok": bot_enabled,
        "label": "يعمل" if bot_enabled else "غير مربوط",
        "details": (
            f"الخدمة: {get_setting('telegram_bot_process_key', 'local-bot')}"
            if bot_enabled
            else "لم يتم ربط بوت تيليجرام لهذا التشغيل المحلي."
        ),
        "configured": bot_enabled,
        "service_ok": bot_enabled,
        "runtime": {},
    }
    db_health = {"ok": True, "message": f"قاعدة SQLite المحلية: {DB_PATH}"}
    needs_attention: List[str] = []
    if not mail_health["ok"]:
        needs_attention.append("البريد غير مهيأ")
    if not bot_health["ok"]:
        needs_attention.append("البوت غير مربوط")
    return {
        "db_health": db_health,
        "mail_health": mail_health,
        "bot_health": bot_health,
        "members_count": members_count,
        "teams_count": teams_count,
        "last_login_at": last_login_at,
        "last_login_at_label": format_platform_datetime(last_login_at),
        "subscription_due_soon": False,
        "needs_attention": needs_attention,
    }


def platform_admin_setup_error() -> Optional[str]:
    if platform_local_mode_enabled():
        return None
    if not PLATFORM_DSN:
        return "إعداد `PLATFORM_DSN` غير موجود في ملف `.env`، لذلك دخول مدير المنصة غير متاح حاليًا."
    if psycopg is None:
        return "حزمة `psycopg` غير مثبتة، لذلك خصائص مدير المنصة غير متاحة حاليًا."
    return None


def platform_admin_session(request: Request) -> Optional[Dict[str, Any]]:
    admin_id = request.session.get("platform_admin_id")
    username = request.session.get("platform_admin_username")
    if not admin_id or not username:
        return None
    return {
        "id": int(admin_id),
        "username": str(username),
        "display_name": str(request.session.get("platform_admin_display_name") or username),
        "role": str(request.session.get("platform_admin_role") or "super_admin"),
        "force_password_change": bool(request.session.get("platform_admin_force_password_change")),
    }


def require_platform_admin(request: Request) -> Optional[RedirectResponse]:
    admin = platform_admin_session(request)
    if admin:
        if admin.get("force_password_change") and request.url.path != "/platform-admin/account/password":
            flash(request, "error", "يجب تغيير كلمة مرور مدير المنصة قبل متابعة الاستخدام.")
            return RedirectResponse(url="/platform-admin/account/password", status_code=303)
        return None
    flash(request, "error", "سجل دخول مدير المنصة أولًا.")
    return RedirectResponse(url="/platform-admin/login", status_code=303)


def get_platform_admin_record(username: str) -> Optional[Dict[str, Any]]:
    if platform_local_mode_enabled():
        with get_platform_sqlite_conn() as con:
            cur = con.cursor()
            cur.execute(
                """
                SELECT id, username, display_name, role, is_active, last_login_at, password_hash,
                       failed_login_attempts, locked_until, force_password_change, last_login_ip,
                       password_changed_at
                FROM platform_admins
                WHERE LOWER(username) = LOWER(?)
                LIMIT 1
                """,
                (username.strip(),),
            )
            row = cur.fetchone()
        if not row:
            return None
        return {
            "id": int(row[0]),
            "username": str(row[1]),
            "display_name": str(row[2]),
            "role": str(row[3]),
            "is_active": bool(row[4]),
            "last_login_at": row[5],
            "password_hash": row[6],
            "failed_login_attempts": int(row[7] or 0),
            "locked_until": row[8],
            "force_password_change": bool(row[9]),
            "last_login_ip": row[10] or "",
            "password_changed_at": row[11],
        }
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT
                    id,
                    username,
                    display_name,
                    role,
                    is_active,
                    last_login_at,
                    password_hash,
                    failed_login_attempts,
                    locked_until,
                    force_password_change,
                    last_login_ip,
                    password_changed_at
                FROM platform_admins
                WHERE LOWER(username) = LOWER(%s)
                LIMIT 1
                """,
                (username.strip(),),
            )
            row = cur.fetchone()
    if not row:
        return None
    return {
        "id": int(row[0]),
        "username": str(row[1]),
        "display_name": str(row[2]),
        "role": str(row[3]),
        "is_active": bool(row[4]),
        "last_login_at": row[5],
        "password_hash": row[6],
        "failed_login_attempts": int(row[7] or 0),
        "locked_until": row[8],
        "force_password_change": bool(row[9]),
        "last_login_ip": row[10] or "",
        "password_changed_at": row[11],
    }


def ensure_platform_security_schema() -> None:
    if platform_local_mode_enabled():
        with get_platform_sqlite_conn() as con:
            cur = con.cursor()
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS platform_admins (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL DEFAULT '',
                    role TEXT NOT NULL DEFAULT 'super_admin',
                    is_active INTEGER NOT NULL DEFAULT 1,
                    last_login_at TEXT,
                    password_hash TEXT,
                    failed_login_attempts INTEGER NOT NULL DEFAULT 0,
                    locked_until TEXT,
                    force_password_change INTEGER NOT NULL DEFAULT 0,
                    last_login_ip TEXT,
                    password_changed_at TEXT,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS platform_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS platform_audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    actor_type TEXT NOT NULL DEFAULT 'platform_admin',
                    actor_identifier TEXT NOT NULL,
                    action_key TEXT NOT NULL,
                    store_id INTEGER,
                    details TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            con.commit()
        return
    if not PLATFORM_DSN:
        return
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute("ALTER TABLE platform_admins ADD COLUMN IF NOT EXISTS password_hash TEXT")
            cur.execute("ALTER TABLE platform_admins ADD COLUMN IF NOT EXISTS failed_login_attempts INTEGER NOT NULL DEFAULT 0")
            cur.execute("ALTER TABLE platform_admins ADD COLUMN IF NOT EXISTS locked_until TIMESTAMPTZ")
            cur.execute("ALTER TABLE platform_admins ADD COLUMN IF NOT EXISTS force_password_change BOOLEAN NOT NULL DEFAULT FALSE")
            cur.execute("ALTER TABLE platform_admins ADD COLUMN IF NOT EXISTS last_login_ip TEXT")
            cur.execute("ALTER TABLE platform_admins ADD COLUMN IF NOT EXISTS password_changed_at TIMESTAMPTZ")
            cur.execute("ALTER TABLE platform_admins ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()")
        con.commit()


def bootstrap_platform_admin_passwords() -> None:
    if platform_local_mode_enabled():
        ensure_platform_security_schema()
        username = (WEB_BOOTSTRAP_USERNAME or "admin").strip().lower() or "admin"
        display_name = "مدير المنصة"
        con = get_conn()
        try:
            cur = con.cursor()
            cur.execute(
                "SELECT name FROM bot_users WHERE role='admin' AND COALESCE(is_active, 1)=1 ORDER BY user_id ASC LIMIT 1"
            )
            row = cur.fetchone()
            if row and row[0]:
                display_name = str(row[0])
        finally:
            con.close()
        with get_platform_sqlite_conn() as con:
            cur = con.cursor()
            cur.execute(
                "SELECT id, password_hash FROM platform_admins WHERE LOWER(username)=LOWER(?) LIMIT 1",
                (username,),
            )
            existing = cur.fetchone()
            password_hash_value = existing[1] if existing else ""
            if not password_hash_value and WEB_BOOTSTRAP_PASSWORD:
                password_hash_value = hash_password(WEB_BOOTSTRAP_PASSWORD)
            if existing:
                cur.execute(
                    """
                    UPDATE platform_admins
                    SET display_name=?, role='super_admin', is_active=1,
                        password_hash=COALESCE(NULLIF(password_hash, ''), ?),
                        updated_at=?
                    WHERE id=?
                    """,
                    (display_name, password_hash_value or None, local_platform_now_iso(), int(existing[0])),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO platform_admins
                    (username, display_name, role, is_active, password_hash, failed_login_attempts, force_password_change, updated_at)
                    VALUES (?, ?, 'super_admin', 1, ?, 0, 0, ?)
                    """,
                    (username, display_name, password_hash_value or "", local_platform_now_iso()),
                )
            con.commit()
        return
    if not PLATFORM_DSN:
        return
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute("SELECT id, username FROM platform_admins WHERE password_hash IS NULL OR password_hash = ''")
            pending = [(int(row[0]), str(row[1])) for row in cur.fetchall()]
    bootstrap_hash = ""
    if WEB_BOOTSTRAP_PASSWORD:
        try:
            bootstrap_hash = hash_password(WEB_BOOTSTRAP_PASSWORD)
        except ValueError:
            bootstrap_hash = ""
    for admin_id, username in pending:
        password_hash_value = bootstrap_hash
        if not password_hash_value:
            store_user = get_web_user_by_username(username)
            if not store_user or not store_user[5]:
                continue
            password_hash_value = store_user[5]
        with get_platform_conn() as con:
            with con.cursor() as cur:
                cur.execute(
                    """
                    UPDATE platform_admins
                    SET password_hash = %s,
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    (password_hash_value, admin_id),
                )
            con.commit()


def set_platform_admin_password(admin_id: int, password_hash_value: str, force_password_change: bool = False) -> None:
    if platform_local_mode_enabled():
        with get_platform_sqlite_conn() as con:
            cur = con.cursor()
            cur.execute(
                """
                UPDATE platform_admins
                SET password_hash=?,
                    failed_login_attempts=0,
                    locked_until=NULL,
                    force_password_change=?,
                    password_changed_at=?,
                    updated_at=?
                WHERE id=?
                """,
                (
                    password_hash_value,
                    1 if force_password_change else 0,
                    local_platform_now_iso(),
                    local_platform_now_iso(),
                    admin_id,
                ),
            )
            con.commit()
        return
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                UPDATE platform_admins
                SET password_hash = %s,
                    failed_login_attempts = 0,
                    locked_until = NULL,
                    force_password_change = %s,
                    password_changed_at = NOW(),
                    updated_at = NOW()
                WHERE id = %s
                """,
                (password_hash_value, force_password_change, admin_id),
            )
        con.commit()


def authenticate_platform_admin(username: str, password: str, login_ip: str = "") -> tuple[Optional[Dict[str, Any]], str]:
    admin = get_platform_admin_record(username)
    if not admin:
        record_platform_audit((username or "").strip() or "unknown", "platform_login_failed", None, {"status": "invalid_credentials", "ip": login_ip})
        return None, "invalid_credentials"
    if not admin["is_active"]:
        record_platform_audit(admin["username"], "platform_login_failed", None, {"status": "inactive_admin", "ip": login_ip})
        return None, "inactive_admin"
    locked_until = admin.get("locked_until")
    if not isinstance(locked_until, datetime) and locked_until:
        try:
            locked_until = datetime.fromisoformat(str(locked_until).replace("Z", "+00:00"))
        except Exception:
            locked_until = None
    if isinstance(locked_until, datetime) and locked_until > now_local():
        record_platform_audit(admin["username"], "platform_login_failed", None, {"status": "account_locked", "ip": login_ip})
        return None, "account_locked"
    password_hash_value = admin.get("password_hash")
    if not password_hash_value or not verify_password(password, password_hash_value):
        attempts = int(admin.get("failed_login_attempts") or 0) + 1
        lock_until = None
        if attempts >= 5:
            lock_until = now_local() + timedelta(minutes=15)
            attempts = 0
        if platform_local_mode_enabled():
            with get_platform_sqlite_conn() as con:
                cur = con.cursor()
                cur.execute(
                    """
                    UPDATE platform_admins
                    SET failed_login_attempts = ?,
                        locked_until = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        attempts,
                        lock_until.isoformat(timespec="seconds") if isinstance(lock_until, datetime) else None,
                        local_platform_now_iso(),
                        admin["id"],
                    ),
                )
                con.commit()
        else:
            with get_platform_conn() as con:
                with con.cursor() as cur:
                    cur.execute(
                        """
                        UPDATE platform_admins
                        SET failed_login_attempts = %s,
                            locked_until = %s,
                            updated_at = NOW()
                        WHERE id = %s
                        """,
                        (attempts, lock_until, admin["id"]),
                    )
                con.commit()
        record_platform_audit(admin["username"], "platform_login_failed", None, {"status": "invalid_credentials", "ip": login_ip})
        return None, "invalid_credentials"
    if platform_local_mode_enabled():
        now_iso = local_platform_now_iso()
        with get_platform_sqlite_conn() as con:
            cur = con.cursor()
            cur.execute(
                """
                UPDATE platform_admins
                SET failed_login_attempts = 0,
                    locked_until = NULL,
                    last_login_at = ?,
                    last_login_ip = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (now_iso, (login_ip or "").strip(), now_iso, admin["id"]),
            )
            con.commit()
    else:
        with get_platform_conn() as con:
            with con.cursor() as cur:
                cur.execute(
                    """
                    UPDATE platform_admins
                    SET failed_login_attempts = 0,
                        locked_until = NULL,
                        last_login_at = NOW(),
                        last_login_ip = %s,
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    ((login_ip or "").strip(), admin["id"]),
                )
            con.commit()
    return get_platform_admin_record(username), "ok"


def record_platform_audit(actor: str, action_key: str, store_id: Optional[int] = None, details: Optional[Dict[str, Any]] = None) -> None:
    if platform_local_mode_enabled():
        with get_platform_sqlite_conn() as con:
            cur = con.cursor()
            cur.execute(
                """
                INSERT INTO platform_audit_logs (actor_type, actor_identifier, action_key, store_id, details, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    "platform_admin",
                    actor,
                    action_key,
                    store_id,
                    json.dumps(details or {}, ensure_ascii=False),
                    local_platform_now_iso(),
                ),
            )
            con.commit()
        return
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                INSERT INTO platform_audit_logs (actor_type, actor_identifier, action_key, store_id, details)
                VALUES (%s, %s, %s, %s, %s::jsonb)
                """,
                ("platform_admin", actor, action_key, store_id, json.dumps(details or {}, ensure_ascii=False)),
            )
        con.commit()


PLAN_LABELS = {
    "starter": "أساسية",
    "founder": "انطلاقة",
    "growth": "نمو",
    "enterprise": "مؤسسية",
}

SUBSCRIPTION_STATUS_LABELS = {
    "trial": "تجريبي",
    "active": "نشط",
    "past_due": "متأخر",
    "expired": "منتهي",
    "cancelled": "ملغي",
}

STORE_STATUS_LABELS = {
    "draft": "مسودة",
    "active": "نشط",
    "suspended": "موقوف",
}

PLATFORM_AUDIT_LABELS = {
    "platform_login": "تسجيل دخول مدير المنصة",
    "platform_logout": "تسجيل خروج مدير المنصة",
    "platform_login_failed": "فشل تسجيل دخول مدير المنصة",
    "platform_password_changed": "تغيير كلمة مرور مدير المنصة",
    "platform_security_rotation_required": "طلب تغيير كلمة المرور في الدخول القادم",
    "store_created": "إنشاء متجر",
    "store_deleted": "حذف متجر",
    "store_status_updated": "تحديث حالة متجر",
    "subscription_updated": "تحديث اشتراك متجر",
    "store_provisioned": "تهيئة متجر",
    "platform_settings_updated": "تحديث إعدادات المنصة",
    "store_admin_password_reset": "إعادة تعيين كلمة مرور مدير المتجر",
    "store_admin_username_reset": "إعادة تعيين اسم مستخدم مدير المتجر",
    "store_admin_account_reset": "إعادة تعيين حساب مدير المتجر بالكامل",
    "store_reset": "إعادة تعيين المتجر",
    "store_email_source_updated": "تحديث مصدر بريد المتجر",
    "store_email_tested": "اختبار البريد",
    "store_bot_tested": "اختبار البوت",
    "store_subscription_extended": "تمديد اشتراك المتجر",
    "store_secret_revealed": "إظهار بيانات حساسة لمرة واحدة",
}


def pretty_platform_status(value: str, mapping: Dict[str, str]) -> str:
    raw = str(value or "").strip().lower()
    return mapping.get(raw, raw or "-")


def format_platform_datetime(value: Any) -> str:
    if value in (None, ""):
        return "-"
    try:
        if isinstance(value, datetime):
            dt = value
        else:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(value)


def parse_platform_date(value: str) -> Optional[datetime]:
    raw = (value or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(raw, fmt)
            return LOCAL_TZ.localize(dt) if dt.tzinfo is None else dt.astimezone(LOCAL_TZ)
        except Exception:
            continue
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.astimezone(LOCAL_TZ) if dt.tzinfo else LOCAL_TZ.localize(dt)
    except Exception:
        return None


def platform_subscription_dates_from_duration(start_value: str, duration_days_value: Any) -> Dict[str, Any]:
    start_date = parse_iso_date(start_value) or now_local().date()
    try:
        duration_days = int(duration_days_value or 0)
    except (TypeError, ValueError):
        duration_days = 0
    duration_days = max(duration_days, 1)
    start_dt = datetime.combine(start_date, datetime.min.time(), tzinfo=LOCAL_TZ)
    expires_dt = start_dt + timedelta(days=duration_days)
    return {
        "duration_days": duration_days,
        "starts_at": start_dt.isoformat(timespec="seconds"),
        "renews_at": expires_dt.isoformat(timespec="seconds"),
        "expires_at": expires_dt.isoformat(timespec="seconds"),
    }


def get_store_dsn_from_connection(connection_row: Optional[Dict[str, Any]]) -> str:
    if not connection_row:
        return ""
    secret_ref = str(connection_row.get("secret_ref") or "").strip()
    if not secret_ref:
        return ""
    env_values, _resolved_path = read_env_values_from_candidates(secret_ref)
    return env_values.get("POSTGRES_DSN", "").strip()


def read_store_runtime_settings(store_dsn: str, keys: List[str]) -> Dict[str, str]:
    if not store_dsn or psycopg is None:
        return {}
    with psycopg.connect(store_dsn) as con:
        with con.cursor() as cur:
            if "use_global_email" in keys:
                cur.execute("SELECT 1 FROM bot_settings WHERE key = %s", ("use_global_email",))
                if cur.fetchone() is None:
                    cur.execute(
                        "INSERT INTO bot_settings (key, value) VALUES (%s, %s)",
                        ("use_global_email", "0"),
                    )
                    con.commit()
            cur.execute("SELECT key, value FROM bot_settings WHERE key = ANY(%s)", (keys,))
            return {str(row[0]): str(row[1] or "") for row in cur.fetchall()}


def write_store_runtime_settings(store_dsn: str, values: Dict[str, str]) -> None:
    if not store_dsn or psycopg is None:
        raise RuntimeError("تعذر الوصول إلى قاعدة بيانات المتجر.")
    with psycopg.connect(store_dsn) as con:
        with con.cursor() as cur:
            for key, value in values.items():
                normalized_value = str(value or "")
                cur.execute(
                    "UPDATE bot_settings SET value = %s WHERE key = %s",
                    (normalized_value, key),
                )
                if cur.rowcount == 0:
                    cur.execute(
                        "INSERT INTO bot_settings (key, value) VALUES (%s, %s)",
                        (key, normalized_value),
                    )
        con.commit()


def bool_setting_value(value: Any, default: bool = False) -> bool:
    raw = str(value if value is not None else "").strip()
    if not raw:
        return default
    return raw not in {"0", "false", "False", "no", "No"}


def resolve_mail_config_from_settings(settings: Dict[str, str]) -> Dict[str, Any]:
    use_global = bool_setting_value(settings.get("use_global_email"), False)
    if use_global:
        host = clean_mail_header_value(SMTP_HOST or "")
        port = str(SMTP_PORT or 587).strip()
        username = clean_mail_address(SMTP_USERNAME or "")
        password = str(SMTP_PASSWORD or "")
        sender_email = clean_mail_address(SMTP_FROM_EMAIL or "")
        sender_name = clean_mail_header_value(SMTP_FROM_NAME or "AI ZONE")
        source = "global"
    else:
        host = clean_mail_header_value(settings.get("smtp_host") or "")
        port = clean_mail_header_value(settings.get("smtp_port") or "")
        username = clean_mail_address(settings.get("smtp_username") or "")
        password = str(settings.get("smtp_password") or "")
        sender_email = clean_mail_address(settings.get("sender_email") or "")
        sender_name = clean_mail_header_value(settings.get("sender_name") or "")
        source = "store"
    if not sender_email and "@" in username:
        sender_email = username
    if host.lower().endswith("gmail.com") and "@" not in username and sender_email:
        username = sender_email
    if not sender_name:
        sender_name = clean_mail_header_value(settings.get("store_name") or "AI ZONE")
    return {
        "source": source,
        "source_label": "البريد العام للمنصة" if source == "global" else "بريد SMTP الخاص بالمتجر",
        "use_global_email": use_global,
        "from_email": sender_email,
        "from_name": sender_name,
        "host": host,
        "port": port,
        "username": username,
        "configured": bool(host and port and sender_email and username and password),
    }


def get_store_primary_admin(store_dsn: str) -> Optional[Dict[str, Any]]:
    if not store_dsn or psycopg is None:
        return None
    with psycopg.connect(store_dsn) as con:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT user_id, name, role, web_username, last_login_at, password_reset_required
                FROM bot_users
                WHERE COALESCE(is_active::text, '0') NOT IN ('0', 'false', 'False', '')
                  AND COALESCE(web_enabled::text, '0') NOT IN ('0', 'false', 'False', '')
                ORDER BY CASE WHEN role = 'super_admin' THEN 0 WHEN role = 'admin' THEN 1 ELSE 2 END,
                         user_id ASC
                LIMIT 1
                """
            )
            row = cur.fetchone()
    if not row:
        return None
    return {
        "user_id": int(row[0]),
        "name": str(row[1] or ""),
        "role": str(row[2] or ""),
        "web_username": str(row[3] or ""),
        "last_login_at": row[4],
        "password_reset_required": bool(row[5]),
    }


def get_store_counts_and_recent_flags(store_dsn: str) -> Dict[str, Any]:
    cache_key = ("store_counts_and_recent_flags", store_dsn or "")
    if not platform_local_mode_enabled() and store_dsn:
        cached = _ttl_cache_get(cache_key, 20)
        if cached is not None:
            return dict(cached)
    result = {
        "members_count": 0,
        "teams_count": 0,
        "last_login_at": None,
        "mail_failed": False,
        "mail_failure_at": None,
    }
    if not store_dsn or psycopg is None:
        return result
    with psycopg.connect(store_dsn) as con:
        with con.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM members")
            result["members_count"] = int(cur.fetchone()[0] or 0)
            cur.execute("SELECT COUNT(*) FROM teams")
            result["teams_count"] = int(cur.fetchone()[0] or 0)
            cur.execute(
                """
                SELECT MAX(last_login_at)
                FROM bot_users
                WHERE COALESCE(web_enabled::text, '0') NOT IN ('0', 'false', 'False', '')
                """
            )
            result["last_login_at"] = cur.fetchone()[0]
            cur.execute(
                """
                SELECT created_at
                FROM activity_logs
                WHERE action_key IN ('invoice_send_failed', 'invoice_resend_failed')
                ORDER BY id DESC
                LIMIT 1
                """
            )
            failed_row = cur.fetchone()
            if failed_row:
                result["mail_failed"] = True
                result["mail_failure_at"] = failed_row[0]
    if not platform_local_mode_enabled() and store_dsn:
        return dict(_ttl_cache_set(cache_key, dict(result), 20))
    return result


def get_store_mail_health(store_dsn: str) -> Dict[str, Any]:
    cache_key = ("store_mail_health", store_dsn or "")
    if not platform_local_mode_enabled() and store_dsn:
        cached = _ttl_cache_get(cache_key, 20)
        if cached is not None:
            return dict(cached)
    defaults = {
        "ok": False,
        "label": "غير مهيأ",
        "details": "إعدادات البريد غير مكتملة.",
        "configured": False,
        "failed_recently": False,
    }
    settings = read_store_runtime_settings(
        store_dsn,
        [
            "email_enabled",
            "store_name",
            "use_global_email",
            "notification_email",
            "sender_email",
            "sender_name",
            "smtp_host",
            "smtp_port",
            "smtp_username",
            "smtp_password",
        ],
    )
    enabled = str(settings.get("email_enabled", "0")).strip() not in {"0", "", "false", "False"}
    resolved_mail = resolve_mail_config_from_settings(settings)
    sender_email = str(resolved_mail.get("from_email") or "").strip()
    sender_name = str(resolved_mail.get("from_name") or "").strip()
    smtp_host = str(resolved_mail.get("host") or "").strip()
    smtp_port = str(resolved_mail.get("port") or "").strip()
    smtp_username = str(resolved_mail.get("username") or "").strip()
    smtp_password = str(settings.get("smtp_password") or (SMTP_PASSWORD if resolved_mail.get("source") == "global" else "") or "").strip()
    has_required_credentials = bool(smtp_username and smtp_password)
    configured = bool(enabled and sender_email and smtp_host and smtp_port and has_required_credentials)
    defaults["configured"] = configured
    defaults["source"] = resolved_mail["source"]
    defaults["source_label"] = resolved_mail["source_label"]
    defaults["from_email"] = sender_email
    if configured:
        details = f"الإرسال مضبوط عبر {smtp_host} من {sender_email} ({resolved_mail['source_label']})"
        if sender_name:
            details += f" باسم {sender_name}"
        if smtp_username and smtp_password:
            details += " مع مصادقة SMTP"
        defaults.update({"ok": True, "label": "يعمل", "details": details})
    elif enabled:
        missing_message = "البريد مفعل لكن خادم SMTP أو المنفذ أو بريد المرسل غير مكتمل."
        if not smtp_username or not smtp_password:
            missing_message = "البريد مفعل لكن اسم مستخدم SMTP أو كلمة المرور غير مكتملة."
        defaults.update({"label": "ناقص", "details": missing_message})
    if not platform_local_mode_enabled() and store_dsn:
        return dict(_ttl_cache_set(cache_key, dict(defaults), 20))
    return defaults









def ensure_platform_settings_schema() -> None:
    if platform_local_mode_enabled():
        ensure_platform_security_schema()
        return
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS platform_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL DEFAULT '',
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                )
                """
            )
        con.commit()


def get_platform_setting(key: str, default: str = "") -> str:
    ensure_platform_settings_schema()
    if platform_local_mode_enabled():
        with get_platform_sqlite_conn() as con:
            cur = con.cursor()
            cur.execute("SELECT value FROM platform_settings WHERE key = ? LIMIT 1", (key,))
            row = cur.fetchone()
        if not row or row[0] is None:
            return default
        return str(row[0])
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute("SELECT value FROM platform_settings WHERE key = %s LIMIT 1", (key,))
            row = cur.fetchone()
    if not row or row[0] is None:
        return default
    return str(row[0])


def set_platform_setting(key: str, value: str) -> None:
    ensure_platform_settings_schema()
    if platform_local_mode_enabled():
        with get_platform_sqlite_conn() as con:
            cur = con.cursor()
            cur.execute(
                """
                INSERT INTO platform_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (key, value, local_platform_now_iso()),
            )
            con.commit()
        return
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                INSERT INTO platform_settings (key, value, updated_at)
                VALUES (%s, %s, NOW())
                ON CONFLICT (key) DO UPDATE
                SET value = EXCLUDED.value,
                    updated_at = NOW()
                """,
                (key, value),
            )
        con.commit()


def platform_settings_data() -> Dict[str, Any]:
    activity_limit = max(to_int(get_platform_setting("activity_log_retention_limit", "3000"), 3000), 1)
    trash_limit = max(to_int(get_platform_setting("deleted_items_retention_limit", "3000"), 3000), 1)
    return {
        "retention_settings": {
            "activity_log_retention_limit": activity_limit,
            "deleted_items_retention_limit": trash_limit,
        }
    }


def apply_platform_retention_now(activity_limit: int, trash_limit: int) -> Dict[str, int]:
    if psycopg is None or not PLATFORM_DSN:
        return {"stores": 0, "activity_deleted": 0, "trash_deleted": 0}
    stores_count = 0
    activity_deleted = 0
    trash_deleted = 0
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT c.secret_ref
                FROM stores s
                JOIN store_db_connections c ON c.store_id = s.id
                WHERE c.is_active = TRUE
                ORDER BY s.id ASC
                """
            )
            secret_refs = [str(row[0]).strip() for row in cur.fetchall() if row and row[0]]
    for secret_ref in secret_refs:
        dsn = _read_env_key_values(Path(secret_ref)).get("POSTGRES_DSN", "").strip()
        if not dsn:
            continue
        try:
            with psycopg.connect(dsn) as store_con:
                with store_con.cursor() as cur:
                    cur.execute("SELECT GREATEST(COUNT(*) - %s, 0) FROM activity_logs", (activity_limit,))
                    activity_deleted += int(cur.fetchone()[0] or 0)
                    cur.execute(
                        """
                        DELETE FROM activity_logs
                        WHERE id NOT IN (
                            SELECT id
                            FROM activity_logs
                            ORDER BY id DESC
                            LIMIT %s
                        )
                        """,
                        (activity_limit,),
                    )
                    cur.execute(
                        "SELECT GREATEST(COUNT(*) - %s, 0) FROM deleted_items WHERE restored_at IS NULL",
                        (trash_limit,),
                    )
                    trash_deleted += int(cur.fetchone()[0] or 0)
                    cur.execute(
                        """
                        DELETE FROM deleted_items
                        WHERE restored_at IS NULL
                          AND id NOT IN (
                              SELECT id
                              FROM deleted_items
                              WHERE restored_at IS NULL
                              ORDER BY id DESC
                              LIMIT %s
                          )
                        """,
                        (trash_limit,),
                    )
                store_con.commit()
            stores_count += 1
        except Exception:
            continue
    return {
        "stores": stores_count,
        "activity_deleted": activity_deleted,
        "trash_deleted": trash_deleted,
    }


def try_log_activity(
    user_id: int,
    user_name: str,
    action_key: str,
    entity_type: str = "",
    entity_id: Optional[str] = None,
    details: str = "",
) -> None:
    try:
        log_activity(user_id, user_name, action_key, entity_type, entity_id, details)
        return None
    except Exception:
        try:
            con = get_conn()
            try:
                try:
                    con.rollback()
                except Exception:
                    pass
                cur = con.cursor()
                cur.execute(
                    """
                    INSERT INTO activity_logs (user_id, user_name, action_key, entity_type, entity_id, details, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        user_name,
                        action_key,
                        entity_type,
                        entity_id,
                        details,
                        datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds"),
                    ),
                )
                con.commit()
            finally:
                con.close()
        except Exception:
            return None


def platform_nav_context(request: Request, page_title: str, **extra: Any) -> Dict[str, Any]:
    admin = platform_admin_session(request) or {}
    notifications_meta = platform_notifications_data(limit=24)
    current_path = request.url.path
    base_items = platform_menu_items()
    active_path = ""
    for item in sorted(base_items, key=lambda row: len(row["path"]), reverse=True):
        path = item["path"]
        if current_path == path or current_path.startswith(path + "/"):
            active_path = path
            break
    nav_items = [{**item, "is_active": item["path"] == active_path} for item in base_items]
    return base_context(
        request,
        page_title,
        nav_items=nav_items,
        current_user=admin.get("display_name") or admin.get("username"),
        current_user_role=admin.get("role", "super_admin"),
        can_view_notifications=True,
        notifications_count=notifications_meta["platform_notifications_unread"],
        notifications_path="/platform-admin/notifications",
        top_search_path="",
        topbar_kicker="منصة AI ZONE SaaS",
        store_name="AI ZONE Platform",
        store_logo_url="",
        currency="-",
        logout_path="/platform-admin/logout",
        platform_mode=True,
        platform_admin=admin,
        PLAN_LABELS=PLAN_LABELS,
        STORE_STATUS_LABELS=STORE_STATUS_LABELS,
        SUBSCRIPTION_STATUS_LABELS=SUBSCRIPTION_STATUS_LABELS,
        pretty_platform_status=pretty_platform_status,
        platform_notifications_meta=notifications_meta,
        **extra,
    )


def render_platform_template(request: Request, name: str, title: str, **context: Any) -> HTMLResponse:
    return templates.TemplateResponse(request=request, name=name, context=platform_nav_context(request, title, **context))


def platform_security_data(request: Request, admin_record: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    admin = platform_admin_session(request) or {}
    record = admin_record or get_platform_admin_record(str(admin.get("username") or ""))
    login_ip = request_ip_address(request)
    user_agent = (request.headers.get("user-agent") or "").strip()
    short_agent = user_agent if len(user_agent) <= 120 else user_agent[:117] + "..."
    current_session = {
        "title": "الجلسة الحالية",
        "status": "نشطة الآن",
        "ip": login_ip or "-",
        "device": short_agent or "غير معروف",
        "time": format_platform_datetime(now_local()),
        "is_current": True,
    }
    last_login_snapshot = {
        "title": "آخر دخول ناجح معروف",
        "status": "آخر تسجيل ناجح محفوظ",
        "ip": (record or {}).get("last_login_ip") or "-",
        "device": "آخر جلسة محفوظة في سجل المنصة",
        "time": format_platform_datetime((record or {}).get("last_login_at")),
        "is_current": False,
    }
    failed_attempts = int((record or {}).get("failed_login_attempts") or 0)
    lock_until = (record or {}).get("locked_until")
    return {
        "security_summary": {
            "failed_attempts": failed_attempts,
            "locked_until_label": format_platform_datetime(lock_until) if lock_until else "غير مقفل",
            "password_changed_at_label": format_platform_datetime((record or {}).get("password_changed_at")),
            "force_password_change": bool((record or {}).get("force_password_change")),
        },
        "active_sessions": [current_session, last_login_snapshot],
        "security_options": [
            {
                "title": "سياسة كلمة المرور",
                "description": "الحد الأدنى الحالي 8 أحرف، ويتم رفض التأكيد غير المطابق.",
                "tone": "info",
            },
            {
                "title": "حماية محاولات الدخول",
                "description": "بعد 5 محاولات فاشلة يتم قفل الحساب لمدة 15 دقيقة.",
                "tone": "warn" if failed_attempts else "ok",
            },
            {
                "title": "تغيير إلزامي في الدخول القادم",
                "description": "يمكنك فرض تحديث كلمة المرور في تسجيل الدخول التالي إذا شككت بأي وصول غير مرغوب.",
                "tone": "warn" if not bool((record or {}).get("force_password_change")) else "ok",
            },
        ],
    }


def platform_notifications_data(limit: int = 24) -> Dict[str, Any]:
    items = build_platform_notifications()
    return {
        "platform_notifications": items[:limit],
        "platform_notifications_total": len(items),
        "platform_notifications_unread": sum(1 for item in items if item.get("level") in {"danger", "warn"}),
        "platform_notifications_latest": items[:5],
    }


def build_platform_notifications() -> List[Dict[str, Any]]:
    stores = list_platform_stores_data()
    notifications: List[Dict[str, Any]] = []
    now_dt = now_local()
    for store in stores:
        store_key = str(store.get("store_key") or "")
        display_name = str(store.get("display_name") or store_key)
        base_url = f"/platform-admin/stores/{store_key}"
        if store.get("status") == "suspended":
            notifications.append(
                {
                    "id": f"suspended:{store_key}",
                    "level": "danger",
                    "title": f"المتجر {display_name} موقوف",
                    "summary": "هذا المتجر لا يعمل حاليًا ويحتاج قرارًا إداريًا.",
                    "details": "راجع حالة الاشتراك والبريد والبوت قبل إعادة التفعيل.",
                    "created_at": now_dt,
                    "action_url": base_url,
                    "action_label": "فتح المتجر",
                }
            )
        if store.get("subscription_due_soon"):
            notifications.append(
                {
                    "id": f"renewal:{store_key}",
                    "level": "warn",
                    "title": f"تجديد قريب للمتجر {display_name}",
                    "summary": "ينتهي الاشتراك خلال 3 أيام أو أقل.",
                    "details": f"الحالة الحالية: {store.get('subscription_status_label') or 'غير محددة'}.",
                    "created_at": now_dt - timedelta(minutes=5),
                    "action_url": base_url,
                    "action_label": "تمديد الاشتراك",
                }
            )
        if not (store.get("mail_health") or {}).get("ok"):
            notifications.append(
                {
                    "id": f"mail:{store_key}",
                    "level": "danger",
                    "title": f"مشكلة بريد في {display_name}",
                    "summary": (store.get("mail_health") or {}).get("label") or "البريد لا يعمل",
                    "details": (store.get("mail_health") or {}).get("details") or "تحقق من SMTP أو إعدادات الإرسال.",
                    "created_at": now_dt - timedelta(minutes=8),
                    "action_url": base_url,
                    "action_label": "فحص البريد",
                }
            )
        if not (store.get("bot_health") or {}).get("ok"):
            notifications.append(
                {
                    "id": f"bot:{store_key}",
                    "level": "warn",
                    "title": f"مشكلة بوت في {display_name}",
                    "summary": (store.get("bot_health") or {}).get("label") or "البوت يحتاج متابعة",
                    "details": (store.get("bot_health") or {}).get("details") or "تحقق من التوكن وربط الخدمة.",
                    "created_at": now_dt - timedelta(minutes=11),
                    "action_url": base_url,
                    "action_label": "فحص البوت",
                }
            )
        if not (store.get("db_health") or {}).get("ok"):
            notifications.append(
                {
                    "id": f"db:{store_key}",
                    "level": "danger",
                    "title": f"قاعدة بيانات {display_name} غير سليمة",
                    "summary": "فشل فحص الاتصال أو الاستعلام الصحي.",
                    "details": (store.get("db_health") or {}).get("message") or "تحقق من اتصال PostgreSQL لهذا المتجر.",
                    "created_at": now_dt - timedelta(minutes=14),
                    "action_url": base_url,
                    "action_label": "مراجعة التفاصيل",
                }
            )
    audit_data = list_platform_audit_rows(page=1, limit=8)
    for row in audit_data.get("rows", [])[:5]:
        notifications.append(
            {
                "id": f"audit:{row.get('store_key') or 'platform'}:{row.get('action_key') or 'event'}:{format_platform_datetime(row.get('created_at'))}",
                "level": "info",
                "title": row.get("action_label") or "نشاط جديد على المنصة",
                "summary": row.get("details_text") or "تم تنفيذ عملية إدارية جديدة.",
                "details": f"المدير: {row.get('actor_identifier') or '-'}",
                "created_at": row.get("created_at") or now_dt,
                "action_url": "/platform-admin/audit",
                "action_label": "فتح السجل",
            }
        )
    level_rank = {"danger": 0, "warn": 1, "info": 2, "ok": 3}
    notifications.sort(
        key=lambda item: (
            level_rank.get(str(item.get("level") or "info"), 9),
            -(item.get("created_at").timestamp() if isinstance(item.get("created_at"), datetime) else now_dt.timestamp()),
        )
    )
    for item in notifications:
        level = str(item.get("level") or "info")
        item["level_label"] = {
            "danger": "عاجل",
            "warn": "تنبيه",
            "info": "معلومة",
            "ok": "مستقر",
        }.get(level, "إشعار")
        item["created_at_label"] = format_platform_datetime(item.get("created_at"))
    return notifications






def get_store_db_health(connection_row: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    cache_key = (
        "store_db_health",
        str((connection_row or {}).get("host") or ""),
        int((connection_row or {}).get("port") or 0),
        str((connection_row or {}).get("database_name") or ""),
        str((connection_row or {}).get("username") or ""),
        str((connection_row or {}).get("secret_ref") or ""),
        str((connection_row or {}).get("ssl_mode") or ""),
    )
    if not platform_local_mode_enabled() and connection_row:
        cached = _ttl_cache_get(cache_key, 20)
        if cached is not None:
            return dict(cached)
    if not connection_row:
        return {"ok": False, "message": "لا يوجد اتصال قاعدة بيانات مسجل"}
    secret_values = {}
    secret_ref = connection_row.get("secret_ref") or ""
    if secret_ref:
        secret_path = resolve_existing_secret_path(str(secret_ref))
        try:
            if secret_path.exists():
                for raw_line in secret_path.read_text(encoding="utf-8").splitlines():
                    line = raw_line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    key, value = line.split("=", 1)
                    secret_values[key.strip()] = value.strip().strip('"').strip("'")
        except OSError:
            return {"ok": False, "message": "ملف سر قاعدة البيانات غير قابل للقراءة من خدمة الويب"}
    password = secret_values.get("STORE_POSTGRES_PASSWORD") or secret_values.get("POSTGRES_PASSWORD") or ""
    postgres_dsn = secret_values.get("POSTGRES_DSN") or ""
    if not password and postgres_dsn:
        match = re.search(r":([^:@/]+)@", postgres_dsn)
        if match:
            password = match.group(1)
    if not password:
        return {"ok": False, "message": "ملف السر لا يحتوي كلمة مرور قاعدة البيانات"}
    try:
        with psycopg.connect(
            host=connection_row["host"],
            port=connection_row["port"],
            dbname=connection_row["database_name"],
            user=connection_row["username"],
            password=password,
            sslmode=connection_row.get("ssl_mode") or "prefer",
        ) as con:
            with con.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM members")
                members_count = int(cur.fetchone()[0])
                cur.execute("SELECT COUNT(*) FROM teams")
                teams_count = int(cur.fetchone()[0])
        result = {"ok": True, "message": "الاتصال ناجح", "members_count": members_count, "teams_count": teams_count}
        if not platform_local_mode_enabled() and connection_row:
            return dict(_ttl_cache_set(cache_key, dict(result), 20))
        return result
    except Exception as exc:
        return {"ok": False, "message": str(exc)}




def create_platform_store_record(payload: Dict[str, Any], actor: str) -> str:
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                INSERT INTO stores (
                    store_key, slug, display_name, legal_name, status, timezone_name,
                    currency_code, locale_code, owner_name, owner_email, owner_phone, notes
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id, store_key
                """,
                (
                    payload["store_key"],
                    payload["slug"],
                    payload["display_name"],
                    payload.get("legal_name") or None,
                    payload["status"],
                    payload["timezone_name"],
                    payload["currency_code"],
                    payload["locale_code"],
                    payload.get("owner_name") or None,
                    payload.get("owner_email") or None,
                    payload.get("owner_phone") or None,
                    payload.get("notes") or None,
                ),
            )
            store_id, store_key = cur.fetchone()
            if payload.get("primary_host"):
                cur.execute(
                    """
                    INSERT INTO store_domains (store_id, host, domain_type, is_primary, is_active)
                    VALUES (%s, %s, %s, TRUE, TRUE)
                    """,
                    (store_id, payload["primary_host"], payload.get("domain_type") or "manual_host"),
                )
            if payload.get("database_name") and payload.get("db_username") and payload.get("db_host") and payload.get("secret_ref"):
                cur.execute(
                    """
                    INSERT INTO store_db_connections (
                        store_id, driver, host, port, database_name, username, secret_ref, ssl_mode, is_active
                    )
                    VALUES (%s, 'postgresql', %s, %s, %s, %s, %s, %s, TRUE)
                    """,
                    (
                        store_id,
                        payload["db_host"],
                        payload.get("db_port") or 5432,
                        payload["database_name"],
                        payload["db_username"],
                        payload["secret_ref"],
                        payload.get("ssl_mode") or "prefer",
                    ),
                )
            cur.execute(
                """
                INSERT INTO subscriptions (
                    store_id, plan_code, billing_model, setup_fee, recurring_fee, billing_currency, status,
                    starts_at, renews_at, expires_at, grace_until
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, COALESCE(NULLIF(%s, '')::timestamptz, NOW()), NULLIF(%s, '')::timestamptz,
                        NULLIF(%s, '')::timestamptz, NULLIF(%s, '')::timestamptz)
                """,
                (
                    store_id,
                    payload.get("plan_code") or "founder",
                    payload.get("billing_model") or "setup_plus_monthly",
                    payload.get("setup_fee") or 0,
                    payload.get("recurring_fee") or 0,
                    payload.get("billing_currency") or payload["currency_code"],
                    payload.get("subscription_status") or "active",
                    payload.get("starts_at") or "",
                    payload.get("renews_at") or "",
                    payload.get("expires_at") or "",
                    payload.get("grace_until") or "",
                ),
            )
        con.commit()
    record_platform_audit(actor, "store_created", int(store_id), {"store_key": store_key})
    return str(store_key)


def update_platform_store_status(store_key: str, new_status: str, actor: str) -> None:
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                UPDATE stores
                SET status = %s,
                    activated_at = CASE WHEN %s = 'active' THEN NOW() ELSE activated_at END,
                    suspended_at = CASE WHEN %s = 'suspended' THEN NOW() ELSE suspended_at END
                WHERE store_key = %s
                RETURNING id
                """,
                (new_status, new_status, new_status, store_key),
            )
            row = cur.fetchone()
        con.commit()
    if row:
        record_platform_audit(actor, "store_status_updated", int(row[0]), {"store_key": store_key, "status": new_status})


def update_platform_subscription(store_key: str, payload: Dict[str, Any], actor: str) -> None:
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute("SELECT id FROM stores WHERE store_key = %s LIMIT 1", (store_key,))
            row = cur.fetchone()
            if not row:
                return
            store_id = int(row[0])
            cur.execute(
                """
                INSERT INTO subscriptions (
                    store_id, plan_code, billing_model, setup_fee, recurring_fee, billing_currency, status,
                    starts_at, renews_at, expires_at, grace_until
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, NOW(), NULLIF(%s, '')::timestamptz,
                        NULLIF(%s, '')::timestamptz, NULLIF(%s, '')::timestamptz)
                """,
                (
                    store_id,
                    payload.get("plan_code") or "founder",
                    payload.get("billing_model") or "setup_plus_monthly",
                    payload.get("setup_fee") or 0,
                    payload.get("recurring_fee") or 0,
                    payload.get("billing_currency") or "YER",
                    payload.get("subscription_status") or "active",
                    payload.get("renews_at") or "",
                    payload.get("expires_at") or "",
                    payload.get("grace_until") or "",
                ),
            )
        con.commit()
    record_platform_audit(actor, "subscription_updated", store_id, {"store_key": store_key, "plan_code": payload.get("plan_code")})




def ensure_store_provisioning_ready(*, require_admin_tools: bool = True) -> None:
    missing_items: List[str] = []
    if psycopg is None:
        missing_items.append("Python package 'psycopg'")
    if not STORE_SCHEMA_PATH.exists():
        missing_items.append(str(STORE_SCHEMA_PATH.relative_to(BASE_DIR)))
    if require_admin_tools:
        if shutil.which("sudo") is None:
            missing_items.append("system command 'sudo'")
        if shutil.which("psql") is None:
            missing_items.append("system command 'psql'")
    if missing_items:
        joined = ", ".join(missing_items)
        raise RuntimeError(f"تعذر تهيئة المتجر لأن مكونات provisioning التالية غير متاحة على الخادم: {joined}.")


def provisioning_schema_sql() -> str:
    ensure_store_provisioning_ready(require_admin_tools=False)
    return STORE_SCHEMA_PATH.read_text(encoding="utf-8")


def provisioning_compat_sql() -> str:
    if not STORE_RUNTIME_COMPAT_PATH.exists():
        return ""
    return STORE_RUNTIME_COMPAT_PATH.read_text(encoding="utf-8")


def execute_sql_script(cur, sql_text: str) -> None:
    for statement in [item.strip() for item in sql_text.split(";")]:
        if not statement:
            continue
        cur.execute(statement)


def provision_job_create(actor: str, payload: Dict[str, Any]) -> int:
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                INSERT INTO provision_jobs (job_type, status, requested_by, payload, result_payload, started_at)
                VALUES (%s, 'running', %s, %s::jsonb, '{}'::jsonb, NOW())
                RETURNING id
                """,
                ("store_provision", actor, json.dumps(payload, ensure_ascii=False)),
            )
            job_id = int(cur.fetchone()[0])
        con.commit()
    return job_id


def provision_job_finish(job_id: int, status: str, result_payload: Dict[str, Any], store_id: Optional[int] = None) -> None:
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                UPDATE provision_jobs
                SET status = %s,
                    store_id = COALESCE(%s, store_id),
                    result_payload = %s::jsonb,
                    finished_at = NOW()
                WHERE id = %s
                """,
                (status, store_id, json.dumps(result_payload, ensure_ascii=False), job_id),
            )
        con.commit()


def sanitize_store_identifier(raw_value: str, fallback: str = "store") -> str:
    text = re.sub(r"[^a-z0-9_]+", "_", (raw_value or "").strip().lower())
    text = re.sub(r"_+", "_", text).strip("_")
    if not text:
        text = fallback
    if text[0].isdigit():
        text = f"s_{text}"
    return text[:40]


def derive_store_identity(display_name: str, slug_hint: str = "") -> Dict[str, str]:
    slug_source = (slug_hint or display_name or "").strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", slug_source)
    slug = re.sub(r"-+", "-", slug).strip("-") or "store"
    slug = slug[:40]
    store_key = sanitize_store_identifier(slug.replace("-", "_"), "store")
    primary_host = f"{slug}.store-control.online"
    return {"slug": slug, "store_key": store_key, "primary_host": primary_host}


def postgres_literal(value: str) -> str:
    return "'" + str(value).replace("\\", "\\\\").replace("'", "''") + "'"


def run_postgres_admin_sql(sql: str, database: str = "postgres") -> str:
    command = [
        "sudo",
        "-u",
        "postgres",
        "psql",
        "-d",
        database,
        "-v",
        "ON_ERROR_STOP=1",
        "-At",
        "-c",
        sql,
    ]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as exc:
        missing = exc.filename or "sudo/psql"
        raise RuntimeError(f"تعذر تشغيل أمر PostgreSQL الإداري: الأمر غير موجود ({missing}).") from exc
    if result.returncode != 0:
        raise RuntimeError((result.stderr or result.stdout or "psql command failed").strip())
    return (result.stdout or "").strip()


def build_store_secret_ref(store_key: str) -> Path:
    base = preferred_secret_base_dir()
    base.mkdir(parents=True, exist_ok=True)
    return base / f"{sanitize_store_identifier(store_key)}_postgres.env"


def create_store_database_artifacts(store_key: str) -> Dict[str, Any]:
    normalized = sanitize_store_identifier(store_key, "store")
    database_name = f"aiz_{normalized}"
    username = f"aiz_{normalized}_user"
    password = secrets.token_urlsafe(24)
    secret_ref = build_store_secret_ref(store_key)
    existing_role = run_postgres_admin_sql(
        f"SELECT 1 FROM pg_roles WHERE rolname = {postgres_literal(username)}"
    )
    if existing_role:
        raise RuntimeError("اسم مستخدم قاعدة البيانات مستخدم بالفعل، غيّر store_key أو slug.")
    existing_db = run_postgres_admin_sql(
        f"SELECT 1 FROM pg_database WHERE datname = {postgres_literal(database_name)}"
    )
    if existing_db:
        raise RuntimeError("اسم قاعدة البيانات مستخدم بالفعل، غيّر store_key أو slug.")
    created_role = False
    created_database = False
    try:
        run_postgres_admin_sql(f"CREATE ROLE {username} LOGIN PASSWORD {postgres_literal(password)}")
        created_role = True
        run_postgres_admin_sql(f"CREATE DATABASE {database_name} OWNER {username}")
        created_database = True
        try:
            secret_ref.write_text(
                "\n".join(
                    [
                        f"POSTGRES_DSN=postgresql://{username}:{password}@127.0.0.1:5432/{database_name}",
                        f"STORE_POSTGRES_PASSWORD={password}",
                        "SQLITE_PATH=",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
        except Exception as exc:
            raise RuntimeError(f"تعذر كتابة ملف أسرار قاعدة المتجر: {secret_ref}") from exc
    except Exception:
        if created_database:
            try:
                run_postgres_admin_sql(
                    f"""
                    SELECT pg_terminate_backend(pid)
                    FROM pg_stat_activity
                    WHERE datname = {postgres_literal(database_name)} AND pid <> pg_backend_pid()
                    """
                )
                run_postgres_admin_sql(f"DROP DATABASE IF EXISTS {database_name}")
            except Exception:
                pass
        if created_role:
            try:
                run_postgres_admin_sql(f"DROP ROLE IF EXISTS {username}")
            except Exception:
                pass
        try:
            secret_ref.unlink(missing_ok=True)
        except Exception:
            pass
        raise
    return {
        "database_name": database_name,
        "db_username": username,
        "db_password": password,
        "db_host": "127.0.0.1",
        "db_port": 5432,
        "secret_ref": str(secret_ref),
        "postgres_dsn": f"postgresql://{username}:{password}@127.0.0.1:5432/{database_name}",
    }


def cleanup_store_database_artifacts(artifacts: Dict[str, Any]) -> None:
    database_name = artifacts.get("database_name") or ""
    username = artifacts.get("db_username") or ""
    secret_ref = artifacts.get("secret_ref") or ""
    if database_name:
        run_postgres_admin_sql(
            f"""
            SELECT pg_terminate_backend(pid)
            FROM pg_stat_activity
            WHERE datname = {postgres_literal(database_name)} AND pid <> pg_backend_pid()
            """
        )
        run_postgres_admin_sql(f"DROP DATABASE IF EXISTS {database_name}")
    if username:
        run_postgres_admin_sql(f"DROP ROLE IF EXISTS {username}")
    if secret_ref:
        try:
            Path(secret_ref).unlink(missing_ok=True)
        except Exception:
            pass


def apply_store_schema_and_seed(
    artifacts: Dict[str, Any],
    *,
    display_name: str,
    currency_code: str,
    owner_name: str,
    store_email: str,
    timezone_name: str,
    locale_code: str,
    owner_phone: str,
    admin_username: str,
    admin_password: str,
) -> Dict[str, Any]:
    admin_user_id = int(datetime.now(tz=LOCAL_TZ).strftime("%Y%m%d%H%M%S"))
    admin_name = owner_name.strip() or display_name.strip() or admin_username
    now_iso = datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds")
    postgres_dsn = artifacts["postgres_dsn"]
    with psycopg.connect(postgres_dsn) as con:
        with con.cursor() as cur:
            execute_sql_script(cur, provisioning_schema_sql())
            compat_sql = provisioning_compat_sql().strip()
            if compat_sql:
                execute_sql_script(cur, compat_sql)
            team_service_keys = {service_key for service_key, _ in TEAM_SERVICES}
            for service_key, label in ALL_SERVICES:
                cur.execute(
                    """
                    INSERT INTO services (key, label, is_team_service, is_active)
                    VALUES (%s, %s, %s, 1)
                    ON CONFLICT (key) DO UPDATE SET
                        label = EXCLUDED.label,
                        is_team_service = EXCLUDED.is_team_service,
                        is_active = 1
                    """,
                    (service_key, label, 1 if service_key in team_service_keys else 0),
                )
            for method in PAYMENT_METHODS:
                cur.execute(
                    """
                    INSERT INTO payment_methods (name, is_active)
                    VALUES (%s, 1)
                    ON CONFLICT (name) DO UPDATE SET is_active = 1
                    """,
                    (method,),
                )
            default_settings = {
                "store_name": display_name.strip(),
                "default_price": str(DEFAULT_PRICE),
                "team_max_seats": str(TEAM_MAX_SEATS),
                "alert_lead_days": str(ALERT_LEAD_DAYS),
                "duration_options": ",".join(str(value) for value in DEFAULT_DURATION_OPTIONS),
                "currency": (currency_code or DEFAULT_CURRENCY).strip().upper(),
                "email_enabled": "1" if DEFAULT_EMAIL_ENABLED else "0",
                "use_global_email": "0",
                "invoice_template": DEFAULT_INVOICE_TEMPLATE,
                "reminder_template": DEFAULT_REMINDER_TEMPLATE,
                "store_email": (store_email or "").strip(),
                "notification_email": (store_email or "").strip(),
                "sender_email": (store_email or "").strip(),
                "sender_name": display_name.strip(),
                "timezone_name": (timezone_name or "Asia/Aden").strip(),
                "locale_code": (locale_code or "ar_YE").strip(),
                "contact_phone": (owner_phone or "").strip(),
                "contact_whatsapp": (owner_phone or "").strip(),
                "invoice_footer": f"هذه رسالة فاتورة تلقائية صادرة من نظام {display_name.strip()}.",
            }
            for key, value in default_settings.items():
                cur.execute(
                    """
                    INSERT INTO bot_settings (key, value)
                    VALUES (%s, %s)
                    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
                    """,
                    (key, value),
                )
            bootstrap_user_id = int(WEB_BOOTSTRAP_USER_ID)
            normalized_admin_username = normalize_web_username(admin_username)
            normalized_bootstrap_username = normalize_web_username(WEB_BOOTSTRAP_USERNAME) if WEB_BOOTSTRAP_USERNAME else ""
            if normalized_bootstrap_username and normalized_admin_username == normalized_bootstrap_username:
                admin_user_id = bootstrap_user_id
            cur.execute(
                """
                INSERT INTO bot_users (
                    user_id, name, role, is_active, web_username, password_hash, web_enabled,
                    failed_login_attempts, locked_until, created_at, updated_at,
                    password_reset_required, password_changed_at
                )
                VALUES (%s, %s, 'admin', 1, %s, %s, 1, 0, NULL, %s, %s, 1, %s)
                ON CONFLICT (user_id) DO UPDATE SET
                    name = EXCLUDED.name,
                    role = 'admin',
                    is_active = 1,
                    web_username = EXCLUDED.web_username,
                    password_hash = EXCLUDED.password_hash,
                    web_enabled = 1,
                    failed_login_attempts = 0,
                    locked_until = NULL,
                    updated_at = EXCLUDED.updated_at,
                    password_reset_required = EXCLUDED.password_reset_required,
                    password_changed_at = EXCLUDED.password_changed_at
                """,
                (admin_user_id, admin_name, admin_username, hash_password(admin_password), now_iso, now_iso, now_iso),
            )
            admin_user_ids = {admin_user_id}
            if bootstrap_user_id != admin_user_id:
                cur.execute(
                    """
                    INSERT INTO bot_users (
                        user_id, name, role, is_active, web_username, password_hash, web_enabled,
                        failed_login_attempts, locked_until, created_at, updated_at,
                        password_reset_required, password_changed_at
                    )
                    VALUES (%s, %s, 'admin', 1, NULL, NULL, 0, 0, NULL, %s, %s, 0, NULL)
                    ON CONFLICT (user_id) DO UPDATE SET
                        role = 'admin',
                        is_active = 1,
                        updated_at = EXCLUDED.updated_at
                    """,
                    (bootstrap_user_id, WEB_BOOTSTRAP_USERNAME or "Bootstrap Admin", now_iso, now_iso),
                )
                admin_user_ids.add(bootstrap_user_id)
            for permission_user_id in admin_user_ids:
                for permission_key in DEFAULT_ROLE_PERMISSIONS.get("admin", []):
                    cur.execute(
                        """
                        INSERT INTO user_permissions (user_id, permission_key, is_allowed)
                        VALUES (%s, %s, 1)
                        ON CONFLICT (user_id, permission_key) DO UPDATE SET is_allowed = 1
                        """,
                        (permission_user_id, permission_key),
                    )
        con.commit()
    return {
        "admin_user_id": admin_user_id,
        "admin_name": admin_name,
        "admin_username": admin_username,
        "admin_password": admin_password,
    }


def register_provisioned_store(
    payload: Dict[str, Any],
    artifacts: Dict[str, Any],
    seed_result: Dict[str, Any],
    actor: str,
    job_id: int,
) -> Dict[str, Any]:
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                INSERT INTO stores (
                    store_key, slug, display_name, legal_name, status, timezone_name,
                    currency_code, locale_code, owner_name, owner_email, owner_phone, notes
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    payload["store_key"],
                    payload["slug"],
                    payload["display_name"],
                    payload.get("legal_name") or None,
                    payload.get("status") or "active",
                    payload.get("timezone_name") or "Asia/Aden",
                    payload.get("currency_code") or DEFAULT_CURRENCY,
                    payload.get("locale_code") or "ar_YE",
                    payload.get("owner_name") or None,
                    payload.get("owner_email") or None,
                    payload.get("owner_phone") or None,
                    payload.get("notes") or None,
                ),
            )
            store_id = int(cur.fetchone()[0])
            if payload.get("primary_host"):
                cur.execute(
                    """
                    INSERT INTO store_domains (store_id, host, domain_type, is_primary, is_active)
                    VALUES (%s, %s, %s, TRUE, TRUE)
                    """,
                    (store_id, payload["primary_host"], payload.get("domain_type") or "subdomain"),
                )
            cur.execute(
                """
                INSERT INTO store_db_connections (
                    store_id, driver, host, port, database_name, username, secret_ref, ssl_mode, is_active
                )
                VALUES (%s, 'postgresql', %s, %s, %s, %s, %s, %s, TRUE)
                """,
                (
                    store_id,
                    artifacts["db_host"],
                    artifacts["db_port"],
                    artifacts["database_name"],
                    artifacts["db_username"],
                    artifacts["secret_ref"],
                    payload.get("ssl_mode") or "prefer",
                ),
            )
            cur.execute(
                """
                INSERT INTO subscriptions (
                    store_id, plan_code, billing_model, setup_fee, recurring_fee, billing_currency,
                    status, starts_at, renews_at, expires_at, grace_until
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, COALESCE(NULLIF(%s, '')::timestamptz, NOW()),
                        NULLIF(%s, '')::timestamptz, NULLIF(%s, '')::timestamptz, NULLIF(%s, '')::timestamptz)
                """,
                (
                    store_id,
                    payload.get("plan_code") or "founder",
                    payload.get("billing_model") or "setup_plus_monthly",
                    payload.get("setup_fee") or 0,
                    payload.get("recurring_fee") or 0,
                    payload.get("billing_currency") or payload.get("currency_code") or DEFAULT_CURRENCY,
                    payload.get("subscription_status") or "trial",
                    payload.get("starts_at") or "",
                    payload.get("renews_at") or "",
                    payload.get("expires_at") or "",
                    payload.get("grace_until") or "",
                ),
            )
            bot_process_key = (payload.get("bot_process_key") or "").strip()
            if bot_process_key:
                cur.execute(
                    """
                    INSERT INTO store_bot_bindings (store_id, process_key, binding_mode, is_active)
                    VALUES (%s, %s, 'polling_process', TRUE)
                    """,
                    (store_id, bot_process_key),
                )
            result_payload = {
                "store_key": payload["store_key"],
                "display_name": payload["display_name"],
                "primary_host": payload.get("primary_host") or "",
                "database_name": artifacts["database_name"],
                "db_username": artifacts["db_username"],
                "db_password": artifacts["db_password"],
                "secret_ref": artifacts["secret_ref"],
                "admin_username": seed_result["admin_username"],
                "admin_password": seed_result["admin_password"],
                "admin_user_id": seed_result["admin_user_id"],
                "bot_process_key": bot_process_key,
            }
            cur.execute(
                """
                UPDATE provision_jobs
                SET store_id = %s,
                    status = 'completed',
                    result_payload = %s::jsonb,
                    finished_at = NOW()
                WHERE id = %s
                """,
                (store_id, json.dumps(result_payload, ensure_ascii=False), job_id),
            )
        con.commit()
    record_platform_audit(actor, "store_provisioned", store_id, {"store_key": payload["store_key"], "job_id": job_id})
    return {"store_id": store_id, "result_payload": result_payload}


def latest_provision_job_for_store(store_id: int) -> Optional[Dict[str, Any]]:
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT id, status, requested_by, payload, result_payload, started_at, finished_at, created_at
                FROM provision_jobs
                WHERE store_id = %s
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (store_id,),
            )
            row = cur.fetchone()
    if not row:
        return None
    return {
        "id": int(row[0]),
        "status": row[1],
        "requested_by": row[2],
        "payload": row[3],
        "result_payload": row[4],
        "started_at": row[5],
        "finished_at": row[6],
        "created_at": row[7],
    }


def provision_store(payload: Dict[str, Any], actor: str) -> Dict[str, Any]:
    ensure_store_provisioning_ready()
    job_id = provision_job_create(actor, payload)
    artifacts: Dict[str, Any] = {}
    try:
        artifacts = create_store_database_artifacts(payload["store_key"])
        seed_result = apply_store_schema_and_seed(
            artifacts,
            display_name=payload["display_name"],
            currency_code=payload["currency_code"],
            owner_name=payload.get("owner_name") or payload["display_name"],
            store_email=payload.get("owner_email") or "",
            timezone_name=payload.get("timezone_name") or "Asia/Aden",
            locale_code=payload.get("locale_code") or "ar_YE",
            owner_phone=payload.get("owner_phone") or "",
            admin_username=payload["admin_username"],
            admin_password=payload["admin_password"],
        )
        registration = register_provisioned_store(payload, artifacts, seed_result, actor, job_id)
        return {
            "job_id": job_id,
            "store_id": registration["store_id"],
            "store_key": payload["store_key"],
            "onboarding": registration["result_payload"],
        }
    except Exception as exc:
        if artifacts:
            try:
                cleanup_store_database_artifacts(artifacts)
            except Exception:
                pass
        provision_job_finish(job_id, "failed", {"error": str(exc)})
        raise


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/platform-admin/login", response_class=HTMLResponse)
def platform_login_page(request: Request) -> HTMLResponse:
    if platform_admin_session(request):
        return RedirectResponse(url="/platform-admin", status_code=303)
    return templates.TemplateResponse(
        request=request,
        name="platform_admin_login.html",
        context={
            "request": request,
            "page_title": "دخول مدير المنصة",
            "flash_message": pop_flash(request),
            "csrf_token": ensure_csrf_token(request),
            "error": platform_admin_setup_error(),
        },
    )


@app.post("/platform-admin/login", response_class=HTMLResponse)
def platform_login_submit(request: Request, username: str = Form(...), password: str = Form(...)) -> Response:
    setup_error = platform_admin_setup_error()
    if setup_error:
        return templates.TemplateResponse(
            request=request,
            name="platform_admin_login.html",
            context={
                "request": request,
                "page_title": "دخول مدير المنصة",
                "flash_message": None,
                "csrf_token": ensure_csrf_token(request),
                "error": setup_error,
            },
            status_code=503,
        )
    login_ip = request_ip_address(request)
    admin, status = authenticate_platform_admin(username, password, login_ip=login_ip)
    if not admin:
        return templates.TemplateResponse(
            request=request,
            name="platform_admin_login.html",
            context={
                "request": request,
                "page_title": "دخول مدير المنصة",
                "flash_message": None,
                "csrf_token": ensure_csrf_token(request),
                "error": (
                    "الحساب مقفل مؤقتًا بسبب كثرة المحاولات." if status == "account_locked"
                    else "هذا المستخدم ليس مدير منصة مفعلًا." if status == "inactive_admin"
                    else "بيانات الدخول غير صحيحة."
                ),
            },
        )
    request.session["platform_admin_id"] = int(admin["id"])
    request.session["platform_admin_username"] = admin["username"]
    request.session["platform_admin_display_name"] = admin["display_name"]
    request.session["platform_admin_role"] = admin["role"]
    request.session["platform_admin_force_password_change"] = bool(admin.get("force_password_change"))
    record_platform_audit(admin["username"], "platform_login", None, {"source": "platform_admin_login", "ip": login_ip})
    if request.session["platform_admin_force_password_change"]:
        flash(request, "error", "يجب تغيير كلمة مرور مدير المنصة أولًا.")
        return RedirectResponse(url="/platform-admin/account/password", status_code=303)
    flash(request, "success", "تم تسجيل دخول مدير المنصة.")
    return RedirectResponse(url="/platform-admin", status_code=303)


@app.get("/platform-admin/logout")
def platform_logout(request: Request) -> RedirectResponse:
    admin = platform_admin_session(request)
    if admin:
        record_platform_audit(admin["username"], "platform_logout", None, {})
    for key in ["platform_admin_id", "platform_admin_username", "platform_admin_display_name", "platform_admin_role", "platform_admin_force_password_change"]:
        request.session.pop(key, None)
    return RedirectResponse(url="/platform-admin/login", status_code=303)


@app.get("/platform-admin/account/password", response_class=HTMLResponse)
def platform_account_password_page(request: Request) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    admin = platform_admin_session(request) or {}
    admin_record = get_platform_admin_record(str(admin.get("username") or ""))
    return render_platform_template(
        request,
        "platform_admin.html",
        "أمان المنصة",
        view_mode="account_password",
        force_password_change=bool(admin.get("force_password_change")),
        error=None,
        **platform_security_data(request, admin_record),
    )


@app.post("/platform-admin/account/password", response_class=HTMLResponse)
def platform_account_password_submit(
    request: Request,
    current_password: str = Form(""),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    admin = platform_admin_session(request) or {}
    admin_record = get_platform_admin_record(str(admin.get("username") or ""))
    if not admin_record:
        for key in ["platform_admin_id", "platform_admin_username", "platform_admin_display_name", "platform_admin_role", "platform_admin_force_password_change"]:
            request.session.pop(key, None)
        return RedirectResponse(url="/platform-admin/login", status_code=303)
    if not admin_record.get("force_password_change"):
        current_hash = admin_record.get("password_hash")
        if not current_hash or not verify_password(current_password, current_hash):
            return render_platform_template(
                request,
                "platform_admin.html",
                "أمان المنصة",
                view_mode="account_password",
                force_password_change=bool(admin_record.get("force_password_change")),
                error="كلمة المرور الحالية غير صحيحة.",
                **platform_security_data(request, admin_record),
            )
    if len(new_password or "") < 8:
        return render_platform_template(
            request,
            "platform_admin.html",
            "أمان المنصة",
            view_mode="account_password",
            force_password_change=bool(admin_record.get("force_password_change")),
            error="كلمة المرور الجديدة يجب أن تكون 8 أحرف على الأقل.",
            **platform_security_data(request, admin_record),
        )
    if new_password != confirm_password:
        return render_platform_template(
            request,
            "platform_admin.html",
            "أمان المنصة",
            view_mode="account_password",
            force_password_change=bool(admin_record.get("force_password_change")),
            error="تأكيد كلمة المرور لا يطابق القيمة الجديدة.",
            **platform_security_data(request, admin_record),
        )
    set_platform_admin_password(int(admin_record["id"]), hash_password(new_password), force_password_change=False)
    request.session["platform_admin_force_password_change"] = False
    record_platform_audit(str(admin_record["username"]), "platform_password_changed", None, {"self_service": True})
    flash(request, "success", "تم تحديث كلمة مرور مدير المنصة.")
    return RedirectResponse(url="/platform-admin", status_code=303)


@app.post("/platform-admin/account/security/require-rotation")
def platform_account_require_rotation(request: Request) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    admin = platform_admin_session(request) or {}
    admin_record = get_platform_admin_record(str(admin.get("username") or ""))
    if not admin_record:
        return RedirectResponse(url="/platform-admin/login", status_code=303)
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                UPDATE platform_admins
                SET force_password_change = TRUE,
                    updated_at = NOW()
                WHERE id = %s
                """,
                (int(admin_record["id"]),),
            )
        con.commit()
    request.session["platform_admin_force_password_change"] = True
    record_platform_audit(str(admin_record["username"]), "platform_security_rotation_required", None, {"requested_by": "self"})
    flash(request, "success", "تم تفعيل طلب تغيير كلمة المرور في تسجيل الدخول القادم.")
    return RedirectResponse(url="/platform-admin/account/password", status_code=303)


def _platform_store_base_rows() -> List[Dict[str, Any]]:
    if platform_local_mode_enabled():
        return [local_platform_primary_store()]
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT
                    s.id,
                    s.store_key,
                    s.slug,
                    s.display_name,
                    s.legal_name,
                    s.status,
                    s.currency_code,
                    s.owner_name,
                    s.owner_email,
                    s.owner_phone,
                    s.notes,
                    s.created_at,
                    COALESCE(sd.host, ''),
                    COALESCE(sub.plan_code, ''),
                    COALESCE(sub.status, ''),
                    COALESCE(sub.recurring_fee, 0),
                    sub.renews_at,
                    sub.expires_at
                FROM stores s
                LEFT JOIN LATERAL (
                    SELECT host
                    FROM store_domains
                    WHERE store_id = s.id AND is_active = TRUE
                    ORDER BY is_primary DESC, id ASC
                    LIMIT 1
                ) sd ON TRUE
                LEFT JOIN LATERAL (
                    SELECT plan_code, status, recurring_fee, renews_at, expires_at
                    FROM subscriptions
                    WHERE store_id = s.id
                    ORDER BY created_at DESC
                    LIMIT 1
                ) sub ON TRUE
                ORDER BY s.created_at DESC, s.id DESC
                """
            )
            rows = cur.fetchall()
    return [
        {
            "id": int(row[0]),
            "store_key": row[1],
            "slug": row[2],
            "display_name": row[3],
            "legal_name": row[4],
            "status": row[5],
            "currency_code": row[6],
            "owner_name": row[7],
            "owner_email": row[8],
            "owner_phone": row[9],
            "notes": row[10],
            "created_at": row[11],
            "primary_host": row[12],
            "plan_code": row[13],
            "subscription_status": row[14],
            "recurring_fee": float(row[15] or 0),
            "renews_at": row[16],
            "expires_at": row[17],
        }
        for row in rows
    ]


def _platform_store_connection(store_id: int) -> Optional[Dict[str, Any]]:
    if platform_local_mode_enabled():
        return {
            "driver": "sqlite",
            "host": "localhost",
            "port": 0,
            "database_name": Path(DB_PATH).name,
            "username": "sqlite",
            "secret_ref": "",
            "ssl_mode": "disabled",
            "is_active": True,
            "updated_at": local_platform_now_iso(),
        }
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT driver, host, port, database_name, username, secret_ref, ssl_mode, is_active, updated_at
                FROM store_db_connections
                WHERE store_id = %s
                ORDER BY is_active DESC, id DESC
                LIMIT 1
                """,
                (store_id,),
            )
            db_row = cur.fetchone()
    if not db_row:
        return None
    return {
        "driver": db_row[0],
        "host": db_row[1],
        "port": int(db_row[2]),
        "database_name": db_row[3],
        "username": db_row[4],
        "secret_ref": db_row[5],
        "ssl_mode": db_row[6],
        "is_active": bool(db_row[7]),
        "updated_at": db_row[8],
    }


def _platform_subscription(store_id: int) -> Optional[Dict[str, Any]]:
    if platform_local_mode_enabled():
        store = local_platform_primary_store()
        return {
            "plan_code": store["plan_code"],
            "billing_model": "setup_plus_monthly",
            "setup_fee": 0,
            "recurring_fee": 0,
            "billing_currency": store["currency_code"],
            "status": store["subscription_status"],
            "starts_at": store["created_at"],
            "renews_at": store["renews_at"],
            "expires_at": store["expires_at"],
            "grace_until": "",
            "created_at": store["created_at"],
        }
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT plan_code, billing_model, setup_fee, recurring_fee, billing_currency,
                       status, starts_at, renews_at, expires_at, grace_until, created_at
                FROM subscriptions
                WHERE store_id = %s
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (store_id,),
            )
            row = cur.fetchone()
    if not row:
        return None
    return {
        "plan_code": row[0],
        "billing_model": row[1],
        "setup_fee": float(row[2] or 0),
        "recurring_fee": float(row[3] or 0),
        "billing_currency": row[4],
        "status": row[5],
        "starts_at": row[6],
        "renews_at": row[7],
        "expires_at": row[8],
        "grace_until": row[9],
        "created_at": row[10],
    }


def _platform_store_domains(store_id: int) -> List[Dict[str, Any]]:
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT host, domain_type, is_primary, is_active, created_at
                FROM store_domains
                WHERE store_id = %s
                ORDER BY is_primary DESC, id ASC
                """,
                (store_id,),
            )
            rows = cur.fetchall()
    return [
        {
            "host": row[0],
            "domain_type": row[1],
            "is_primary": bool(row[2]),
            "is_active": bool(row[3]),
            "created_at": row[4],
        }
        for row in rows
    ]


def get_store_bot_health(store_key: str) -> Dict[str, Any]:
    runtime = read_store_bot_runtime(store_key)
    configured = bool(runtime.get("configured"))
    service_ok = bool(runtime.get("service_ok"))
    binding_active = bool((runtime.get("binding") or {}).get("is_active"))
    service_state = str(runtime.get("service_state") or "").strip().lower()
    if configured and service_ok:
        label = "يعمل"
        details = runtime.get("service_state_label") or "-"
        ok = True
    elif binding_active and service_state == "unknown":
        label = "مربوط"
        details = "الربط مسجل في المنصة، لكن تعذر فحص الخدمة من هذه البيئة."
        ok = True
    elif configured:
        label = "مهيأ لكن متوقف"
        details = runtime.get("service_state_label") or "-"
        ok = False
    elif binding_active:
        label = "مربوط"
        details = "الربط مسجل في المنصة لكن ملف التوكن غير متاح للفحص."
        ok = False
    else:
        label = "غير مربوط"
        details = runtime.get("service_state_label") or "-"
        ok = False
    return {
        "ok": ok,
        "label": label,
        "details": details,
        "configured": configured,
        "service_ok": service_ok,
        "runtime": runtime,
    }


def build_store_operational_snapshot(store: Dict[str, Any], connection: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    cache_key = ("store_operational_snapshot", str(store.get("store_key") or ""), int(store.get("id") or 0))
    if not platform_local_mode_enabled():
        cached = _ttl_cache_get(cache_key, 20)
        if cached is not None:
            return dict(cached)
    store_dsn = get_store_dsn_from_connection(connection)
    db_health = get_store_db_health(connection)
    stats = get_store_counts_and_recent_flags(store_dsn) if db_health.get("ok") else {
        "members_count": 0,
        "teams_count": 0,
        "last_login_at": None,
        "mail_failed": False,
        "mail_failure_at": None,
    }
    mail_health = get_store_mail_health(store_dsn) if db_health.get("ok") else {
        "ok": False,
        "label": "غير متاح",
        "details": "تعذر قراءة إعدادات البريد بسبب مشكلة قاعدة البيانات.",
        "configured": False,
        "failed_recently": False,
    }
    if stats.get("mail_failed"):
        mail_health["ok"] = False
        mail_health["failed_recently"] = True
        mail_health["label"] = "فشل حديثًا"
        mail_health["details"] = f"آخر فشل إرسال: {format_platform_datetime(stats.get('mail_failure_at'))}"
    bot_health = get_store_bot_health(store["store_key"])
    subscription_status = str(store.get("subscription_status") or "").strip().lower()
    renews_at = store.get("renews_at")
    expires_at = store.get("expires_at")
    due_soon = False
    renewal_reference = renews_at or expires_at
    try:
        if renewal_reference:
            ref_dt = renewal_reference if isinstance(renewal_reference, datetime) else datetime.fromisoformat(str(renewal_reference).replace("Z", "+00:00"))
            if ref_dt.tzinfo is None:
                ref_dt = ref_dt.replace(tzinfo=LOCAL_TZ)
            due_soon = ref_dt <= now_local() + timedelta(days=3)
    except Exception:
        due_soon = False
    needs_attention = []
    if store.get("status") == "suspended":
        needs_attention.append("المتجر موقوف")
    if subscription_status in {"past_due", "expired"}:
        needs_attention.append("الاشتراك يحتاج معالجة")
    elif due_soon:
        needs_attention.append("التجديد خلال 3 أيام")
    if not db_health.get("ok"):
        needs_attention.append("مشكلة في قاعدة البيانات")
    if not bot_health.get("ok"):
        needs_attention.append("البوت يحتاج فحص")
    if not mail_health.get("ok"):
        needs_attention.append("البريد يحتاج فحص")
    result = {
        "db_health": db_health,
        "mail_health": mail_health,
        "bot_health": bot_health,
        "members_count": stats.get("members_count", 0),
        "teams_count": stats.get("teams_count", 0),
        "last_login_at": stats.get("last_login_at"),
        "last_login_at_label": format_platform_datetime(stats.get("last_login_at")),
        "needs_attention": needs_attention,
        "subscription_due_soon": due_soon,
        "subscription_status_label": pretty_platform_status(subscription_status, SUBSCRIPTION_STATUS_LABELS),
    }
    if not platform_local_mode_enabled():
        return dict(_ttl_cache_set(cache_key, dict(result), 20))
    return result


def format_platform_audit_details(action_key: str, details: Any) -> str:
    if details in (None, "", {}):
        return "-"
    if isinstance(details, str):
        try:
            details_obj = json.loads(details)
        except Exception:
            return details
    else:
        details_obj = details
    if not isinstance(details_obj, dict):
        return str(details_obj)
    if action_key == "store_created":
        return f"تم إنشاء المتجر {details_obj.get('store_key') or '-'}."
    if action_key == "store_deleted":
        return f"تم حذف المتجر {details_obj.get('store_key') or '-'}."
    if action_key == "store_status_updated":
        return f"الحالة الجديدة: {pretty_platform_status(str(details_obj.get('status') or ''), STORE_STATUS_LABELS)}."
    if action_key == "subscription_updated":
        return f"الخطة: {pretty_platform_status(str(details_obj.get('plan_code') or ''), PLAN_LABELS)}."
    if action_key == "platform_settings_updated":
        return (
            f"حد النشاط: {details_obj.get('activity_log_retention_limit', '-')}, "
            f"حد السلة: {details_obj.get('deleted_items_retention_limit', '-')}, "
            f"المتاجر المطبقة: {details_obj.get('stores_pruned', '-')}"
        )
    if action_key == "store_admin_password_reset":
        return f"تمت إعادة تعيين كلمة مرور المدير {details_obj.get('web_username') or '-'}."
    if action_key == "store_email_tested":
        return f"نتيجة الاختبار: {details_obj.get('status') or '-'}."
    if action_key == "store_bot_tested":
        return f"نتيجة الاختبار: {details_obj.get('status') or '-'}."
    if action_key == "store_subscription_extended":
        return f"تمديد {details_obj.get('days', '-')} يومًا حتى {details_obj.get('new_expires_at') or '-'}."
    if action_key == "store_secret_revealed":
        return f"إظهار {details_obj.get('field_label') or '-'} لمرة واحدة."
    parts = []
    for key, value in details_obj.items():
        if value in (None, "", []):
            continue
        parts.append(f"{key}: {value}")
    return " | ".join(parts) if parts else "-"


def format_platform_audit_row(row: Dict[str, Any]) -> Dict[str, Any]:
    action_key = str(row.get("action_key") or "")
    return {
        **row,
        "action_label": PLATFORM_AUDIT_LABELS.get(action_key, action_key),
        "details_text": format_platform_audit_details(action_key, row.get("details")),
        "created_at_label": format_platform_datetime(row.get("created_at")),
    }


def platform_dashboard_data() -> Dict[str, Any]:
    if not platform_local_mode_enabled():
        cached = _ttl_cache_get(("platform_dashboard_data",), 15)
        if cached is not None:
            return dict(cached)
    if platform_local_mode_enabled():
        stores = list_platform_stores_data()
        with get_platform_sqlite_conn() as con:
            cur = con.cursor()
            cur.execute("SELECT COUNT(*) FROM platform_admins WHERE is_active = 1")
            admins_count = int(cur.fetchone()[0] or 0)
        recent_audit = list_platform_audit_rows(page=1, limit=8).get("rows", [])
        attention_rows = [item for item in stores if item["needs_attention"]]
        notifications = build_platform_notifications()
        return {
            "summary_cards": [
                {"label": "إجمالي المتاجر", "value": len(stores)},
                {"label": "المتاجر الموقوفة", "value": sum(1 for item in stores if item.get("status") == "suspended")},
                {"label": "تجديد خلال 3 أيام", "value": sum(1 for item in stores if item.get("subscription_due_soon"))},
                {"label": "متاجر فشل فيها البريد", "value": sum(1 for item in stores if not item.get("mail_health", {}).get("ok"))},
                {"label": "متاجر فشل فيها البوت", "value": sum(1 for item in stores if not item.get("bot_health", {}).get("ok"))},
                {"label": "قواعد بيانات غير سليمة", "value": sum(1 for item in stores if not item.get("db_health", {}).get("ok"))},
                {"label": "المتاجر النشطة", "value": sum(1 for item in stores if item.get("status") == "active")},
                {"label": "مديرو المنصة", "value": admins_count},
            ],
            "attention_rows": attention_rows[:10],
            "latest_notifications": notifications[:5],
            "recent_stores": stores[:6],
            "recent_audit": recent_audit,
        }
    stores = []
    for base_store in _platform_store_base_rows():
        connection = _platform_store_connection(base_store["id"])
        stores.append({**base_store, **build_store_operational_snapshot(base_store, connection)})
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM platform_admins WHERE is_active = TRUE")
            admins_count = int(cur.fetchone()[0] or 0)
            cur.execute(
                """
                SELECT actor_identifier, action_key, created_at, details
                FROM platform_audit_logs
                ORDER BY created_at DESC
                LIMIT 8
                """
            )
            recent_audit = [
                {"actor_identifier": row[0], "action_key": row[1], "created_at": row[2], "details": row[3]}
                for row in cur.fetchall()
            ]
    attention_rows = [item for item in stores if item["needs_attention"]]
    notifications = build_platform_notifications()
    result = {
        "summary_cards": [
            {"label": "إجمالي المتاجر", "value": len(stores)},
            {"label": "المتاجر الموقوفة", "value": sum(1 for item in stores if item.get("status") == "suspended")},
            {"label": "تجديد خلال 3 أيام", "value": sum(1 for item in stores if item.get("subscription_due_soon"))},
            {"label": "متاجر فشل فيها البريد", "value": sum(1 for item in stores if not item.get("mail_health", {}).get("ok"))},
            {"label": "متاجر فشل فيها البوت", "value": sum(1 for item in stores if not item.get("bot_health", {}).get("ok"))},
            {"label": "قواعد بيانات غير سليمة", "value": sum(1 for item in stores if not item.get("db_health", {}).get("ok"))},
            {"label": "المتاجر النشطة", "value": sum(1 for item in stores if item.get("status") == "active")},
            {"label": "مديرو المنصة", "value": admins_count},
        ],
        "attention_rows": attention_rows[:10],
        "latest_notifications": notifications[:5],
        "recent_stores": stores[:6],
        "recent_audit": [format_platform_audit_row(item) for item in recent_audit],
    }
    if not platform_local_mode_enabled():
        return dict(_ttl_cache_set(("platform_dashboard_data",), dict(result), 15))
    return result


def list_platform_stores_data(search_text: str = "", status_filter: str = "", subscription_filter: str = "") -> List[Dict[str, Any]]:
    normalized_search = (search_text or "").strip().lower()
    normalized_status = (status_filter or "").strip().lower()
    normalized_subscription = (subscription_filter or "").strip().lower()
    stores = []
    for item in _platform_store_base_rows():
        haystack = " ".join([str(item.get("display_name") or ""), str(item.get("store_key") or ""), str(item.get("primary_host") or "")]).lower()
        if normalized_search and normalized_search not in haystack:
            continue
        if normalized_status and str(item.get("status") or "").lower() != normalized_status:
            continue
        if normalized_subscription and str(item.get("subscription_status") or "").lower() != normalized_subscription:
            continue
        connection = _platform_store_connection(item["id"])
        snapshot = build_store_operational_snapshot(item, connection)
        stores.append(
            {
                **item,
                **snapshot,
                "plan_label": pretty_platform_status(item.get("plan_code", ""), PLAN_LABELS),
                "store_status_label": pretty_platform_status(item.get("status", ""), STORE_STATUS_LABELS),
                "subscription_status_label": pretty_platform_status(item.get("subscription_status", ""), SUBSCRIPTION_STATUS_LABELS),
            }
        )
    return stores


def format_platform_money_totals(totals: Dict[str, float]) -> str:
    parts: List[str] = []
    for currency_code, amount in totals.items():
        try:
            numeric = float(amount or 0)
        except Exception:
            numeric = 0.0
        if not numeric:
            continue
        if abs(numeric - round(numeric)) < 0.0001:
            amount_label = f"{int(round(numeric)):,}"
        else:
            amount_label = f"{numeric:,.2f}"
        parts.append(f"{amount_label} {currency_code}")
    return " + ".join(parts) if parts else "0"


def fetch_store_recent_invoices(store_dsn: str, *, limit: int = 6) -> List[Dict[str, Any]]:
    if platform_local_mode_enabled():
        con = get_conn()
        try:
            cur = con.cursor()
            cur.execute(
                """
                SELECT invoice_number, invoice_kind, amount, email_to, sent_email, created_at
                FROM invoice_records
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (max(1, int(limit)),),
            )
            rows = cur.fetchall()
        finally:
            con.close()
        return [
            {
                "invoice_number": str(row[0] or "-"),
                "invoice_kind": str(row[1] or ""),
                "amount": float(row[2] or 0),
                "email_to": str(row[3] or ""),
                "sent_email": bool(row[4]),
                "created_at": row[5],
            }
            for row in rows
        ]
    if not store_dsn or psycopg is None:
        return []
    try:
        with psycopg.connect(store_dsn) as con:
            with con.cursor() as cur:
                cur.execute(
                    """
                    SELECT invoice_number, invoice_kind, amount, email_to, sent_email, created_at
                    FROM invoice_records
                    ORDER BY created_at DESC, id DESC
                    LIMIT %s
                    """,
                    (max(1, int(limit)),),
                )
                rows = cur.fetchall()
    except Exception:
        return []
    return [
        {
            "invoice_number": str(row[0] or "-"),
            "invoice_kind": str(row[1] or ""),
            "amount": float(row[2] or 0),
            "email_to": str(row[3] or ""),
            "sent_email": bool(row[4]),
            "created_at": row[5],
        }
        for row in rows
    ]


def platform_finance_data() -> Dict[str, Any]:
    if platform_local_mode_enabled():
        subscriptions: List[Dict[str, Any]] = []
        attention_items: List[Dict[str, Any]] = []
        recent_invoices: List[Dict[str, Any]] = []
        totals: Dict[str, float] = {}
        for store in _platform_store_base_rows():
            snapshot = local_platform_snapshot(store)
            subscription = _platform_subscription(store["id"]) or {}
            billing_currency = str(subscription.get("billing_currency") or store.get("currency_code") or "YER")
            recurring_fee = float(subscription.get("recurring_fee") or 0)
            setup_fee = float(subscription.get("setup_fee") or 0)
            totals[billing_currency] = totals.get(billing_currency, 0.0) + recurring_fee + setup_fee
            finance_note = "تشغيل محلي على قاعدة SQLite الحالية."
            subscriptions.append(
                {
                    "store_key": store["store_key"],
                    "display_name": store["display_name"],
                    "plan_label": pretty_platform_status(subscription.get("plan_code", ""), PLAN_LABELS),
                    "status": subscription.get("status") or "active",
                    "status_label": pretty_platform_status(subscription.get("status", ""), SUBSCRIPTION_STATUS_LABELS),
                    "expires_at_label": format_platform_datetime(subscription.get("expires_at")),
                    "recurring_fee": recurring_fee,
                    "setup_fee": setup_fee,
                    "billing_currency": billing_currency,
                    "members_count": snapshot["members_count"],
                    "teams_count": snapshot["teams_count"],
                    "finance_note": finance_note,
                }
            )
            if snapshot["needs_attention"]:
                attention_items.append(
                    {
                        "display_name": store["display_name"],
                        "description": store["store_key"],
                        "badge_label": "متابعة",
                        "badge_tone": "warn",
                        "note": "، ".join(snapshot["needs_attention"]),
                        "action_url": f"/platform-admin/stores/{store['store_key']}",
                    }
                )
            for invoice in fetch_store_recent_invoices("", limit=6):
                recent_invoices.append(
                    {
                        **invoice,
                        "store_name": store["display_name"],
                        "created_at_label": format_platform_datetime(invoice.get("created_at")),
                        "status_label": "مرسل" if invoice.get("sent_email") else "غير مرسل",
                    }
                )
                break
        return {
            "kpis": [
                {"label": "إجمالي الاشتراكات", "value": len(subscriptions), "tone": "info"},
                {"label": "إيراد مجمع", "value": format_platform_money_totals(totals), "tone": "info"},
                {"label": "عناصر تحتاج متابعة", "value": len(attention_items), "tone": "warn" if attention_items else "info"},
                {"label": "عدد الفواتير الحديثة", "value": len(recent_invoices), "tone": "info"},
            ],
            "attention_items": attention_items,
            "subscriptions": subscriptions,
            "recent_invoices": recent_invoices[:6],
        }
    subscriptions: List[Dict[str, Any]] = []
    attention_items: List[Dict[str, Any]] = []
    recent_invoices: List[Dict[str, Any]] = []
    total_revenue_by_currency: Dict[str, float] = {}
    active_subscriptions = 0
    due_soon_count = 0
    suspended_subscriptions = 0
    unpaid_invoices = 0

    for store in _platform_store_base_rows():
        connection = _platform_store_connection(store["id"])
        snapshot = build_store_operational_snapshot(store, connection)
        subscription = _platform_subscription(store["id"]) or {}
        store_dsn = get_store_dsn_from_connection(connection)
        billing_currency = str(subscription.get("billing_currency") or store.get("currency_code") or "YER").strip() or "YER"
        recurring_fee = float(subscription.get("recurring_fee") or 0)
        setup_fee = float(subscription.get("setup_fee") or 0)
        subscription_status = str(subscription.get("status") or store.get("subscription_status") or "").strip().lower()

        total_revenue_by_currency[billing_currency] = total_revenue_by_currency.get(billing_currency, 0.0) + recurring_fee + setup_fee
        if subscription_status == "active":
            active_subscriptions += 1
        if snapshot.get("subscription_due_soon"):
            due_soon_count += 1
        if subscription_status in {"past_due", "expired", "suspended"}:
            suspended_subscriptions += 1
        if subscription_status in {"past_due", "expired"}:
            unpaid_invoices += 1

        mail_health = snapshot.get("mail_health", {})
        payment_issue = subscription_status in {"past_due", "expired"}
        finance_note_parts: List[str] = []
        if payment_issue:
            finance_note_parts.append("الاشتراك يحتاج تحصيل أو تمديد")
        if snapshot.get("subscription_due_soon"):
            finance_note_parts.append("الاشتراك قريب الانتهاء خلال 3 أيام")
        if not mail_health.get("ok"):
            finance_note_parts.append("إعدادات البريد المالية غير مكتملة")
        if not finance_note_parts:
            finance_note_parts.append("الوضع المالي مستقر حاليًا")

        subscriptions.append(
            {
                "store_key": store["store_key"],
                "display_name": store["display_name"],
                "plan_label": pretty_platform_status(str(subscription.get("plan_code") or store.get("plan_code") or ""), PLAN_LABELS),
                "status": subscription_status,
                "status_label": pretty_platform_status(subscription_status, SUBSCRIPTION_STATUS_LABELS),
                "expires_at": subscription.get("expires_at") or store.get("expires_at"),
                "expires_at_label": format_platform_datetime(subscription.get("expires_at") or store.get("expires_at")),
                "renews_at_label": format_platform_datetime(subscription.get("renews_at") or store.get("renews_at")),
                "price_label": f"{recurring_fee:,.0f} {billing_currency}" if recurring_fee else f"0 {billing_currency}",
                "setup_fee_label": f"{setup_fee:,.0f} {billing_currency}" if setup_fee else f"0 {billing_currency}",
                "members_count": snapshot.get("members_count", 0),
                "teams_count": snapshot.get("teams_count", 0),
                "mail_health": mail_health,
                "bot_health": snapshot.get("bot_health", {}),
                "details_url": f"/platform-admin/stores/{store['store_key']}",
                "finance_note": " • ".join(finance_note_parts),
            }
        )

        if payment_issue or snapshot.get("subscription_due_soon") or not mail_health.get("ok"):
            badge_label = "غير مدفوع" if payment_issue else ("قريب الانتهاء" if snapshot.get("subscription_due_soon") else "مشكلة دفع")
            tone = "danger" if payment_issue else "warn"
            attention_items.append(
                {
                    "store_key": store["store_key"],
                    "display_name": store["display_name"],
                    "badge_label": badge_label,
                    "badge_tone": tone,
                    "description": " • ".join(finance_note_parts),
                    "details_url": f"/platform-admin/stores/{store['store_key']}",
                }
            )

        for invoice in fetch_store_recent_invoices(store_dsn, limit=4):
            invoice_status = "غير مدفوع" if subscription_status in {"past_due", "expired"} else "مدفوع"
            invoice_tone = "danger" if invoice_status == "غير مدفوع" else "ok"
            recent_invoices.append(
                {
                    "invoice_number": invoice["invoice_number"],
                    "store_name": store["display_name"],
                    "amount_label": f"{invoice['amount']:,.0f} {billing_currency}",
                    "status_label": invoice_status,
                    "status_tone": invoice_tone,
                    "created_at": invoice["created_at"],
                    "created_at_label": format_platform_datetime(invoice["created_at"]),
                    "store_url": f"/platform-admin/stores/{store['store_key']}",
                }
            )

    def _platform_sort_timestamp(value: Any, fallback: datetime) -> float:
        if not value:
            return fallback.timestamp()
        try:
            if isinstance(value, datetime):
                dt = value
            else:
                dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = LOCAL_TZ.localize(dt)
            return dt.astimezone(LOCAL_TZ).timestamp()
        except Exception:
            return fallback.timestamp()

    subscriptions.sort(
        key=lambda item: (
            0 if item["status"] in {"past_due", "expired"} else 1 if item["status"] == "trial" else 2,
            _platform_sort_timestamp(item.get("expires_at"), datetime.max.replace(tzinfo=LOCAL_TZ)),
        )
    )
    attention_items.sort(key=lambda item: (0 if item["badge_tone"] == "danger" else 1, item["display_name"]))
    recent_invoices.sort(key=lambda item: _platform_sort_timestamp(item.get("created_at"), datetime.min.replace(tzinfo=LOCAL_TZ)), reverse=True)

    finance_kpis = [
        {"label": "إجمالي الإيرادات", "value": format_platform_money_totals(total_revenue_by_currency), "tone": "info"},
        {"label": "عدد الاشتراكات النشطة", "value": active_subscriptions, "tone": "ok"},
        {"label": "اشتراكات قريبة الانتهاء", "value": due_soon_count, "tone": "warn"},
        {"label": "اشتراكات متوقفة", "value": suspended_subscriptions, "tone": "danger"},
        {"label": "فواتير غير مدفوعة", "value": unpaid_invoices, "tone": "danger"},
    ]

    return {
        "kpis": finance_kpis,
        "attention_items": attention_items[:12],
        "subscriptions": subscriptions,
        "recent_invoices": recent_invoices[:12],
    }


def get_platform_store_detail(store_key: str) -> Optional[Dict[str, Any]]:
    if platform_local_mode_enabled():
        base_store = local_platform_primary_store()
        if base_store["store_key"] != store_key:
            return None
        snapshot = local_platform_snapshot(base_store)
        subscription = _platform_subscription(base_store["id"])
        audit_rows = list_platform_audit_rows(page=1, limit=20, store_key=store_key).get("rows", [])
        local_mail_config = resolved_email_delivery_config()
        return {
            "store": base_store,
            "connection": _platform_store_connection(base_store["id"]),
            "subscription": subscription,
            "domains": [
                {"host": "localhost", "domain_type": "local", "is_primary": True, "is_active": True}
            ],
            "bot_binding": None,
            "audit_rows": audit_rows,
            "latest_provision_job": None,
            "mail_config": {
                "use_global_email": get_store_use_global_email(),
                "source_label": "البريد العام للمنصة" if local_mail_config.get("source") == "global" else "بريد SMTP الخاص بالمتجر",
                "from_email": local_mail_config.get("from_email") or "",
                "host": local_mail_config.get("host") or "",
            },
            "subscription_status_label": pretty_platform_status(base_store["subscription_status"], SUBSCRIPTION_STATUS_LABELS),
            **snapshot,
        }
    base_store = next((item for item in _platform_store_base_rows() if item["store_key"] == store_key), None)
    if not base_store:
        return None
    connection = _platform_store_connection(base_store["id"])
    subscription = _platform_subscription(base_store["id"])
    domains = _platform_store_domains(base_store["id"])
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                """
                SELECT process_key, binding_mode, is_active, created_at
                FROM store_bot_bindings
                WHERE store_id = %s
                ORDER BY is_active DESC, id DESC
                LIMIT 1
                """,
                (base_store["id"],),
            )
            bot_row = cur.fetchone()
            cur.execute(
                """
                SELECT actor_identifier, action_key, details, created_at
                FROM platform_audit_logs
                WHERE store_id = %s
                ORDER BY created_at DESC
                LIMIT 20
                """,
                (base_store["id"],),
            )
            audit_rows = [
                {"actor_identifier": item[0], "action_key": item[1], "details": item[2], "created_at": item[3]}
                for item in cur.fetchall()
            ]
    bot_binding = None
    if bot_row:
        bot_binding = {
            "process_key": bot_row[0],
            "binding_mode": bot_row[1],
            "is_active": bool(bot_row[2]),
            "created_at": bot_row[3],
        }
    snapshot = build_store_operational_snapshot(base_store, connection)
    store_dsn = get_store_dsn_from_connection(connection)
    mail_settings = read_store_runtime_settings(
        store_dsn,
        ["store_name", "use_global_email", "sender_email", "sender_name", "smtp_host", "smtp_port", "smtp_username", "smtp_password"],
    ) if store_dsn else {}
    mail_config = resolve_mail_config_from_settings(mail_settings)
    primary_admin = get_store_primary_admin(store_dsn) if store_dsn else None
    return {
        "store": base_store,
        "domains": domains,
        "connection": connection,
        "subscription": subscription,
        "bot_binding": bot_binding,
        "primary_admin": primary_admin,
        "db_health": snapshot["db_health"],
        "mail_health": snapshot["mail_health"],
        "mail_config": mail_config,
        "bot_health": snapshot["bot_health"],
        "members_count": snapshot["members_count"],
        "teams_count": snapshot["teams_count"],
        "last_login_at_label": snapshot["last_login_at_label"],
        "needs_attention": snapshot["needs_attention"],
        "subscription_status_label": snapshot["subscription_status_label"],
        "audit_rows": [format_platform_audit_row(item) for item in audit_rows],
        "latest_provision_job": latest_provision_job_for_store(base_store["id"]),
    }


def list_platform_audit_rows(
    page: int = 1,
    limit: int = 50,
    store_key: str = "",
    action_key: str = "",
    actor: str = "",
    date_from: str = "",
    date_to: str = "",
) -> Dict[str, Any]:
    if platform_local_mode_enabled():
        page = max(1, int(page or 1))
        offset = (page - 1) * limit
        with get_platform_sqlite_conn() as con:
            cur = con.cursor()
            cur.execute(
                """
                SELECT actor_type, actor_identifier, action_key, store_id, details, created_at
                FROM platform_audit_logs
                ORDER BY created_at DESC, id DESC
                """
            )
            raw_rows = cur.fetchall()
        mapped_rows: List[Dict[str, Any]] = []
        for item in raw_rows:
            current_store_key = DEFAULT_STORE_KEY if item[3] else ""
            row = {
                "actor_type": item[0],
                "actor_identifier": item[1],
                "action_key": item[2],
                "store_id": item[3],
                "details": item[4],
                "created_at": item[5],
                "store_key": current_store_key,
            }
            if store_key and current_store_key != store_key:
                continue
            if action_key and str(item[2] or "") != action_key:
                continue
            if actor and actor.strip().lower() not in str(item[1] or "").lower():
                continue
            from_dt = parse_platform_date(date_from)
            to_dt = parse_platform_date(date_to)
            created_at_dt = parse_platform_date(str(item[5] or ""))
            if from_dt and created_at_dt and created_at_dt < from_dt:
                continue
            if to_dt and created_at_dt and created_at_dt > (to_dt + timedelta(days=1) if len((date_to or "").strip()) == 10 else to_dt):
                continue
            mapped_rows.append(row)
        total_rows = len(mapped_rows)
        page_rows = mapped_rows[offset:offset + limit]
        total_pages = max(1, math.ceil(total_rows / limit))
        return {
            "rows": [format_platform_audit_row(item) for item in page_rows],
            "page": page,
            "total_pages": total_pages,
            "total_rows": total_rows,
            "filters": {
                "store_key": store_key or "",
                "action_key": action_key or "",
                "actor": actor or "",
                "date_from": date_from or "",
                "date_to": date_to or "",
            },
        }
    page = max(1, int(page or 1))
    offset = (page - 1) * limit
    conditions = ["1=1"]
    params: List[Any] = []
    if (store_key or "").strip():
        conditions.append("COALESCE(s.store_key, '') = %s")
        params.append(store_key.strip())
    if (action_key or "").strip():
        conditions.append("pal.action_key = %s")
        params.append(action_key.strip())
    if (actor or "").strip():
        conditions.append("LOWER(pal.actor_identifier) LIKE %s")
        params.append(f"%{actor.strip().lower()}%")
    from_dt = parse_platform_date(date_from)
    if from_dt:
        conditions.append("pal.created_at >= %s")
        params.append(from_dt)
    to_dt = parse_platform_date(date_to)
    if to_dt:
        conditions.append("pal.created_at <= %s")
        params.append(to_dt + timedelta(days=1) if len((date_to or "").strip()) == 10 else to_dt)
    where_sql = " WHERE " + " AND ".join(conditions)
    with get_platform_conn() as con:
        with con.cursor() as cur:
            cur.execute(
                f"SELECT COUNT(*) FROM platform_audit_logs pal LEFT JOIN stores s ON s.id = pal.store_id {where_sql}",
                tuple(params),
            )
            total_rows = int(cur.fetchone()[0] or 0)
            cur.execute(
                f"""
                SELECT pal.actor_type, pal.actor_identifier, pal.action_key, pal.store_id, pal.details, pal.created_at, COALESCE(s.store_key, '')
                FROM platform_audit_logs pal
                LEFT JOIN stores s ON s.id = pal.store_id
                {where_sql}
                ORDER BY pal.created_at DESC
                LIMIT %s OFFSET %s
                """,
                tuple(params + [limit, offset]),
            )
            rows = [
                {
                    "actor_type": item[0],
                    "actor_identifier": item[1],
                    "action_key": item[2],
                    "store_id": item[3],
                    "details": item[4],
                    "created_at": item[5],
                    "store_key": item[6],
                }
                for item in cur.fetchall()
            ]
    total_pages = max(1, math.ceil(total_rows / limit))
    return {
        "rows": [format_platform_audit_row(item) for item in rows],
        "page": page,
        "total_pages": total_pages,
        "total_rows": total_rows,
        "filters": {
            "store_key": store_key or "",
            "action_key": action_key or "",
            "actor": actor or "",
            "date_from": date_from or "",
            "date_to": date_to or "",
        },
    }


def build_platform_audit_csv(audit_rows: List[Dict[str, Any]]) -> str:
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(["النوع", "المدير", "العملية", "المتجر", "التفاصيل", "الوقت"])
    for row in audit_rows:
        writer.writerow(
            [
                row.get("actor_type") or "",
                row.get("actor_identifier") or "",
                row.get("action_label") or row.get("action_key") or "",
                row.get("store_key") or "",
                row.get("details_text") or "",
                row.get("created_at_label") or "",
            ]
        )
    return output.getvalue()


def stash_platform_reveal(request: Request, store_key: str, field_key: str, field_label: str, value: str) -> None:
    request.session["platform_reveal_once"] = {
        "store_key": store_key,
        "field_key": field_key,
        "field_label": field_label,
        "value": value,
    }


def pop_platform_reveal(request: Request, store_key: str) -> Dict[str, str]:
    payload = request.session.pop("platform_reveal_once", None) or {}
    if payload.get("store_key") != store_key:
        return {}
    return payload


def reset_store_admin_login(detail: Dict[str, Any], actor: str, action: str, new_username: str = "") -> Dict[str, str]:
    connection = detail.get("connection")
    store_dsn = get_store_dsn_from_connection(connection)
    admin_user = get_store_primary_admin(store_dsn)
    if not admin_user:
        raise RuntimeError("لم يتم العثور على مدير متجر بصلاحية دخول للويب.")
    normalized_action = (action or "").strip().lower()
    if normalized_action not in {"username", "password", "account"}:
        raise RuntimeError("نوع إعادة التعيين غير معروف.")
    old_username = str(admin_user.get("web_username") or "").strip()
    target_username = old_username
    if normalized_action in {"username", "account"}:
        try:
            target_username = validate_web_username(new_username)
        except Exception as exc:
            raise RuntimeError("اسم المستخدم يجب أن يكون من 3 إلى 64 حرفًا، ويقبل الحروف الإنجليزية والأرقام و . _ - فقط.") from exc
    reset_password = normalized_action in {"password", "account"}
    temp_password = f"Temp{secrets.randbelow(900000)+100000}!Ai" if reset_password else ""
    now_iso = datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds")
    with psycopg.connect(store_dsn) as con:
        with con.cursor() as cur:
            if normalized_action in {"username", "account"}:
                cur.execute("""SELECT user_id FROM bot_users WHERE LOWER(COALESCE(web_username, '')) = LOWER(%s) AND user_id <> %s LIMIT 1""", (target_username, admin_user["user_id"]))
                if cur.fetchone():
                    raise RuntimeError("اسم المستخدم الجديد مستخدم بالفعل داخل هذا المتجر.")
            if normalized_action == "username":
                cur.execute("""UPDATE bot_users SET web_username=%s, updated_at=%s WHERE user_id=%s""", (target_username, now_iso, admin_user["user_id"]))
            elif normalized_action == "password":
                cur.execute("""UPDATE bot_users SET password_hash=%s, failed_login_attempts=0, locked_until=NULL, password_reset_required=1, password_changed_at=%s, updated_at=%s WHERE user_id=%s""", (hash_password(temp_password), now_iso, now_iso, admin_user["user_id"]))
            else:
                cur.execute("""UPDATE bot_users SET web_username=%s, password_hash=%s, failed_login_attempts=0, locked_until=NULL, password_reset_required=1, password_changed_at=%s, updated_at=%s WHERE user_id=%s""", (target_username, hash_password(temp_password), now_iso, now_iso, admin_user["user_id"]))
        con.commit()
    audit_action = {"username": "store_admin_username_reset", "password": "store_admin_password_reset", "account": "store_admin_account_reset"}[normalized_action]
    record_platform_audit(actor, audit_action, detail["store"]["id"], {"store_key": detail["store"]["store_key"], "old_web_username": old_username, "web_username": target_username, "password_reset": reset_password})
    return {"web_username": target_username, "old_web_username": old_username, "password": temp_password, "action": normalized_action}


def reset_store_admin_password(detail: Dict[str, Any], actor: str) -> Dict[str, str]:
    connection = detail.get("connection")
    store_dsn = get_store_dsn_from_connection(connection)
    admin_user = get_store_primary_admin(store_dsn)
    if not admin_user:
        raise RuntimeError("لم يتم العثور على مدير متجر بصلاحية دخول للويب.")
    temp_password = f"Temp{secrets.randbelow(900000)+100000}!Ai"
    with psycopg.connect(store_dsn) as con:
        with con.cursor() as cur:
            cur.execute(
                """
                UPDATE bot_users
                SET password_hash = %s,
                    failed_login_attempts = 0,
                    locked_until = NULL,
                    password_reset_required = 1,
                    password_changed_at = %s,
                    updated_at = %s
                WHERE user_id = %s
                """,
                (
                    hash_password(temp_password),
                    datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds"),
                    datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds"),
                    admin_user["user_id"],
                ),
            )
        con.commit()
    record_platform_audit(actor, "store_admin_password_reset", detail["store"]["id"], {"store_key": detail["store"]["store_key"], "web_username": admin_user["web_username"]})
    return {"web_username": admin_user["web_username"], "password": temp_password}


def send_store_test_email(detail: Dict[str, Any], actor: str) -> Dict[str, str]:
    connection = detail.get("connection")
    store_dsn = get_store_dsn_from_connection(connection)
    settings = read_store_runtime_settings(
        store_dsn,
        ["store_name", "use_global_email", "notification_email", "sender_email", "sender_name", "smtp_host", "smtp_port", "smtp_username", "smtp_password"],
    )
    resolved_mail = resolve_mail_config_from_settings(settings)
    target_email = clean_mail_address(settings.get("notification_email") or settings.get("sender_email") or "")
    if not target_email:
        target_email = clean_mail_address(resolved_mail.get("from_email") or "")
    if not target_email:
        raise RuntimeError("لا يوجد بريد لاختبار الإرسال.")
    host = clean_mail_header_value(resolved_mail.get("host") or "")
    port = int(str(resolved_mail.get("port") or "587").strip() or "587")
    username = clean_mail_address(resolved_mail.get("username") or "")
    password = str(settings.get("smtp_password") or (SMTP_PASSWORD if resolved_mail.get("source") == "global" else "") or "").strip()
    sender_email = clean_mail_address(resolved_mail.get("from_email") or "")
    sender_name = clean_mail_header_value(resolved_mail.get("from_name") or detail["store"]["display_name"] or "Store")
    if not all([host, port, sender_email, username, password]):
        raise RuntimeError("إعدادات SMTP غير مكتملة لهذا المتجر.")
    message = EmailMessage()
    message["Subject"] = clean_mail_header_value(f"اختبار البريد - {detail['store']['display_name']}")
    message["From"] = formataddr((clean_mail_header_value(sender_name or "Store"), sender_email))
    message["To"] = target_email
    message.set_content(
        f"هذا بريد اختبار للتأكد من أن إعدادات الإرسال تعمل لمتجر {detail['store']['display_name']}.",
        charset="utf-8",
    )
    with smtplib.SMTP(host, port, timeout=30) as server:
        server.ehlo()
        if SMTP_USE_TLS:
            server.starttls()
            server.ehlo()
        if username:
            server.login(username, password)
        server.send_message(message)
    record_platform_audit(actor, "store_email_tested", detail["store"]["id"], {"store_key": detail["store"]["store_key"], "status": "sent", "target_email": target_email})
    return {"target_email": target_email}


def test_store_bot(detail: Dict[str, Any], actor: str) -> Dict[str, str]:
    runtime = read_store_bot_runtime(detail["store"]["store_key"])
    secret_path = resolve_existing_secret_path(str(runtime.get("secret_path") or ""), f"{detail['store']['store_key']}_telegram.env")
    env_values = _read_env_key_values(secret_path) if secret_path.exists() else {}
    token = str(env_values.get("BOT_TOKEN") or "").strip()
    if not token and str(runtime.get("process_key") or "").strip() == (BOT_PROCESS_KEY or "ai-zone-bot.service").strip():
        token = str(BOT_TOKEN or "").strip()
    if not token:
        raise RuntimeError("لا يوجد توكن محفوظ لهذا البوت.")
    bot_info = validate_telegram_bot_token(token)
    record_platform_audit(actor, "store_bot_tested", detail["store"]["id"], {"store_key": detail["store"]["store_key"], "status": "ok", "bot_username": bot_info.get("bot_username") or "-"})
    return {"bot_username": bot_info.get("bot_username") or "-", "bot_name": bot_info.get("bot_name") or "-"}


def extend_platform_subscription_quick(store_key: str, actor: str, days: int = 30) -> Dict[str, Any]:
    detail = get_platform_store_detail(store_key)
    if not detail:
        raise RuntimeError("المتجر غير موجود.")
    subscription = detail.get("subscription") or {}
    base_date = None
    for candidate in [subscription.get("expires_at"), subscription.get("renews_at")]:
        if candidate:
            try:
                base_date = candidate if isinstance(candidate, datetime) else datetime.fromisoformat(str(candidate).replace("Z", "+00:00"))
                if base_date.tzinfo is None:
                    base_date = LOCAL_TZ.localize(base_date)
                break
            except Exception:
                continue
    if base_date is None or base_date < now_local():
        base_date = now_local()
    new_expiry = base_date + timedelta(days=max(int(days or 0), 1))
    payload = {
        "plan_code": subscription.get("plan_code") or "founder",
        "billing_model": subscription.get("billing_model") or "setup_plus_monthly",
        "setup_fee": subscription.get("setup_fee") or 0,
        "recurring_fee": subscription.get("recurring_fee") or 0,
        "billing_currency": subscription.get("billing_currency") or detail["store"]["currency_code"] or "YER",
        "subscription_status": "active",
        "renews_at": new_expiry.isoformat(timespec="seconds"),
        "expires_at": new_expiry.isoformat(timespec="seconds"),
        "grace_until": "",
    }
    update_platform_subscription(store_key, payload, actor)
    record_platform_audit(actor, "store_subscription_extended", detail["store"]["id"], {"store_key": store_key, "days": days, "new_expires_at": new_expiry.isoformat(timespec="seconds")})
    return {"days": days, "new_expires_at": new_expiry.isoformat(timespec="seconds")}


@app.get("/platform-admin", response_class=HTMLResponse)
def platform_dashboard_page(request: Request) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    return render_platform_template(request, "platform_admin.html", "لوحة المنصة", view_mode="dashboard", **platform_dashboard_data())


@app.get("/platform-admin/notifications", response_class=HTMLResponse)
def platform_notifications_page(request: Request) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    return render_platform_template(
        request,
        "platform_admin.html",
        "إشعارات المنصة",
        view_mode="platform_notifications",
        **platform_notifications_data(limit=50),
    )


@app.get("/platform-admin/settings", response_class=HTMLResponse)
def platform_settings_page(request: Request) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    return render_platform_template(
        request,
        "platform_admin.html",
        "إعدادات المنصة",
        view_mode="settings",
        **platform_settings_data(),
    )


@app.post("/platform-admin/settings")
def platform_settings_submit(
    request: Request,
    activity_log_retention_limit: str = Form("3000"),
    deleted_items_retention_limit: str = Form("3000"),
) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    admin = platform_admin_session(request) or {}
    activity_limit = max(to_int(activity_log_retention_limit, 3000), 1)
    trash_limit = max(to_int(deleted_items_retention_limit, 3000), 1)
    set_platform_setting("activity_log_retention_limit", str(activity_limit))
    set_platform_setting("deleted_items_retention_limit", str(trash_limit))
    prune_result = apply_platform_retention_now(activity_limit, trash_limit)
    record_platform_audit(
        admin.get("username", "platform-admin"),
        "platform_settings_updated",
        None,
        {
            "activity_log_retention_limit": activity_limit,
            "deleted_items_retention_limit": trash_limit,
            "stores_pruned": prune_result["stores"],
            "activity_deleted": prune_result["activity_deleted"],
            "trash_deleted": prune_result["trash_deleted"],
        },
    )
    flash(
        request,
        "success",
        f"تم تحديث حدود الاحتفاظ وتطبيقها فورًا على {prune_result['stores']} متجر/متاجر. "
        f"تم حذف {prune_result['activity_deleted']} سجل نشاط و{prune_result['trash_deleted']} عنصرًا من سلة المحذوفات.",
    )
    return RedirectResponse(url="/platform-admin/settings", status_code=303)


@app.get("/platform-admin/finance")
def platform_finance_page(request: Request, export: str = "") -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    finance_data = platform_finance_data()
    if (export or "").strip().lower() == "csv":
        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(["المتجر", "نوع الاشتراك", "الحالة", "تاريخ الانتهاء", "السعر الشهري", "الرسوم التأسيسية", "الأعضاء", "الفرق"])
        for item in finance_data["subscriptions"]:
            writer.writerow(
                [
                    item["display_name"],
                    item["plan_label"],
                    item["status_label"],
                    item["expires_at_label"],
                    item["price_label"],
                    item["setup_fee_label"],
                    item["members_count"],
                    item["teams_count"],
                ]
            )
        return Response(
            content=output.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="platform-finance-report.csv"'},
        )
    return render_platform_template(
        request,
        "platform_admin.html",
        "الإدارة المالية",
        view_mode="finance",
        finance_data=finance_data,
    )


@app.get("/platform-admin/stores", response_class=HTMLResponse)
def platform_stores_page(
    request: Request,
    q: str = "",
    status: str = "",
    subscription_status: str = "",
) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    return render_platform_template(
        request,
        "platform_admin.html",
        "المتاجر",
        view_mode="stores",
        stores=list_platform_stores_data(q, status, subscription_status),
        store_filters={"q": q, "status": status, "subscription_status": subscription_status},
    )


@app.get("/platform-admin/stores/new", response_class=HTMLResponse)
def platform_store_create_page(request: Request) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    defaults = {
        "status": "active",
        "timezone_name": "Asia/Aden",
        "currency_code": "YER",
        "locale_code": "ar_YE",
        "plan_code": "founder",
        "billing_model": "setup_plus_monthly",
        "billing_currency": "YER",
        "subscription_status": "trial",
        "subscription_start_at": now_local().date().isoformat(),
        "subscription_duration_days": 30,
        "ssl_mode": "prefer",
        "admin_username": "",
        "admin_name": "",
        "admin_password": "",
        "bot_process_key": "",
        "slug": "",
    }
    return render_platform_template(
        request,
        "platform_admin.html",
        "تهيئة متجر جديد",
        view_mode="create_store",
        form_defaults=defaults,
    )


@app.post("/platform-admin/stores/new")
def platform_store_create_submit(
    request: Request,
    display_name: str = Form(...),
    slug: str = Form(""),
    legal_name: str = Form(""),
    status: str = Form("active"),
    timezone_name: str = Form("Asia/Aden"),
    currency_code: str = Form("YER"),
    locale_code: str = Form("ar_YE"),
    owner_name: str = Form(""),
    owner_email: str = Form(""),
    owner_phone: str = Form(""),
    notes: str = Form(""),
    domain_type: str = Form("manual_host"),
    plan_code: str = Form("founder"),
    billing_model: str = Form("setup_plus_monthly"),
    setup_fee: float = Form(0),
    recurring_fee: float = Form(0),
    billing_currency: str = Form("YER"),
    subscription_status: str = Form("trial"),
    subscription_start_at: str = Form(""),
    subscription_duration_days: int = Form(30),
    renews_at: str = Form(""),
    expires_at: str = Form(""),
    grace_until: str = Form(""),
    admin_name: str = Form(""),
    admin_username: str = Form(...),
    admin_password: str = Form(...),
    bot_process_key: str = Form(""),
) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    admin = platform_admin_session(request) or {}
    display_name = display_name.strip()
    owner_name = owner_name.strip()
    owner_email = owner_email.strip()
    owner_phone = owner_phone.strip()
    notes = notes.strip()
    admin_name = owner_name
    admin_username = admin_username.strip().lower()
    renews_at = renews_at.strip()
    expires_at = expires_at.strip()
    grace_until = grace_until.strip()
    required_errors: List[str] = []
    if not display_name:
        required_errors.append("اسم المتجر مطلوب.")
    if not owner_name:
        required_errors.append("اسم المسؤول مطلوب.")
    if not owner_email:
        required_errors.append("إيميل المتجر مطلوب.")
    if not admin_name:
        required_errors.append("اسم المدير مطلوب.")
    if not admin_username:
        required_errors.append("اسم المستخدم مطلوب.")
    if not admin_password:
        required_errors.append("كلمة المرور الأولى مطلوبة.")
    if required_errors:
        return render_platform_template(
            request,
            "platform_admin.html",
            "تهيئة متجر جديد",
            view_mode="create_store",
            form_defaults={
                "display_name": display_name,
                "legal_name": legal_name.strip(),
                "status": status,
                "timezone_name": timezone_name,
                "currency_code": currency_code,
                "locale_code": locale_code,
                "owner_name": owner_name,
                "owner_email": owner_email,
                "owner_phone": owner_phone,
                "notes": notes,
                "plan_code": plan_code,
                "billing_model": billing_model,
                "setup_fee": setup_fee,
                "recurring_fee": recurring_fee,
                "billing_currency": billing_currency,
                "subscription_status": subscription_status,
                "subscription_start_at": subscription_start_at,
                "subscription_duration_days": subscription_duration_days,
                "renews_at": renews_at,
                "expires_at": expires_at,
                "grace_until": grace_until,
                "admin_name": admin_name,
                "admin_username": admin_username,
                "admin_password": admin_password,
            },
            create_error=" ".join(required_errors),
        )
    identity = derive_store_identity(display_name, slug)
    normalized_status = (status or "active").strip().lower()
    if normalized_status not in {"draft", "active", "suspended"}:
        normalized_status = "active"
    normalized_timezone = (timezone_name or "Asia/Aden").strip()
    if normalized_timezone not in {"Asia/Aden", "UTC", "Asia/Riyadh"}:
        normalized_timezone = "Asia/Aden"
    normalized_currency = (currency_code or "YER").strip().upper()
    if normalized_currency not in {"YER", "SAR", "USD"}:
        normalized_currency = "YER"
    normalized_locale = (locale_code or "ar_YE").strip()
    if normalized_locale not in {"ar_YE", "ar_SA", "en_US"}:
        normalized_locale = "ar_YE"
    normalized_plan = (plan_code or "founder").strip().lower()
    if normalized_plan not in {"starter", "founder", "growth", "enterprise"}:
        normalized_plan = "founder"
    normalized_billing_model = (billing_model or "setup_plus_monthly").strip().lower()
    if normalized_billing_model not in {"setup_plus_monthly", "monthly_only", "custom"}:
        normalized_billing_model = "setup_plus_monthly"
    subscription_status_by_store_status = {
        "active": "active",
        "draft": "trial",
        "suspended": "cancelled",
    }
    normalized_subscription_status = subscription_status_by_store_status.get(normalized_status, "trial")
    if normalized_subscription_status not in {"trial", "active", "past_due", "expired", "cancelled"}:
        normalized_subscription_status = "trial"
    normalized_billing_currency = (billing_currency or normalized_currency).strip().upper()
    if normalized_billing_currency not in {"YER", "SAR", "USD"}:
        normalized_billing_currency = normalized_currency
    subscription_dates = platform_subscription_dates_from_duration(subscription_start_at, subscription_duration_days)
    payload = {
        "store_key": identity["store_key"],
        "slug": identity["slug"],
        "display_name": display_name,
        "legal_name": "",
        "status": normalized_status,
        "timezone_name": normalized_timezone,
        "currency_code": normalized_currency,
        "locale_code": normalized_locale,
        "owner_name": owner_name,
        "owner_email": owner_email,
        "owner_phone": owner_phone,
        "notes": notes,
        "primary_host": identity["primary_host"],
        "domain_type": "subdomain",
        "plan_code": normalized_plan,
        "billing_model": normalized_billing_model,
        "setup_fee": setup_fee,
        "recurring_fee": recurring_fee,
        "billing_currency": normalized_billing_currency,
        "subscription_status": normalized_subscription_status,
        "subscription_start_at": subscription_start_at,
        "subscription_duration_days": subscription_dates["duration_days"],
        "starts_at": subscription_dates["starts_at"],
        "renews_at": subscription_dates["renews_at"],
        "expires_at": subscription_dates["expires_at"],
        "grace_until": grace_until,
        "admin_name": admin_name or owner_name or display_name,
        "admin_username": admin_username,
        "admin_password": admin_password,
        "bot_process_key": "",
        "ssl_mode": "prefer",
    }
    try:
        provision_result = provision_store(payload, admin.get("username", "platform-admin"))
    except Exception as exc:
        return render_platform_template(
            request,
            "platform_admin.html",
            "تهيئة متجر جديد",
            view_mode="create_store",
            form_defaults=payload,
            create_error=str(exc),
        )
    flash(request, "success", f"تمت تهيئة المتجر {provision_result['store_key']} بنجاح.")
    return RedirectResponse(
        url=f"/platform-admin/stores/{provision_result['store_key']}?job_id={provision_result['job_id']}",
        status_code=303,
    )


@app.get("/platform-admin/stores/{store_key}", response_class=HTMLResponse)
def platform_store_detail_page(request: Request, store_key: str) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    detail = get_platform_store_detail(store_key)
    if not detail:
        flash(request, "error", "المتجر غير موجود في سجل المنصة.")
        return RedirectResponse(url="/platform-admin/stores", status_code=303)
    reveal_payload = pop_platform_reveal(request, store_key)
    return render_platform_template(
        request,
        "platform_admin.html",
        detail["store"]["display_name"],
        view_mode="store_detail",
        reveal_payload=reveal_payload,
        **detail,
    )


@app.post("/platform-admin/stores/{store_key}/status")
def platform_store_status_submit(request: Request, store_key: str, status: str = Form(...)) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    admin = platform_admin_session(request) or {}
    update_platform_store_status(store_key, status.strip().lower(), admin.get("username", "platform-admin"))
    flash(request, "success", "تم تحديث حالة المتجر.")
    return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)


@app.post("/platform-admin/stores/{store_key}/email-source")
def platform_store_email_source_submit(request: Request, store_key: str, use_global_email: Optional[str] = Form(None)) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    detail = get_platform_store_detail(store_key)
    if not detail:
        flash(request, "error", "المتجر غير موجود.")
        return RedirectResponse(url="/platform-admin/stores", status_code=303)
    admin = platform_admin_session(request) or {}
    if str(admin.get("role") or "").strip() != "super_admin":
        flash(request, "error", "هذا الإجراء متاح للسوبر أدمن فقط.")
        return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)
    enabled = "1" if use_global_email else "0"
    if platform_local_mode_enabled():
        set_setting("use_global_email", enabled)
    else:
        store_dsn = get_store_dsn_from_connection(detail.get("connection") or {})
        try:
            write_store_runtime_settings(store_dsn, {"use_global_email": enabled})
        except Exception as exc:
            flash(request, "error", f"تعذر تحديث مصدر البريد: {exc}")
            return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)
    _ttl_cache_clear()
    record_platform_audit(
        admin.get("username", "platform-admin"),
        "store_email_source_updated",
        detail["store"]["id"],
        {"store_key": store_key, "use_global_email": bool(use_global_email)},
    )
    if use_global_email:
        flash(request, "success", "تم ضبط المتجر لاستخدام البريد العام للمنصة.")
    else:
        flash(request, "success", "تم ضبط المتجر لاستخدام SMTP الخاص به فقط.")
    return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)


@app.post("/platform-admin/stores/{store_key}/reveal")
def platform_store_reveal_submit(request: Request, store_key: str, field: str = Form(...)) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    detail = get_platform_store_detail(store_key)
    if not detail:
        flash(request, "error", "المتجر غير موجود.")
        return RedirectResponse(url="/platform-admin/stores", status_code=303)
    latest_job = detail.get("latest_provision_job") or {}
    result_payload = latest_job.get("result_payload") or {}
    if field == "secret_ref":
        value = str((detail.get("connection") or {}).get("secret_ref") or "").strip()
        label = "مرجع السر"
    elif field == "admin_password":
        value = str(result_payload.get("admin_password") or "").strip()
        label = "كلمة مرور المدير الأول"
    else:
        flash(request, "error", "الحقل المطلوب غير معروف.")
        return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)
    if not value:
        flash(request, "error", "لا توجد قيمة محفوظة لهذا الحقل.")
        return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)
    admin = platform_admin_session(request) or {}
    stash_platform_reveal(request, store_key, field, label, value)
    record_platform_audit(admin.get("username", "platform-admin"), "store_secret_revealed", detail["store"]["id"], {"store_key": store_key, "field_label": label})
    flash(request, "success", f"تم إظهار {label} لمرة واحدة في هذه الصفحة.")
    return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)


@app.post("/platform-admin/stores/{store_key}/subscription")
def platform_store_subscription_submit(
    request: Request,
    store_key: str,
    plan_code: str = Form("founder"),
    billing_model: str = Form("setup_plus_monthly"),
    setup_fee: float = Form(0),
    recurring_fee: float = Form(0),
    billing_currency: str = Form("YER"),
    subscription_status: str = Form("active"),
    renews_at: str = Form(""),
    expires_at: str = Form(""),
    grace_until: str = Form(""),
) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    admin = platform_admin_session(request) or {}
    payload = {
        "plan_code": plan_code.strip(),
        "billing_model": billing_model.strip(),
        "setup_fee": setup_fee,
        "recurring_fee": recurring_fee,
        "billing_currency": billing_currency.strip().upper(),
        "subscription_status": subscription_status.strip(),
        "renews_at": renews_at.strip(),
        "expires_at": expires_at.strip(),
        "grace_until": grace_until.strip(),
    }
    update_platform_subscription(store_key, payload, admin.get("username", "platform-admin"))
    flash(request, "success", "تم إضافة نسخة جديدة من بيانات الاشتراك.")
    return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)



@app.post("/platform-admin/stores/{store_key}/delete")
def platform_store_delete_submit(request: Request, store_key: str, confirm_store_key: str = Form("")) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    if confirm_store_key.strip() != store_key:
        flash(request, "error", "اكتب معرف المتجر بشكل مطابق لتأكيد الحذف الكامل.")
        return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)
    admin = platform_admin_session(request) or {}
    try:
        delete_platform_store(store_key, admin.get("username", "platform-admin"))
    except Exception as exc:
        flash(request, "error", str(exc))
        return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)
    flash(request, "success", "تم حذف المتجر بالكامل من النظام.")
    return RedirectResponse(url="/platform-admin/stores", status_code=303)


@app.post("/platform-admin/stores/{store_key}/reset")
def platform_store_reset_submit(request: Request, store_key: str, confirm_store_key: str = Form("")) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    if confirm_store_key.strip() != store_key:
        flash(request, "error", "اكتب معرف المتجر بشكل مطابق لتأكيد إعادة التعيين.")
        return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)
    admin = platform_admin_session(request) or {}
    try:
        result = reset_platform_store(store_key, admin.get("username", "platform-admin"))
    except Exception as exc:
        flash(request, "error", str(exc))
        return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)
    if result.get("admin_password"):
        stash_platform_reveal(request, store_key, "reset_store_admin_password", "كلمة مرور مدير المتجر المؤقتة", result["admin_password"])
        flash(request, "success", f"تمت إعادة تعيين المتجر. بقي البريد والبوت محفوظين، وتم إنشاء كلمة مرور مؤقتة للمستخدم {result.get('admin_username') or '-'}.")
    else:
        flash(request, "success", "تمت إعادة تعيين المتجر. بقي البريد والبوت محفوظين.")
    return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)


@app.post("/platform-admin/stores/{store_key}/reset-admin-password")
def platform_store_reset_admin_password(request: Request, store_key: str) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    detail = get_platform_store_detail(store_key)
    if not detail:
        flash(request, "error", "المتجر غير موجود.")
        return RedirectResponse(url="/platform-admin/stores", status_code=303)
    admin = platform_admin_session(request) or {}
    try:
        payload = reset_store_admin_login(detail, admin.get("username", "platform-admin"), "password")
    except Exception as exc:
        flash(request, "error", str(exc))
        return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)
    stash_platform_reveal(request, store_key, "reset_admin_password", "كلمة المرور المؤقتة", payload["password"])
    flash(request, "success", f"تم تحديث بيانات الدخول بنجاح. تم إنشاء كلمة مرور مؤقتة للمستخدم {payload['web_username']}.")
    return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)


@app.post("/platform-admin/stores/{store_key}/reset-admin-login")
def platform_store_reset_admin_login(request: Request, store_key: str, action: str = Form(...), new_username: str = Form("")) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    detail = get_platform_store_detail(store_key)
    if not detail:
        flash(request, "error", "المتجر غير موجود.")
        return RedirectResponse(url="/platform-admin/stores", status_code=303)
    admin = platform_admin_session(request) or {}
    try:
        payload = reset_store_admin_login(detail, admin.get("username", "platform-admin"), action, new_username)
    except Exception as exc:
        flash(request, "error", str(exc))
        return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)
    if payload.get("password"):
        stash_platform_reveal(request, store_key, "reset_admin_login_password", "كلمة المرور المؤقتة", payload["password"])
    if payload.get("action") == "username":
        flash(request, "success", f"تم تحديث بيانات الدخول بنجاح. تم تغيير اليوزر إلى {payload['web_username']}.")
    elif payload.get("action") == "account":
        flash(request, "success", f"تم تحديث بيانات الدخول بنجاح. اليوزر الجديد {payload['web_username']} وتم إنشاء كلمة مرور مؤقتة.")
    else:
        flash(request, "success", f"تم تحديث بيانات الدخول بنجاح. تم إنشاء كلمة مرور مؤقتة للمستخدم {payload['web_username']}.")
    return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)


@app.post("/platform-admin/stores/{store_key}/test-email")
def platform_store_test_email_submit(request: Request, store_key: str) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    detail = get_platform_store_detail(store_key)
    if not detail:
        flash(request, "error", "المتجر غير موجود.")
        return RedirectResponse(url="/platform-admin/stores", status_code=303)
    admin = platform_admin_session(request) or {}
    try:
        result = send_store_test_email(detail, admin.get("username", "platform-admin"))
    except Exception as exc:
        record_platform_audit(admin.get("username", "platform-admin"), "store_email_tested", detail["store"]["id"], {"store_key": store_key, "status": f"failed: {exc}"})
        flash(request, "error", f"فشل اختبار البريد: {exc}")
        return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)
    flash(request, "success", f"تم إرسال بريد اختبار إلى {result['target_email']}.")
    return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)


@app.post("/platform-admin/stores/{store_key}/test-bot")
def platform_store_test_bot_submit(request: Request, store_key: str) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    detail = get_platform_store_detail(store_key)
    if not detail:
        flash(request, "error", "المتجر غير موجود.")
        return RedirectResponse(url="/platform-admin/stores", status_code=303)
    admin = platform_admin_session(request) or {}
    try:
        result = test_store_bot(detail, admin.get("username", "platform-admin"))
    except Exception as exc:
        record_platform_audit(admin.get("username", "platform-admin"), "store_bot_tested", detail["store"]["id"], {"store_key": store_key, "status": f"failed: {exc}"})
        flash(request, "error", f"فشل اختبار البوت: {exc}")
        return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)
    flash(request, "success", f"البوت @{result['bot_username']} متصل ويستجيب.")
    return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)


@app.post("/platform-admin/stores/{store_key}/extend-subscription")
def platform_store_extend_subscription_submit(request: Request, store_key: str, days: int = Form(30)) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    admin = platform_admin_session(request) or {}
    try:
        result = extend_platform_subscription_quick(store_key, admin.get("username", "platform-admin"), days)
    except Exception as exc:
        flash(request, "error", str(exc))
        return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)
    flash(request, "success", f"تم تمديد الاشتراك {result['days']} يومًا حتى {format_platform_datetime(result['new_expires_at'])}.")
    return RedirectResponse(url=f"/platform-admin/stores/{store_key}", status_code=303)


@app.get("/platform-admin/audit", response_class=HTMLResponse)
def platform_audit_page(
    request: Request,
    page: int = 1,
    store_key: str = "",
    action_key: str = "",
    actor: str = "",
    date_from: str = "",
    date_to: str = "",
    export: str = "",
) -> Response:
    redirect = require_platform_admin(request)
    if redirect:
        return redirect
    audit_data = list_platform_audit_rows(page=page, store_key=store_key, action_key=action_key, actor=actor, date_from=date_from, date_to=date_to)
    if (export or "").strip().lower() == "csv":
        csv_payload = build_platform_audit_csv(audit_data["rows"])
        return Response(
            content=csv_payload,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=platform-audit.csv"},
        )
    return render_platform_template(
        request,
        "platform_admin.html",
        "سجل المنصة",
        view_mode="audit",
        audit_data=audit_data,
        audit_filter_options={
            "stores": _platform_store_base_rows(),
            "actions": sorted(PLATFORM_AUDIT_LABELS.items(), key=lambda item: item[1]),
        },
    )


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, store: str = "") -> HTMLResponse:
    shared_testing = False
    selected_store = str(getattr(request.state, "current_store_key", "") or DEFAULT_STORE_KEY)
    context = {
        "logged_in": bool(current_user_id(request)),
        "error": None,
        "store_choices": [],
        "selected_store": selected_store,
        "is_shared_testing": shared_testing,
    }
    return render_template(request, "login.html", "Login", **context)


@app.post("/login", response_class=HTMLResponse)
def login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
) -> Response:
    shared_testing = False
    selected_store = str(getattr(request.state, "current_store_key", "") or DEFAULT_STORE_KEY)
    login_ip = request_ip_address(request)
    user, status = authenticate_web_user(username, password, login_ip=login_ip)
    if user:
        request.session["web_user_id"] = int(user[0])
        request.session["web_user_name"] = user[1]
        request.session["web_user_role"] = user[2]
        request.session["web_permissions"] = get_user_permissions(user[0])
        request.session["web_password_reset_required"] = bool(user[13]) if len(user) > 13 else False
        ensure_csrf_token(request)
        try_log_activity(
            int(user[0]),
            str(user[1] or username),
            "web_login_success",
            "auth",
            str(user[0]),
            f"store_key={selected_store or DEFAULT_STORE_KEY}, ip={login_ip}, role={user[2]}",
        )
        if request.session["web_password_reset_required"]:
            flash(request, "error", "Password reset is required before continuing.")
            return RedirectResponse(url="/settings?tab=general#account-security-card", status_code=303)
        flash(request, "success", "Login successful.")
        return RedirectResponse(url="/", status_code=303)
    try_log_activity(
        0,
        (username or "").strip() or "unknown",
        "web_login_failed",
        "auth",
        selected_store or DEFAULT_STORE_KEY,
        f"status={status}, ip={login_ip}",
    )
    return render_template(
        request,
        "login.html",
        "Login",
        logged_in=False,
        error=(
            "Account locked temporarily due to too many login attempts." if status == "account_locked"
            else "Web access is disabled for this user." if status == "web_access_disabled"
            else "Invalid login. Check the username and password."
        ),
        store_choices=[],
        selected_store=selected_store,
        is_shared_testing=shared_testing,
    )


@app.get("/logout")
def logout(request: Request) -> RedirectResponse:
    operator_id = current_user_id(request) or 0
    operator_name = str(request.session.get("web_user_name") or "unknown")
    current_store = str(getattr(request.state, "current_store_key", "") or DEFAULT_STORE_KEY)
    try_log_activity(
        int(operator_id),
        operator_name,
        "web_logout",
        "auth",
        str(operator_id or ""),
        f"store_key={current_store}",
    )
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)


@app.get("/account/password", response_class=HTMLResponse)
def account_password_page(request: Request) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    return RedirectResponse(url="/settings?tab=general#account-security-card", status_code=303)


@app.post("/account/password", response_class=HTMLResponse)
def account_password_submit(
    request: Request,
    current_password: str = Form(""),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
    return_to: str = Form("/settings?tab=general#account-security-card"),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    safe_return_to = return_to if (return_to or "").startswith("/settings") else "/settings?tab=general#account-security-card"
    user_id = current_user_id(request)
    if user_id is None:
        return RedirectResponse(url="/login", status_code=303)
    user = get_bot_user(user_id)
    if not user:
        request.session.clear()
        return RedirectResponse(url="/login", status_code=303)
    password_change_required = current_user_password_reset_required(request)
    if not password_change_required:
        stored_hash = user[5]
        if not stored_hash or not verify_password(current_password, stored_hash):
            flash(request, "error", "كلمة المرور الحالية غير صحيحة.")
            return RedirectResponse(url=safe_return_to, status_code=303)
    if len(new_password or "") < 8:
        flash(request, "error", "كلمة المرور الجديدة يجب أن تكون 8 أحرف على الأقل.")
        return RedirectResponse(url=safe_return_to, status_code=303)
    if new_password != confirm_password:
        flash(request, "error", "تأكيد كلمة المرور لا يطابق القيمة الجديدة.")
        return RedirectResponse(url=safe_return_to, status_code=303)
    set_web_password(user_id, hash_password(new_password), require_password_change=False)
    request.session["web_password_reset_required"] = False
    operator_id, operator_name = web_operator(request)
    log_activity(operator_id, operator_name, "self_password_changed", "user", str(user_id), "changed_via_account_security")
    flash(request, "success", "تم تحديث كلمة المرور بنجاح.")
    if password_change_required:
        return RedirectResponse(url="/", status_code=303)
    return RedirectResponse(url=safe_return_to, status_code=303)


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    return render_template(request, "dashboard.html", "لوحة التحكم", **fetch_dashboard_data())


@app.get("/members", response_class=HTMLResponse)
def members_page(
    request: Request,
    page: int = 1,
    team_id: str = "",
    service_key: str = "",
    status: str = "",
    is_trial: str = "",
    search_text: str = "",
    sort_by: str = "newest",
    selected_member_id: int = 0,
    selected_invoice_number: str = "",
    return_to: str = "",
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    selected_member = None
    if selected_member_id:
        if not has_permission(request, "customers_view"):
            flash(request, "error", "ليس لديك صلاحية عرض تفاصيل العميل.")
        else:
            selected_member = fetch_member_detail(selected_member_id)
    return render_template(
        request,
        "members.html",
        "المبيعات",
        **members_page_context(
            page=page,
            team_id=team_id,
            service_key=service_key,
            status=status,
            is_trial=is_trial,
            search_text=search_text,
            sort_by=sort_by,
            edit_member=None,
            selected_member=selected_member,
            selected_invoice_number=selected_invoice_number,
            return_to=return_to,
        ),
    )


@app.get("/customers", response_class=HTMLResponse)
def customers_page(
    request: Request,
    page: int = 1,
    search_text: str = "",
    sort_by: str = "latest_activity",
    selected_customer_id: int = 0,
    selected_invoice_number: str = "",
    return_to: str = "",
    bulk_email_job: str = "",
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    permission_redirect = require_permission(request, "customers_view")
    if permission_redirect:
        return permission_redirect
    if selected_customer_id:
        representative_member_id = customer_representative_member_id(selected_customer_id)
        if not representative_member_id:
            flash(request, "danger", "العميل غير موجود.")
            return RedirectResponse("/customers", status_code=303)
        target_url = "/members" + build_query_string(
            selected_member_id=representative_member_id,
            selected_invoice_number=selected_invoice_number,
            return_to=normalize_context_return_to(return_to),
        )
        return RedirectResponse(f"{target_url}#selected-member-card", status_code=303)
    selected_customer = get_customer_profile(selected_customer_id) if selected_customer_id else None
    selected_bulk_email_job = get_bulk_email_job_state(bulk_email_job or str(request.session.get("last_bulk_email_job") or ""))
    return render_template(
        request,
        "customers.html",
        "العملاء",
        **customers_page_context(
            page=page,
            search_text=search_text,
            sort_by=sort_by,
            selected_customer=selected_customer,
            selected_invoice_number=selected_invoice_number,
            return_to=return_to,
            bulk_email_job=selected_bulk_email_job,
        ),
    )


@app.get("/customers/bulk-email-jobs/{job_token}")
def customers_bulk_email_job_status(request: Request, job_token: str) -> JSONResponse:
    redirect = require_auth(request)
    if redirect:
        return JSONResponse({"ok": False, "error": "auth_required"}, status_code=401)
    permission_redirect = require_permission(request, "member_message_send", action=True)
    if permission_redirect:
        return JSONResponse({"ok": False, "error": "permission_denied"}, status_code=403)
    job_state = get_bulk_email_job_state(job_token)
    if not job_state:
        return JSONResponse({"ok": False, "error": "not_found"}, status_code=404)
    return JSONResponse({"ok": True, "job": job_state})


@app.get("/customers/{customer_id}", response_class=HTMLResponse)
def customer_view_page(
    request: Request,
    customer_id: int,
    page: int = 1,
    search_text: str = "",
    sort_by: str = "latest_activity",
    selected_invoice_number: str = "",
    return_to: str = "",
) -> Response:
    redirect = require_permission(request, "customers_view")
    if redirect:
        return redirect
    representative_member_id = customer_representative_member_id(customer_id)
    if not representative_member_id:
        flash(request, "danger", "العميل غير موجود.")
        return RedirectResponse("/customers", status_code=303)
    target_url = "/members" + build_query_string(
        selected_member_id=representative_member_id,
        selected_invoice_number=selected_invoice_number,
        return_to=normalize_context_return_to(return_to),
    )
    return RedirectResponse(f"{target_url}#selected-member-card", status_code=303)


@app.get("/customers/{customer_id}/edit", response_class=HTMLResponse)
def customer_edit_page(
    request: Request,
    customer_id: int,
    page: int = 1,
    search_text: str = "",
    sort_by: str = "latest_activity",
    return_to: str = "",
) -> Response:
    redirect = require_permission(request, "customers_edit")
    if redirect:
        return redirect
    customer = fetch_customer_for_edit(customer_id)
    if not customer:
        flash(request, "danger", "العميل غير موجود.")
        return RedirectResponse("/customers", status_code=303)
    return render_template(
        request,
        "customers.html",
        "تعديل العميل",
        **customers_page_context(
            page=page,
            search_text=search_text,
            sort_by=sort_by,
            edit_customer=customer,
            selected_customer=customer,
            return_to=return_to,
        ),
    )


@app.post("/customers/{customer_id}/edit")
def customer_edit_submit(
    request: Request,
    customer_id: int,
    page: int = 1,
    search_text: str = "",
    sort_by: str = "latest_activity",
    name: str = Form(...),
    return_to: str = Form(""),
) -> Response:
    if _customer_edit_submit_impl is not None:
        return _customer_edit_submit_impl(
            request=request,
            customer_id=customer_id,
            page=page,
            search_text=search_text,
            sort_by=sort_by,
            name=name,
            return_to=return_to,
        )
    raise RuntimeError("customer_edit_submit implementation is not configured")


@app.post("/customers/{customer_id}/delete")
def customer_delete_submit(
    request: Request,
    customer_id: int,
    page: int = 1,
    search_text: str = "",
    sort_by: str = "latest_activity",
    return_to: str = "",
) -> Response:
    if _customer_delete_submit_impl is not None:
        return _customer_delete_submit_impl(
            request=request,
            customer_id=customer_id,
            page=page,
            search_text=search_text,
            sort_by=sort_by,
        )
    raise RuntimeError("customer_delete_submit implementation is not configured")


@app.get("/data-import", response_class=HTMLResponse)
def historical_import_page(request: Request) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    permission_redirect = require_permission(request, "data_import")
    if permission_redirect:
        return permission_redirect
    _cleanup_historical_import_previews()
    return render_template(
        request,
        "data_import.html",
        "استيراد البيانات التاريخية",
        **_historical_import_template_context(request),
    )


@app.post("/data-import/upload", response_class=HTMLResponse)
def historical_import_upload(
    request: Request,
    import_file: UploadFile = File(...),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    permission_redirect = require_permission(request, "data_import", action=True)
    if permission_redirect:
        return permission_redirect
    _cleanup_historical_import_previews()
    try:
        dataframe = _read_historical_import_dataframe(import_file)
    except ValueError as exc:
        message = "صيغة الملف غير مدعومة. استخدم Excel أو CSV."
        if str(exc) == "empty_file":
            message = "الملف فارغ."
        elif str(exc) == "invalid_csv":
            message = "تعذر قراءة ملف CSV. تأكد من الترميز والفواصل."
        flash(request, "danger", message)
        return RedirectResponse("/data-import", status_code=303)
    except Exception:
        flash(request, "danger", "تعذر قراءة الملف. تأكد من أن الملف غير تالف.")
        return RedirectResponse("/data-import", status_code=303)
    if dataframe.empty:
        flash(request, "danger", "الملف لا يحتوي على صفوف قابلة للاستيراد.")
        return RedirectResponse("/data-import", status_code=303)
    if len(dataframe.index) > HISTORICAL_IMPORT_MAX_ROWS:
        flash(request, "danger", f"الحد الأقصى للاستيراد في الدفعة الواحدة هو {HISTORICAL_IMPORT_MAX_ROWS} صف.")
        return RedirectResponse("/data-import", status_code=303)

    dataframe = dataframe.where(pd.notna(dataframe), None)
    columns = [str(column).strip() for column in dataframe.columns]
    dataframe.columns = columns
    payload = {
        "filename": import_file.filename or "import",
        "columns": columns,
        "rows": dataframe.to_dict(orient="records"),
        "created_at_ts": time.time(),
    }
    token = secrets.token_urlsafe(18)
    mapping = _historical_import_auto_mapping(columns)
    options = _historical_import_default_options()
    validation = _historical_import_validate(payload, mapping, options)
    payload["mapping"] = mapping
    payload["options"] = options
    _historical_import_previews[token] = payload
    return render_template(
        request,
        "data_import.html",
        "استيراد البيانات التاريخية",
        **_historical_import_template_context(
            request,
            token=token,
            payload=payload,
            mapping=mapping,
            options=options,
            validation=validation,
        ),
    )


@app.post("/data-import/preview", response_class=HTMLResponse)
async def historical_import_preview(request: Request) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    permission_redirect = require_permission(request, "data_import", action=True)
    if permission_redirect:
        return permission_redirect
    _cleanup_historical_import_previews()
    form = await request.form()
    token = str(form.get("import_token") or "").strip()
    payload = _historical_import_previews.get(token)
    if not payload:
        flash(request, "danger", "انتهت صلاحية المعاينة. ارفع الملف مرة أخرى.")
        return RedirectResponse("/data-import", status_code=303)
    mapping = _historical_import_mapping_from_form(form, payload.get("columns") or [])
    options = _historical_import_options_from_form(form)
    validation = _historical_import_validate(payload, mapping, options)
    payload["mapping"] = mapping
    payload["options"] = options
    return render_template(
        request,
        "data_import.html",
        "استيراد البيانات التاريخية",
        **_historical_import_template_context(
            request,
            token=token,
            payload=payload,
            mapping=mapping,
            options=options,
            validation=validation,
        ),
    )


@app.post("/data-import/confirm", response_class=HTMLResponse)
async def historical_import_confirm(request: Request) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    permission_redirect = require_permission(request, "data_import", action=True)
    if permission_redirect:
        return permission_redirect
    _cleanup_historical_import_previews()
    form = await request.form()
    token = str(form.get("import_token") or "").strip()
    payload = _historical_import_previews.get(token)
    if not payload:
        flash(request, "danger", "انتهت صلاحية المعاينة. ارفع الملف مرة أخرى.")
        return RedirectResponse("/data-import", status_code=303)
    mapping = _historical_import_mapping_from_form(form, payload.get("columns") or [])
    options = _historical_import_options_from_form(form)
    validation = _historical_import_validate(payload, mapping, options)
    if validation.get("has_blocking_errors"):
        flash(request, "danger", "لا يمكن تأكيد الاستيراد قبل معالجة الأخطاء الظاهرة في المعاينة.")
        return render_template(
            request,
            "data_import.html",
            "استيراد البيانات التاريخية",
            **_historical_import_template_context(
                request,
                token=token,
                payload=payload,
                mapping=mapping,
                options=options,
                validation=validation,
            ),
        )
    result = _historical_import_validate(payload, mapping, options, commit=True, request=request)
    _historical_import_previews.pop(token, None)
    flash(request, "success", f"تم استيراد {result['summary']['created']} سجل تاريخي.")
    return render_template(
        request,
        "data_import.html",
        "استيراد البيانات التاريخية",
        **_historical_import_template_context(
            request,
            mapping=mapping,
            options=options,
            result=result,
        ),
    )


@app.get("/members/export.xlsx")
def members_export(
    request: Request,
    team_id: str = "",
    service_key: str = "",
    status: str = "",
    is_trial: str = "",
    search_text: str = "",
    sort_by: str = "newest",
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    permission_redirect = require_permission(request, "data_export", action=True)
    if permission_redirect:
        return permission_redirect
    filtered = fetch_filtered_members(
        team_id=team_id,
        service_key=service_key,
        status=status,
        is_trial=normalize_member_payment_status_filter(is_trial),
        search_text=search_text,
        sort_by=sort_by,
        page=1,
        per_page=10000,
    )
    rows: List[Dict[str, Any]] = []
    for item in filtered["items"]:
        rows.append(
            {
                "id": item["id"],
                "name": item["name"],
                "email": item["email"],
                "role": item["role"],
                "contact_method": item["contact_label"],
                "team_id": item["team_id"],
                "team_name": item["team_name"],
                "service": item["service_label"],
                "joined_at": item["joined_at"],
                "duration_days": item["duration_days"],
                "ends_at": item["status"]["ends_at"],
                "status": item["status"]["label"],
                "amount": float(item["amount"] or 0),
                "effective_purchase_cost": float(item.get("effective_purchase_cost") or 0),
                "estimated_profit": float(item.get("estimated_profit") or 0),
                "payment_method": item["payment_method"],
                "invoice_number": item["invoice_number"],
                "is_trial": member_payment_status_label(item["is_trial"]),
            }
        )
    return excel_download_response("members_export", rows)


@app.get("/members/add")
def members_add_shortcut(
    request: Request,
    page: int = 1,
    team_id: str = "",
    service_key: str = "",
    status: str = "",
    is_trial: str = "",
    search_text: str = "",
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    return render_template(
        request,
        "members.html",
        "إضافة بيع",
        **members_page_context(
            page=page,
            team_id=team_id,
            service_key=service_key,
            status=status,
            is_trial=is_trial,
            search_text=search_text,
            add_member_page=True,
        ),
    )


@app.get("/members/name-group-check", response_class=JSONResponse)
def member_name_group_check(request: Request, name: str = "") -> JSONResponse:
    redirect = require_auth(request)
    if redirect:
        return JSONResponse({"ok": False, "message": "unauthorized"}, status_code=401)
    summary = summarize_existing_customer_group(name)
    services = summary["service_labels"]
    return JSONResponse(
        {
            "ok": True,
            "exists": summary["exists"],
            "normalized_name": summary["normalized_name"],
            "customer_name": summary["customer_name"],
            "subscriptions_count": summary["subscriptions_count"],
            "service_labels": services,
            "services_label": "، ".join(services) if services else "-",
            "message": "هذا العميل لديه اشتراكات مسجلة مسبقًا في النظام، وسيتم إضافة هذا الاشتراك إلى اشتراكاته الحالية",
        }
    )


@app.get("/members/{member_id}", response_class=HTMLResponse)
def member_view_page(
    request: Request,
    member_id: int,
    page: int = 1,
    team_id: str = "",
    service_key: str = "",
    status: str = "",
    is_trial: str = "",
    search_text: str = "",
) -> Response:
    redirect = require_permission(request, "customers_view")
    if redirect:
        return redirect
    member = fetch_member_detail(member_id)
    if not member:
        flash(request, "danger", "سجل البيع غير موجود.")
        return RedirectResponse("/members", status_code=303)
    target_url = "/members" + build_query_string(
        page=page,
        team_id=team_id,
        service_key=service_key,
        status=status,
        is_trial=is_trial,
        search_text=search_text,
        selected_member_id=member_id,
    )
    return RedirectResponse(f"{target_url}#selected-member-card", status_code=303)


@app.get("/members/{member_id}/invoices", response_class=HTMLResponse)
def member_invoices_page(
    request: Request,
    member_id: int,
    page: int = 1,
    team_id: str = "",
    service_key: str = "",
    status: str = "",
    is_trial: str = "",
    search_text: str = "",
) -> Response:
    redirect = require_permission(request, "customers_view")
    if redirect:
        return redirect
    member = fetch_member_detail(member_id)
    if not member:
        flash(request, "danger", "سجل البيع غير موجود.")
        return RedirectResponse("/members", status_code=303)
    target_url = "/members" + build_query_string(
        page=page,
        team_id=team_id,
        service_key=service_key,
        status=status,
        is_trial=is_trial,
        search_text=search_text,
        selected_member_id=member_id,
    )
    return RedirectResponse(f"{target_url}#member-invoices-card", status_code=303)


@app.post("/members/add")
def members_add(
    request: Request,
    team_id: str = Form(""),
    service_hint: str = Form(""),
    name: str = Form(...),
    email: str = Form(...),
    joined_at: str = Form(...),
    amount: str = Form(...),
    purchase_cost: str = Form(""),
    supplier_id: str = Form(""),
    supplier_name: str = Form(""),
    payment_method: str = Form(...),
    contact_method: str = Form(""),
    role: str = Form("Member"),
    duration_days: str = Form("30"),
    duration_days_custom: str = Form(""),
    is_trial: Optional[str] = Form(None),
    modal_mode: str = Form(""),
    return_to: str = Form(""),
) -> Response:
    if _members_add_impl is not None:
        return _members_add_impl(
            request=request,
            team_id=team_id,
            service_hint=service_hint,
            name=name,
            email=email,
            joined_at=joined_at,
            amount=amount,
            purchase_cost=purchase_cost,
            supplier_id=supplier_id,
            supplier_name=supplier_name,
            payment_method=payment_method,
            contact_method=contact_method,
            role=role,
            duration_days=duration_days,
            duration_days_custom=duration_days_custom,
            is_trial=is_trial,
            modal_mode=modal_mode,
            return_to=return_to,
        )
    raise RuntimeError("members_add implementation is not configured")

@app.get("/members/{member_id}/edit", response_class=HTMLResponse)
def member_edit_page(
    request: Request,
    member_id: int,
    page: int = 1,
    team_id: str = "",
    service_key: str = "",
    status: str = "",
    is_trial: str = "",
    search_text: str = "",
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    member = fetch_member_for_edit(member_id)
    if not member:
        flash(request, "danger", "سجل البيع غير موجود.")
        return RedirectResponse("/members", status_code=303)
    return render_template(
        request,
        "members.html",
        "تعديل البيع",
        **members_page_context(
            page=page,
            team_id=team_id,
            service_key=service_key,
            status=status,
            is_trial=is_trial,
            search_text=search_text,
            edit_member=member,
            selected_member=member,
        ),
    )


@app.get("/members/{member_id}/renew", response_class=HTMLResponse)
def member_renew_page(
    request: Request,
    member_id: int,
    page: int = 1,
    team_id: str = "",
    service_key: str = "",
    status: str = "",
    is_trial: str = "",
    search_text: str = "",
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    member = fetch_member_for_edit(member_id)
    if not member:
        flash(request, "danger", "العضو غير موجود.")
        return RedirectResponse("/members", status_code=303)
    return render_template(
        request,
        "member_renew.html",
        "تجديد العضو",
        member=member,
        teams=fetch_team_options(),
        supplier_options=fetch_supplier_options(),
        service_options=all_service_options(),
        payment_methods=payment_method_options(),
        members_query=build_query_string(
            page=page,
            team_id=team_id,
            service_key=service_key,
            status=status,
            is_trial=is_trial,
            search_text=search_text,
        ),
    )


@app.post("/members/{member_id}/edit")
def member_edit_submit(
    request: Request,
    member_id: int,
    page: int = 1,
    team_id_filter: str = Query("", alias="team_id"),
    service_key: str = "",
    status: str = "",
    is_trial_filter: str = Query("", alias="is_trial"),
    search_text: str = "",
    team_id: str = Form(""),
    service_hint: str = Form(""),
    name: str = Form(...),
    email: str = Form(...),
    joined_at: str = Form(...),
    amount: str = Form(...),
    purchase_cost: str = Form(""),
    supplier_id: str = Form(""),
    supplier_name: str = Form(""),
    payment_method: str = Form(""),
    contact_method: str = Form(""),
    duration_days: str = Form("30"),
    duration_days_custom: str = Form(""),
    is_trial: Optional[str] = Form(None),
    submit_section: str = Form(""),
    inline_context: str = Form("", alias="_inline_context"),
    modal_mode: str = Form(""),
) -> Response:
    if _member_edit_submit_impl is not None:
        return _member_edit_submit_impl(
            request=request,
            member_id=member_id,
            page=page,
            team_id_filter=team_id_filter,
            service_key=service_key,
            status=status,
            is_trial_filter=is_trial_filter,
            search_text=search_text,
            team_id=team_id,
            service_hint=service_hint,
            name=name,
            email=email,
            joined_at=joined_at,
            amount=amount,
            purchase_cost=purchase_cost,
            supplier_id=supplier_id,
            supplier_name=supplier_name,
            payment_method=payment_method,
            contact_method=contact_method,
            duration_days=duration_days,
            duration_days_custom=duration_days_custom,
            is_trial=is_trial,
            submit_section=submit_section,
            inline_context=inline_context,
            modal_mode=modal_mode,
        )
    raise RuntimeError("member_edit_submit implementation is not configured")

@app.post("/members/{member_id}/renew")
def member_renew_submit(
    request: Request,
    member_id: int,
    page: int = 1,
    team_id_filter: str = Query("", alias="team_id"),
    service_key: str = "",
    status: str = "",
    is_trial: str = "",
    search_text: str = "",
    service_hint: str = Form(""),
    renew_team_id: str = Form(""),
    purchase_cost: str = Form(""),
    supplier_id: str = Form(""),
    supplier_name: str = Form(""),
    extra_days: int = Form(...),
    renewal_start_at: str = Form(""),
    renew_amount_mode: str = Form("same"),
    renewal_amount: str = Form(""),
    renewal_payment_method: str = Form(""),
    inline_context: str = Form("", alias="_inline_context"),
    modal_mode: str = Form(""),
) -> Response:
    if _member_renew_submit_impl is not None:
        return _member_renew_submit_impl(
            request=request,
            member_id=member_id,
            page=page,
            team_id=team_id_filter,
            service_key=service_key,
            status=status,
            is_trial=is_trial,
            search_text=search_text,
            service_hint=service_hint,
            renew_team_id=renew_team_id,
            purchase_cost=purchase_cost,
            supplier_id=supplier_id,
            supplier_name=supplier_name,
            extra_days=extra_days,
            renewal_start_at=renewal_start_at,
            renew_amount_mode=renew_amount_mode,
            renewal_amount=renewal_amount,
            renewal_payment_method=renewal_payment_method,
            inline_context=inline_context,
            modal_mode=modal_mode,
        )
    raise RuntimeError("member_renew_submit implementation is not configured")

@app.post("/members/{member_id}/resend-invoice")
def member_resend_invoice_submit(
    request: Request,
    member_id: int,
    page: int = 1,
    team_id: str = "",
    service_key: str = "",
    status: str = "",
    is_trial: str = "",
    search_text: str = "",
    return_mode: str = Form("view"),
) -> Response:
    if _member_resend_invoice_submit_impl is not None:
        return _member_resend_invoice_submit_impl(
            request=request,
            member_id=member_id,
            page=page,
            team_id=team_id,
            service_key=service_key,
            status=status,
            is_trial=is_trial,
            search_text=search_text,
            return_mode=return_mode,
        )
    raise RuntimeError("member_resend_invoice_submit implementation is not configured")


@app.post("/members/{member_id}/send-expiry-reminder")
def member_send_expiry_reminder_submit(
    request: Request,
    member_id: int,
    page: int = 1,
    team_id: str = "",
    service_key: str = "",
    status: str = "",
    is_trial: str = "",
    search_text: str = "",
    return_mode: str = Form("view"),
) -> Response:
    if _member_send_expiry_reminder_submit_impl is not None:
        return _member_send_expiry_reminder_submit_impl(
            request=request,
            member_id=member_id,
            page=page,
            team_id=team_id,
            service_key=service_key,
            status=status,
            is_trial=is_trial,
            search_text=search_text,
            return_mode=return_mode,
        )
    raise RuntimeError("member_send_expiry_reminder_submit implementation is not configured")


@app.post("/members/{member_id}/send-email")
def member_send_email_submit(
    request: Request,
    member_id: int,
    page: int = 1,
    team_id: str = "",
    service_key: str = "",
    status: str = "",
    is_trial: str = "",
    search_text: str = "",
    recipient_email: str = Form(""),
    subject: str = Form(""),
    message_body: str = Form(""),
    return_mode: str = Form("view"),
    return_to: str = Form(""),
) -> Response:
    if _member_send_email_submit_impl is not None:
        return _member_send_email_submit_impl(
            request=request,
            member_id=member_id,
            page=page,
            team_id=team_id,
            service_key=service_key,
            status=status,
            is_trial=is_trial,
            search_text=search_text,
            recipient_email=recipient_email,
            subject=subject,
            message_body=message_body,
            return_mode=return_mode,
            return_to=return_to,
        )
    raise RuntimeError("member_send_email_submit implementation is not configured")


@app.post("/customers/send-bulk-email")
def customers_send_bulk_email_submit(
    request: Request,
    subject: str = Form(""),
    message_body: str = Form(""),
    bulk_action: str = Form("preview"),
    recipient_fingerprint: str = Form(""),
    recipient_emails: str = Form(""),
    preview_ready: str = Form(""),
    preview_subject: str = Form(""),
    preview_message_body: str = Form(""),
) -> Response:
    redirect = require_permission(request, "member_message_send")
    if redirect:
        return redirect
    clean_subject = str(subject or "").strip()
    clean_message = str(message_body or "").strip()
    if str(bulk_action or "").strip().lower() == "send":
        clean_subject = clean_subject or str(preview_subject or "").strip()
        clean_message = clean_message or str(preview_message_body or "").strip()
    form_state = {"subject": clean_subject, "message_body": clean_message}

    def render_bulk_email_dialog(
        notice_kind: str,
        notice_text: str,
        *,
        preview: Optional[Dict[str, Any]] = None,
    ) -> HTMLResponse:
        return render_template(
            request,
            "customers.html",
            "العملاء",
            **customers_page_context(
                bulk_email_preview=preview,
                bulk_email_form=form_state,
                bulk_email_notice={"kind": notice_kind, "text": notice_text},
            ),
        )

    if not clean_subject:
        return render_bulk_email_dialog("error", "اكتب عنوان الرسالة أولا.")
    if not clean_message:
        return render_bulk_email_dialog("error", "اكتب نص الرسالة أولا.")

    action = str(bulk_action or "").strip().lower()
    has_preview_list = bool(str(recipient_fingerprint or "").strip() or str(recipient_emails or "").strip())
    recipients = collect_preview_email_recipients(recipient_emails) if has_preview_list else collect_member_email_recipients()
    emails = recipients["emails"]

    if action != "send":
        return render_bulk_email_dialog(
            "info",
            f"تم تجهيز معاينة آمنة: سيتم الإرسال إلى {recipients['count']} بريد، واستبعاد {recipients['duplicate_count']} مكرر، و{recipients['missing_count']} بدون بريد، و{recipients['invalid_count']} غير صالح.",
            preview=recipients,
        )
    if str(preview_ready or "").strip() != "1" or not recipient_fingerprint:
        return render_bulk_email_dialog(
            "error",
            "راجع المعاينة الآمنة قبل تأكيد الإرسال.",
            preview=recipients if has_preview_list else None,
        )
    if recipient_fingerprint != recipients.get("fingerprint"):
        return render_bulk_email_dialog(
            "error",
            "تغيرت قائمة المستلمين بعد المعاينة. راجع المعاينة الآمنة ثم أكد الإرسال من جديد.",
            preview=recipients,
        )
    if recipients.get("invalid_count"):
        return render_bulk_email_dialog("error", "تحتوي قائمة المستلمين على بريد غير صالح. عدل القائمة ثم جهز المعاينة من جديد.", preview=recipients)
    email_enabled = email_notifications_enabled()
    smtp_configured = email_delivery_is_configured()
    if not email_enabled or not smtp_configured:
        delivery_errors: List[str] = []
        if not email_enabled:
            delivery_errors.append("إرسال البريد غير مفعل لهذا المتجر من إعدادات البريد.")
        if not smtp_configured:
            delivery_errors.append("بيانات SMTP غير مكتملة، لذلك لا يمكن للنظام الاتصال بخادم البريد.")
        delivery_errors.append("فعّل إرسال البريد وأكمل بيانات SMTP من الإعدادات ثم أعد المحاولة.")
        return render_bulk_email_dialog("error", "تعذر تأكيد الإرسال. " + " ".join(delivery_errors), preview=recipients)

    if not emails:
        return render_bulk_email_dialog("error", "لا توجد عناوين بريد صالحة للعملاء.", preview=recipients)

    operator_id, operator_name = web_operator(request)
    job_fingerprint = customer_bulk_email_job_fingerprint(operator_id, clean_subject, clean_message, recipients)
    job_token = _bulk_email_job_token(job_fingerprint)
    if not begin_recent_action("customers_bulk_email", job_fingerprint, window_seconds=3600.0):
        flash(request, "warning", "تم استلام نفس طلب الإرسال الجماعي مؤخرًا. انتظر قليلًا قبل إعادة المحاولة.")
        return RedirectResponse("/customers#customers-list-card", status_code=303)
    queued_details = (
        f"job={job_token}, recipients={len(emails)}, "
        f"duplicates={recipients['duplicate_count']}, missing={recipients['missing_count']}, "
        f"invalid={recipients['invalid_count']}, source={recipients['source_table']}.{recipients['source_column']}, "
        f"subject={clean_mail_header_value(clean_subject)}"
    )
    log_activity(
        operator_id,
        operator_name,
        "customers_bulk_email_queued",
        "customer",
        None,
        queued_details,
    )
    queued_state = remember_bulk_email_job(
        job_fingerprint,
        status="queued",
        recipients_count=len(emails),
        subject=clean_subject,
        activity_key="customers_bulk_email_queued",
        details=queued_details,
    )
    request.session["last_bulk_email_job"] = job_token
    try:
        worker = threading.Thread(
            target=send_customer_bulk_email_job,
            args=(operator_id, operator_name, clean_subject, clean_message, emails, recipients, job_fingerprint),
            daemon=True,
            name=f"customers-bulk-email-{job_fingerprint[:8]}",
        )
        worker.start()
    except Exception:
        release_recent_action("customers_bulk_email", job_fingerprint)
        failed_details = f"job={job_token}, sent=0, failed=0, recipients={len(emails)}, error=thread_start_failed"
        log_activity(operator_id, operator_name, "customers_bulk_email_failed", "customer", None, failed_details)
        remember_bulk_email_job(
            job_fingerprint,
            status="failed",
            recipients_count=len(emails),
            subject=clean_subject,
            activity_key="customers_bulk_email_failed",
            details=failed_details,
        )
        flash(request, "danger", "تعذرت جدولة الرسالة الجماعية. حاول مرة أخرى.")
        return RedirectResponse(f"/customers?bulk_email_job={job_token}#customers-bulk-email-result", status_code=303)

    flash(request, "success", f"تمت جدولة الرسالة الجماعية إلى {queued_state['recipients_count']} بريد. ستظهر نتيجة التنفيذ في بطاقة البريد الجماعي.")
    return RedirectResponse(f"/customers?bulk_email_job={job_token}#customers-bulk-email-result", status_code=303)


@app.post("/members/{member_id}/cancel")
def member_cancel_submit(
    request: Request,
    member_id: int,
    return_to: str = Form(""),
    purchase_refund_mode: str = Form("without_purchase_refund"),
) -> Response:
    if _member_cancel_submit_impl is not None:
        return _member_cancel_submit_impl(
            request=request,
            member_id=member_id,
            return_to=return_to,
            purchase_refund_mode=purchase_refund_mode,
        )
    raise RuntimeError("member_cancel_submit implementation is not configured")


@app.post("/members/{member_id}/delete")
def member_delete_submit(
    request: Request,
    member_id: int,
    return_to: str = Form(""),
) -> Response:
    if _member_delete_submit_impl is not None:
        return _member_delete_submit_impl(
            request=request,
            member_id=member_id,
            return_to=return_to,
        )
    raise RuntimeError("member_delete_submit implementation is not configured")


@app.post("/members/{member_id}/customer-invoices/{invoice_number}/delete")
def member_delete_invoice_submit(
    request: Request,
    member_id: int,
    invoice_number: str,
    page: int = 1,
    team_id: str = "",
    service_key: str = "",
    status: str = "",
    is_trial: str = "",
    search_text: str = "",
) -> Response:
    if _member_delete_invoice_submit_impl is not None:
        return _member_delete_invoice_submit_impl(
            request=request,
            member_id=member_id,
            invoice_number=invoice_number,
            page=page,
            team_id=team_id,
            service_key=service_key,
            status=status,
            is_trial=is_trial,
            search_text=search_text,
        )
    raise RuntimeError("member_delete_invoice_submit implementation is not configured")


@app.get("/members/{member_id}/customer-invoices/export")
def customer_invoices_export(request: Request, member_id: int) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    permission_redirect = require_permission(request, "data_export", action=True)
    if permission_redirect:
        return permission_redirect
    customer_group = fetch_customer_group(member_id)
    if not customer_group:
        flash(request, "danger", "\u0627\u0644\u0639\u0645\u064a\u0644 \u063a\u064a\u0631 \u0645\u0648\u062c\u0648\u062f.")
        return RedirectResponse("/members", status_code=303)
    invoices = customer_group.get("invoices") or []
    if invoices:
        base_url = str(request.base_url).rstrip("/")
        safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(customer_group.get("normalized_name") or f"customer_{member_id}")).strip("_") or f"customer_{member_id}"
        filename = f"{safe_name}_invoices_{now_local().strftime('%Y%m%d_%H%M%S')}.html"
        sections = []
        for invoice in invoices:
            file_url = str(invoice.get("file_url") or "").strip()
            absolute_file_url = f"{base_url}{file_url}" if file_url.startswith("/") else file_url
            file_name = str(invoice.get("file_name") or "").strip()
            action_links = []
            if absolute_file_url:
                action_links.append(
                    f'<a class="invoice-export-link" href="{html.escape(absolute_file_url)}" target="_blank" rel="noopener">\u0641\u062a\u062d \u0627\u0644\u0641\u0627\u062a\u0648\u0631\u0629</a>'
                )
                action_links.append(
                    f'<a class="invoice-export-link" href="{html.escape(absolute_file_url)}" download="{html.escape(file_name or str(invoice.get("invoice_number") or "invoice"))}.html">\u062a\u062d\u0645\u064a\u0644 \u0627\u0644\u0641\u0627\u062a\u0648\u0631\u0629</a>'
                )
            else:
                action_links.append('<span class="invoice-export-link invoice-export-link--muted">\u0644\u0627 \u064a\u0648\u062c\u062f \u0645\u0644\u0641 HTML \u0645\u062d\u0641\u0648\u0638</span>')
            sections.append(
                f"""
                <article class="invoice-export-card">
                    <div class="invoice-export-card__head">
                        <h2>{html.escape(str(invoice.get("invoice_number") or "-"))}</h2>
                        <span class="invoice-export-badge">{html.escape(str(invoice.get("status_label") or "-"))}</span>
                    </div>
                    <dl class="invoice-export-grid">
                        <div><dt>\u0627\u0633\u0645 \u0627\u0644\u0639\u0645\u064a\u0644</dt><dd>{html.escape(repair_display_text(invoice.get("customer_name") or "-"))}</dd></div>
                        <div><dt>\u0627\u0644\u062e\u062f\u0645\u0629</dt><dd>{html.escape(repair_display_text(invoice.get("service_label") or "-"))}</dd></div>
                        <div><dt>\u0627\u0644\u0641\u0631\u064a\u0642</dt><dd>{html.escape(repair_display_text(invoice.get("team_name") or "-"))}</dd></div>
                        <div><dt>\u0627\u0644\u0645\u0628\u0644\u063a</dt><dd>{html.escape(str(invoice.get("amount_label") or "-"))}</dd></div>
                        <div><dt>\u0648\u0635\u0641 \u0627\u0644\u0641\u0627\u062a\u0648\u0631\u0629</dt><dd>{html.escape(repair_display_text(invoice.get("invoice_kind_label") or "-"))}</dd></div>
                        <div><dt>\u0637\u0631\u064a\u0642\u0629 \u0627\u0644\u062f\u0641\u0639</dt><dd>{html.escape(repair_display_text(invoice.get("payment_method") or "-"))}</dd></div>
                        <div><dt>\u062d\u0627\u0644\u0629 \u0627\u0644\u0633\u062f\u0627\u062f</dt><dd>{html.escape(str(invoice.get("payment_status_label") or "-"))}</dd></div>
                        <div><dt>\u0627\u0644\u0628\u0631\u064a\u062f</dt><dd>{html.escape(str(invoice.get("email_to") or "-"))}</dd></div>
                        <div><dt>\u0627\u0644\u062a\u0627\u0631\u064a\u062e</dt><dd>{html.escape(str(invoice.get("created_at_label") or "-"))}</dd></div>
                    </dl>
                    <div class="invoice-export-actions">{''.join(action_links)}</div>
                </article>
                """
            )
        content = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>\u0641\u0648\u0627\u062a\u064a\u0631 \u0627\u0644\u0639\u0645\u064a\u0644 {html.escape(repair_display_text(customer_group.get("customer_name") or "-"))}</title>
    <style>
        body {{
            margin: 0;
            font-family: "Segoe UI", Tahoma, sans-serif;
            background: #f5f0e6;
            color: #1f2933;
        }}
        .invoice-export-page {{
            max-width: 1100px;
            margin: 0 auto;
            padding: 32px 20px 48px;
        }}
        .invoice-export-hero {{
            background: linear-gradient(135deg, #fff7ed, #ffffff);
            border: 1px solid #f4d7b8;
            border-radius: 24px;
            padding: 24px;
            margin-bottom: 24px;
            box-shadow: 0 18px 40px rgba(148, 91, 30, 0.08);
        }}
        .invoice-export-hero h1 {{
            margin: 0 0 8px;
            font-size: 30px;
        }}
        .invoice-export-hero p {{
            margin: 0;
            color: #52606d;
        }}
        .invoice-export-list {{
            display: grid;
            gap: 18px;
        }}
        .invoice-export-card {{
            background: #ffffff;
            border: 1px solid #e6ded3;
            border-radius: 20px;
            padding: 20px;
            box-shadow: 0 12px 30px rgba(15, 23, 42, 0.05);
        }}
        .invoice-export-card__head {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            gap: 12px;
            margin-bottom: 16px;
        }}
        .invoice-export-card__head h2 {{
            margin: 0;
            font-size: 20px;
        }}
        .invoice-export-badge {{
            display: inline-flex;
            align-items: center;
            border-radius: 999px;
            padding: 6px 12px;
            background: #fef3c7;
            color: #92400e;
            font-size: 13px;
            white-space: nowrap;
        }}
        .invoice-export-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
            gap: 14px 18px;
            margin: 0;
        }}
        .invoice-export-grid div {{
            background: #faf7f2;
            border-radius: 14px;
            padding: 12px 14px;
        }}
        .invoice-export-grid dt {{
            font-size: 12px;
            color: #7b8794;
            margin-bottom: 6px;
        }}
        .invoice-export-grid dd {{
            margin: 0;
            font-weight: 600;
        }}
        .invoice-export-actions {{
            display: flex;
            flex-wrap: wrap;
            gap: 10px;
            margin-top: 18px;
        }}
        .invoice-export-link {{
            display: inline-flex;
            align-items: center;
            justify-content: center;
            min-height: 40px;
            padding: 0 16px;
            border-radius: 999px;
            background: #1f6feb;
            color: #ffffff;
            text-decoration: none;
        }}
        .invoice-export-link--muted {{
            background: #e5e7eb;
            color: #6b7280;
        }}
        @media (max-width: 640px) {{
            .invoice-export-page {{
                padding: 20px 14px 36px;
            }}
            .invoice-export-card__head {{
                flex-direction: column;
                align-items: flex-start;
            }}
        }}
    </style>
</head>
<body>
    <main class="invoice-export-page">
        <section class="invoice-export-hero">
            <h1>\u0641\u0648\u0627\u062a\u064a\u0631 \u0627\u0644\u0639\u0645\u064a\u0644: {html.escape(repair_display_text(customer_group.get("customer_name") or "-"))}</h1>
            <p>\u062a\u0645 \u062a\u062c\u0645\u064a\u0639 {len(invoices)} \u0641\u0627\u062a\u0648\u0631\u0629 \u0641\u064a \u0645\u0644\u0641 HTML \u0648\u0627\u062d\u062f \u0644\u0633\u0647\u0648\u0644\u0629 \u0627\u0644\u0645\u0631\u0627\u062c\u0639\u0629 \u0648\u0627\u0644\u0637\u0628\u0627\u0639\u0629 \u0648\u0627\u0644\u062a\u0646\u0632\u064a\u0644.</p>
        </section>
        <section class="invoice-export-list">
            {''.join(sections)}
        </section>
    </main>
</body>
</html>"""
        headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
        return HTMLResponse(content=content, headers=headers)
    invoice_files = []
    seen_files: set[str] = set()
    for invoice in customer_group.get("invoices") or []:
        file_name = str(invoice.get("file_name") or "").strip()
        if not file_name or file_name in seen_files:
            continue
        file_path = (Path(EXPORT_DIR) / file_name).resolve()
        if not file_path.exists():
            continue
        seen_files.add(file_name)
        invoice_files.append((file_name, file_path))
    if not invoice_files:
        flash(request, "danger", "لا توجد ملفات فواتير HTML متاحة لهذا العميل.")
        return RedirectResponse(f"/members?selected_member_id={member_id}#member-invoices-card", status_code=303)

    archive_buffer = BytesIO()
    with zipfile.ZipFile(archive_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for file_name, file_path in invoice_files:
            archive.writestr(file_name, file_path.read_bytes())
    archive_buffer.seek(0)
    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(customer_group.get("normalized_name") or f"customer_{member_id}")).strip("_") or f"customer_{member_id}"
    filename = f"{safe_name}_invoices_{now_local().strftime('%Y%m%d_%H%M%S')}.zip"
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    return StreamingResponse(archive_buffer, media_type="application/zip", headers=headers)


@app.get("/invoice-files/{filename:path}", response_class=HTMLResponse)
def invoice_file_view(request: Request, filename: str) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    safe_name = Path(filename).name
    if safe_name != filename or not safe_name.endswith(".html"):
        flash(request, "danger", "ملف الفاتورة غير صالح.")
        return RedirectResponse("/members", status_code=303)
    invoice_path = (Path(EXPORT_DIR) / safe_name).resolve()
    export_root = Path(EXPORT_DIR).resolve()
    if export_root not in invoice_path.parents or not invoice_path.exists():
        flash(request, "danger", "ملف الفاتورة غير موجود.")
        return RedirectResponse("/members", status_code=303)
    try:
        content = invoice_path.read_text(encoding="utf-8")
    except Exception:
        flash(request, "danger", "تعذر فتح ملف الفاتورة.")
        return RedirectResponse("/members", status_code=303)
    return HTMLResponse(content=content)

@app.get("/suppliers", response_class=HTMLResponse)
def suppliers_page(
    request: Request,
    page: int = 1,
    search_text: str = "",
    sort_by: str = "latest_activity",
    selected_supplier_id: int = 0,
    return_to: str = "",
) -> Response:
    redirect = require_permission(request, "suppliers_view")
    if redirect:
        return redirect
    selected_supplier = fetch_supplier_detail(selected_supplier_id) if selected_supplier_id else None
    return render_template(
        request,
        "suppliers.html",
        "الموردين",
        **suppliers_page_context(
            page=page,
            search_text=search_text,
            sort_by=sort_by,
            selected_supplier=selected_supplier,
            return_to=return_to,
        ),
    )


@app.get("/suppliers/add", response_class=HTMLResponse)
def suppliers_add_page(
    request: Request,
    page: int = 1,
    search_text: str = "",
    sort_by: str = "latest_activity",
) -> Response:
    redirect = require_permission(request, "suppliers_add")
    if redirect:
        return redirect
    return render_template(
        request,
        "suppliers.html",
        "إضافة مورد",
        **suppliers_page_context(
            page=page,
            search_text=search_text,
            sort_by=sort_by,
            add_supplier_page=True,
        ),
    )


@app.get("/suppliers/{supplier_id}", response_class=HTMLResponse)
def supplier_view_page(
    request: Request,
    supplier_id: int,
    page: int = 1,
    search_text: str = "",
    sort_by: str = "latest_activity",
    return_to: str = "",
) -> Response:
    redirect = require_permission(request, "suppliers_view")
    if redirect:
        return redirect
    selected_supplier = fetch_supplier_detail(supplier_id)
    if not selected_supplier:
        flash(request, "danger", "المورد غير موجود.")
        return RedirectResponse("/suppliers", status_code=303)
    return render_template(
        request,
        "suppliers.html",
        "تفاصيل المورد",
        **suppliers_page_context(
            page=page,
            search_text=search_text,
            sort_by=sort_by,
            selected_supplier=selected_supplier,
            return_to=return_to,
        ),
    )


@app.get("/suppliers/{supplier_id}/edit", response_class=HTMLResponse)
def supplier_edit_page(
    request: Request,
    supplier_id: int,
    page: int = 1,
    search_text: str = "",
    sort_by: str = "latest_activity",
) -> Response:
    redirect = require_permission(request, "suppliers_edit")
    if redirect:
        return redirect
    selected_supplier = fetch_supplier_detail(supplier_id)
    if not selected_supplier:
        flash(request, "danger", "المورد غير موجود.")
        return RedirectResponse("/suppliers", status_code=303)
    return render_template(
        request,
        "suppliers.html",
        "تعديل المورد",
        **suppliers_page_context(
            page=page,
            search_text=search_text,
            sort_by=sort_by,
            selected_supplier=selected_supplier,
            edit_supplier=selected_supplier,
        ),
    )


@app.post("/suppliers/add")
def suppliers_add_submit(
    request: Request,
    name: str = Form(...),
    phone_or_username: str = Form(""),
    contact_method: str = Form(""),
    notes: str = Form(""),
) -> Response:
    redirect = require_permission(request, "suppliers_add", action=True)
    if redirect:
        return redirect
    try:
        supplier_id = create_or_reuse_supplier(
            name.strip(),
            phone_or_username=phone_or_username.strip(),
            contact_method=contact_method.strip() or None,
            notes=notes.strip(),
        )
    except ValueError:
        flash(request, "danger", "\u064a\u0631\u062c\u0649 \u0625\u062f\u062e\u0627\u0644 \u0627\u0633\u0645 \u0645\u0648\u0631\u062f \u0635\u062d\u064a\u062d.")
        return RedirectResponse("/suppliers/add", status_code=303)
    operator_id, operator_name = web_operator(request)
    log_activity(operator_id, operator_name, "supplier_added", "supplier", str(supplier_id), f"name={name.strip()}")
    flash(request, "success", "\u062a\u0645 \u062d\u0641\u0638 \u0627\u0644\u0645\u0648\u0631\u062f \u0628\u0646\u062c\u0627\u062d.")
    return RedirectResponse(f"/suppliers?selected_supplier_id={supplier_id}#selected-supplier-card", status_code=303)

@app.post("/suppliers/{supplier_id}/edit")
def supplier_edit_submit(
    request: Request,
    supplier_id: int,
    page: int = 1,
    search_text: str = "",
    sort_by: str = "latest_activity",
    name: str = Form(...),
    phone_or_username: str = Form(""),
    contact_method: str = Form(""),
    notes: str = Form(""),
) -> Response:
    redirect = require_permission(request, "suppliers_edit", action=True)
    if redirect:
        return redirect
    redirect_url = f"/suppliers/{supplier_id}/edit" + build_query_string(page=page, search_text=search_text, sort_by=sort_by)
    try:
        update_supplier_profile(
            supplier_id,
            name=name.strip(),
            phone_or_username=phone_or_username.strip(),
            contact_method=contact_method.strip() or None,
            notes=notes.strip(),
        )
    except ValueError as exc:
        if str(exc) == "supplier_name_conflict":
            flash(request, "danger", "يوجد مورد آخر بنفس الاسم.")
        else:
            flash(request, "danger", "تعذر تحديث بيانات المورد.")
        return RedirectResponse(f"{redirect_url}#supplier-form-card", status_code=303)
    operator_id, operator_name = web_operator(request)
    log_activity(operator_id, operator_name, "supplier_updated", "supplier", str(supplier_id), f"name={name.strip()}")
    flash(request, "success", "تم تحديث المورد بنجاح.")
    return RedirectResponse(f"{redirect_url}#supplier-form-card", status_code=303)


@app.post("/suppliers/{supplier_id}/delete")
def supplier_delete_submit(request: Request, supplier_id: int, return_to: str = Form("")) -> Response:
    redirect = require_permission(request, "suppliers_delete", action=True)
    if redirect:
        return redirect
    supplier = get_supplier_profile(supplier_id, include_deleted=True)
    if not supplier:
        flash(request, "danger", "\u0627\u0644\u0645\u0648\u0631\u062f \u063a\u064a\u0631 \u0645\u0648\u062c\u0648\u062f.")
        return RedirectResponse("/suppliers", status_code=303)
    operator_id, operator_name = web_operator(request)
    deleted_item_id = soft_delete_supplier(
        supplier_id,
        deleted_by_id=operator_id,
        deleted_by_name=operator_name,
        deleted_via="web",
    )
    if not deleted_item_id:
        flash(request, "danger", "\u0627\u0644\u0645\u0648\u0631\u062f \u0645\u062d\u0630\u0648\u0641 \u0628\u0627\u0644\u0641\u0639\u0644 \u0623\u0648 \u063a\u064a\u0631 \u0645\u062a\u0627\u062d.")
        return RedirectResponse("/suppliers", status_code=303)
    log_activity(operator_id, operator_name, "supplier_deleted", "supplier", str(supplier_id), f"name={supplier.get('name') or supplier_id}, deleted_item_id={deleted_item_id}")
    flash(request, "success", "\u062a\u0645 \u062d\u0630\u0641 \u0627\u0644\u0645\u0648\u0631\u062f \u0648\u0646\u0642\u0644\u0647 \u0625\u0644\u0649 \u0633\u0644\u0629 \u0627\u0644\u0645\u062d\u0630\u0648\u0641\u0627\u062a \u0645\u0639 \u0627\u0644\u062d\u0641\u0627\u0638 \u0639\u0644\u0649 \u0643\u0644 \u0627\u0644\u0627\u0631\u062a\u0628\u0627\u0637\u0627\u062a \u0627\u0644\u062a\u0627\u0631\u064a\u062e\u064a\u0629.")
    if return_to.startswith("/suppliers"):
        return RedirectResponse(return_to, status_code=303)
    return RedirectResponse("/suppliers", status_code=303)

@app.get("/teams", response_class=HTMLResponse)
def teams_page(request: Request, page: int = 1, service_key: str = "", status: str = "", search_text: str = "", sort_by: str = "newest", return_to: str = "") -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    return render_template(
        request,
        "teams.html",
        "الفرق",
        **teams_page_context(page=page, service_key=service_key, status=status, search_text=search_text, sort_by=sort_by, edit_team=None, return_to=return_to),
    )


@app.get("/teams/export.xlsx")
def teams_export(
    request: Request,
    service_key: str = "",
    status: str = "",
    search_text: str = "",
    sort_by: str = "newest",
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    permission_redirect = require_permission(request, "data_export", action=True)
    if permission_redirect:
        return permission_redirect
    filtered = fetch_paginated_teams(
        service_key=service_key,
        status=status,
        search_text=search_text,
        sort_by=sort_by,
        page=1,
        per_page=10000,
    )
    rows: List[Dict[str, Any]] = []
    for item in filtered["items"]:
        team_detail = fetch_team_detail(int(item["id"]))
        rows.append(
            {
                "id": item["id"],
                "name": item["name"],
                "service_key": item["service_type"],
                "service": item["service_label"],
                "created_at": item["created_at"],
                "ends_at": item["ends_at"],
                "status": item["status_label"],
                "members_count": item["members_count"],
                "team_cost": float(item["team_cost"] or 0),
                "team_profit": float((team_detail or {}).get("total_profit") or 0),
                "notes": item["notes"],
            }
        )
    return excel_download_response("teams_export", rows)


@app.get("/teams/add")
def teams_add_shortcut(request: Request, page: int = 1, service_key: str = "", status: str = "", search_text: str = "") -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    return render_template(
        request,
        "teams.html",
        "إضافة فريق",
        **teams_page_context(page=page, service_key=service_key, status=status, search_text=search_text, add_team_page=True),
    )


@app.get("/teams/{team_id}", response_class=HTMLResponse)
def team_view_page(
    request: Request,
    team_id: int,
    page: int = 1,
    service_key: str = "",
    status: str = "",
    search_text: str = "",
    sort_by: str = "newest",
    return_to: str = "",
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    team = fetch_team_detail(team_id)
    if not team:
        flash(request, "danger", "الفريق غير موجود.")
        return RedirectResponse("/teams", status_code=303)
    return render_template(
        request,
        "teams.html",
        "تفاصيل فريق",
        **teams_page_context(
            page=page,
            service_key=service_key,
            status=status,
            search_text=search_text,
            sort_by=sort_by,
            selected_team=team,
            return_to=return_to,
        ),
    )


@app.post("/teams/add")
def teams_add(
    request: Request,
    name: str = Form(...),
    created_at: str = Form(...),
    ends_at: str = Form(...),
    service_type: str = Form(...),
    team_cost: str = Form(...),
    supplier_id: str = Form(""),
    supplier_name: str = Form(""),
    notes: str = Form(""),
    modal_mode: str = Form(""),
    return_to: str = Form(""),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    action_fingerprint = ""
    action_claimed = False
    created = parse_iso_date(created_at)
    ends = parse_iso_date(ends_at)
    service_key = service_type.strip()
    cost_value = team_cost.strip()
    if not name.strip() or not service_key or not cost_value:
        flash(request, "danger", "الرجاء تعبئة كل الحقول المطلوبة، ما عدا الملاحظات.")
        if return_to.startswith("/teams"):
            return RedirectResponse(return_to, status_code=303)
        return RedirectResponse("/teams/add", status_code=303)
    if not created or not ends:
        flash(request, "danger", "الرجاء إدخال تاريخ صحيح.")
        if return_to.startswith("/teams"):
            return RedirectResponse(return_to, status_code=303)
        return RedirectResponse("/teams/add", status_code=303)
    normalized_cost = to_float(cost_value, 0.0)
    if normalized_cost <= 0:
        flash(request, "danger", "الرجاء إدخال تكلفة فريق صحيحة أكبر من صفر.")
        if return_to.startswith("/teams"):
            return RedirectResponse(return_to, status_code=303)
        return RedirectResponse("/teams/add", status_code=303)
    try:
        resolved_supplier_id = resolve_supplier_selection(supplier_id, supplier_name, require_value=True)
    except ValueError:
        flash(request, "danger", "يرجى اختيار مورد موجود أو إدخال اسم مورد جديد.")
        if return_to.startswith("/teams"):
            return RedirectResponse(return_to, status_code=303)
        return RedirectResponse("/teams/add", status_code=303)
    operator_id, operator_name = web_operator(request)
    try:
        action_fingerprint = f"{operator_id}:{name.strip()}:{created.isoformat()}:{ends.isoformat()}:{service_key}:{resolved_supplier_id or 0}:{normalized_cost:.2f}"
        if not begin_recent_action("team_add", action_fingerprint):
            raise ValueError("duplicate_recent_submission")
        action_claimed = True
        team_id = create_team_with_cost(
            name=name.strip(),
            created_at=created,
            ends_at=ends,
            service_type=service_key,
            team_cost=normalized_cost,
            supplier_id=resolved_supplier_id,
            notes=notes.strip(),
            admin_id=operator_id,
            admin_name=operator_name,
        )
    except ValueError as exc:
        if action_claimed:
            release_recent_action("team_add", action_fingerprint)
        if str(exc) == "insufficient_balance":
            flash(request, "danger", "الرصيد الحالي لا يكفي لتكلفة الفريق.")
        elif str(exc) == "duplicate_recent_submission":
            flash(request, "danger", "تم استلام طلب مماثل مؤخرًا. انتظر لحظات قليلة قبل إعادة المحاولة.")
        else:
            flash(request, "danger", "لا يمكن إنشاء الفريق الآن.")
        if return_to.startswith("/teams"):
            return RedirectResponse(return_to, status_code=303)
        return RedirectResponse("/teams/add", status_code=303)
    service_label = get_service_label(service_key) if service_key else "-"
    reason = f"تكلفة فريق {service_label} جديد #{team_id} ({name.strip()})"
    log_activity(operator_id, operator_name, "withdraw_added", "withdrawal", str(team_id), reason)
    log_activity(operator_id, operator_name, "team_added", "team", str(team_id), f"name={name.strip()}, service={service_key}, cost={normalized_cost}, supplier_id={resolved_supplier_id or 0}")
    flash(request, "success", "تمت إضافة الفريق بنجاح.")
    return RedirectResponse("/teams", status_code=303)


@app.get("/teams/{team_id}/edit", response_class=HTMLResponse)
def team_edit_page(request: Request, team_id: int, page: int = 1, service_key: str = "", status: str = "", search_text: str = "") -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    team = fetch_team_for_edit(team_id)
    if not team:
        flash(request, "danger", "الفريق غير موجود.")
        return RedirectResponse("/teams", status_code=303)
    return render_template(
        request,
        "teams.html",
        "تعديل فريق",
        **teams_page_context(page=page, service_key=service_key, status=status, search_text=search_text, edit_team=team, selected_team=fetch_team_detail(team_id)),
    )


@app.get("/teams/{team_id}/renew", response_class=HTMLResponse)
def team_renew_page(request: Request, team_id: int, page: int = 1, service_key: str = "", status: str = "", search_text: str = "") -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    team = fetch_team_for_edit(team_id)
    if not team:
        flash(request, "danger", "ط§ظ„ظپط±ظٹظ‚ ط؛ظٹط± ظ…ظˆط¬ظˆط¯.")
        return RedirectResponse("/teams", status_code=303)
    return render_template(
        request,
        "team_renew.html",
        "طھط¬ط¯ظٹط¯ ظپط±ظٹظ‚",
        team=team,
        teams_query=build_query_string(
            page=page,
            service_key=service_key,
            status=status,
            search_text=search_text,
        ),
    )


@app.post("/teams/{team_id}/edit")
def team_edit_submit(
    request: Request,
    team_id: int,
    page: int = 1,
    service_key_filter: str = Query("", alias="service_key"),
    status_filter: str = Query("", alias="status"),
    search_text_filter: str = Query("", alias="search_text"),
    name: str = Form(...),
    created_at: str = Form(...),
    ends_at: str = Form(...),
    service_type: str = Form(""),
    team_cost: str = Form(""),
    supplier_id: str = Form(""),
    supplier_name: str = Form(""),
    notes: str = Form(""),
    modal_mode: str = Form(""),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    existing_team = fetch_team_for_edit(team_id)
    if not existing_team:
        flash(request, "danger", "الفريق غير موجود.")
        return RedirectResponse("/teams", status_code=303)
    created = parse_iso_date(created_at)
    ends = parse_iso_date(ends_at)
    if not created or not ends:
        flash(request, "danger", "تواريخ الفريق غير صحيحة.")
        redirect_url = f"/teams/{team_id}/edit" + build_query_string(
            page=page,
            service_key=service_key_filter,
            status=status_filter,
            search_text=search_text_filter,
        )
        return RedirectResponse(f"{redirect_url}#team-form-card", status_code=303)
    submitted_team_cost = to_float(team_cost, 0.0) if team_cost.strip() else 0.0
    current_team_cost = float(existing_team.get("team_cost") or 0.0)
    if abs(submitted_team_cost - current_team_cost) > 0.0001:
        flash(request, "danger", "تم قفل تعديل تكلفة الفريق من شاشة التعديل العادية حتى لا يختل السجل المالي. إذا احتجت تغييرها فليكن عبر حركة مالية مستقلة وواضحة.")
        redirect_url = f"/teams/{team_id}/edit" + build_query_string(
            page=page,
            service_key=service_key_filter,
            status=status_filter,
            search_text=search_text_filter,
        )
        return RedirectResponse(f"{redirect_url}#team-form-card", status_code=303)
    try:
        resolved_supplier_id = resolve_supplier_selection(supplier_id, supplier_name, require_value=False)
    except ValueError:
        redirect_url = f"/teams/{team_id}/edit" + build_query_string(
            page=page,
            service_key=service_key_filter,
            status=status_filter,
            search_text=search_text_filter,
        )
        flash(request, "danger", "تعذر تحديد المورد المحدد لهذا الفريق.")
        return RedirectResponse(f"{redirect_url}#team-form-card", status_code=303)
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        UPDATE teams
        SET name=?, created_at=?, ends_at=?, notes=?, service_type=?, supplier_id=?
        WHERE id=?
        """,
        (
            name.strip(),
            created.isoformat(),
            ends.isoformat(),
            notes.strip(),
            service_type.strip() or None,
            resolved_supplier_id,
            team_id,
        ),
    )
    con.commit()
    con.close()
    operator_id, operator_name = web_operator(request)
    detail_parts = []
    old_name = str(existing_team.get("name") or "").strip() or "-"
    new_name = name.strip() or "-"
    if old_name != new_name:
        detail_parts.extend([("old_name", old_name), ("new_name", new_name)])
    old_created = str(existing_team.get("created_at") or "").strip() or "-"
    new_created = created.isoformat()
    if old_created != new_created:
        detail_parts.extend([("old_created_at", old_created), ("new_created_at", new_created)])
    old_end = str(existing_team.get("ends_at") or "").strip() or "-"
    new_end_value = ends.isoformat()
    if old_end != new_end_value:
        detail_parts.extend([("old_ends_at", old_end), ("new_ends_at", new_end_value)])
    old_notes = str(existing_team.get("notes") or "").strip() or "-"
    new_notes = notes.strip() or "-"
    if old_notes != new_notes:
        detail_parts.extend([("old_notes", old_notes), ("new_notes", new_notes)])
    old_service = str(existing_team.get("service_key") or existing_team.get("service_type") or "").strip() or "-"
    new_service = service_type.strip() or "-"
    if old_service != new_service:
        detail_parts.extend([("old_service", old_service), ("new_service", new_service)])
    old_supplier = str(existing_team.get("supplier_name") or "").strip() or "-"
    new_supplier_profile = get_supplier_profile(resolved_supplier_id, include_deleted=True) if resolved_supplier_id else None
    new_supplier = str((new_supplier_profile or {}).get("name") or "").strip() or "-"
    if old_supplier != new_supplier:
        detail_parts.extend([("old_supplier", old_supplier), ("new_supplier", new_supplier)])
    log_activity(operator_id, operator_name, "team_updated", "team", str(team_id), ", ".join(f"{key}={value}" for key, value in detail_parts) if detail_parts else "team_saved")
    flash(request, "success", "تم تعديل بيانات الفريق.")
    if modal_mode == "1":
        return RedirectResponse(
            f"/teams/{team_id}" + build_query_string(
                page=page,
                service_key=service_key_filter,
                status=status_filter,
                search_text=search_text_filter,
            ) + "#selected-team-card",
            status_code=303,
        )
    redirect_url = f"/teams/{team_id}/edit" + build_query_string(
        page=page,
        service_key=service_key_filter,
        status=status_filter,
        search_text=search_text_filter,
    )
    return RedirectResponse(f"{redirect_url}#team-form-card", status_code=303)


@app.post("/teams/{team_id}/renew")
def team_renew_submit(
    request: Request,
    team_id: int,
    page: int = 1,
    service_key: str = "",
    status: str = "",
    search_text: str = "",
    extra_days: int = Form(29),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    team = fetch_team_for_edit(team_id)
    if not team:
        flash(request, "danger", "الفريق غير موجود.")
        return RedirectResponse("/teams#teams-list-card", status_code=303)
    created_at = parse_iso_date(team["created_at"]) or now_local().date()
    ends_at = parse_iso_date(team["ends_at"]) or created_at
    new_end = ends_at + timedelta(days=max(extra_days, 1))
    operator_id, operator_name = web_operator(request)
    action_fingerprint = f"{operator_id}:{team_id}:{max(extra_days, 1)}:{new_end.isoformat()}"
    if not begin_recent_action("team_renew", action_fingerprint):
        flash(request, "danger", "تم استلام طلب تجديد مماثل مؤخرًا. انتظر لحظات قليلة قبل إعادة المحاولة.")
        redirect_url = f"/teams/{team_id}/renew" + build_query_string(
            page=page,
            service_key=service_key,
            status=status,
            search_text=search_text,
        )
        return RedirectResponse(f"{redirect_url}#team-renew-card", status_code=303)
    try:
        con = get_conn()
        cur = con.cursor()
        cur.execute("UPDATE teams SET ends_at=? WHERE id=?", (new_end.isoformat(), team_id))
        con.commit()
        con.close()
    except Exception:
        release_recent_action("team_renew", action_fingerprint)
        raise
    log_activity(operator_id, operator_name, "team_updated", "team", str(team_id), f"old_ends_at={ends_at.isoformat()}, new_ends_at={new_end.isoformat()}, renewed_days={extra_days}")
    flash(request, "success", f"تم تجديد الفريق حتى {new_end.isoformat()}.")
    redirect_url = f"/teams/{team_id}/renew" + build_query_string(
        page=page,
        service_key=service_key,
        status=status,
        search_text=search_text,
    )
    return RedirectResponse(f"{redirect_url}#team-renew-card", status_code=303)


@app.post("/teams/{team_id}/delete")
def team_delete_submit(request: Request, team_id: int, return_to: str = Form("")) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    operator_id, operator_name = web_operator(request)
    deleted_item_id = delete_team(team_id, operator_id, operator_name, "web")
    if not deleted_item_id:
        flash(request, "danger", "الفريق غير موجود أو لم يتم حذفه.")
        if return_to.startswith("/teams") or return_to.startswith("/search"):
            return RedirectResponse(return_to, status_code=303)
        return RedirectResponse("/teams#teams-list-card", status_code=303)
    log_activity(operator_id, operator_name, "team_deleted", "team", str(team_id), f"deleted_from_web, deleted_item_id={deleted_item_id or '-'}")
    flash(request, "success", "تم نقل الفريق إلى سلة المحذوفات ويمكن استعادته لاحقًا.")
    if return_to.startswith("/teams") or return_to.startswith("/search"):
        return RedirectResponse(return_to, status_code=303)
    return RedirectResponse("/teams#teams-list-card", status_code=303)


@app.get("/withdrawals", response_class=HTMLResponse)
def withdrawals_page(request: Request, page: int = 1, op_type: str = "", search_text: str = "", sort_by: str = "newest") -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    return render_template(
        request,
        "withdrawals.html",
        "السحوبات والتوريد",
        **withdrawals_page_context(page=page, op_type=op_type, search_text=search_text, sort_by=sort_by, edit_withdrawal=None),
    )


@app.get("/withdrawals/export.xlsx")
def withdrawals_export(request: Request, op_type: str = "", search_text: str = "", sort_by: str = "newest") -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    permission_redirect = require_permission(request, "finance_export", action=True)
    if permission_redirect:
        return permission_redirect
    data = fetch_paginated_withdrawals(op_type=op_type, search_text=search_text, sort_by=sort_by, page=1, per_page=10000)
    rows: List[Dict[str, Any]] = []
    for item in data["items"]:
        rows.append(
            {
                "id": item["id"],
                "kind": item["kind"],
                "kind_label": item["kind_label"],
                "source_type": item.get("source_type") or item["kind"],
                "source_label": item["kind_label"],
                "amount": float(item["amount"] or 0),
                "note": item["note"],
                "admin_id": item["admin_id"],
                "admin_name": item["admin_name"],
                "created_at": item["created_at"],
            }
        )
    return excel_download_response("withdrawals_export", rows)


@app.get("/withdrawals/add")
def withdrawals_add_shortcut(request: Request, page: int = 1, op_type: str = "", search_text: str = "") -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    return render_template(
        request,
        "withdrawals.html",
        "إضافة سحب",
        **withdrawals_page_context(page=page, op_type=op_type, search_text=search_text, add_withdrawal_page=True),
    )


@app.post("/withdrawals/add")
def withdrawals_add(
    request: Request,
    amount: str = Form(...),
    reason: str = Form(...),
    admin_id: int = Form(...),
    return_to: str = Form(""),
) -> Response:
    if _withdrawals_add_impl is not None:
        return _withdrawals_add_impl(
            request=request,
            amount=amount,
            reason=reason,
            admin_id=admin_id,
            return_to=return_to,
        )
    raise RuntimeError("withdrawals_add implementation is not configured")

@app.get("/withdrawals/deposit/new")
def withdrawals_deposit_shortcut(request: Request, page: int = 1, op_type: str = "", search_text: str = "") -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    return render_template(
        request,
        "withdrawals.html",
        "إضافة توريد",
        **withdrawals_page_context(page=page, op_type=op_type, search_text=search_text, add_deposit_page=True),
    )


@app.post("/withdrawals/deposit")
def withdrawals_deposit(
    request: Request,
    amount: str = Form(...),
    note: str = Form(""),
    admin_id: int = Form(0),
    return_to: str = Form(""),
) -> Response:
    if _withdrawals_deposit_impl is not None:
        return _withdrawals_deposit_impl(
            request=request,
            amount=amount,
            note=note,
            admin_id=admin_id,
            return_to=return_to,
        )
    raise RuntimeError("withdrawals_deposit implementation is not configured")

@app.get("/withdrawals/deposits/{deposit_id}/edit", response_class=HTMLResponse)
def deposit_edit_page(request: Request, deposit_id: int, page: int = 1, op_type: str = "", search_text: str = "") -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    deposit = fetch_deposit_for_edit(deposit_id)
    if not deposit:
        flash(request, "danger", "عملية التوريد غير موجودة.")
        return RedirectResponse("/withdrawals", status_code=303)
    return render_template(
        request,
        "withdrawals.html",
        "تعديل توريد",
        **withdrawals_page_context(page=page, op_type=op_type, search_text=search_text, edit_withdrawal=None, edit_deposit=deposit),
    )


@app.post("/withdrawals/deposits/{deposit_id}/edit")
def deposit_edit_submit(
    request: Request,
    deposit_id: int,
    page: int = 1,
    op_type: str = "",
    search_text: str = "",
    amount: str = Form(...),
    note: str = Form(""),
    admin_id: int = Form(0),
    modal_mode: str = Form(""),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    operator_id, operator_name = web_operator(request)
    responsible_id = admin_id or operator_id
    responsible_name = admin_name_by_id(responsible_id) if admin_id else operator_name
    existing_deposit = fetch_deposit_for_edit(deposit_id)
    try:
        update_deposit_entry(
            deposit_id,
            amount=parse_positive_amount(amount),
            note=note.strip(),
            admin_id=responsible_id,
            admin_name=responsible_name,
        )
    except ValueError:
        flash(request, "danger", "تعذر تحديث التوريد. تأكد من صحة المبلغ والبيانات.")
        redirect_url = f"/withdrawals/deposits/{deposit_id}/edit" + build_query_string(page=page, op_type=op_type, search_text=search_text)
        return RedirectResponse(f"{redirect_url}#deposit-card", status_code=303)
    detail_parts = []
    if existing_deposit:
        old_amount = str(existing_deposit.get("amount") or "-")
        new_amount = str(parse_positive_amount(amount))
        if old_amount != new_amount:
            detail_parts.extend([("old_amount", old_amount), ("new_amount", new_amount)])
        old_note = str(existing_deposit.get("note") or "").strip() or "-"
        new_note = note.strip() or "-"
        if old_note != new_note:
            detail_parts.extend([("old_note", old_note), ("new_note", new_note)])
    log_activity(operator_id, operator_name, "deposit_updated", "deposit", str(deposit_id), ", ".join(f"{key}={value}" for key, value in detail_parts) if detail_parts else "deposit_saved")
    flash(request, "success", "تم تحديث عملية التوريد.")
    if modal_mode == "1":
        return RedirectResponse(
            "/withdrawals" + build_query_string(page=page, op_type=op_type, search_text=search_text) + "#withdrawals-list-card",
            status_code=303,
        )
    redirect_url = f"/withdrawals/deposits/{deposit_id}/edit" + build_query_string(page=page, op_type=op_type, search_text=search_text)
    return RedirectResponse(f"{redirect_url}#deposit-card", status_code=303)


@app.get("/withdrawals/{withdrawal_id}/edit", response_class=HTMLResponse)
def withdrawal_edit_page(request: Request, withdrawal_id: int, page: int = 1, op_type: str = "", search_text: str = "") -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    withdrawal = fetch_withdrawal_for_edit(withdrawal_id)
    if not withdrawal:
        flash(request, "danger", "السحب غير موجود.")
        return RedirectResponse("/withdrawals", status_code=303)
    return render_template(
        request,
        "withdrawals.html",
        "تعديل سحب",
        **withdrawals_page_context(page=page, op_type=op_type, search_text=search_text, edit_withdrawal=withdrawal, edit_deposit=None),
    )


@app.post("/withdrawals/{withdrawal_id}/edit")
def withdrawal_edit_submit(
    request: Request,
    withdrawal_id: int,
    page: int = 1,
    op_type: str = "",
    search_text: str = "",
    amount: str = Form(...),
    reason: str = Form(...),
    withdrawal_date: str = Form(""),
    modal_mode: str = Form(""),
) -> Response:
    if _withdrawal_edit_submit_impl is not None:
        return _withdrawal_edit_submit_impl(
            request=request,
            withdrawal_id=withdrawal_id,
            page=page,
            op_type=op_type,
            search_text=search_text,
            amount=amount,
            reason=reason,
            withdrawal_date=withdrawal_date,
            modal_mode=modal_mode,
        )
    raise RuntimeError("withdrawal_edit_submit implementation is not configured")

@app.post("/withdrawals/{withdrawal_id}/delete")
def withdrawal_delete_submit(request: Request, withdrawal_id: int, return_to: str = Form("")) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    operator_id, operator_name = web_operator(request)
    deleted_item_id = delete_withdrawal(withdrawal_id, operator_id, operator_name, "web")
    if not deleted_item_id:
        flash(request, "danger", "عملية السحب غير موجودة أو لم يتم حذفها.")
        if return_to.startswith("/withdrawals"):
            return RedirectResponse(return_to, status_code=303)
        return RedirectResponse("/withdrawals#withdrawals-list-card", status_code=303)
    log_activity(operator_id, operator_name, "withdraw_deleted", "withdrawal", str(withdrawal_id), f"deleted_from_web, deleted_item_id={deleted_item_id or '-'}")
    flash(request, "success", "تم حذف السحب.")
    if return_to.startswith("/withdrawals"):
        return RedirectResponse(return_to, status_code=303)
    return RedirectResponse("/withdrawals#withdrawals-list-card", status_code=303)


@app.post("/withdrawals/deposits/{deposit_id}/delete")
def deposit_delete_submit(request: Request, deposit_id: int, return_to: str = Form("")) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    operator_id, operator_name = web_operator(request)
    deleted_item_id = delete_deposit_entry(deposit_id, operator_id, operator_name, "web")
    if not deleted_item_id:
        flash(request, "danger", "عملية التوريد غير موجودة أو لم يتم حذفها.")
        if return_to.startswith("/withdrawals"):
            return RedirectResponse(return_to, status_code=303)
        return RedirectResponse("/withdrawals#withdrawals-list-card", status_code=303)
    log_activity(operator_id, operator_name, "deposit_deleted", "deposit", str(deposit_id), f"deleted_from_web, deleted_item_id={deleted_item_id or '-'}")
    flash(request, "success", "تم حذف التوريد.")
    if return_to.startswith("/withdrawals"):
        return RedirectResponse(return_to, status_code=303)
    return RedirectResponse("/withdrawals#withdrawals-list-card", status_code=303)


@app.get("/search", response_class=HTMLResponse)
def search_page(request: Request, q: str = "", mode: str = "global") -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    query = q.strip()
    can_view_members = has_permission(request, "members_view")
    can_view_teams = has_permission(request, "teams_view")
    results = {"members": [], "teams": []}
    invoice_result = None
    if query:
        if mode == "invoice":
            if can_view_members:
                invoice_result = fetch_invoice_result(query)
        else:
            raw_results = run_search(query)
            if can_view_members:
                results["members"] = raw_results.get("members", [])
            if can_view_teams:
                results["teams"] = raw_results.get("teams", [])
    return render_template(
        request,
        "search.html",
        "البحث",
        query=query,
        search_mode=mode if mode in {"global", "invoice"} else "global",
        results=results,
        invoice_result=invoice_result,
    )


@app.get("/search/live", response_class=JSONResponse)
def search_live(request: Request, q: str = "") -> JSONResponse:
    redirect = require_auth(request)
    if redirect:
        return JSONResponse({"ok": False, "items": [], "groups": {}}, status_code=401)
    if not can_access_search(request):
        return JSONResponse(
            {"ok": False, "message": ACTION_PERMISSION_DENIED_MESSAGE, "items": [], "groups": {}},
            status_code=403,
        )

    query = (q or "").strip()
    if len(query) < 2:
        return JSONResponse({"ok": True, "items": [], "groups": {"members": [], "teams": [], "invoice": []}})

    can_view_members = has_permission(request, "members_view")
    can_view_teams = has_permission(request, "teams_view")
    results = run_search(query)
    invoice_result = fetch_invoice_result(query) if can_view_members else None

    members = [
        {
            "kind": "member",
            "title": member["name"],
            "subtitle": f"#{member['id']} • {member['team_name']} • {member['service_label']}",
            "meta": member["invoice_number"] or "-",
            "href": f"/members?selected_member_id={member['id']}#selected-member-card",
        }
        for member in results["members"][:5]
    ] if can_view_members else []
    teams = [
        {
            "kind": "team",
            "title": team["name"],
            "subtitle": f"#{team['id']} • {team['service_label']}",
            "meta": f"{team['members_count']} أعضاء",
            "href": f"/teams/{team['id']}#selected-team-card",
        }
        for team in results["teams"][:5]
    ] if can_view_teams else []
    invoice_items = []
    if invoice_result:
        matched_invoice_number = invoice_result.get("matched_invoice_number") or invoice_result["invoice_number"]
        invoice_items.append(
            {
                "kind": "invoice",
                "title": matched_invoice_number,
                "subtitle": f"{invoice_result['name']} • {invoice_result['service_label']}",
                "meta": invoice_result["email"],
                "href": f"/members?selected_member_id={invoice_result['id']}&selected_invoice_number={matched_invoice_number}#customer-invoice-detail-card",
            }
        )

    return JSONResponse(
        {
            "ok": True,
            "items": invoice_items + members + teams,
            "groups": {
                "invoice": invoice_items,
                "members": members,
                "teams": teams,
            },
        }
    )


@app.get("/notifications", response_class=HTMLResponse)
def notifications_page(request: Request, kind: str = "", q: str = "") -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    return render_template(
        request,
        "notifications.html",
        "الإشعارات",
        **fetch_notifications_data(request, kind=kind, q=q),
    )


@app.get("/notifications/export.xlsx")
def notifications_export(request: Request, kind: str = "", q: str = "") -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    permission_redirect = require_permission(request, "data_export", action=True)
    if permission_redirect:
        return permission_redirect
    data = fetch_notifications_data(request, kind=kind, q=q)
    rows: List[Dict[str, Any]] = []
    for item in data["notifications"]:
        rows.append(
            {
                "id": item["id"],
                "kind": item["kind"],
                "kind_label": item["kind_label"],
                "title": item["title"],
                "summary": item["summary"],
                "details": item["details"],
                "status": item["status_label"],
                "is_read": "yes" if item["is_read"] else "no",
                "tone": item["tone"],
                "source_type": item["source_type"],
                "created_at": item["created_at_label"],
                "href": item["href"],
            }
        )
    return excel_download_response("notifications_export", rows)


@app.post("/notifications/mark-all-read")
def notifications_mark_all_read(request: Request, kind: str = Form(""), q: str = Form("")) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    data = fetch_notifications_data(request, kind=kind, q=q)
    read_ids = notification_read_ids(request)
    read_ids.update(item["id"] for item in data["notifications"])
    store_notification_state(request, read_ids=read_ids)
    flash(request, "success", "تم تحديد الإشعارات الظاهرة كمقروءة.")
    return RedirectResponse("/notifications" + build_query_string(kind=kind, q=q), status_code=303)


@app.post("/notifications/cleanup")
def notifications_cleanup(request: Request, kind: str = Form(""), q: str = Form("")) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    data = fetch_notifications_data(request, kind=kind, q=q)
    hidden_ids = notification_hidden_ids(request)
    for item in data["notifications"]:
        age_days = (now_local() - item["created_at"]).days
        if item["is_read"] or age_days >= 14:
            hidden_ids.add(item["id"])
    store_notification_state(request, hidden_ids=hidden_ids)
    flash(request, "success", "تم إخفاء الإشعارات القديمة أو المقروءة من هذه القائمة.")
    return RedirectResponse("/notifications" + build_query_string(kind=kind, q=q), status_code=303)


@app.get("/statistics", response_class=HTMLResponse)
def statistics_page(request: Request) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    return render_template(request, "statistics.html", "الإحصائيات", **fetch_statistics_data())


@app.get("/use-cases-guide", response_class=HTMLResponse)
def use_cases_guide_page(request: Request) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    sections = build_use_cases_guide(request)
    total_cases = sum(int(section.get("count") or 0) for section in sections)
    return render_template(
        request,
        "use_cases_guide.html",
        "دليل الاستخدام",
        use_case_sections=sections,
        use_cases_count=total_cases,
    )


@app.get("/use-cases-guide/download/{guide_format}")
def use_cases_guide_download(request: Request, guide_format: str) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    guide = USER_GUIDE_DOWNLOADS.get((guide_format or "").strip().lower())
    if not guide:
        return JSONResponse({"ok": False, "error": "not_found"}, status_code=404)
    guide_path = Path(guide["path"]).resolve()
    allowed_dir = (Path(__file__).resolve().parent / "user_guides").resolve()
    if allowed_dir not in guide_path.parents or not guide_path.is_file():
        return JSONResponse({"ok": False, "error": "not_found"}, status_code=404)
    return FileResponse(
        guide_path,
        media_type=str(guide["media_type"]),
        filename=str(guide["filename"]),
    )


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, tab: str = "general") -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    force_password_change = current_user_password_reset_required(request)
    requested_tab = (tab or "").strip().lower()
    if requested_tab == "payments":
        requested_tab = "services"
    active_tab = requested_tab if requested_tab in {"general", "notifications", "telegram", "templates", "services", "system"} else "general"
    if force_password_change:
        active_tab = "general"
    open_section = str(request.query_params.get("open_section", "") or "").strip().lower()
    if open_section not in {"services", "payments", "contacts"}:
        open_section = ""
    return render_template(
        request,
        "settings.html",
        "Settings",
        active_tab=active_tab,
        open_section=open_section,
        force_password_change=force_password_change,
        account_password_return_to="/settings?tab=general#account-security-card",
        **fetch_settings_data(request),
    )


@app.post("/settings/update")
def settings_update(
    request: Request,
    tab: str = Form("general"),
    store_name: str = Form(""),
    currency: str = Form(""),
    currency_target: str = Form(""),
    currency_quote_rate: str = Form(""),
    currency_rate_mode: str = Form(""),
    store_email: str = Form(""),
    contact_phone: str = Form(""),
    contact_whatsapp: str = Form(""),
    exchange_rate_yer_to_sar: str = Form(""),
    exchange_rate_sar_to_yer: str = Form(""),
    exchange_rate_yer_to_usd: str = Form(""),
    exchange_rate_usd_to_yer: str = Form(""),
    timezone_name: str = Form(""),
    locale_code: str = Form(""),
    default_price: str = Form(""),
    team_max_seats: str = Form(""),
    alert_lead_days: str = Form(""),
    email_enabled: Optional[str] = Form(None),
    notification_email: str = Form(""),
    sender_email: str = Form(""),
    sender_name: str = Form(""),
    smtp_host: str = Form(""),
    smtp_port: str = Form(""),
    smtp_username: str = Form(""),
    smtp_password: str = Form(""),
    smtp_use_tls: Optional[str] = Form(None),
    telegram_bot_token: str = Form(""),
    telegram_authorized_ids: str = Form(""),
    telegram_authorized_id_add: str = Form(""),
    invoice_template: str = Form(""),
    reminder_template: str = Form(""),
    invoice_footer: str = Form(""),
    inline_context: str = Form("", alias="_inline_context"),
    store_logo: Optional[UploadFile] = File(None),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    set_inline_flash_context(request, inline_context)
    permission_redirect = require_permission(request, settings_permission_for_tab(tab), action=True)
    if permission_redirect:
        return permission_redirect
    operator_id, operator_name = web_operator(request)
    if tab == "general":
        current_currency = get_currency()
        requested_currency = (currency_target.strip() or currency.strip() or current_currency).upper()
        new_logo_path = ""
        if store_logo and str(getattr(store_logo, "filename", "") or "").strip():
            try:
                new_logo_path = save_store_logo_upload(request, store_logo)
            except ValueError as exc:
                flash(request, "error", str(exc))
                return RedirectResponse(f"/settings?tab={tab}", status_code=303)
            except OSError:
                flash(request, "error", "تعذر حفظ الشعار على الخادم. تحقق من صلاحيات مجلد الرفع ثم حاول مرة أخرى.")
                return RedirectResponse(f"/settings?tab={tab}", status_code=303)
        if requested_currency not in CURRENCY_LABELS:
            requested_currency = current_currency
        submitted_default_price = default_price.strip() or (get_setting("default_price", str(get_default_price())) or str(get_default_price()))
        default_price_value = to_float(submitted_default_price, float(get_default_price()))
        if requested_currency != current_currency:
            try:
                quoted_rate = parse_positive_decimal(currency_quote_rate, "سعر الصرف")
            except ValueError as exc:
                flash(request, "error", str(exc))
                return RedirectResponse(f"/settings?tab={tab}", status_code=303)
            rate_mode = (currency_rate_mode or get_currency_rate_mode(current_currency, requested_currency)).strip().lower()
            if rate_mode == "current_per_target":
                conversion_factor = Decimal("1") / quoted_rate
                current_to_target_rate = conversion_factor
                target_to_current_rate = quoted_rate
            else:
                conversion_factor = quoted_rate
                current_to_target_rate = quoted_rate
                target_to_current_rate = Decimal("1") / quoted_rate
            conn = get_conn()
            try:
                apply_currency_conversion(conn, conversion_factor)
                conn.commit()
            except Exception:
                try:
                    conn.rollback()
                except Exception:
                    pass
                raise
            finally:
                conn.close()
            converted_default_price = Decimal(str(default_price_value)) * conversion_factor
            set_exchange_rate_pair(current_currency, requested_currency, current_to_target_rate)
            set_exchange_rate_pair(requested_currency, current_currency, target_to_current_rate)
            set_setting("currency", requested_currency)
            set_setting("default_price", normalize_money_text(converted_default_price))
            log_activity(
                operator_id,
                operator_name,
                "currency_updated",
                "settings",
                "general",
                f"from={current_currency}, to={requested_currency}, rate_mode={rate_mode}, quoted_rate={quoted_rate}",
            )
            success_message = f"تم تحويل العملة إلى {get_currency_label(requested_currency)} وتحديث الأسعار."
        else:
            set_setting("currency", current_currency)
            set_setting("default_price", normalize_money_text(Decimal(str(default_price_value))))
            success_message = "تم حفظ إعدادات الهوية."
        set_setting("store_name", store_name.strip() or get_store_name())
        set_setting("store_email", store_email.strip())
        set_setting("contact_phone", contact_phone.strip())
        set_setting("contact_whatsapp", contact_whatsapp.strip())
        if new_logo_path:
            set_setting("store_logo_path", normalize_store_logo_path(new_logo_path) or new_logo_path)
        set_setting("timezone_name", timezone_name.strip() or get_store_timezone())
        set_setting("locale_code", locale_code.strip() or get_store_locale())
        set_setting("team_max_seats", str(to_int(team_max_seats or get_setting("team_max_seats", "0"), 0)))
        set_setting("alert_lead_days", str(to_int(alert_lead_days or get_setting("alert_lead_days", "3"), 3)))
        log_activity(
            operator_id,
            operator_name,
            "general_settings_updated",
            "settings",
            "general",
            f"store_name={store_name.strip() or get_store_name()}, contact_phone={contact_phone.strip() or '-'}, contact_whatsapp={contact_whatsapp.strip() or '-'}, timezone={timezone_name.strip() or get_store_timezone()}, default_price={normalize_money_text(Decimal(str(default_price_value)))}, logo_updated={bool(new_logo_path)}",
        )
    elif tab == "notifications":
        existing_notification_email = get_notification_email().strip()
        existing_sender_email = get_sender_email().strip()
        existing_sender_name = get_sender_name().strip()
        existing_smtp_host = get_store_smtp_host().strip()
        existing_smtp_port = get_store_smtp_port().strip()
        existing_smtp_username = get_store_smtp_username().strip()
        existing_smtp_password = get_store_smtp_password().strip()

        normalized_notification_email = clean_mail_address(notification_email.strip() or existing_notification_email)
        normalized_sender_email = clean_mail_address(sender_email.strip() or existing_sender_email)
        normalized_sender_name = clean_mail_header_value(sender_name.strip() or existing_sender_name or get_store_name())
        normalized_smtp_host = clean_mail_header_value(smtp_host.strip() or existing_smtp_host)
        normalized_smtp_port = clean_mail_header_value(smtp_port.strip() or existing_smtp_port)
        normalized_smtp_username = clean_mail_address(smtp_username.strip() or existing_smtp_username)
        normalized_smtp_password = smtp_password.strip() or existing_smtp_password

        if not normalized_sender_email and "@" in normalized_smtp_username:
            normalized_sender_email = normalized_smtp_username

        # Common recovery path: Gmail configs often use the sender address as SMTP username.
        if normalized_smtp_host.lower().endswith("gmail.com") and "@" not in normalized_smtp_username and normalized_sender_email:
            normalized_smtp_username = normalized_sender_email

        set_setting("email_enabled", "1" if email_enabled else "0")
        if email_enabled:
            set_setting("notification_email", normalized_notification_email)
            set_setting("sender_email", normalized_sender_email)
            set_setting("sender_name", normalized_sender_name)
            set_setting("smtp_host", normalized_smtp_host)
            set_setting("smtp_port", normalized_smtp_port)
            set_setting("smtp_username", normalized_smtp_username)
            if normalized_smtp_password:
                set_setting("smtp_password", normalized_smtp_password)
        set_setting("smtp_use_tls", "1" if smtp_use_tls else "0")
        set_setting("invoice_footer", invoice_footer.strip())
        success_message = "Notification settings updated."
        log_activity(
            operator_id,
            operator_name,
            "notification_settings_updated",
            "settings",
            "notifications",
            f"email_enabled={bool(email_enabled)}, notification_email={normalized_notification_email or '-'}, sender_email={normalized_sender_email or '-'}, sender_name={normalized_sender_name or '-'}, smtp_host={normalized_smtp_host or '-'}, smtp_port={normalized_smtp_port or '-'}, smtp_username={normalized_smtp_username or '-'}, smtp_password_changed={bool(smtp_password.strip())}",
        )
    elif tab == "telegram":
        current_store_key = getattr(request.state, "current_store_key", DEFAULT_STORE_KEY)
        raw_token = telegram_bot_token.strip()
        current_ids = parse_telegram_authorized_ids(get_setting("telegram_authorized_ids", "") or "")
        added_ids = parse_telegram_authorized_ids(telegram_authorized_id_add or telegram_authorized_ids)
        merged_ids: List[int] = []
        seen_ids = set()
        for value in [*current_ids, *added_ids]:
            if value in seen_ids:
                continue
            seen_ids.add(value)
            merged_ids.append(value)
        authorized_ids = sync_telegram_authorized_ids(",".join(str(value) for value in merged_ids))
        if raw_token:
            try:
                result = connect_store_telegram_bot(current_store_key, raw_token)
            except Exception as exc:
                flash(request, "error", f"Bot connection failed: {exc}")
                return RedirectResponse(f"/settings?tab={tab}", status_code=303)
            log_activity(
                operator_id,
                operator_name,
                "telegram_bot_connected",
                "settings",
                "telegram",
                f"store_key={current_store_key}, bot_username={result['bot_username'] or '-'}, process_key={result['process_key']}, authorized_ids={len(authorized_ids)}",
            )
            success_message = f"Bot @{result['bot_username'] or 'bot'} connected and service {result['process_key']} started. Allowed IDs: {len(authorized_ids)}"
        else:
            log_activity(
                operator_id,
                operator_name,
                "telegram_settings_updated",
                "settings",
                "telegram",
                f"store_key={current_store_key}, authorized_ids={len(authorized_ids)}",
            )
            success_message = f"Telegram access IDs updated. Allowed IDs: {len(authorized_ids)}"
    elif tab == "templates":
        set_setting("invoice_template", invoice_template)
        set_setting("reminder_template", reminder_template)
        success_message = "Templates updated."
        log_activity(
            operator_id,
            operator_name,
            "templates_updated",
            "settings",
            "templates",
            f"invoice_template_length={len(invoice_template or '')}, reminder_template_length={len(reminder_template or '')}, footer_length={len(invoice_footer or get_setting('invoice_footer', '') or '')}",
        )
    else:
        success_message = "Settings saved successfully."
    log_activity(operator_id, operator_name, "settings_updated", "settings", tab, success_message)
    flash(request, "success", success_message)
    return RedirectResponse(f"/settings?tab={tab}", status_code=303)


@app.post("/settings/telegram-id/remove")
def settings_remove_telegram_id(
    request: Request,
    target_id: str = Form(...),
    inline_context: str = Form("#telegram-ids-list-alert-slot", alias="_inline_context"),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    set_inline_flash_context(request, inline_context)
    current_ids = parse_telegram_authorized_ids(get_setting("telegram_authorized_ids", "") or "")
    try:
        target_value = int((target_id or "").strip())
    except Exception:
        flash(request, "error", "Telegram ID غير صالح.")
        return RedirectResponse("/settings?tab=telegram", status_code=303)
    remaining = [value for value in current_ids if value != target_value]
    sync_telegram_authorized_ids(",".join(str(value) for value in remaining))
    operator_id, operator_name = web_operator(request)
    log_activity(operator_id, operator_name, "settings_updated", "settings", "telegram", f"Removed Telegram ID {target_value}")
    flash(request, "success", f"تم حذف Telegram ID {target_value}.")
    return RedirectResponse("/settings?tab=telegram", status_code=303)


def _settings_collection_redirect(tab: str, open_section: str) -> RedirectResponse:
    normalized_tab = (tab or "services").strip().lower() or "services"
    normalized_section = (open_section or "").strip().lower()
    if normalized_section not in {"services", "payments", "contacts"}:
        normalized_section = ""
    suffix = f"&open_section={normalized_section}" if normalized_section else ""
    return RedirectResponse(f"/settings?tab={normalized_tab}{suffix}", status_code=303)


@app.post("/settings/services/add")
def settings_add_service(
    request: Request,
    tab: str = Form("services"),
    open_section: str = Form("services"),
    label: str = Form(...),
    is_team_service: Optional[str] = Form(None),
    inline_context: str = Form("#service-add-form", alias="_inline_context"),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    set_inline_flash_context(request, inline_context)
    try:
        created_service_key = add_service_option(label.strip(), bool(is_team_service))
        if not bool(is_team_service):
            get_or_create_other_team(created_service_key)
    except ValueError as exc:
        flash(request, "danger", str(exc))
        return _settings_collection_redirect(tab, open_section)
    operator_id, operator_name = web_operator(request)
    log_activity(operator_id, operator_name, "settings_updated", "service", label.strip(), "service_added_from_web")
    flash(request, "success", "تمت إضافة الخدمة.")
    return _settings_collection_redirect(tab, open_section)


@app.post("/settings/services/update")
def settings_update_service(
    request: Request,
    service_key: str = Form(...),
    label: str = Form(...),
    tab: str = Form("services"),
    open_section: str = Form("services"),
    inline_context: str = Form("", alias="_inline_context"),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    set_inline_flash_context(request, inline_context)
    try:
        update_service_option_label(service_key, label.strip())
    except ValueError as exc:
        flash(request, "danger", str(exc))
        return _settings_collection_redirect(tab, open_section)
    operator_id, operator_name = web_operator(request)
    log_activity(operator_id, operator_name, "settings_updated", "service", service_key, "service_renamed_from_web")
    flash(request, "success", "تم تحديث اسم الخدمة.")
    return _settings_collection_redirect(tab, open_section)


@app.post("/settings/services/toggle")
def settings_toggle_service(
    request: Request,
    service_key: str = Form(...),
    tab: str = Form("services"),
    open_section: str = Form("services"),
    make_active: str = Form("0"),
    inline_context: str = Form("", alias="_inline_context"),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    set_inline_flash_context(request, inline_context)
    should_activate = str(make_active).strip() == "1"
    try:
        set_service_option_active(service_key, should_activate)
    except ValueError as exc:
        flash(request, "danger", str(exc))
        return _settings_collection_redirect(tab, open_section)
    operator_id, operator_name = web_operator(request)
    if should_activate:
        log_activity(operator_id, operator_name, "settings_updated", "service", service_key, "service_enabled_from_web")
        flash(request, "success", "تم تفعيل الخدمة.")
    else:
        log_activity(operator_id, operator_name, "settings_updated", "service", service_key, "service_disabled_from_web")
        flash(request, "success", "تم تعطيل الخدمة.")
    return _settings_collection_redirect(tab, open_section)


@app.post("/settings/services/delete")
def settings_delete_service(
    request: Request,
    service_key: str = Form(...),
    tab: str = Form("services"),
    open_section: str = Form("services"),
    inline_context: str = Form("#services-list-alert-slot", alias="_inline_context"),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    set_inline_flash_context(request, inline_context)
    try:
        remove_service_option(service_key)
    except ValueError as exc:
        flash(request, "danger", str(exc))
        return _settings_collection_redirect(tab, open_section)
    operator_id, operator_name = web_operator(request)
    log_activity(operator_id, operator_name, "settings_updated", "service", service_key, "service_deleted_from_web")
    flash(request, "success", "تم حذف الخدمة.")
    return _settings_collection_redirect(tab, open_section)


@app.post("/settings/payment-methods/add")
def settings_add_payment_method(
    request: Request,
    name: str = Form(...),
    tab: str = Form("services"),
    open_section: str = Form("payments"),
    inline_context: str = Form("#payment-add-form", alias="_inline_context"),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    set_inline_flash_context(request, inline_context)
    try:
        add_payment_method_option(name.strip())
    except ValueError as exc:
        flash(request, "danger", str(exc))
        return _settings_collection_redirect(tab, open_section)
    operator_id, operator_name = web_operator(request)
    log_activity(operator_id, operator_name, "settings_updated", "payment_method", name.strip(), "payment_method_added_from_web")
    flash(request, "success", "تمت إضافة طريقة الدفع.")
    return _settings_collection_redirect(tab, open_section)


@app.post("/settings/payment-methods/update")
def settings_update_payment_method(
    request: Request,
    current_name: str = Form(...),
    name: str = Form(...),
    tab: str = Form("services"),
    open_section: str = Form("payments"),
    inline_context: str = Form("", alias="_inline_context"),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    set_inline_flash_context(request, inline_context)
    try:
        rename_payment_method_option(current_name, name.strip())
    except ValueError as exc:
        flash(request, "danger", str(exc))
        return _settings_collection_redirect(tab, open_section)
    operator_id, operator_name = web_operator(request)
    log_activity(operator_id, operator_name, "settings_updated", "payment_method", current_name, "payment_method_renamed_from_web")
    flash(request, "success", "تم تحديث اسم طريقة الدفع.")
    return _settings_collection_redirect(tab, open_section)


@app.post("/settings/payment-methods/toggle")
def settings_toggle_payment_method(
    request: Request,
    method_name: str = Form(...),
    tab: str = Form("services"),
    open_section: str = Form("payments"),
    make_active: str = Form("0"),
    inline_context: str = Form("", alias="_inline_context"),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    set_inline_flash_context(request, inline_context)
    should_activate = str(make_active).strip() == "1"
    try:
        set_payment_method_option_active(method_name, should_activate)
    except ValueError as exc:
        flash(request, "danger", str(exc))
        return _settings_collection_redirect(tab, open_section)
    operator_id, operator_name = web_operator(request)
    if should_activate:
        log_activity(operator_id, operator_name, "settings_updated", "payment_method", method_name, "payment_method_enabled_from_web")
        flash(request, "success", "تم تفعيل طريقة الدفع.")
    else:
        log_activity(operator_id, operator_name, "settings_updated", "payment_method", method_name, "payment_method_disabled_from_web")
        flash(request, "success", "تم تعطيل طريقة الدفع.")
    return _settings_collection_redirect(tab, open_section)


@app.post("/settings/payment-methods/delete")
def settings_delete_payment_method(
    request: Request,
    method_name: str = Form(...),
    tab: str = Form("services"),
    open_section: str = Form("payments"),
    inline_context: str = Form("#payments-list-alert-slot", alias="_inline_context"),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    set_inline_flash_context(request, inline_context)
    try:
        remove_payment_method_option(method_name)
    except ValueError as exc:
        flash(request, "danger", str(exc))
        return _settings_collection_redirect(tab, open_section)
    operator_id, operator_name = web_operator(request)
    log_activity(operator_id, operator_name, "settings_updated", "payment_method", method_name, "payment_method_deleted_from_web")
    flash(request, "success", "تم حذف طريقة الدفع.")
    return _settings_collection_redirect(tab, open_section)


@app.post("/settings/contact-methods/add")
def settings_add_contact_method(
    request: Request,
    label: str = Form(...),
    tab: str = Form("services"),
    open_section: str = Form("contacts"),
    inline_context: str = Form("#contact-add-form", alias="_inline_context"),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    set_inline_flash_context(request, inline_context)
    try:
        key = add_contact_method_option(label.strip())
    except ValueError as exc:
        flash(request, "danger", str(exc))
        return _settings_collection_redirect(tab, open_section)
    operator_id, operator_name = web_operator(request)
    log_activity(operator_id, operator_name, "settings_updated", "contact_method", key, "contact_method_added_from_web")
    flash(request, "success", "تمت إضافة طريقة التواصل.")
    return _settings_collection_redirect(tab, open_section)


@app.post("/settings/contact-methods/update")
def settings_update_contact_method(
    request: Request,
    contact_key: str = Form(...),
    label: str = Form(...),
    tab: str = Form("services"),
    open_section: str = Form("contacts"),
    inline_context: str = Form("", alias="_inline_context"),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    set_inline_flash_context(request, inline_context)
    try:
        update_contact_method_option_label(contact_key, label.strip())
    except ValueError as exc:
        flash(request, "danger", str(exc))
        return _settings_collection_redirect(tab, open_section)
    operator_id, operator_name = web_operator(request)
    log_activity(operator_id, operator_name, "settings_updated", "contact_method", contact_key, "contact_method_renamed_from_web")
    flash(request, "success", "تم تحديث اسم طريقة التواصل.")
    return _settings_collection_redirect(tab, open_section)


@app.post("/settings/contact-methods/toggle")
def settings_toggle_contact_method(
    request: Request,
    contact_key: str = Form(...),
    tab: str = Form("services"),
    open_section: str = Form("contacts"),
    make_active: str = Form("0"),
    inline_context: str = Form("", alias="_inline_context"),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    set_inline_flash_context(request, inline_context)
    should_activate = str(make_active).strip() == "1"
    try:
        set_contact_method_option_active(contact_key, should_activate)
    except ValueError as exc:
        flash(request, "danger", str(exc))
        return _settings_collection_redirect(tab, open_section)
    operator_id, operator_name = web_operator(request)
    if should_activate:
        log_activity(operator_id, operator_name, "settings_updated", "contact_method", contact_key, "contact_method_enabled_from_web")
        flash(request, "success", "تم تفعيل طريقة التواصل.")
    else:
        log_activity(operator_id, operator_name, "settings_updated", "contact_method", contact_key, "contact_method_disabled_from_web")
        flash(request, "success", "تم تعطيل طريقة التواصل.")
    return _settings_collection_redirect(tab, open_section)


@app.post("/settings/contact-methods/delete")
def settings_delete_contact_method(
    request: Request,
    contact_key: str = Form(...),
    tab: str = Form("services"),
    open_section: str = Form("contacts"),
    inline_context: str = Form("#contacts-list-alert-slot", alias="_inline_context"),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    set_inline_flash_context(request, inline_context)
    try:
        remove_contact_method_option(contact_key)
    except ValueError as exc:
        flash(request, "danger", str(exc))
        return _settings_collection_redirect(tab, open_section)
    operator_id, operator_name = web_operator(request)
    log_activity(operator_id, operator_name, "settings_updated", "contact_method", contact_key, "contact_method_deleted_from_web")
    flash(request, "success", "تم حذف طريقة التواصل.")
    return _settings_collection_redirect(tab, open_section)


@app.get("/users", response_class=HTMLResponse)
def users_page(request: Request, selected_user_id: int = 0, sort_by: str = "name_asc") -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    return render_template(request, "users.html", "المستخدمون", **fetch_users_data(selected_user_id or None, sort_by=sort_by))


@app.post("/users/add")
def user_add_submit(
    request: Request,
    user_id: int = Form(...),
    name: str = Form(...),
    role: str = Form("user"),
) -> Response:
    if _user_add_submit_impl is not None:
        return _user_add_submit_impl(
            request=request,
            user_id=user_id,
            name=name,
            role=role,
        )
    raise RuntimeError("user_add_submit implementation is not configured")

@app.post("/users/{user_id}/role")
def user_role_submit(request: Request, user_id: int, role: str = Form(...)) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    users_data = fetch_users_data(user_id)
    selected_user = users_data.get("selected_user") or {}
    previous_role = str(selected_user.get("role") or "").strip() or "-"
    new_role = role.strip() or "-"
    set_user_role(user_id, role.strip())
    operator_id, operator_name = web_operator(request)
    details = f"old_role={previous_role}, new_role={new_role}" if previous_role != new_role else "role_saved"
    log_activity(operator_id, operator_name, "user_role_updated", "user", str(user_id), details)
    flash(request, "success", "تم تحديث رتبة المستخدم.")
    return RedirectResponse(f"/users?selected_user_id={user_id}", status_code=303)


@app.post("/users/{user_id}/toggle")
def user_toggle_submit(request: Request, user_id: int, is_active: int = Form(...)) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    users_data = fetch_users_data(user_id)
    selected_user = users_data.get("selected_user") or {}
    previous_active = "1" if bool(selected_user.get("is_active")) else "0"
    new_active = "1" if bool(is_active) else "0"
    set_user_active(user_id, bool(is_active))
    operator_id, operator_name = web_operator(request)
    details = f"old_is_active={previous_active}, new_is_active={new_active}" if previous_active != new_active else "status_saved"
    log_activity(operator_id, operator_name, "user_status_updated", "user", str(user_id), details)
    flash(request, "success", "تم تحديث حالة المستخدم.")
    return RedirectResponse(f"/users?selected_user_id={user_id}", status_code=303)


@app.post("/users/{user_id}/permissions")
def user_permissions_submit(request: Request, user_id: int, permissions: Optional[List[str]] = Form(None)) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    users_data = fetch_users_data(user_id)
    previous_permissions = ",".join(sorted(users_data.get("selected_permissions") or [])) or "-"
    new_permissions = ",".join(sorted(permissions or [])) or "-"
    replace_user_permissions(user_id, permissions or [])
    operator_id, operator_name = web_operator(request)
    details = f"old_permissions={previous_permissions}, new_permissions={new_permissions}" if previous_permissions != new_permissions else "permissions_saved"
    log_activity(operator_id, operator_name, "user_permission_updated", "user", str(user_id), details)
    flash(request, "success", "تم تحديث صلاحيات المستخدم.")
    return RedirectResponse(f"/users?selected_user_id={user_id}", status_code=303)


@app.get("/activity", response_class=HTMLResponse)
def activity_page(
    request: Request,
    page: int = 1,
    action_filter: str = "",
    user_filter: str = "",
    source_filter: str = "",
    sort_by: str = "newest",
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    return render_template(
        request,
        "activity.html",
        "سجل النشاط",
        **fetch_activity_data(
            page=page,
            action_filter=action_filter,
            user_filter=user_filter,
            source_filter=source_filter,
            sort_by=sort_by,
        ),
    )


@app.get("/activity/export.xlsx")
def activity_export(
    request: Request,
    action_filter: str = "",
    user_filter: str = "",
    source_filter: str = "",
    sort_by: str = "newest",
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    permission_redirect = require_permission(request, "data_export", action=True)
    if permission_redirect:
        return permission_redirect
    data = fetch_activity_data(
        page=1,
        action_filter=action_filter,
        user_filter=user_filter,
        source_filter=source_filter,
        sort_by=sort_by,
        limit=10000,
    )
    rows: List[Dict[str, Any]] = []
    for item in data["logs"]:
        rows.append(
            {
                "id": item["id"],
                "user_id": item["user_id"],
                "user_name": item["user_name"],
                "action_key": item["action_key"],
                "source_context": item.get("source_context_label") or item.get("source_context") or "",
                "entity_type": item["entity_type"],
                "entity_id": item["entity_id"],
                "details": item["details"],
                "created_at": item["created_at"],
            }
        )
    return excel_download_response("activity_export", rows)


@app.get("/trash", response_class=HTMLResponse)
def trash_page(
    request: Request,
    page: int = 1,
    entity_type: str = "",
    deleted_via: str = "",
    deleted_by: str = "",
    search_text: str = "",
    sort_by: str = "newest",
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    if entity_type not in {"", "member", "team", "withdrawal", "deposit", "user", "invoice_resend"}:
        entity_type = ""
    deleted_via = (deleted_via or "").strip()
    deleted_by = (deleted_by or "").strip()
    search_text = (search_text or "").strip()
    return render_template(
        request,
        "trash.html",
        "سلة المحذوفات",
        **fetch_trash_data(
            page=page,
            entity_type=entity_type,
            deleted_via=deleted_via,
            deleted_by=deleted_by,
            search_text=search_text,
            sort_by=sort_by,
        ),
    )


@app.post("/trash/{deleted_item_id}/restore")
def trash_restore_submit(
    request: Request,
    deleted_item_id: int,
    entity_type: str = Form(""),
    deleted_via: str = Form(""),
    deleted_by: str = Form(""),
    search_text: str = Form(""),
    sort_by: str = Form("newest"),
    page: int = Form(1),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    operator_id, operator_name = web_operator(request)
    ok, message, restored_entity_type, restored_entity_id = restore_deleted_item(
        deleted_item_id,
        restored_by_id=operator_id,
        restored_by_name=operator_name,
    )
    if ok:
        action_key = {
            "member": "member_restored",
            "team": "team_restored",
            "withdrawal": "withdraw_restored",
            "deposit": "deposit_restored",
            "supplier": "supplier_restored",
            "user": "user_restored",
        }.get(restored_entity_type, "settings_updated")
        log_activity(
            operator_id,
            operator_name,
            action_key,
            restored_entity_type,
            str(restored_entity_id or ""),
            f"deleted_item_id={deleted_item_id}",
        )
        flash(request, "success", message)
    else:
        flash(request, "danger", message)
    return RedirectResponse(
        build_url(
            "/trash",
            page=page,
            entity_type=entity_type,
            deleted_via=deleted_via,
            deleted_by=deleted_by,
            search_text=search_text,
            sort_by=sort_by,
        ),
        status_code=303,
    )


@app.post("/trash/{deleted_item_id}/delete")
def trash_delete_submit(
    request: Request,
    deleted_item_id: int,
    entity_type: str = Form(""),
    deleted_via: str = Form(""),
    deleted_by: str = Form(""),
    search_text: str = Form(""),
    sort_by: str = Form("newest"),
    page: int = Form(1),
) -> Response:
    redirect = require_auth(request)
    if redirect:
        return redirect
    operator_id, operator_name = web_operator(request)
    ok, message, deleted_entity_type, deleted_entity_id = permanently_delete_deleted_item(deleted_item_id)
    if ok:
        log_activity(
            operator_id,
            operator_name,
            "trash_item_deleted",
            deleted_entity_type or "deleted_item",
            str(deleted_entity_id or ""),
            f"deleted_item_id={deleted_item_id}",
        )
        flash(request, "success", message)
    else:
        flash(request, "danger", message)
    return RedirectResponse(
        build_url(
            "/trash",
            page=page,
            entity_type=entity_type,
            deleted_via=deleted_via,
            deleted_by=deleted_by,
            search_text=search_text,
            sort_by=sort_by,
        ),
        status_code=303,
    )


install_web_runtime(app, sys.modules[__name__])


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("WEB_HOST", "0.0.0.0").strip() or "0.0.0.0"
    port = int(os.environ.get("WEB_PORT", "8000"))
    uvicorn.run("web_panel:app", host=host, port=port, reload=False)
