import logging
import os
from datetime import timedelta, timezone
from pathlib import Path
from typing import Dict, List, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    import pandas as pd
    HAS_PANDAS = True
except ImportError:
    pd = None
    HAS_PANDAS = False

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv_file(path: Path) -> dict:
    values = {}
    if not path.exists():
        return values
    try:
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key:
                values[key] = value
    except Exception:
        return {}
    return values


_DOTENV = _load_dotenv_file(BASE_DIR / ".env")

BOT_TOKEN = os.environ.get("BOT_TOKEN", _DOTENV.get("BOT_TOKEN", "")).strip()
BOT_STORE_KEY = os.environ.get("BOT_STORE_KEY", _DOTENV.get("BOT_STORE_KEY", "")).strip()
BOT_PROCESS_KEY = os.environ.get("BOT_PROCESS_KEY", _DOTENV.get("BOT_PROCESS_KEY", "ai-zone-bot.service")).strip()
DB_PATH = os.environ.get("DB_PATH", _DOTENV.get("DB_PATH", str(BASE_DIR / "aizoneTest.db"))).strip()
PLATFORM_DSN = os.environ.get("PLATFORM_DSN", _DOTENV.get("PLATFORM_DSN", "")).strip()
STORE_POSTGRES_DSN = os.environ.get("STORE_POSTGRES_DSN", _DOTENV.get("STORE_POSTGRES_DSN", "")).strip()
DEFAULT_STORE_KEY = os.environ.get("DEFAULT_STORE_KEY", _DOTENV.get("DEFAULT_STORE_KEY", "store_001")).strip()
PLATFORM_ADMIN_HOST = os.environ.get("PLATFORM_ADMIN_HOST", _DOTENV.get("PLATFORM_ADMIN_HOST", "admin.local")).strip()
STORE_SECRET_BASE = os.environ.get("STORE_SECRET_BASE", _DOTENV.get("STORE_SECRET_BASE", "/root")).strip()
EXPORT_DIR = os.environ.get("EXPORT_DIR", _DOTENV.get("EXPORT_DIR", str(BASE_DIR / "exports"))).strip()
os.makedirs(EXPORT_DIR, exist_ok=True)
SMTP_HOST = os.environ.get("SMTP_HOST", _DOTENV.get("SMTP_HOST", "")).strip()
SMTP_PORT = int(os.environ.get("SMTP_PORT", _DOTENV.get("SMTP_PORT", "587")))
SMTP_USERNAME = os.environ.get("SMTP_USERNAME", _DOTENV.get("SMTP_USERNAME", "")).strip()
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", _DOTENV.get("SMTP_PASSWORD", ""))
SMTP_FROM_EMAIL = os.environ.get("SMTP_FROM_EMAIL", _DOTENV.get("SMTP_FROM_EMAIL", SMTP_USERNAME)).strip()
SMTP_FROM_NAME = os.environ.get("SMTP_FROM_NAME", _DOTENV.get("SMTP_FROM_NAME", "AI ZONE")).strip()
SMTP_USE_TLS = os.environ.get("SMTP_USE_TLS", _DOTENV.get("SMTP_USE_TLS", "1")).strip() not in {"0", "false", "False"}
WEB_BOOTSTRAP_USERNAME = os.environ.get("WEB_BOOTSTRAP_USERNAME", _DOTENV.get("WEB_BOOTSTRAP_USERNAME", _DOTENV.get("WEB_USERNAME", ""))).strip()
WEB_BOOTSTRAP_PASSWORD = os.environ.get("WEB_BOOTSTRAP_PASSWORD", _DOTENV.get("WEB_BOOTSTRAP_PASSWORD", _DOTENV.get("WEB_PASSWORD", "")))
WEB_BOOTSTRAP_USER_ID = int(os.environ.get("WEB_BOOTSTRAP_USER_ID", _DOTENV.get("WEB_BOOTSTRAP_USER_ID", "0")) or 0)
WEB_SECRET_KEY = os.environ.get("WEB_SECRET_KEY", _DOTENV.get("WEB_SECRET_KEY", "")).strip()
WEB_SESSION_SECURE = os.environ.get("WEB_SESSION_SECURE", _DOTENV.get("WEB_SESSION_SECURE", "0")).strip() in {"1", "true", "True"}
WEB_LOGIN_MAX_ATTEMPTS = int(os.environ.get("WEB_LOGIN_MAX_ATTEMPTS", _DOTENV.get("WEB_LOGIN_MAX_ATTEMPTS", "5")) or 5)
WEB_LOGIN_LOCK_MINUTES = int(os.environ.get("WEB_LOGIN_LOCK_MINUTES", _DOTENV.get("WEB_LOGIN_LOCK_MINUTES", "15")) or 15)

try:
    LOCAL_TZ = ZoneInfo("Asia/Aden")
except ZoneInfoNotFoundError:
    LOCAL_TZ = timezone(timedelta(hours=3))
STORE_NAME = "ai.zone"
DEFAULT_CURRENCY = "YER"
DEFAULT_EMAIL_ENABLED = True
DEFAULT_INVOICE_TEMPLATE = (
    "مرحبًا {customer_name}،\n\n"
    "تم إصدار فاتورة اشتراكك بنجاح من {store_name}.\n"
    "رقم الفاتورة: {invoice_number}\n"
    "تاريخ الإصدار: {invoice_date}\n"
    "الخدمة: {service_label}\n"
    "مدة الاشتراك: {duration_label}\n"
    "تاريخ الانتهاء: {end_date}\n"
    "الإجمالي المستحق: {total_price}\n"
    "حالة السداد: {payment_status_label}\n"
    "هاتف التواصل: {contact_phone}\n"
    "واتساب التواصل: {contact_whatsapp}\n\n"
    "نشكرك على ثقتك بنا، ويسعدنا خدمتك دائمًا.\n"
    "{store_name}"
)
DEFAULT_REMINDER_TEMPLATE = (
    "مرحبًا {customer_name}،\n\n"
    "نود تذكيرك بأن اشتراكك في {service_label} لدى {store_name} سينتهي خلال {days_left} يوم.\n"
    "تاريخ الانتهاء: {end_date}\n"
    "رقم الفاتورة: {invoice_number}\n"
    "الفريق: {team_name}\n"
    "هاتف التواصل: {contact_phone}\n"
    "واتساب التواصل: {contact_whatsapp}\n\n"
    "إذا رغبت في التجديد، يرجى التواصل معنا فورًا حتى نخدمك بسرعة.\n"
    "{store_name}"
)

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

DEFAULT_USERS: List[Tuple[int, str, str]] = [
    (1532329133, "براء", "admin"),
    (5757451534, "احمد", "user"),
]

ADMINS: List[int] = [user_id for user_id, _name, role in DEFAULT_USERS if role == "admin"]

ADMIN_CHOICES: List[Tuple[int, str]] = [
    (user_id, name)
    for user_id, name, role in DEFAULT_USERS
    if role == "admin"
]

PERMISSION_LABELS: Dict[str, str] = {
    "members_view": "عرض المبيعات",
    "members_add": "إضافة بيع",
    "members_edit": "تعديل بيع",
    "members_delete": "حذف بيع",
    "members_renew": "تجديد بيع",
    "customers_view": "عرض العملاء",
    "customers_edit": "تعديل عميل",
    "customers_delete": "حذف عميل",
    "suppliers_view": "عرض الموردين",
    "suppliers_add": "إضافة مورد",
    "suppliers_edit": "تعديل مورد",
    "suppliers_delete": "حذف مورد",
    "teams_view": "عرض الفرق",
    "teams_add": "إضافة فريق",
    "teams_edit": "تعديل فريق",
    "teams_delete": "حذف فريق",
    "teams_renew": "تجديد فريق",
    "finance_view": "عرض المالية",
    "withdrawals_add": "إضافة سحب",
    "withdrawals_edit": "تعديل سحب",
    "withdrawals_delete": "حذف سحب",
    "deposits_add": "إضافة توريد",
    "deposits_edit": "تعديل توريد",
    "deposits_delete": "حذف توريد",
    "finance_export": "تصدير المالية",
    "invoice_resend": "إعادة إرسال الفاتورة",
    "expiry_notice_resend": "إعادة إرسال تنبيه الانتهاء",
    "member_message_send": "إرسال رسالة للعميل",
    "data_import": "استيراد البيانات",
    "data_export": "تصدير البيانات",
    "users_view": "عرض المستخدمين",
    "users_add": "إضافة مستخدم",
    "users_edit": "تعديل مستخدم",
    "users_delete": "حذف مستخدم",
    "settings_view": "عرض الإعدادات",
    "settings_edit": "تعديل الإعدادات العامة",
    "services_edit": "تعديل الخدمات",
    "payment_methods_edit": "تعديل طرق الدفع",
    "mail_settings_edit": "تعديل إعدادات البريد",
    "telegram_settings_edit": "تعديل إعدادات تيليجرام",
    "activity_view": "عرض سجل النشاط",
    "trash_view": "عرض سلة المحذوفات",
    "trash_restore": "استعادة من سلة المحذوفات",
    "trash_delete_permanent": "حذف نهائي من السلة",
    "notifications_view": "عرض الإشعارات",
    "statistics_view": "عرض الإحصائيات",
}

PERMISSION_GROUPS: List[Dict[str, object]] = [
    {"title": "المبيعات", "keys": ["members_view", "members_add", "members_edit", "members_delete", "members_renew"]},
    {"title": "العملاء", "keys": ["customers_view", "customers_edit", "customers_delete"]},
    {"title": "الموردون", "keys": ["suppliers_view", "suppliers_add", "suppliers_edit", "suppliers_delete"]},
    {"title": "الفرق", "keys": ["teams_view", "teams_add", "teams_edit", "teams_delete", "teams_renew"]},
    {
        "title": "المالية",
        "keys": [
            "finance_view",
            "withdrawals_add",
            "withdrawals_edit",
            "withdrawals_delete",
            "deposits_add",
            "deposits_edit",
            "deposits_delete",
            "finance_export",
        ],
    },
    {
        "title": "التصدير والتواصل",
        "keys": ["invoice_resend", "expiry_notice_resend", "member_message_send", "data_import", "data_export"],
    },
    {"title": "المستخدمون", "keys": ["users_view", "users_add", "users_edit", "users_delete"]},
    {
        "title": "الإدارة والمتابعة",
        "keys": [
            "settings_view",
            "settings_edit",
            "services_edit",
            "payment_methods_edit",
            "mail_settings_edit",
            "telegram_settings_edit",
            "activity_view",
            "trash_view",
            "trash_restore",
            "trash_delete_permanent",
            "notifications_view",
            "statistics_view",
        ],
    },
]

LEGACY_PERMISSION_MIGRATION_MAP: Dict[str, List[str]] = {
    "view": ["members_view", "teams_view", "statistics_view"],
    "search": ["members_view", "teams_view"],
    "teams_add": ["teams_add"],
    "teams_edit": ["teams_edit", "teams_renew"],
    "teams_delete": ["teams_delete"],
    "members_add": ["members_add"],
    "members_edit": ["members_edit", "members_renew", "invoice_resend", "expiry_notice_resend", "member_message_send"],
    "members_delete": ["members_delete"],
    "customers_view": ["customers_view"],
    "customers_edit": ["customers_edit"],
    "customers_delete": ["customers_delete"],
    "suppliers_view": ["suppliers_view"],
    "suppliers_edit": ["suppliers_add", "suppliers_edit"],
    "suppliers_delete": ["suppliers_delete"],
    "withdrawals_manage": [
        "finance_view",
        "withdrawals_add",
        "withdrawals_edit",
        "withdrawals_delete",
        "deposits_add",
        "deposits_edit",
        "deposits_delete",
        "finance_export",
    ],
    "exports": ["data_import", "data_export"],
    "settings_access": [
        "settings_view",
        "settings_edit",
        "services_edit",
        "payment_methods_edit",
        "mail_settings_edit",
        "telegram_settings_edit",
    ],
    "user_management": ["users_view", "users_add", "users_edit", "users_delete"],
    "activity_view": ["activity_view", "trash_view", "trash_restore", "trash_delete_permanent", "notifications_view"],
}

DEFAULT_ROLE_PERMISSIONS: Dict[str, List[str]] = {
    "admin": list(PERMISSION_LABELS.keys()),
    "staff": [
        "members_view",
        "members_add",
        "members_edit",
        "members_renew",
        "customers_view",
        "customers_edit",
        "suppliers_view",
        "suppliers_add",
        "suppliers_edit",
        "teams_view",
        "invoice_resend",
        "expiry_notice_resend",
        "member_message_send",
        "statistics_view",
    ],
    "user": [
        "members_view",
        "members_add",
        "members_edit",
        "members_renew",
        "customers_view",
        "customers_edit",
        "suppliers_view",
        "suppliers_add",
        "suppliers_edit",
        "teams_view",
        "teams_add",
        "teams_edit",
        "teams_renew",
        "invoice_resend",
        "expiry_notice_resend",
        "member_message_send",
        "statistics_view",
    ],
}

DEFAULT_PRICE = 3000
PAYMENT_METHODS = ["FREE", "جيب", "كريمي", "حوالة", "ون كاش", "كاش", "نقدًا", "القطيبي", "حوال جنوب", "حوال خارجية"]
TEAM_MAX_SEATS = 500
ALERT_LEAD_DAYS = 3
DEFAULT_DURATION_OPTIONS = [30, 60, 90, 180, 365, 1095]

TEAM_SERVICES = [
    ("chatgpt", "ChatGPT"),
    ("canva", "Canva"),
    ("netflix", "Netflix"),
    ("gemini", "Gemini"),
    ("perplexity", "Perplexity"),
]

ALL_SERVICES = [
    ("chatgpt", "ChatGPT"),
    ("canva", "Canva"),
    ("netflix", "Netflix"),
    ("perplexity", "Perplexity"),
    ("gemini", "Gemini"),
    ("manus", "Manus"),
    ("youtube", "YouTube"),
    ("coursera", "Coursera"),
    ("gamma", "Gamma"),
    ("duolingo", "Duolingo"),
    ("midjourney", "Midjourney"),
]

SERVICE_LABEL_BY_KEY = {key: label for key, label in ALL_SERVICES}

SERVICE_DURATIONS = {
    "chatgpt": [30, 365],
    "canva": [90, 365],
    "netflix": [30, 365],
    "perplexity": [365],
    "gemini": [365],
    "manus": [30],
    "youtube": [30, 60, 365],
    "coursera": [365],
    "gamma": [30, 365],
    "duolingo": [30, 60, 365],
    "midjourney": [30, 60, 365],
}


def get_duration_label(days: int) -> str:
    if days == 30:
        return "شهر (30 يومًا)"
    if days == 60:
        return "شهرين (60 يومًا)"
    if days == 90:
        return "3 أشهر (90 يومًا)"
    if days == 180:
        return "6 أشهر (180 يومًا)"
    if days == 365:
        return "سنة (365 يومًا)"
    if days == 1095:
        return "3 سنين (1095 يومًا)"
    return f"{days} يوم"


CONTACT_METHODS = {
    "whatsapp": "واتساب",
    "telegram": "تيليجرام",
    "facebook": "فيسبوك",
    "instagram": "إنستجرام",
    "other": "أخرى",
}
CONTACT_KEYS = "|".join(CONTACT_METHODS.keys())
