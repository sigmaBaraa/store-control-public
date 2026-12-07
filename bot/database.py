import ast
import json
import re
from contextlib import contextmanager
from pathlib import Path
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
import sqlite3
try:
    import psycopg
except Exception:
    psycopg = None

from .config import (
    ADMINS,
    ALERT_LEAD_DAYS,
    ALL_SERVICES,
    CONTACT_METHODS,
    DB_PATH,
    DEFAULT_STORE_KEY,
    DEFAULT_CURRENCY,
    DEFAULT_EMAIL_ENABLED,
    DEFAULT_INVOICE_TEMPLATE,
    DEFAULT_REMINDER_TEMPLATE,
    LEGACY_PERMISSION_MIGRATION_MAP,
    DEFAULT_ROLE_PERMISSIONS,
    DEFAULT_USERS,
    DEFAULT_DURATION_OPTIONS,
    DEFAULT_PRICE,
    EXPORT_DIR,
    LOCAL_TZ,
    PAYMENT_METHODS,
    PERMISSION_LABELS,
    PLATFORM_DSN,
    SERVICE_LABEL_BY_KEY,
    STORE_POSTGRES_DSN,
    STORE_NAME,
    TEAM_MAX_SEATS,
    TEAM_SERVICES,
    WEB_BOOTSTRAP_PASSWORD,
    WEB_BOOTSTRAP_USER_ID,
    WEB_BOOTSTRAP_USERNAME,
    WEB_LOGIN_LOCK_MINUTES,
    WEB_LOGIN_MAX_ATTEMPTS,
)
from .db_backend import (
    RuntimeDatabaseConfig,
    create_runtime_connection,
    init_postgres_runtime,
    is_pg_runtime_connection,
)
from .runtime_context import (
    get_runtime_db_connection,
    pop_runtime_db_transaction,
    push_runtime_db_transaction,
    runtime_db_reuse_enabled,
    runtime_db_transaction_active,
    set_runtime_db_connection,
    enable_runtime_db_reuse,
)
from .security import hash_password, normalize_web_username, verify_password

ACTIVITY_LOG_RETENTION_LIMIT = 3000
DELETED_ITEMS_RETENTION_LIMIT = 3000
PLATFORM_ACTIVITY_RETENTION_KEY = "activity_log_retention_limit"
PLATFORM_TRASH_RETENTION_KEY = "deleted_items_retention_limit"

class _RuntimeConnectionProxy:
    def __init__(self, inner: Any):
        self._inner = inner

    def close(self) -> None:
        return None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def _platform_retention_limit(setting_key: str, default: int) -> int:
    try:
        if not PLATFORM_DSN or psycopg is None:
            return default
        with psycopg.connect(PLATFORM_DSN) as con:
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
                cur.execute("SELECT value FROM platform_settings WHERE key = %s LIMIT 1", (setting_key,))
                row = cur.fetchone()
                if not row or row[0] in (None, ""):
                    return default
                return max(int(str(row[0]).strip()), 1)
    except Exception:
        return default


def get_conn():
    """إنشاء اتصال بقاعدة البيانات"""
    if runtime_db_reuse_enabled():
        shared = get_runtime_db_connection()
        if shared is None:
            shared = create_runtime_connection(
                RuntimeDatabaseConfig(
                    sqlite_path=DB_PATH,
                    platform_dsn=PLATFORM_DSN,
                    direct_store_dsn=STORE_POSTGRES_DSN,
                    default_store_key=DEFAULT_STORE_KEY,
                )
            )
            set_runtime_db_connection(shared)
        return _RuntimeConnectionProxy(shared)
    return create_runtime_connection(
        RuntimeDatabaseConfig(
            sqlite_path=DB_PATH,
            platform_dsn=PLATFORM_DSN,
            direct_store_dsn=STORE_POSTGRES_DSN,
            default_store_key=DEFAULT_STORE_KEY,
        )
    )


@contextmanager
def business_transaction():
    outermost = not runtime_db_transaction_active()
    previous_reuse = runtime_db_reuse_enabled()
    shared_conn = get_runtime_db_connection()
    created_connection = False
    if outermost:
        enable_runtime_db_reuse(True)
        if shared_conn is None:
            shared_conn = create_runtime_connection(
                RuntimeDatabaseConfig(
                    sqlite_path=DB_PATH,
                    platform_dsn=PLATFORM_DSN,
                    direct_store_dsn=STORE_POSTGRES_DSN,
                    default_store_key=DEFAULT_STORE_KEY,
                )
            )
            set_runtime_db_connection(shared_conn)
            created_connection = True
    push_runtime_db_transaction()
    try:
        yield get_runtime_db_connection() if outermost else shared_conn
        if outermost and shared_conn is not None:
            shared_conn.commit()
    except Exception:
        if outermost and shared_conn is not None:
            try:
                shared_conn.rollback()
            except Exception:
                pass
        raise
    finally:
        pop_runtime_db_transaction()
        if outermost:
            if created_connection and shared_conn is not None:
                try:
                    shared_conn.close()
                except Exception:
                    pass
                set_runtime_db_connection(None)
            enable_runtime_db_reuse(previous_reuse)


def _finalize_write(con, *, rollback: bool = False) -> None:
    if rollback and not runtime_db_transaction_active():
        try:
            con.rollback()
        except Exception:
            pass
    elif not rollback and not runtime_db_transaction_active():
        con.commit()
    con.close()


def _reset_connection_state_for_read(con) -> None:
    if runtime_db_transaction_active():
        return
    try:
        con.rollback()
    except Exception:
        pass


def normalize_permission_keys(permission_keys: List[str]) -> List[str]:
    normalized = set()
    for raw_key in permission_keys or []:
        key = str(raw_key or "").strip()
        if not key:
            continue
        if key in PERMISSION_LABELS:
            normalized.add(key)
        for mapped_key in LEGACY_PERMISSION_MIGRATION_MAP.get(key, []):
            if mapped_key in PERMISSION_LABELS:
                normalized.add(mapped_key)
    return sorted(normalized)


def migrate_legacy_user_permissions(user_id: int, raw_permissions: Optional[List[str]] = None) -> List[str]:
    existing_permissions = [str(item or "").strip() for item in (raw_permissions or []) if str(item or "").strip()]
    normalized_permissions = normalize_permission_keys(existing_permissions)
    missing_permissions = [key for key in normalized_permissions if key not in set(existing_permissions)]
    if not missing_permissions:
        return normalized_permissions
    con = get_conn()
    cur = con.cursor()
    for permission_key in missing_permissions:
        cur.execute(
            """
            INSERT INTO user_permissions (user_id, permission_key, is_allowed)
            VALUES (?, ?, 1)
            ON CONFLICT(user_id, permission_key) DO UPDATE SET is_allowed=1
            """,
            (user_id, permission_key),
        )
    cur.execute(
        "UPDATE bot_users SET updated_at=? WHERE user_id=?",
        (datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds"), user_id),
    )
    con.commit()
    con.close()
    return normalized_permissions


def migrate_all_legacy_permissions() -> None:
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT user_id, permission_key
        FROM user_permissions
        WHERE is_allowed=1
        ORDER BY user_id, permission_key
        """
    )
    rows = cur.fetchall()
    con.close()
    permissions_by_user: Dict[int, List[str]] = {}
    for row in rows:
        try:
            user_id = int(row[0])
        except Exception:
            continue
        permissions_by_user.setdefault(user_id, []).append(str(row[1] or "").strip())
    for user_id, permission_keys in permissions_by_user.items():
        migrate_legacy_user_permissions(user_id, permission_keys)

def init_db():
    """تهيئة الجداول عند تشغيل البوت لأول مرة"""
    con = get_conn()
    if is_pg_runtime_connection(con):
        normalized_username = normalize_web_username(WEB_BOOTSTRAP_USERNAME) if WEB_BOOTSTRAP_USERNAME else ""
        password_hash = hash_password(WEB_BOOTSTRAP_PASSWORD) if WEB_BOOTSTRAP_PASSWORD else None
        cur = con.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS customer_profiles (
                id BIGSERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                normalized_name TEXT NOT NULL,
                is_deleted INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                deleted_at TEXT
            )
            """
        )
        cur.execute("ALTER TABLE members ADD COLUMN IF NOT EXISTS customer_id BIGINT")
        init_postgres_runtime(
            con,
            bootstrap_username=normalized_username,
            bootstrap_password_hash=password_hash,
            bootstrap_user_id=WEB_BOOTSTRAP_USER_ID,
            now_iso=datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds"),
        )
        con = get_conn()
        cur = con.cursor()
        cur.execute("ALTER TABLE bot_users ADD COLUMN IF NOT EXISTS last_login_at TEXT")
        cur.execute("ALTER TABLE bot_users ADD COLUMN IF NOT EXISTS last_login_ip TEXT")
        cur.execute("ALTER TABLE bot_users ADD COLUMN IF NOT EXISTS password_reset_required INTEGER NOT NULL DEFAULT 0")
        cur.execute("ALTER TABLE bot_users ADD COLUMN IF NOT EXISTS password_changed_at TEXT")
        cur.execute("ALTER TABLE members ADD COLUMN IF NOT EXISTS purchase_cost DOUBLE PRECISION")
        cur.execute("ALTER TABLE members ADD COLUMN IF NOT EXISTS customer_id BIGINT")
        cur.execute("ALTER TABLE members ADD COLUMN IF NOT EXISTS supplier_id BIGINT")
        cur.execute("ALTER TABLE teams ADD COLUMN IF NOT EXISTS supplier_id BIGINT")
        cur.execute("ALTER TABLE activity_logs ADD COLUMN IF NOT EXISTS source_context TEXT NOT NULL DEFAULT 'bot'")
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS suppliers (
                id BIGSERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                normalized_name TEXT NOT NULL,
                phone_or_username TEXT,
                contact_method TEXT,
                notes TEXT,
                is_deleted INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                deleted_at TEXT
            )
            """
        )
        cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_suppliers_normalized_name ON suppliers(normalized_name)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_members_supplier_id ON members(supplier_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_teams_supplier_id ON teams(supplier_id)")
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS customer_profiles (
                id BIGSERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                normalized_name TEXT NOT NULL,
                is_deleted INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                deleted_at TEXT
            )
            """
        )
        _sync_customer_profiles(cur)
        con.commit()
        con.close()
        migrate_all_legacy_permissions()
        return
    cur = con.cursor()
    
    # دالة مساعدة لمعرفة الأعمدة الموجودة (للميجرشن)
    def get_table_columns(cursor, table_name):
        try:
            cursor.execute(f"PRAGMA table_info({table_name})")
            return [r[1] for r in cursor.fetchall()]
        except sqlite3.OperationalError:
            return []

    # جدول الفرق
    cur.execute("""
        CREATE TABLE IF NOT EXISTS teams (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            ends_at TEXT NOT NULL,
            notes TEXT,
            service_type TEXT,
            team_cost REAL,
            supplier_id INTEGER
        )""")

    # جدول الأعضاء
    cur.execute("""
        CREATE TABLE IF NOT EXISTS members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            team_id INTEGER,
            customer_id INTEGER,
            supplier_id INTEGER,
            service_key TEXT,
            name TEXT NOT NULL,
            email TEXT NOT NULL,
            joined_at TEXT NOT NULL,
            amount INTEGER NOT NULL,
            purchase_cost REAL,
            collected_amount REAL DEFAULT 0,
            payment_method TEXT NOT NULL,
            contact_method TEXT,
            role TEXT DEFAULT 'Member',
            is_trial INTEGER DEFAULT 0,
            FOREIGN KEY(team_id) REFERENCES teams(id) ON DELETE CASCADE
        )""")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS customer_profiles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            normalized_name TEXT NOT NULL,
            is_deleted INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT
        )""")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS suppliers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            normalized_name TEXT NOT NULL,
            phone_or_username TEXT,
            contact_method TEXT,
            notes TEXT,
            is_deleted INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT
        )""")
    
    # جدول السحوبات
    cur.execute("""
        CREATE TABLE IF NOT EXISTS withdrawals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            amount REAL NOT NULL,
            reason TEXT NOT NULL,
            admin_id INTEGER NOT NULL,
            admin_name TEXT NOT NULL,
            created_at TEXT NOT NULL
        )""")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS income_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            amount REAL NOT NULL,
            source_type TEXT NOT NULL,
            note TEXT,
            member_id INTEGER,
            payment_method TEXT,
            admin_id INTEGER,
            admin_name TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY(member_id) REFERENCES members(id) ON DELETE SET NULL
        )""")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS services (
            key TEXT PRIMARY KEY,
            label TEXT NOT NULL,
            is_team_service INTEGER DEFAULT 0,
            is_active INTEGER DEFAULT 1
        )""")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS payment_methods (
            name TEXT PRIMARY KEY,
            is_active INTEGER DEFAULT 1
        )""")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS bot_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )""")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS bot_users (
            user_id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            is_active INTEGER NOT NULL DEFAULT 1,
            web_username TEXT,
            password_hash TEXT,
            web_enabled INTEGER NOT NULL DEFAULT 0,
            failed_login_attempts INTEGER NOT NULL DEFAULT 0,
            locked_until TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )""")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS user_permissions (
            user_id INTEGER NOT NULL,
            permission_key TEXT NOT NULL,
            is_allowed INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY (user_id, permission_key),
            FOREIGN KEY(user_id) REFERENCES bot_users(user_id) ON DELETE CASCADE
        )""")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS activity_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            user_name TEXT,
            action_key TEXT NOT NULL,
            entity_type TEXT,
            entity_id TEXT,
            details TEXT,
            source_context TEXT NOT NULL DEFAULT 'bot',
            created_at TEXT NOT NULL
        )""")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS deleted_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            entity_type TEXT NOT NULL,
            entity_id INTEGER,
            display_name TEXT,
            payload TEXT NOT NULL,
            deleted_by_id INTEGER,
            deleted_by_name TEXT,
            deleted_via TEXT,
            deleted_at TEXT NOT NULL,
            restored_at TEXT,
            restored_by_id INTEGER,
            restored_by_name TEXT
        )""")

    cur.execute("""
        CREATE TABLE IF NOT EXISTS invoice_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            member_id INTEGER NOT NULL,
            invoice_number TEXT NOT NULL UNIQUE,
            invoice_kind TEXT NOT NULL,
            amount REAL NOT NULL DEFAULT 0,
            payment_method TEXT,
            duration_days INTEGER,
            period_start TEXT,
            period_end TEXT,
            email_to TEXT,
            file_name TEXT,
            source_context TEXT,
            sent_email INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            FOREIGN KEY(member_id) REFERENCES members(id) ON DELETE CASCADE
        )""")

    # التحقق وإضافة الأعمدة الناقصة (للتحديثات)
    def add_column_if_not_exists(cursor, table_name, column_name, column_type):
        cols = get_table_columns(cursor, table_name)
        if column_name not in cols:
            print(f"Adding column {column_name} to {table_name}...")
            try:
                cursor.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type}")
            except Exception as e:
                print(f"Error adding column: {e}")

    # إضافة أعمدة جدول الأعضاء
    add_column_if_not_exists(cur, "members", "name", "TEXT")
    add_column_if_not_exists(cur, "members", "email", "TEXT")
    add_column_if_not_exists(cur, "members", "joined_at", "TEXT")
    add_column_if_not_exists(cur, "members", "amount", "INTEGER DEFAULT 0")
    add_column_if_not_exists(cur, "members", "purchase_cost", "REAL")
    add_column_if_not_exists(cur, "members", "collected_amount", "REAL DEFAULT 0")
    add_column_if_not_exists(cur, "members", "payment_method", "TEXT")
    add_column_if_not_exists(cur, "members", "role", "TEXT DEFAULT 'Member'")
    add_column_if_not_exists(cur, "members", "contact_method", "TEXT")
    add_column_if_not_exists(cur, "members", "is_trial", "INTEGER DEFAULT 0")
    add_column_if_not_exists(cur, "members", "duration_days", "INTEGER DEFAULT 30")
    add_column_if_not_exists(cur, "members", "service_key", "TEXT")
    add_column_if_not_exists(cur, "members", "invoice_number", "TEXT")
    add_column_if_not_exists(cur, "members", "expiry_notice_sent_for", "TEXT")
    add_column_if_not_exists(cur, "members", "expiry_notice_sent_at", "TEXT")
    add_column_if_not_exists(cur, "members", "customer_id", "INTEGER")
    add_column_if_not_exists(cur, "members", "supplier_id", "INTEGER")

    # إضافة أعمدة جدول الفرق
    add_column_if_not_exists(cur, "teams", "service_type", "TEXT")
    add_column_if_not_exists(cur, "teams", "team_cost", "REAL")
    add_column_if_not_exists(cur, "teams", "supplier_id", "INTEGER")
    add_column_if_not_exists(cur, "bot_users", "web_username", "TEXT")
    add_column_if_not_exists(cur, "bot_users", "password_hash", "TEXT")
    add_column_if_not_exists(cur, "bot_users", "web_enabled", "INTEGER NOT NULL DEFAULT 0")
    add_column_if_not_exists(cur, "bot_users", "failed_login_attempts", "INTEGER NOT NULL DEFAULT 0")
    add_column_if_not_exists(cur, "bot_users", "locked_until", "TEXT")
    add_column_if_not_exists(cur, "bot_users", "last_login_at", "TEXT")
    add_column_if_not_exists(cur, "bot_users", "last_login_ip", "TEXT")
    add_column_if_not_exists(cur, "bot_users", "password_reset_required", "INTEGER NOT NULL DEFAULT 0")
    add_column_if_not_exists(cur, "bot_users", "password_changed_at", "TEXT")
    add_column_if_not_exists(cur, "activity_logs", "source_context", "TEXT NOT NULL DEFAULT 'bot'")

    # تنظيف الأعضاء اليتامى الناتجين عن إصدارات قديمة قبل تفعيل foreign keys.
    cur.execute("SELECT COUNT(*) FROM members WHERE team_id IS NOT NULL AND team_id NOT IN (SELECT id FROM teams)")
    orphan_members_count = int(cur.fetchone()[0] or 0)
    if orphan_members_count > 0:
        print(f"Warning: found {orphan_members_count} member records linked to missing teams; no automatic deletion was performed.")

    _sync_customer_profiles(cur)

    # تهيئة المبلغ المتراكم لكل عضو بناءً على المقبوض فعليًا + التجديدات السابقة.
    # الأعضاء غير الدافعين لا يجب أن يظهروا كإيراد محصل.
    cur.execute(
        """
        UPDATE members
        SET collected_amount = CASE
            WHEN COALESCE(is_trial, 0) = 1 THEN COALESCE((
                SELECT SUM(ie.amount)
                FROM income_entries ie
                WHERE ie.member_id = members.id
                  AND ie.source_type = 'renewal'
            ), 0)
            ELSE COALESCE(amount, 0) + COALESCE((
                SELECT SUM(ie.amount)
                FROM income_entries ie
                WHERE ie.member_id = members.id
                  AND ie.source_type = 'renewal'
            ), 0)
        END
        WHERE collected_amount IS NULL OR collected_amount = 0
        """
    )

    # محاولة استرجاع أرقام الفواتير القديمة من ملفات exports إذا كانت موجودة.
    export_dir = Path(EXPORT_DIR)
    if export_dir.exists():
        for invoice_file in export_dir.glob("invoice_*.html"):
            try:
                content = invoice_file.read_text(encoding="utf-8")
            except Exception:
                continue
            match = re.search(r"INV-(\d+)-\d{14}", content)
            if not match:
                continue
            member_id = int(match.group(1))
            invoice_number = match.group(0)
            cur.execute(
                "UPDATE members SET invoice_number=? WHERE id=? AND (invoice_number IS NULL OR invoice_number='')",
                (invoice_number, member_id),
            )

    team_service_keys = {service_key for service_key, _ in TEAM_SERVICES}
    for service_key, label in ALL_SERVICES:
        cur.execute(
            """
            INSERT INTO services (key, label, is_team_service, is_active)
            VALUES (?, ?, ?, 1)
            ON CONFLICT(key) DO UPDATE SET label=excluded.label
            """,
            (service_key, label, 1 if service_key in team_service_keys else 0),
        )

    for method in PAYMENT_METHODS:
        cur.execute(
            """
            INSERT INTO payment_methods (name, is_active)
            VALUES (?, 1)
            ON CONFLICT(name) DO NOTHING
            """,
            (method,),
        )

    default_settings = {
        "store_name": STORE_NAME,
        "default_price": str(DEFAULT_PRICE),
        "team_max_seats": str(TEAM_MAX_SEATS),
        "alert_lead_days": str(ALERT_LEAD_DAYS),
        "duration_options": ",".join(str(value) for value in DEFAULT_DURATION_OPTIONS),
        "currency": DEFAULT_CURRENCY,
        "email_enabled": "1" if DEFAULT_EMAIL_ENABLED else "0",
        "use_global_email": "0",
        "invoice_template": DEFAULT_INVOICE_TEMPLATE,
        "reminder_template": DEFAULT_REMINDER_TEMPLATE,
    }
    for key, value in default_settings.items():
        cur.execute(
            """
            INSERT INTO bot_settings (key, value)
            VALUES (?, ?)
            ON CONFLICT(key) DO NOTHING
            """,
            (key, value),
        )

    cur.execute(
        """
        INSERT INTO bot_settings (key, value)
        VALUES (?, ?)
        ON CONFLICT(key) DO NOTHING
        """,
        (
            CONTACT_METHOD_OPTIONS_SETTING,
            json.dumps(_default_contact_method_catalog(), ensure_ascii=False),
        ),
    )

    now_iso = datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds")
    for user_id, name, role in DEFAULT_USERS:
        cur.execute(
            """
            INSERT INTO bot_users (user_id, name, role, is_active, created_at, updated_at)
            VALUES (?, ?, ?, 1, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                name=excluded.name,
                role=excluded.role,
                is_active=1,
                updated_at=excluded.updated_at
            """,
            (user_id, name, role, now_iso, now_iso),
        )
        for permission_key in DEFAULT_ROLE_PERMISSIONS.get(role, []):
            cur.execute(
                """
                INSERT INTO user_permissions (user_id, permission_key, is_allowed)
                VALUES (?, ?, 1)
                ON CONFLICT(user_id, permission_key) DO UPDATE SET is_allowed=1
                """,
                (user_id, permission_key),
            )

    cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_bot_users_web_username ON bot_users(web_username)")
    cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_suppliers_normalized_name ON suppliers(normalized_name)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_members_team_id ON members(team_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_members_supplier_id ON members(supplier_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_members_invoice_number ON members(invoice_number)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_members_joined_at ON members(joined_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_members_email ON members(email)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_teams_service_type ON teams(service_type)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_teams_supplier_id ON teams(supplier_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_income_entries_member_source_created ON income_entries(member_id, source_type, created_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_income_entries_source_created ON income_entries(source_type, created_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_activity_logs_created_at ON activity_logs(created_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_deleted_items_type_restored ON deleted_items(entity_type, restored_at, deleted_at)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_invoice_records_member_created ON invoice_records(member_id, created_at)")

    # Migrate older SQLite databases that still require a team for every member.
    cur.execute("PRAGMA table_info(members)")
    member_columns = cur.fetchall()
    team_col = next((col for col in member_columns if col[1] == "team_id"), None)
    if team_col and int(team_col[3] or 0) == 1:
        cur.execute("PRAGMA foreign_keys=OFF")
        cur.execute("DROP TABLE IF EXISTS members_new_nullable_team")
        cur.execute(
            """
            CREATE TABLE members_new_nullable_team (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                team_id INTEGER,
                customer_id INTEGER,
                supplier_id INTEGER,
                service_key TEXT,
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                joined_at TEXT NOT NULL,
                amount INTEGER NOT NULL,
                purchase_cost REAL,
                collected_amount REAL DEFAULT 0,
                payment_method TEXT NOT NULL,
                contact_method TEXT,
                role TEXT DEFAULT 'Member',
                is_trial INTEGER DEFAULT 0,
                duration_days INTEGER DEFAULT 30,
                invoice_number TEXT,
                expiry_notice_sent_for TEXT,
                expiry_notice_sent_at TEXT,
                FOREIGN KEY(team_id) REFERENCES teams(id) ON DELETE CASCADE
            )
            """
        )
        cur.execute(
            """
            INSERT INTO members_new_nullable_team (
                id, team_id, customer_id, supplier_id, service_key, name, email, joined_at, amount, purchase_cost, collected_amount,
                payment_method, contact_method, role, is_trial, duration_days,
                invoice_number, expiry_notice_sent_for, expiry_notice_sent_at
            )
            SELECT
                id,
                NULLIF(team_id, 0),
                COALESCE(customer_id, 0),
                NULL,
                NULL,
                name,
                email,
                joined_at,
                amount,
                NULL,
                COALESCE(collected_amount, 0),
                payment_method,
                contact_method,
                role,
                COALESCE(is_trial, 0),
                COALESCE(duration_days, 30),
                invoice_number,
                expiry_notice_sent_for,
                expiry_notice_sent_at
            FROM members
            """
        )
        cur.execute("DROP TABLE members")
        cur.execute("ALTER TABLE members_new_nullable_team RENAME TO members")
        cur.execute("PRAGMA foreign_keys=ON")

    backfill_fallback_date = date.today().isoformat()
    cur.execute(
        """
        INSERT INTO income_entries (amount, source_type, note, member_id, payment_method, created_at)
        SELECT
            CAST(COALESCE(m.amount, 0) AS REAL),
            'sale',
            'backfill_initial_sale',
            m.id,
            m.payment_method,
            COALESCE(NULLIF(m.joined_at, ''), ?)
        FROM members m
        WHERE COALESCE(m.amount, 0) > 0
          AND NOT EXISTS (
              SELECT 1
              FROM income_entries ie
              WHERE ie.source_type = 'sale'
                AND (
                    ie.member_id = m.id
                    OR (
                        ie.member_id IS NULL
                        AND COALESCE(ie.note, '') = 'backfill_initial_sale'
                        AND CAST(COALESCE(ie.amount, 0) AS REAL) = CAST(COALESCE(m.amount, 0) AS REAL)
                        AND COALESCE(ie.payment_method, '') = COALESCE(m.payment_method, '')
                        AND COALESCE(NULLIF(ie.created_at, ''), ?) = COALESCE(NULLIF(m.joined_at, ''), ?)
                    )
                )
          )
        """,
        (backfill_fallback_date, backfill_fallback_date, backfill_fallback_date),
    )

    cur.execute(
        """
        INSERT INTO invoice_records (
            member_id, invoice_number, invoice_kind, amount, payment_method,
            duration_days, period_start, period_end, email_to, source_context,
            sent_email, created_at
        )
        SELECT
            m.id,
            m.invoice_number,
            'sale',
            CAST(COALESCE(m.amount, 0) AS REAL),
            m.payment_method,
            COALESCE(m.duration_days, 30),
            m.joined_at,
            date(m.joined_at, printf('+%s day', COALESCE(m.duration_days, 30))),
            m.email,
            'backfill_member_invoice',
            0,
            COALESCE(m.joined_at, ?)
        FROM members m
        WHERE COALESCE(m.invoice_number, '') <> ''
          AND COALESCE(m.invoice_number, '') <> '-'
          AND NOT EXISTS (
              SELECT 1
              FROM invoice_records ir
              WHERE ir.invoice_number = m.invoice_number
          )
        """,
        (date.today().isoformat(),),
    )

    if WEB_BOOTSTRAP_USERNAME and WEB_BOOTSTRAP_PASSWORD:
        normalized_username = normalize_web_username(WEB_BOOTSTRAP_USERNAME)
        cur.execute(
            "SELECT password_hash FROM bot_users WHERE user_id=?",
            (WEB_BOOTSTRAP_USER_ID,),
        )
        existing_auth_row = cur.fetchone()
        password_hash = existing_auth_row[0] if existing_auth_row else ""
        if not password_hash:
            password_hash = hash_password(WEB_BOOTSTRAP_PASSWORD)
        cur.execute(
            """
            UPDATE bot_users
            SET web_username=?, password_hash=?, web_enabled=1, failed_login_attempts=0, locked_until=NULL, updated_at=?
            WHERE user_id=?
            """,
            (normalized_username, password_hash, now_iso, WEB_BOOTSTRAP_USER_ID),
        )

    con.commit()
    con.close()
    migrate_all_legacy_permissions()


def _now_iso() -> str:
    return datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds")


def normalize_customer_identity_name(value: Any) -> str:
    return str(value or "").strip().lower()


def normalize_supplier_identity_name(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip()).lower()


def _ensure_customer_profile_id(cursor, customer_name: str) -> Optional[int]:
    normalized_name = normalize_customer_identity_name(customer_name)
    if not normalized_name:
        return None
    cursor.execute(
        """
        SELECT id
        FROM customer_profiles
        WHERE normalized_name=? AND COALESCE(is_deleted, 0)=0
        ORDER BY id ASC
        LIMIT 1
        """,
        (normalized_name,),
    )
    existing = cursor.fetchone()
    if existing:
        return int(existing[0])
    now_iso = _now_iso()
    cursor.execute(
        """
        INSERT INTO customer_profiles (name, normalized_name, is_deleted, created_at, updated_at, deleted_at)
        VALUES (?, ?, 0, ?, ?, NULL)
        """,
        (str(customer_name or "").strip(), normalized_name, now_iso, now_iso),
    )
    return int(cursor.lastrowid or 0)


def _cleanup_customer_profile_if_orphaned(cursor, customer_id: Optional[int]) -> None:
    if not customer_id:
        return
    cursor.execute("SELECT COUNT(*) FROM members WHERE customer_id=?", (int(customer_id),))
    remaining = int(cursor.fetchone()[0] or 0)
    if remaining > 0:
        return
    now_iso = _now_iso()
    cursor.execute(
        """
        UPDATE customer_profiles
        SET is_deleted=1,
            deleted_at=COALESCE(deleted_at, ?),
            updated_at=?
        WHERE id=?
        """,
        (now_iso, now_iso, int(customer_id)),
    )


def _sync_customer_profiles(cursor) -> None:
    cursor.execute(
        """
        SELECT id, name, COALESCE(customer_id, 0)
        FROM members
        ORDER BY id ASC
        """
    )
    rows = cursor.fetchall()
    for member_id, member_name, customer_id in rows:
        normalized_name = normalize_customer_identity_name(member_name)
        if not normalized_name:
            continue
        resolved_customer_id = int(customer_id or 0) or _ensure_customer_profile_id(cursor, str(member_name or "").strip())
        if not resolved_customer_id:
            continue
        cursor.execute(
            """
            UPDATE customer_profiles
            SET name=CASE WHEN COALESCE(name, '')='' THEN ? ELSE name END,
                normalized_name=?,
                updated_at=?
            WHERE id=?
            """,
            (str(member_name or "").strip(), normalized_name, _now_iso(), resolved_customer_id),
        )
        cursor.execute("UPDATE members SET customer_id=? WHERE id=?", (resolved_customer_id, int(member_id)))


def get_supplier_profile(supplier_id: int, *, include_deleted: bool = False) -> Optional[Dict[str, Any]]:
    con = get_conn()
    cur = con.cursor()
    query = """
        SELECT id, name, normalized_name, phone_or_username, contact_method, notes, is_deleted, created_at, updated_at, deleted_at
        FROM suppliers
        WHERE id=?
    """
    params: List[Any] = [int(supplier_id)]
    if not include_deleted:
        query += " AND COALESCE(is_deleted, 0)=0"
    row = _fetch_one_dict(cur, query, tuple(params))
    con.close()
    return row


def list_suppliers(*, include_deleted: bool = False) -> List[Dict[str, Any]]:
    con = get_conn()
    cur = con.cursor()
    query = """
        SELECT id, name, normalized_name, phone_or_username, contact_method, notes, is_deleted, created_at, updated_at, deleted_at
        FROM suppliers
    """
    params: List[Any] = []
    if not include_deleted:
        query += " WHERE COALESCE(is_deleted, 0)=0"
    query += " ORDER BY LOWER(name) ASC, id DESC"
    rows = _fetch_all_dicts(cur, query, tuple(params))
    con.close()
    return rows


def create_or_reuse_supplier(
    name: str,
    *,
    phone_or_username: str = "",
    contact_method: Optional[str] = None,
    notes: str = "",
) -> int:
    clean_name = str(name or "").strip()
    normalized_name = normalize_supplier_identity_name(clean_name)
    if not normalized_name:
        raise ValueError("invalid_supplier_name")
    clean_phone_or_username = str(phone_or_username or "").strip()
    clean_contact_method = str(contact_method or "").strip() or None
    clean_notes = str(notes or "").strip()
    now_iso = _now_iso()
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT id, phone_or_username, contact_method, notes
        FROM suppliers
        WHERE normalized_name=?
        ORDER BY id ASC
        LIMIT 1
        """,
        (normalized_name,),
    )
    existing = cur.fetchone()
    if existing:
        supplier_id = int(existing[0] or 0)
        cur.execute(
            """
            UPDATE suppliers
            SET name=?,
                phone_or_username=?,
                contact_method=?,
                notes=?,
                is_deleted=0,
                deleted_at=NULL,
                updated_at=?
            WHERE id=?
            """,
            (
                clean_name,
                clean_phone_or_username or existing[1] or "",
                clean_contact_method or existing[2],
                clean_notes or existing[3] or "",
                now_iso,
                supplier_id,
            ),
        )
        _finalize_write(con)
        return supplier_id
    cur.execute(
        """
        INSERT INTO suppliers (
            name, normalized_name, phone_or_username, contact_method, notes, is_deleted, created_at, updated_at, deleted_at
        )
        VALUES (?, ?, ?, ?, ?, 0, ?, ?, NULL)
        """,
        (clean_name, normalized_name, clean_phone_or_username, clean_contact_method, clean_notes, now_iso, now_iso),
    )
    supplier_id = int(cur.lastrowid or 0)
    _finalize_write(con)
    return supplier_id


def update_supplier_profile(
    supplier_id: int,
    *,
    name: str,
    phone_or_username: str = "",
    contact_method: Optional[str] = None,
    notes: str = "",
) -> int:
    clean_name = str(name or "").strip()
    normalized_name = normalize_supplier_identity_name(clean_name)
    if not normalized_name:
        raise ValueError("invalid_supplier_name")
    clean_phone_or_username = str(phone_or_username or "").strip()
    clean_contact_method = str(contact_method or "").strip() or None
    clean_notes = str(notes or "").strip()
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT id
        FROM suppliers
        WHERE normalized_name=? AND id<>? AND COALESCE(is_deleted, 0)=0
        LIMIT 1
        """,
        (normalized_name, int(supplier_id)),
    )
    if cur.fetchone():
        con.close()
        raise ValueError("supplier_name_conflict")
    cur.execute(
        """
        UPDATE suppliers
        SET name=?, normalized_name=?, phone_or_username=?, contact_method=?, notes=?, updated_at=?, is_deleted=0, deleted_at=NULL
        WHERE id=?
        """,
        (clean_name, normalized_name, clean_phone_or_username, clean_contact_method, clean_notes, _now_iso(), int(supplier_id)),
    )
    if int(cur.rowcount or 0) <= 0:
        con.close()
        raise ValueError("supplier_not_found")
    _finalize_write(con)
    return int(supplier_id)


def soft_delete_supplier(
    supplier_id: int,
    deleted_by_id: Optional[int] = None,
    deleted_by_name: str = "",
    deleted_via: str = "system",
) -> Optional[int]:
    con = get_conn()
    cur = con.cursor()
    supplier = _fetch_one_dict(
        cur,
        """
        SELECT id, name, normalized_name, phone_or_username, contact_method, notes, is_deleted, created_at, updated_at, deleted_at
        FROM suppliers
        WHERE id=?
        """,
        (int(supplier_id),),
    )
    if not supplier or int(supplier.get("is_deleted") or 0) == 1:
        con.close()
        return None
    deleted_item_id = _insert_deleted_item(
        cur,
        entity_type="supplier",
        entity_id=int(supplier_id),
        display_name=supplier.get("name") or f"#{supplier_id}",
        payload={"supplier": supplier},
        deleted_by_id=deleted_by_id,
        deleted_by_name=deleted_by_name,
        deleted_via=deleted_via,
    )
    cur.execute(
        """
        UPDATE suppliers
        SET is_deleted=1, deleted_at=COALESCE(deleted_at, ?), updated_at=?
        WHERE id=? AND COALESCE(is_deleted, 0)=0
        """,
        (_now_iso(), _now_iso(), int(supplier_id)),
    )
    if int(cur.rowcount or 0) <= 0:
        con.rollback()
        con.close()
        return None
    _finalize_write(con)
    return deleted_item_id


def get_customer_profile(customer_id: int, *, include_deleted: bool = False) -> Optional[Dict[str, Any]]:
    con = get_conn()
    cur = con.cursor()
    query = """
        SELECT id, name, normalized_name, is_deleted, created_at, updated_at, deleted_at
        FROM customer_profiles
        WHERE id=?
    """
    params: List[Any] = [int(customer_id)]
    if not include_deleted:
        query += " AND COALESCE(is_deleted, 0)=0"
    row = _fetch_one_dict(cur, query, tuple(params))
    con.close()
    return row


def list_customer_profiles(*, include_deleted: bool = False) -> List[Dict[str, Any]]:
    con = get_conn()
    cur = con.cursor()
    query = """
        SELECT id, name, normalized_name, is_deleted, created_at, updated_at, deleted_at
        FROM customer_profiles
    """
    params: List[Any] = []
    if not include_deleted:
        query += " WHERE COALESCE(is_deleted, 0)=0"
    query += " ORDER BY id DESC"
    rows = _fetch_all_dicts(cur, query, tuple(params))
    con.close()
    return rows


def update_customer_profile_name(customer_id: int, new_name: str) -> int:
    normalized_name = normalize_customer_identity_name(new_name)
    if not normalized_name:
        raise ValueError("invalid_customer_name")
    clean_name = str(new_name or "").strip()
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT id
        FROM customer_profiles
        WHERE normalized_name=? AND COALESCE(is_deleted, 0)=0 AND id<>?
        LIMIT 1
        """,
        (normalized_name, int(customer_id)),
    )
    if cur.fetchone():
        con.close()
        raise ValueError("customer_name_conflict")
    cur.execute(
        """
        UPDATE customer_profiles
        SET name=?, normalized_name=?, updated_at=?
        WHERE id=? AND COALESCE(is_deleted, 0)=0
        """,
        (clean_name, normalized_name, _now_iso(), int(customer_id)),
    )
    if int(cur.rowcount or 0) <= 0:
        con.close()
        raise ValueError("customer_not_found")
    cur.execute("UPDATE members SET name=? WHERE customer_id=?", (clean_name, int(customer_id)))
    _finalize_write(con)
    return int(customer_id)


def soft_delete_customer_profile(customer_id: int) -> bool:
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        UPDATE customer_profiles
        SET is_deleted=1, deleted_at=COALESCE(deleted_at, ?), updated_at=?
        WHERE id=? AND COALESCE(is_deleted, 0)=0
        """,
        (_now_iso(), _now_iso(), int(customer_id)),
    )
    changed = int(cur.rowcount or 0) > 0
    _finalize_write(con)
    return changed


def _fetch_one_dict(cursor, query: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
    cursor.execute(query, params)
    row = cursor.fetchone()
    if not row:
        return None
    columns = [col[0] for col in cursor.description]
    return dict(zip(columns, row))


def _fetch_all_dicts(cursor, query: str, params: tuple = ()) -> List[Dict[str, Any]]:
    cursor.execute(query, params)
    rows = cursor.fetchall()
    columns = [col[0] for col in cursor.description]
    return [dict(zip(columns, row)) for row in rows]


def _decode_deleted_item_payload(raw_payload: Any) -> Dict[str, Any]:
    if isinstance(raw_payload, dict):
        return raw_payload
    if raw_payload in (None, ""):
        return {}
    if isinstance(raw_payload, (bytes, bytearray)):
        raw_payload = raw_payload.decode("utf-8")
    if not isinstance(raw_payload, str):
        raise ValueError("deleted_payload_invalid")
    decoded: Any = raw_payload
    for _ in range(2):
        try:
            decoded = json.loads(decoded)
        except json.JSONDecodeError:
            break
        if isinstance(decoded, dict):
            return decoded
        if not isinstance(decoded, str):
            raise ValueError("deleted_payload_invalid")
    if isinstance(decoded, str):
        parsed = ast.literal_eval(decoded)
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("deleted_payload_invalid")


def _insert_deleted_item(
    cursor,
    *,
    entity_type: str,
    entity_id: Optional[int],
    display_name: str,
    payload: Dict[str, Any],
    deleted_by_id: Optional[int],
    deleted_by_name: str,
    deleted_via: str,
) -> int:
    cursor.execute(
        """
        INSERT INTO deleted_items (
            entity_type,
            entity_id,
            display_name,
            payload,
            deleted_by_id,
            deleted_by_name,
            deleted_via,
            deleted_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            entity_type,
            entity_id,
            display_name,
            json.dumps(payload, ensure_ascii=False),
            deleted_by_id,
            deleted_by_name,
            deleted_via,
            _now_iso(),
        ),
    )
    _prune_deleted_items(cursor, keep_last=DELETED_ITEMS_RETENTION_LIMIT)
    return int(cursor.lastrowid)


def _prune_activity_logs(cursor, keep_last: int = ACTIVITY_LOG_RETENTION_LIMIT) -> None:
    keep_last = _platform_retention_limit(PLATFORM_ACTIVITY_RETENTION_KEY, max(int(keep_last or 0), 1))
    cursor.execute(
        """
        DELETE FROM activity_logs
        WHERE id NOT IN (
            SELECT id
            FROM activity_logs
            ORDER BY id DESC
            LIMIT ?
        )
        """,
        (keep_last,),
    )


def _prune_deleted_items(cursor, keep_last: int = DELETED_ITEMS_RETENTION_LIMIT) -> None:
    keep_last = _platform_retention_limit(PLATFORM_TRASH_RETENTION_KEY, max(int(keep_last or 0), 1))
    cursor.execute(
        """
        DELETE FROM deleted_items
        WHERE id NOT IN (
            SELECT id
            FROM deleted_items
            ORDER BY id DESC
            LIMIT ?
        )
        """,
        (keep_last,),
    )


def _row_exists(cursor, table_name: str, row_id: Optional[int]) -> bool:
    if row_id is None:
        return False
    cursor.execute(f"SELECT 1 FROM {table_name} WHERE id=?", (row_id,))
    return cursor.fetchone() is not None


def _insert_record(cursor, table_name: str, record: Dict[str, Any]):
    if not record:
        return
    keys = list(record.keys())
    placeholders = ", ".join("?" for _ in keys)
    columns = ", ".join(keys)
    values = [record[key] for key in keys]
    cursor.execute(f"INSERT INTO {table_name} ({columns}) VALUES ({placeholders})", values)


def _member_delete_snapshot(cursor, member_id: int) -> Optional[Dict[str, Any]]:
    member = _fetch_one_dict(cursor, "SELECT * FROM members WHERE id=?", (member_id,))
    if not member:
        return None
    income_entries = _fetch_all_dicts(
        cursor,
        """
        SELECT *
        FROM income_entries
        WHERE member_id=?
        ORDER BY id ASC
        """,
        (member_id,),
    )
    invoice_records = _fetch_all_dicts(
        cursor,
        """
        SELECT *
        FROM invoice_records
        WHERE member_id=?
        ORDER BY id ASC
        """,
        (member_id,),
    )
    return {
        "member": member,
        "income_entries": income_entries,
        "invoice_records": invoice_records,
    }


def _team_delete_snapshot(cursor, team_id: int) -> Optional[Dict[str, Any]]:
    team = _fetch_one_dict(cursor, "SELECT * FROM teams WHERE id=?", (team_id,))
    if not team:
        return None
    members = _fetch_all_dicts(
        cursor,
        "SELECT * FROM members WHERE team_id=? ORDER BY id ASC",
        (team_id,),
    )
    income_entries: List[Dict[str, Any]] = []
    if members:
        placeholders = ", ".join("?" for _ in members)
        member_ids = tuple(member["id"] for member in members)
        income_entries = _fetch_all_dicts(
            cursor,
            f"""
            SELECT *
            FROM income_entries
            WHERE member_id IN ({placeholders})
            ORDER BY id ASC
            """,
            member_ids,
        )
        invoice_records = _fetch_all_dicts(
            cursor,
            f"""
            SELECT *
            FROM invoice_records
            WHERE member_id IN ({placeholders})
            ORDER BY id ASC
            """,
            member_ids,
        )
    else:
        invoice_records = []
    return {
        "team": team,
        "members": members,
        "income_entries": income_entries,
        "invoice_records": invoice_records,
    }


def _withdrawal_delete_snapshot(cursor, withdrawal_id: int) -> Optional[Dict[str, Any]]:
    withdrawal = _fetch_one_dict(cursor, "SELECT * FROM withdrawals WHERE id=?", (withdrawal_id,))
    if not withdrawal:
        return None
    return {
        "withdrawal": withdrawal,
    }


def _deposit_delete_snapshot(cursor, deposit_id: int) -> Optional[Dict[str, Any]]:
    deposit = _fetch_one_dict(
        cursor,
        """
        SELECT *
        FROM income_entries
        WHERE id=? AND source_type='deposit'
        """,
        (deposit_id,),
    )
    if not deposit:
        return None
    return {
        "deposit": deposit,
    }


def slugify_service_key(label: str) -> str:
    base_key = re.sub(r"[^a-z0-9]+", "_", (label or "").strip().lower()).strip("_")
    return base_key or "service"


CONTACT_METHOD_OPTIONS_SETTING = "contact_method_options"


def _default_contact_method_catalog() -> List[Dict[str, Any]]:
    return [
        {
            "key": str(key).strip(),
            "label": str(label).strip() or str(key).strip(),
            "is_active": 1,
        }
        for key, label in CONTACT_METHODS.items()
        if str(key).strip()
    ]


def _normalize_contact_method_catalog(raw_items: Any) -> List[Dict[str, Any]]:
    normalized: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw_items or []:
        if not isinstance(item, dict):
            continue
        key = slugify_service_key(str(item.get("key") or "").strip())
        label = str(item.get("label") or "").strip()
        is_active = 1 if bool(item.get("is_active", 1)) else 0
        if not key or not label or key in seen:
            continue
        normalized.append({
            "key": key,
            "label": label,
            "is_active": is_active,
        })
        seen.add(key)
    return normalized


def _persist_contact_method_catalog(items: List[Dict[str, Any]]) -> None:
    set_setting(CONTACT_METHOD_OPTIONS_SETTING, json.dumps(items, ensure_ascii=False))


def _load_contact_method_catalog() -> List[Dict[str, Any]]:
    defaults = _default_contact_method_catalog()
    raw_value = get_setting(CONTACT_METHOD_OPTIONS_SETTING, "") or ""
    if not raw_value.strip():
        _persist_contact_method_catalog(defaults)
        return defaults
    try:
        parsed = json.loads(raw_value)
    except Exception:
        _persist_contact_method_catalog(defaults)
        return defaults
    items = _normalize_contact_method_catalog(parsed)
    if not items:
        _persist_contact_method_catalog(defaults)
        return defaults
    existing_keys = {item["key"] for item in items}
    changed = False
    for default_item in defaults:
        if default_item["key"] in existing_keys:
            continue
        items.append(default_item)
        changed = True
    if changed:
        items.sort(key=lambda item: str(item.get("label") or "").lower())
        _persist_contact_method_catalog(items)
    return items


def get_setting(key: str, default: Optional[str] = None) -> Optional[str]:
    con = get_conn()
    cur = con.cursor()
    _reset_connection_state_for_read(con)
    cur.execute("SELECT value FROM bot_settings WHERE key=?", (key,))
    row = cur.fetchone()
    con.close()
    return row[0] if row else default


def set_setting(key: str, value: str):
    con = get_conn()
    if getattr(con, "_is_pg_compat", False):
        inner = getattr(con, "_conn", None)
        if inner is None:
            raise RuntimeError("PostgreSQL runtime connection is not available")
        with inner.cursor() as cur:
            cur.execute(
                """
                INSERT INTO bot_settings (key, value)
                VALUES (%s, %s)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
                """,
                (key, value),
            )
        con.commit()
        con.close()
        return
    cur = con.cursor()
    cur.execute("SELECT 1 FROM bot_settings WHERE key=?", (key,))
    if cur.fetchone():
        cur.execute("UPDATE bot_settings SET value=? WHERE key=?", (value, key))
    else:
        cur.execute("INSERT INTO bot_settings (key, value) VALUES (?, ?)", (key, value))
    con.commit()
    con.close()


def get_setting_bool(key: str, default: bool = False) -> bool:
    raw_value = (get_setting(key, "1" if default else "0") or "").strip().lower()
    return raw_value not in {"0", "false", "no", ""}


def parse_telegram_authorized_ids(raw_value: str) -> List[int]:
    values: List[int] = []
    seen = set()
    text = str(raw_value or "")
    for chunk in re.split(r"[^0-9]+", text):
        if not chunk:
            continue
        try:
            parsed = int(chunk)
        except Exception:
            continue
        if parsed <= 0 or parsed in seen:
            continue
        seen.add(parsed)
        values.append(parsed)
    return values


def get_telegram_authorized_ids() -> List[int]:
    return parse_telegram_authorized_ids(get_setting("telegram_authorized_ids", "") or "")


def sync_telegram_authorized_ids(raw_value: str) -> List[int]:
    ids = parse_telegram_authorized_ids(raw_value)
    normalized = ",".join(str(value) for value in ids)
    set_setting("telegram_authorized_ids", normalized)
    for user_id in ids:
        existing = get_bot_user(user_id)
        if existing:
            set_user_active(user_id, True)
            if existing[2] != "admin":
                update_user_role(user_id, "admin")
    return ids


def get_currency() -> str:
    return (get_setting("currency", DEFAULT_CURRENCY) or DEFAULT_CURRENCY).strip() or DEFAULT_CURRENCY


def email_notifications_enabled() -> bool:
    return get_setting_bool("email_enabled", DEFAULT_EMAIL_ENABLED)


def get_invoice_template() -> str:
    return get_setting("invoice_template", DEFAULT_INVOICE_TEMPLATE) or DEFAULT_INVOICE_TEMPLATE


def get_reminder_template() -> str:
    return get_setting("reminder_template", DEFAULT_REMINDER_TEMPLATE) or DEFAULT_REMINDER_TEMPLATE


def format_currency(amount) -> str:
    try:
        numeric = float(amount)
    except Exception:
        numeric = 0.0
    if numeric.is_integer():
        value_text = str(int(numeric))
    else:
        value_text = f"{numeric:.2f}".rstrip("0").rstrip(".")
    return f"{value_text} {get_currency()}"


def get_store_name() -> str:
    return get_setting("store_name", STORE_NAME) or STORE_NAME


def get_store_logo_path() -> str:
    return (get_setting("store_logo_path", "") or "").strip()


def get_store_email() -> str:
    return (get_setting("store_email", "") or "").strip()


def get_notification_email() -> str:
    value = (get_setting("notification_email", "") or "").strip()
    return value


def get_sender_email() -> str:
    value = (get_setting("sender_email", "") or "").strip()
    return value


def get_sender_name() -> str:
    value = (get_setting("sender_name", "") or "").strip()
    return value or get_store_name()


def get_store_use_global_email() -> bool:
    return get_setting_bool("use_global_email", False)


def get_store_smtp_host() -> str:
    return (get_setting("smtp_host", "") or "").strip()


def get_store_smtp_port() -> str:
    return (get_setting("smtp_port", "") or "").strip()


def get_store_smtp_username() -> str:
    return (get_setting("smtp_username", "") or "").strip()


def get_store_smtp_password() -> str:
    return (get_setting("smtp_password", "") or "").strip()


def get_store_smtp_use_tls() -> str:
    return (get_setting("smtp_use_tls", "") or "").strip()


def get_store_timezone() -> str:
    return (get_setting("timezone_name", "Asia/Aden") or "Asia/Aden").strip() or "Asia/Aden"


def get_store_locale() -> str:
    return (get_setting("locale_code", "ar_YE") or "ar_YE").strip() or "ar_YE"


def get_contact_phone() -> str:
    return (get_setting("contact_phone", "") or "").strip()


def get_contact_whatsapp() -> str:
    return (get_setting("contact_whatsapp", "") or "").strip()


def get_invoice_footer() -> str:
    return (get_setting("invoice_footer", "") or "").strip()


def get_default_price() -> float:
    raw_value = (get_setting("default_price", str(DEFAULT_PRICE)) or str(DEFAULT_PRICE)).strip()
    try:
        return float(raw_value)
    except Exception:
        return float(DEFAULT_PRICE)


def get_team_max_seats() -> int:
    return int(get_setting("team_max_seats", str(TEAM_MAX_SEATS)) or TEAM_MAX_SEATS)


def get_alert_lead_days() -> int:
    return int(get_setting("alert_lead_days", str(ALERT_LEAD_DAYS)) or ALERT_LEAD_DAYS)


def get_duration_options() -> List[int]:
    raw_value = get_setting("duration_options", ",".join(str(value) for value in DEFAULT_DURATION_OPTIONS)) or ""
    values = []
    for item in raw_value.split(","):
        item = item.strip()
        if item.isdigit():
            values.append(int(item))
    return values or list(DEFAULT_DURATION_OPTIONS)


def list_services(active_only: bool = True, team_only: Optional[bool] = None):
    con = get_conn()
    cur = con.cursor()
    query = "SELECT key, label, is_team_service, is_active FROM services"
    conditions = []
    params = []
    if active_only:
        conditions.append("is_active=1")
    if team_only is not None:
        conditions.append("is_team_service=?")
        params.append(1 if team_only else 0)
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    query += " ORDER BY label COLLATE NOCASE ASC"
    cur.execute(query, params)
    rows = cur.fetchall()
    con.close()
    return rows


def get_service_label(service_key: str) -> str:
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT label FROM services WHERE key=?", (service_key,))
    row = cur.fetchone()
    con.close()
    if row:
        return row[0]
    return SERVICE_LABEL_BY_KEY.get(service_key, service_key)


def add_service_option(label: str, is_team_service: bool):
    base_key = slugify_service_key(label)
    key = base_key
    con = get_conn()
    cur = con.cursor()
    suffix = 2
    while True:
        cur.execute("SELECT 1 FROM services WHERE key=?", (key,))
        if not cur.fetchone():
            break
        key = f"{base_key}_{suffix}"
        suffix += 1
    cur.execute(
        "INSERT INTO services (key, label, is_team_service, is_active) VALUES (?, ?, ?, 1)",
        (key, label, 1 if is_team_service else 0),
    )
    con.commit()
    con.close()
    return key


def remove_service_option(service_key: str):
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT COUNT(*) FROM teams WHERE service_type=?", (service_key,))
    teams_count = int(cur.fetchone()[0] or 0)
    cur.execute("SELECT COUNT(*) FROM members WHERE service_key=?", (service_key,))
    members_count = int(cur.fetchone()[0] or 0)
    if teams_count or members_count:
        con.close()
        raise ValueError("لا يمكن حذف الخدمة لأنها مستخدمة داخل الفرق أو الأعضاء.")
    cur.execute("DELETE FROM services WHERE key=?", (service_key,))
    con.commit()
    con.close()


def set_service_option_active(service_key: str, is_active: bool):
    con = get_conn()
    cur = con.cursor()
    cur.execute("UPDATE services SET is_active=? WHERE key=?", (1 if is_active else 0, service_key))
    con.commit()
    con.close()


def update_service_option_label(service_key: str, label: str):
    normalized_label = str(label or "").strip()
    if not normalized_label:
        raise ValueError("اسم الخدمة مطلوب.")
    con = get_conn()
    cur = con.cursor()
    cur.execute("UPDATE services SET label=? WHERE key=?", (normalized_label, service_key))
    con.commit()
    con.close()


def list_service_usage_counts() -> Dict[str, Dict[str, int]]:
    con = get_conn()
    cur = con.cursor()
    usage: Dict[str, Dict[str, int]] = {}
    cur.execute("SELECT service_type, COUNT(*) FROM teams WHERE COALESCE(service_type, '') != '' GROUP BY service_type")
    for service_key, count in cur.fetchall():
        key = str(service_key or "").strip()
        if not key:
            continue
        usage.setdefault(key, {"teams": 0, "members": 0, "total": 0})
        usage[key]["teams"] = int(count or 0)
    cur.execute("SELECT service_key, COUNT(*) FROM members WHERE COALESCE(service_key, '') != '' GROUP BY service_key")
    for service_key, count in cur.fetchall():
        key = str(service_key or "").strip()
        if not key:
            continue
        usage.setdefault(key, {"teams": 0, "members": 0, "total": 0})
        usage[key]["members"] = int(count or 0)
    con.close()
    for item in usage.values():
        item["total"] = int(item.get("teams", 0)) + int(item.get("members", 0))
    return usage


def list_payment_method_options(active_only: bool = True):
    con = get_conn()
    cur = con.cursor()
    query = "SELECT name, is_active FROM payment_methods"
    if active_only:
        query += " WHERE is_active=1"
    query += " ORDER BY name COLLATE NOCASE ASC"
    cur.execute(query)
    rows = cur.fetchall()
    con.close()
    return rows


def add_payment_method_option(name: str):
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        INSERT INTO payment_methods (name, is_active)
        VALUES (?, 1)
        ON CONFLICT(name) DO UPDATE SET is_active=1
        """,
        (name,),
    )
    con.commit()
    con.close()


def remove_payment_method_option(name: str):
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT COUNT(*) FROM members WHERE payment_method=?", (name,))
    members_count = int(cur.fetchone()[0] or 0)
    cur.execute("SELECT COUNT(*) FROM income_entries WHERE payment_method=?", (name,))
    income_count = int(cur.fetchone()[0] or 0)
    cur.execute("SELECT COUNT(*) FROM invoice_records WHERE payment_method=?", (name,))
    invoices_count = int(cur.fetchone()[0] or 0)
    if members_count or income_count or invoices_count:
        con.close()
        raise ValueError("لا يمكن حذف طريقة الدفع لأنها مستخدمة في بيانات موجودة.")
    cur.execute("DELETE FROM payment_methods WHERE name=?", (name,))
    con.commit()
    con.close()


def set_payment_method_option_active(name: str, is_active: bool):
    con = get_conn()
    cur = con.cursor()
    cur.execute("UPDATE payment_methods SET is_active=? WHERE name=?", (1 if is_active else 0, name))
    con.commit()
    con.close()


def rename_payment_method_option(current_name: str, new_name: str):
    normalized_current = str(current_name or "").strip()
    normalized_new = str(new_name or "").strip()
    if not normalized_current or not normalized_new:
        raise ValueError("اسم طريقة الدفع مطلوب.")
    if normalized_current == normalized_new:
        return
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT 1 FROM payment_methods WHERE name=?", (normalized_new,))
    if cur.fetchone():
        con.close()
        raise ValueError("طريقة الدفع موجودة بالفعل.")
    cur.execute("UPDATE payment_methods SET name=? WHERE name=?", (normalized_new, normalized_current))
    cur.execute("UPDATE members SET payment_method=? WHERE payment_method=?", (normalized_new, normalized_current))
    cur.execute("UPDATE income_entries SET payment_method=? WHERE payment_method=?", (normalized_new, normalized_current))
    cur.execute("UPDATE invoice_records SET payment_method=? WHERE payment_method=?", (normalized_new, normalized_current))
    con.commit()
    con.close()


def list_payment_method_usage_counts() -> Dict[str, Dict[str, int]]:
    con = get_conn()
    cur = con.cursor()
    usage: Dict[str, Dict[str, int]] = {}
    queries = [
        ("members", "SELECT payment_method, COUNT(*) FROM members WHERE COALESCE(payment_method, '') != '' GROUP BY payment_method"),
        ("income_entries", "SELECT payment_method, COUNT(*) FROM income_entries WHERE COALESCE(payment_method, '') != '' GROUP BY payment_method"),
        ("invoice_records", "SELECT payment_method, COUNT(*) FROM invoice_records WHERE COALESCE(payment_method, '') != '' GROUP BY payment_method"),
    ]
    for field, query in queries:
        cur.execute(query)
        for method_name, count in cur.fetchall():
            key = str(method_name or "").strip()
            if not key:
                continue
            usage.setdefault(key, {"members": 0, "income_entries": 0, "invoice_records": 0, "total": 0})
            usage[key][field] = int(count or 0)
    con.close()
    for item in usage.values():
        item["total"] = int(item.get("members", 0)) + int(item.get("income_entries", 0)) + int(item.get("invoice_records", 0))
    return usage


def list_contact_method_options(active_only: bool = True):
    items = _load_contact_method_catalog()
    if active_only:
        items = [item for item in items if int(item.get("is_active", 1) or 0) == 1]
    items.sort(key=lambda item: str(item.get("label") or "").lower())
    return [
        (item["key"], item["label"], int(item.get("is_active", 1) or 0))
        for item in items
    ]


def get_contact_method_label(contact_key: str) -> str:
    normalized_key = str(contact_key or "").strip()
    if not normalized_key:
        return "-"
    for key, label, _is_active in list_contact_method_options(active_only=False):
        if key == normalized_key:
            return label
    return CONTACT_METHODS.get(normalized_key, normalized_key)


def add_contact_method_option(label: str) -> str:
    normalized_label = str(label or "").strip()
    if not normalized_label:
        raise ValueError("اسم طريقة التواصل مطلوب.")
    items = _load_contact_method_catalog()
    base_key = slugify_service_key(normalized_label)
    key = base_key
    existing_keys = {str(item.get("key") or "").strip() for item in items}
    suffix = 2
    while key in existing_keys:
        key = f"{base_key}_{suffix}"
        suffix += 1
    items.append({
        "key": key,
        "label": normalized_label,
        "is_active": 1,
    })
    items.sort(key=lambda item: str(item.get("label") or "").lower())
    _persist_contact_method_catalog(items)
    return key


def remove_contact_method_option(contact_key: str):
    normalized_key = str(contact_key or "").strip()
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT COUNT(*) FROM members WHERE contact_method=?", (normalized_key,))
    members_count = int(cur.fetchone()[0] or 0)
    con.close()
    if members_count:
        raise ValueError("لا يمكن حذف طريقة التواصل لأنها مستخدمة في بيانات موجودة.")
    items = _load_contact_method_catalog()
    filtered_items = [item for item in items if str(item.get("key") or "").strip() != normalized_key]
    if len(filtered_items) != len(items):
        _persist_contact_method_catalog(filtered_items)


def set_contact_method_option_active(contact_key: str, is_active: bool):
    normalized_key = str(contact_key or "").strip()
    items = _load_contact_method_catalog()
    changed = False
    for item in items:
        if str(item.get("key") or "").strip() != normalized_key:
            continue
        item["is_active"] = 1 if is_active else 0
        changed = True
        break
    if changed:
        _persist_contact_method_catalog(items)


def update_contact_method_option_label(contact_key: str, label: str):
    normalized_key = str(contact_key or "").strip()
    normalized_label = str(label or "").strip()
    if not normalized_key or not normalized_label:
        raise ValueError("اسم طريقة التواصل مطلوب.")
    items = _load_contact_method_catalog()
    changed = False
    for item in items:
        if str(item.get("key") or "").strip() != normalized_key:
            continue
        item["label"] = normalized_label
        changed = True
        break
    if changed:
        items.sort(key=lambda item: str(item.get("label") or "").lower())
        _persist_contact_method_catalog(items)


def list_contact_method_usage_counts() -> Dict[str, Dict[str, int]]:
    con = get_conn()
    cur = con.cursor()
    usage: Dict[str, Dict[str, int]] = {}
    cur.execute(
        "SELECT contact_method, COUNT(*) FROM members WHERE COALESCE(contact_method, '') != '' GROUP BY contact_method"
    )
    for contact_key, count in cur.fetchall():
        key = str(contact_key or "").strip()
        if not key:
            continue
        usage[key] = {
            "members": int(count or 0),
            "total": int(count or 0),
        }
    con.close()
    return usage

# ==========================================
# 🛠️ دوال المساعدة (CRUD Helpers)
# ==========================================

# --- الفرق ---

def add_team(name: str, created_at: date, ends_at: Optional[date] = None, notes: str = "", service_type: Optional[str] = None, team_cost: Optional[float] = None, supplier_id: Optional[int] = None) -> int:
    if not ends_at:
        ends_at = created_at + timedelta(days=30)
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        "INSERT INTO teams (name, created_at, ends_at, notes, service_type, team_cost, supplier_id) VALUES (?,?,?,?,?,?,?)",
        (name, created_at.isoformat(), ends_at.isoformat(), notes, service_type, team_cost, supplier_id)
    )
    team_id = cur.lastrowid
    con.commit()
    con.close()
    return team_id


def create_team_with_cost(
    *,
    name: str,
    created_at: date,
    ends_at: Optional[date] = None,
    notes: str = "",
    service_type: Optional[str] = None,
    team_cost: Optional[float] = None,
    supplier_id: Optional[int] = None,
    admin_id: int,
    admin_name: str,
    allow_negative_balance: bool = False,
) -> int:
    normalized_cost = round(float(team_cost or 0), 2)
    if normalized_cost < 0:
        raise ValueError("invalid_withdrawal_amount")
    if not ends_at:
        ends_at = created_at + timedelta(days=30)
    if normalized_cost > 0 and not allow_negative_balance and normalized_cost > available_balance_for_withdrawal():
        raise ValueError("insufficient_balance")

    service_label = get_service_label(service_type or "") if service_type else "-"
    reason = f"شراء فريق {service_label} للفريق ({name})"

    con = get_conn()
    cur = con.cursor()
    try:
        cur.execute(
            "INSERT INTO teams (name, created_at, ends_at, notes, service_type, team_cost, supplier_id) VALUES (?,?,?,?,?,?,?)",
            (name, created_at.isoformat(), ends_at.isoformat(), notes, service_type, normalized_cost if normalized_cost > 0 else None, supplier_id),
        )
        team_id = int(cur.lastrowid or 0)
        if normalized_cost > 0:
            cur.execute(
                """
                INSERT INTO withdrawals (amount, reason, admin_id, admin_name, created_at)
                VALUES (?,?,?,?,?)
                """,
                (
                    normalized_cost,
                    f"{reason} #{team_id}",
                    admin_id,
                    admin_name,
                    datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds"),
                ),
            )
        con.commit()
        return team_id
    except Exception:
        try:
            con.rollback()
        except Exception:
            pass
        raise
    finally:
        con.close()

def list_teams_by_service(service_type: str):
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        "SELECT id, name, created_at, ends_at FROM teams WHERE service_type=? ORDER BY id DESC",
        (service_type,)
    )
    rows = cur.fetchall()
    con.close()
    return rows

def get_or_create_other_team(service_key: str) -> int:
    """إيجاد أو إنشاء فريق 'أخرى' للخدمات الفردية"""
    label = get_service_label(service_key)
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        "SELECT id FROM teams WHERE service_type=? AND notes='OTHER'",
        (service_key,)
    )
    row = cur.fetchone()
    if row:
        tid = row[0]
        con.close()
        return tid

    today = date.today()
    ends = today + timedelta(days=30)
    name = f"أخرى - {label}"
    cur.execute(
        "INSERT INTO teams (name, created_at, ends_at, notes, service_type, team_cost) VALUES (?,?,?,?,?,?)",
        (name, today.isoformat(), ends.isoformat(), "OTHER", service_key, None)
    )
    tid = cur.lastrowid
    con.commit()
    con.close()
    return tid

def list_teams():
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT id, name, created_at, ends_at FROM teams ORDER BY id DESC")
    rows = cur.fetchall()
    con.close()
    return rows

def get_team(team_id: int):
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT id, name, created_at, ends_at FROM teams WHERE id=?", (team_id,))
    row = cur.fetchone()
    con.close()
    return row

def update_team_dates(team_id: int, created_at: Optional[date]=None, ends_at: Optional[date]=None):
    con = get_conn()
    cur = con.cursor()
    if created_at:
        cur.execute("UPDATE teams SET created_at=? WHERE id=?", (created_at.isoformat(), team_id))
    if ends_at:
        cur.execute("UPDATE teams SET ends_at=? WHERE id=?", (ends_at.isoformat(), team_id))
    con.commit()
    con.close()

def delete_team(
    team_id: int,
    deleted_by_id: Optional[int] = None,
    deleted_by_name: str = "",
    deleted_via: str = "system",
) -> Optional[int]:
    con = get_conn()
    cur = con.cursor()
    snapshot = _team_delete_snapshot(cur, team_id)
    if not snapshot:
        con.close()
        return None
    deleted_item_id = _insert_deleted_item(
        cur,
        entity_type="team",
        entity_id=team_id,
        display_name=snapshot["team"].get("name") or f"#{team_id}",
        payload=snapshot,
        deleted_by_id=deleted_by_id,
        deleted_by_name=deleted_by_name,
        deleted_via=deleted_via,
    )
    cur.execute(
        """
        DELETE FROM income_entries
        WHERE member_id IN (SELECT id FROM members WHERE team_id=?)
        """,
        (team_id,),
    )
    cur.execute(
        """
        DELETE FROM invoice_records
        WHERE member_id IN (SELECT id FROM members WHERE team_id=?)
        """,
        (team_id,),
    )
    # حذف الفريق سيحذف الأعضاء تلقائياً بسبب CASCADE في تعريف الجدول
    cur.execute("DELETE FROM teams WHERE id=?", (team_id,))
    con.commit()
    con.close()
    return deleted_item_id

# --- الأعضاء ---

def add_member(team_id: Optional[int], name: str, email: str, joined_at: date,
               amount: int, payment_method: str, contact_method: Optional[str],
               role: str = "Member", is_trial: int = 0, duration_days: int = 30,
               service_key: Optional[str] = None, initial_collected_amount: Optional[float] = None,
               purchase_cost: Optional[float] = None, supplier_id: Optional[int] = None) -> int:
    con = get_conn()
    cur = con.cursor()
    collected_amount = round(float(initial_collected_amount or 0), 2)
    normalized_purchase_cost = None if purchase_cost is None else round(float(purchase_cost), 2)
    customer_id = _ensure_customer_profile_id(cur, name)
    cur.execute("""
        INSERT INTO members (
            team_id, customer_id, service_key, name, email, joined_at, amount, purchase_cost, collected_amount,
            payment_method, contact_method, role, is_trial, duration_days, supplier_id
        )
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, (
        team_id,
        customer_id,
        service_key,
        name,
        email,
        joined_at.isoformat(),
        amount,
        normalized_purchase_cost,
        collected_amount,
        payment_method,
        contact_method,
        role,
        is_trial,
        duration_days,
        supplier_id,
    ))
    mid = cur.lastrowid
    _finalize_write(con)
    return mid


def set_member_invoice_number(member_id: int, invoice_number: str):
    con = get_conn()
    cur = con.cursor()
    cur.execute("UPDATE members SET invoice_number=? WHERE id=?", (invoice_number, member_id))
    _finalize_write(con)


def mark_member_expiry_notice(member_id: int, ends_at: date):
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        UPDATE members
        SET expiry_notice_sent_for=?, expiry_notice_sent_at=?
        WHERE id=?
        """,
        (ends_at.isoformat(), datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds"), member_id),
    )
    con.commit()
    con.close()

def list_members_by_team(team_id: int):
    con = get_conn()
    cur = con.cursor()
    cur.execute("""
        SELECT id, name, email, joined_at, amount, payment_method, contact_method, role, is_trial, duration_days
        FROM members
        WHERE team_id=?
        ORDER BY id ASC
    """, (team_id,))
    rows = cur.fetchall()
    con.close()
    return rows

def get_member(member_id: int):
    con = get_conn()
    cur = con.cursor()
    cur.execute("""
        SELECT id, team_id, name, email, joined_at, amount, payment_method, contact_method, role, is_trial, duration_days, invoice_number, expiry_notice_sent_for, expiry_notice_sent_at, service_key
        FROM members
        WHERE id=?
    """, (member_id,))
    row = cur.fetchone()
    con.close()
    return row

def update_member(member_id: int, *, name=None, email=None, joined_at=None, amount=None,
                  payment_method=None, role=None, contact_method=None, is_trial=None, duration_days=None, invoice_number=None,
                  expiry_notice_sent_for=None, expiry_notice_sent_at=None, purchase_cost=None):
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT customer_id FROM members WHERE id=?", (member_id,))
    existing_row = cur.fetchone()
    previous_customer_id = int(existing_row[0] or 0) if existing_row else 0
    sets = []
    vals = []
    if name is not None:
        sets.append("name=?"); vals.append(name)
        next_customer_id = _ensure_customer_profile_id(cur, name)
        sets.append("customer_id=?"); vals.append(next_customer_id)
    if email is not None:
        sets.append("email=?"); vals.append(email)
    if joined_at is not None:
        sets.append("joined_at=?"); vals.append(joined_at.isoformat())
    if amount is not None:
        sets.append("amount=?"); vals.append(amount)
    if purchase_cost is not None:
        sets.append("purchase_cost=?"); vals.append(round(float(purchase_cost), 2))
    if payment_method is not None:
        sets.append("payment_method=?"); vals.append(payment_method)
    if role is not None:
        sets.append("role=?"); vals.append(role)
    if contact_method is not None:
        sets.append("contact_method=?"); vals.append(contact_method)
    if is_trial is not None:
        sets.append("is_trial=?"); vals.append(is_trial)
    if duration_days is not None:
        sets.append("duration_days=?"); vals.append(duration_days)
    if invoice_number is not None:
        sets.append("invoice_number=?"); vals.append(invoice_number)
    if expiry_notice_sent_for is not None:
        sets.append("expiry_notice_sent_for=?"); vals.append(expiry_notice_sent_for or None)
    if expiry_notice_sent_at is not None:
        sets.append("expiry_notice_sent_at=?"); vals.append(expiry_notice_sent_at or None)
    
    if not sets:
        con.close()
        return

    vals.append(member_id)
    cur.execute(f"UPDATE members SET {', '.join(sets)} WHERE id=?", vals)
    if name is not None and previous_customer_id:
        current_customer_id = int(next_customer_id or 0)
        if current_customer_id != previous_customer_id:
            _cleanup_customer_profile_if_orphaned(cur, previous_customer_id)
    _finalize_write(con)


def sync_member_sale_amount(member_id: int, new_amount: float):
    normalized_amount = round(float(new_amount or 0), 2)
    if normalized_amount < 0:
        raise ValueError("invalid_member_amount")
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT amount, COALESCE(collected_amount, 0), payment_method, joined_at, COALESCE(is_trial, 0)
        FROM members
        WHERE id=?
        """,
        (member_id,),
    )
    row = cur.fetchone()
    if not row:
        con.close()
        raise ValueError("member_not_found")
    old_amount = round(float(row[0] or 0), 2)
    current_collected = round(float(row[1] or 0), 2)
    payment_method = row[2]
    joined_at = row[3]
    is_trial = int(row[4] or 0)
    renewal_collected = max(round(current_collected - old_amount, 2), 0.0)
    sale_amount = 0.0 if is_trial else normalized_amount
    new_collected = round(renewal_collected + sale_amount, 2)

    cur.execute(
        """
        UPDATE members
        SET amount=?, collected_amount=?
        WHERE id=?
        """,
        (normalized_amount, new_collected, member_id),
    )

    cur.execute(
        """
        SELECT id
        FROM income_entries
        WHERE member_id=? AND source_type='sale'
        ORDER BY id ASC
        """,
        (member_id,),
    )
    sale_rows = cur.fetchall()
    if sale_rows:
        first_id = int(sale_rows[0][0])
        cur.execute(
            "UPDATE income_entries SET amount=?, payment_method=? WHERE id=?",
            (sale_amount, payment_method, first_id),
        )
        for extra_row in sale_rows[1:]:
            cur.execute(
                "UPDATE income_entries SET amount=0, payment_method=? WHERE id=?",
                (payment_method, int(extra_row[0])),
            )
    elif sale_amount > 0:
        cur.execute(
            """
            INSERT INTO income_entries (
                amount, source_type, note, member_id, payment_method, admin_id, admin_name, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sale_amount,
                "sale",
                "member_sale",
                member_id,
                payment_method,
                None,
                None,
                joined_at or datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds"),
            ),
        )

    cur.execute(
        """
        SELECT id
        FROM invoice_records
        WHERE member_id=?
          AND (
              lower(COALESCE(invoice_kind, ''))='sale'
              OR lower(COALESCE(source_context, ''))='member_created'
          )
        ORDER BY created_at ASC, id ASC
        LIMIT 1
        """,
        (member_id,),
    )
    invoice_row = cur.fetchone()
    if invoice_row:
        cur.execute(
            """
            UPDATE invoice_records
            SET amount=?, payment_method=?
            WHERE id=?
            """,
            (normalized_amount, payment_method, int(invoice_row[0])),
        )

    con.commit()
    con.close()


def move_member_to_team(member_id: int, team_id: Optional[int], service_key: Optional[str] = None, supplier_id: Optional[int] = None):
    con = get_conn()
    cur = con.cursor()
    effective_supplier_id = supplier_id if not team_id else None
    cur.execute(
        "UPDATE members SET team_id=?, service_key=COALESCE(?, service_key), supplier_id=? WHERE id=?",
        (team_id, service_key, effective_supplier_id, member_id),
    )
    con.commit()
    con.close()

def delete_member(
    member_id: int,
    deleted_by_id: Optional[int] = None,
    deleted_by_name: str = "",
    deleted_via: str = "system",
) -> Optional[int]:
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT customer_id FROM members WHERE id=?", (member_id,))
    existing_member = cur.fetchone()
    customer_id = int(existing_member[0] or 0) if existing_member else 0
    snapshot = _member_delete_snapshot(cur, member_id)
    if not snapshot:
        con.close()
        return None
    deleted_item_id = _insert_deleted_item(
        cur,
        entity_type="member",
        entity_id=member_id,
        display_name=snapshot["member"].get("name") or f"#{member_id}",
        payload=snapshot,
        deleted_by_id=deleted_by_id,
        deleted_by_name=deleted_by_name,
        deleted_via=deleted_via,
    )
    cur.execute("DELETE FROM income_entries WHERE member_id=?", (member_id,))
    cur.execute("DELETE FROM invoice_records WHERE member_id=?", (member_id,))
    cur.execute("DELETE FROM members WHERE id=?", (member_id,))
    _cleanup_customer_profile_if_orphaned(cur, customer_id)
    con.commit()
    con.close()
    return deleted_item_id


def add_member_collected_amount(member_id: int, amount: float):
    normalized_amount = round(float(amount or 0), 2)
    if normalized_amount <= 0:
        return
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        UPDATE members
        SET collected_amount = COALESCE(collected_amount, 0) + ?
        WHERE id=?
        """,
        (normalized_amount, member_id),
    )
    _finalize_write(con)


def add_member_sale_entry(
    member_id: int,
    amount: float,
    payment_method: Optional[str],
    created_at: Optional[str] = None,
    note: str = "member_sale",
    admin_id: Optional[int] = None,
    admin_name: Optional[str] = None,
):
    return add_income_entry(
        amount=amount,
        source_type="sale",
        note=note,
        member_id=member_id,
        payment_method=payment_method,
        created_at=created_at,
        admin_id=admin_id,
        admin_name=admin_name,
    )

def count_team_members(team_id: int) -> Tuple[int, int, int]:
    """Returns total, admins_count, members_count"""
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT role, COUNT(*) FROM members WHERE team_id=? GROUP BY role", (team_id,))
    rows = cur.fetchall()
    con.close()
    total = sum(r[1] for r in rows)
    admins = sum(r[1] for r in rows if r[0] == "Admin")
    members = total - admins
    return total, admins, members


def available_balance_for_withdrawal(excluding_withdrawal_id: Optional[int] = None) -> float:
    balance = net_balance()
    if excluding_withdrawal_id is None:
        return balance
    existing = get_withdrawal(excluding_withdrawal_id)
    if not existing:
        return balance
    return balance + float(existing[1] or 0)

# --- السحوبات والمالية ---

def add_withdrawal(amount: float, reason: str, admin_id: int, admin_name: str, *, allow_negative_balance: bool = False):
    normalized_amount = round(float(amount or 0), 2)
    if normalized_amount <= 0:
        raise ValueError("invalid_withdrawal_amount")
    normalized_reason = (reason or "").strip()
    if len(normalized_reason) < 2:
        raise ValueError("invalid_withdrawal_reason")
    if not allow_negative_balance and normalized_amount > available_balance_for_withdrawal():
        raise ValueError("insufficient_balance")
    con = get_conn()
    cur = con.cursor()
    cur.execute("""
        INSERT INTO withdrawals (amount, reason, admin_id, admin_name, created_at)
        VALUES (?,?,?,?,?)
    """, (normalized_amount, normalized_reason, admin_id, admin_name, datetime.now(tz=LOCAL_TZ).isoformat()))
    con.commit()
    con.close()


def add_income_entry(
    amount: float,
    source_type: str,
    note: str = "",
    member_id: Optional[int] = None,
    payment_method: Optional[str] = None,
    admin_id: Optional[int] = None,
    admin_name: Optional[str] = None,
    created_at: Optional[str] = None,
):
    normalized_amount = round(float(amount or 0), 2)
    if normalized_amount <= 0:
        raise ValueError("invalid_income_amount")
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        INSERT INTO income_entries (
            amount, source_type, note, member_id, payment_method, admin_id, admin_name, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            normalized_amount,
            source_type,
            note,
            member_id,
            payment_method,
            admin_id,
            admin_name,
            created_at or datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds"),
        ),
    )
    entry_id = cur.lastrowid
    _finalize_write(con)
    return entry_id


def add_member_renewal_payment(
    member_id: int,
    amount: float,
    payment_method: Optional[str],
    admin_id: int,
    admin_name: str,
    duration_days: int,
):
    return add_income_entry(
        amount=amount,
        source_type="renewal",
        note=f"member_id={member_id}, duration_days={duration_days}",
        member_id=member_id,
        payment_method=payment_method,
        admin_id=admin_id,
        admin_name=admin_name,
    )


def add_system_deposit(amount: float, note: str, admin_id: int, admin_name: str):
    return add_income_entry(
        amount=amount,
        source_type="deposit",
        note=note,
        admin_id=admin_id,
        admin_name=admin_name,
    )


def get_deposit_entry(deposit_id: int):
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT id, amount, note, admin_id, admin_name, created_at
        FROM income_entries
        WHERE id=? AND source_type='deposit'
        """,
        (deposit_id,),
    )
    row = cur.fetchone()
    con.close()
    return row


def update_deposit_entry(deposit_id: int, *, amount=None, note=None, admin_id=None, admin_name=None):
    existing = get_deposit_entry(deposit_id)
    if not existing:
        raise ValueError("deposit_not_found")
    con = get_conn()
    cur = con.cursor()
    sets = []
    vals = []
    if amount is not None:
        normalized_amount = round(float(amount or 0), 2)
        if normalized_amount <= 0:
            con.close()
            raise ValueError("invalid_income_amount")
        sets.append("amount=?")
        vals.append(normalized_amount)
    if note is not None:
        normalized_note = (note or "").strip()
        sets.append("note=?")
        vals.append(normalized_note)
    if admin_id is not None:
        sets.append("admin_id=?")
        vals.append(admin_id)
    if admin_name is not None:
        sets.append("admin_name=?")
        vals.append((admin_name or "").strip())
    if not sets:
        con.close()
        return
    vals.append(deposit_id)
    cur.execute(
        f"UPDATE income_entries SET {', '.join(sets)} WHERE id=? AND source_type='deposit'",
        vals,
    )
    con.commit()
    con.close()


def delete_deposit_entry(
    deposit_id: int,
    deleted_by_id: Optional[int] = None,
    deleted_by_name: str = "",
    deleted_via: str = "system",
):
    """يحذف التوريد بعد حفظ لقطة استرجاع في سلة المحذوفات."""
    con = get_conn()
    cur = con.cursor()
    snapshot = _deposit_delete_snapshot(cur, deposit_id)
    if not snapshot:
        con.close()
        return None
    deleted_item_id = _insert_deleted_item(
        cur,
        entity_type="deposit",
        entity_id=deposit_id,
        display_name=f"توريد #{deposit_id}",
        payload=snapshot,
        deleted_by_id=deleted_by_id,
        deleted_by_name=deleted_by_name,
        deleted_via=deleted_via,
    )
    cur.execute("DELETE FROM income_entries WHERE id=? AND source_type='deposit'", (deposit_id,))
    con.commit()
    con.close()
    return deleted_item_id

def find_members_pending_expiry_notice():
    today = date.today()
    con = get_conn()
    cur = con.cursor()
    cur.execute("""
        SELECT
            m.id, m.name, m.email, m.joined_at, m.duration_days, m.invoice_number,
            m.expiry_notice_sent_for, t.name, t.service_type
        FROM members m
        LEFT JOIN teams t ON m.team_id = t.id
    """)
    rows = cur.fetchall()
    con.close()

    pending_rows = []
    alert_days = get_alert_lead_days()
    for member_id, name, email, joined_at, duration_days, invoice_number, sent_for, team_name, service_type in rows:
        if not email:
            continue
        try:
            joined_date = date.fromisoformat(joined_at)
            ends_at = joined_date + timedelta(days=duration_days or 30)
        except Exception:
            continue

        days_left = (ends_at - today).days
        if days_left < 0 or days_left > alert_days:
            continue
        if sent_for == ends_at.isoformat():
            continue

        pending_rows.append(
            (member_id, name, email, team_name, service_type, invoice_number, ends_at, days_left, duration_days or 30)
        )
    return pending_rows


def get_withdrawal(withdrawal_id: int):
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        "SELECT id, amount, reason, admin_id, admin_name, created_at FROM withdrawals WHERE id=?",
        (withdrawal_id,),
    )
    row = cur.fetchone()
    con.close()
    return row


def delete_withdrawal(
    withdrawal_id: int,
    deleted_by_id: Optional[int] = None,
    deleted_by_name: str = "",
    deleted_via: str = "system",
):
    """يحذف السحب بعد حفظ لقطة استرجاع في سلة المحذوفات."""
    con = get_conn()
    cur = con.cursor()
    snapshot = _withdrawal_delete_snapshot(cur, withdrawal_id)
    if not snapshot:
        con.close()
        return None
    deleted_item_id = _insert_deleted_item(
        cur,
        entity_type="withdrawal",
        entity_id=withdrawal_id,
        display_name=f"سحب #{withdrawal_id}",
        payload=snapshot,
        deleted_by_id=deleted_by_id,
        deleted_by_name=deleted_by_name,
        deleted_via=deleted_via,
    )
    cur.execute("DELETE FROM withdrawals WHERE id=?", (withdrawal_id,))
    con.commit()
    con.close()
    return deleted_item_id


def query_members_page(
    *,
    team_id: str = "",
    service_key: str = "",
    status: str = "",
    is_trial: str = "",
    search_text: str = "",
    page: int = 1,
    per_page: int = 25,
    alert_days: Optional[int] = None,
) -> Dict[str, Any]:
    today_iso = date.today().isoformat()
    alert_value = alert_days if alert_days is not None else get_alert_lead_days()
    end_expr = "date(m.joined_at, printf('+%s day', COALESCE(m.duration_days, 30)))"
    trial_filter = (is_trial or "").strip().lower()
    conditions: List[str] = []
    params: List[Any] = []
    if team_id:
        conditions.append("m.team_id = ?")
        params.append(int(team_id))
    if service_key:
        conditions.append("t.service_type = ?")
        params.append(service_key)
    if trial_filter in {"yes", "1", "true", "trial"}:
        conditions.append("COALESCE(m.is_trial, 0) = 1")
    elif trial_filter == "unpaid":
        conditions.append("(COALESCE(m.is_trial, 0) = 1 OR COALESCE(m.amount, 0) > COALESCE(m.collected_amount, 0))")
    elif trial_filter in {"no", "0", "false", "paid"}:
        conditions.append("COALESCE(m.is_trial, 0) = 0")
    if status == "expired":
        conditions.append(f"{end_expr} < ?")
        params.append(today_iso)
    elif status == "warning":
        conditions.append(f"{end_expr} >= ? AND (julianday({end_expr}) - julianday(?)) <= ?")
        params.extend([today_iso, today_iso, alert_value])
    elif status == "active":
        conditions.append(f"{end_expr} >= ? AND (julianday({end_expr}) - julianday(?)) > ?")
        params.extend([today_iso, today_iso, alert_value])
    search_value = (search_text or "").strip()
    if search_value:
        like_value = f"%{search_value.lower()}%"
        conditions.append(
            """
            (
                lower(m.name) LIKE ?
                OR lower(m.email) LIKE ?
                OR lower(COALESCE(t.name, '')) LIKE ?
                OR lower(COALESCE(s.label, '')) LIKE ?
                OR lower(COALESCE(m.invoice_number, '')) LIKE ?
                OR CAST(m.id AS TEXT) LIKE ?
            )
            """
        )
        params.extend([like_value, like_value, like_value, like_value, like_value, like_value])
    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    count_sql = f"""
        SELECT COUNT(*)
        FROM members m
        LEFT JOIN teams t ON t.id = m.team_id
        LEFT JOIN services s ON s.key = t.service_type
        {where_sql}
    """
    page = max(page, 1)
    per_page = max(per_page, 1)
    offset = (page - 1) * per_page
    query_sql = f"""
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
            COALESCE(m.customer_id, 0) AS customer_id,
            t.id AS team_id,
            t.name AS team_name,
            COALESCE(s.label, '-') AS service_label,
            COALESCE(m.service_key, t.service_type, '') AS service_key,
            COALESCE(t.team_cost, 0) AS team_cost,
            COALESCE(m.purchase_cost, 0) AS purchase_cost,
            COALESCE(tmc.member_count, 0) AS team_member_count,
            COALESCE(m.supplier_id, 0) AS direct_supplier_id,
            COALESCE(ms.name, '') AS direct_supplier_name,
            COALESCE(t.supplier_id, 0) AS team_supplier_id,
            COALESCE(ts.name, '') AS team_supplier_name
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
        {where_sql}
        ORDER BY m.id DESC
        LIMIT ? OFFSET ?
    """
    con = get_conn()
    cur = con.cursor()
    cur.execute(count_sql, tuple(params))
    total = int(cur.fetchone()[0] or 0)
    cur.execute(query_sql, tuple(params + [per_page, offset]))
    rows = cur.fetchall()
    con.close()
    return {"rows": rows, "total": total, "page": page, "per_page": per_page}


def fetch_member_row(member_id: int) -> Optional[Tuple[Any, ...]]:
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
            COALESCE(m.customer_id, 0) AS customer_id,
            t.id AS team_id,
            t.name AS team_name,
            COALESCE(s.label, '-') AS service_label,
            COALESCE(m.service_key, t.service_type, '') AS service_key,
            COALESCE(t.team_cost, 0) AS team_cost,
            COALESCE(m.purchase_cost, 0) AS purchase_cost,
            COALESCE(tmc.member_count, 0) AS team_member_count,
            COALESCE(m.supplier_id, 0) AS direct_supplier_id,
            COALESCE(ms.name, '') AS direct_supplier_name,
            COALESCE(t.supplier_id, 0) AS team_supplier_id,
            COALESCE(ts.name, '') AS team_supplier_name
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
        WHERE m.id=?
        """,
        (member_id,),
    )
    row = cur.fetchone()
    con.close()
    return row


def query_teams_page(
    *,
    service_key: str = "",
    status: str = "",
    search_text: str = "",
    page: int = 1,
    per_page: int = 25,
) -> Dict[str, Any]:
    today_iso = date.today().isoformat()
    conditions: List[str] = []
    params: List[Any] = []
    if service_key:
        conditions.append("t.service_type = ?")
        params.append(service_key)
    if status == "active":
        conditions.append("date(t.ends_at) >= ?")
        params.append(today_iso)
    elif status == "expired":
        conditions.append("date(t.ends_at) < ?")
        params.append(today_iso)
    search_value = (search_text or "").strip()
    if search_value:
        like_value = f"%{search_value.lower()}%"
        conditions.append(
            """
            (
                lower(t.name) LIKE ?
                OR lower(COALESCE(s.label, '')) LIKE ?
                OR lower(COALESCE(t.notes, '')) LIKE ?
                OR CAST(t.id AS TEXT) LIKE ?
            )
            """
        )
        params.extend([like_value, like_value, like_value, like_value])
    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    count_sql = f"SELECT COUNT(*) FROM teams t LEFT JOIN services s ON s.key = t.service_type {where_sql}"
    page = max(page, 1)
    per_page = max(per_page, 1)
    offset = (page - 1) * per_page
    query_sql = f"""
        SELECT
            t.id, t.name, t.created_at, t.ends_at, COALESCE(t.notes, ''), COALESCE(t.team_cost, 0),
            COALESCE(s.label, '-') AS service_label, COALESCE(t.service_type, '') AS service_key,
            COUNT(m.id) AS members_count,
            COALESCE(t.supplier_id, 0) AS supplier_id,
            COALESCE(sp.name, '') AS supplier_name
        FROM teams t
        LEFT JOIN services s ON s.key = t.service_type
        LEFT JOIN members m ON m.team_id = t.id
        LEFT JOIN suppliers sp ON sp.id = t.supplier_id
        {where_sql}
        GROUP BY t.id, t.name, t.created_at, t.ends_at, t.notes, t.team_cost, s.label, t.service_type, t.supplier_id, sp.name
        ORDER BY t.id DESC
        LIMIT ? OFFSET ?
    """
    con = get_conn()
    cur = con.cursor()
    cur.execute(count_sql, tuple(params))
    total = int(cur.fetchone()[0] or 0)
    cur.execute(query_sql, tuple(params + [per_page, offset]))
    rows = cur.fetchall()
    con.close()
    return {"rows": rows, "total": total, "page": page, "per_page": per_page}


def fetch_team_row(team_id: int) -> Optional[Tuple[Any, ...]]:
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT
            t.id, t.name, t.created_at, t.ends_at, COALESCE(t.notes, ''), COALESCE(t.team_cost, 0),
            COALESCE(s.label, '-') AS service_label, COALESCE(t.service_type, '') AS service_key,
            COUNT(m.id) AS members_count,
            COALESCE(t.supplier_id, 0) AS supplier_id,
            COALESCE(sp.name, '') AS supplier_name
        FROM teams t
        LEFT JOIN services s ON s.key = t.service_type
        LEFT JOIN members m ON m.team_id = t.id
        LEFT JOIN suppliers sp ON sp.id = t.supplier_id
        WHERE t.id=?
        GROUP BY t.id, t.name, t.created_at, t.ends_at, t.notes, t.team_cost, s.label, t.service_type, t.supplier_id, sp.name
        """,
        (team_id,),
    )
    row = cur.fetchone()
    con.close()
    return row


def query_finance_operations_page(
    *,
    op_type: str = "",
    search_text: str = "",
    page: int = 1,
    per_page: int = 25,
) -> Dict[str, Any]:
    conditions: List[str] = []
    params: List[Any] = []
    if op_type:
        conditions.append("kind = ?")
        params.append(op_type)
    search_value = (search_text or "").strip()
    if search_value:
        like_value = f"%{search_value.lower()}%"
        conditions.append(
            """
            (
                lower(op_id) LIKE ?
                OR lower(COALESCE(kind_label, '')) LIKE ?
                OR lower(COALESCE(source_type, '')) LIKE ?
                OR lower(CAST(amount AS TEXT)) LIKE ?
                OR lower(COALESCE(note, '')) LIKE ?
                OR lower(COALESCE(admin_name, '')) LIKE ?
                OR lower(CAST(admin_id AS TEXT)) LIKE ?
            )
            """
        )
        params.extend([like_value, like_value, like_value, like_value, like_value, like_value, like_value])
    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    union_sql = """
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
    """
    page = max(page, 1)
    per_page = max(per_page, 1)
    offset = (page - 1) * per_page
    count_sql = f"SELECT COUNT(*) FROM ({union_sql}) ops {where_sql}"
    query_sql = f"SELECT * FROM ({union_sql}) ops {where_sql} ORDER BY created_at DESC LIMIT ? OFFSET ?"
    con = get_conn()
    cur = con.cursor()
    cur.execute(count_sql, tuple(params))
    total = int(cur.fetchone()[0] or 0)
    cur.execute(query_sql, tuple(params + [per_page, offset]))
    rows = cur.fetchall()
    con.close()
    return {"rows": rows, "total": total, "page": page, "per_page": per_page}


def _ensure_activity_source_context_column(con, cur) -> None:
    if is_pg_runtime_connection(con):
        cur.execute("ALTER TABLE activity_logs ADD COLUMN IF NOT EXISTS source_context TEXT NOT NULL DEFAULT 'bot'")
        con.commit()
        return
    try:
        cur.execute("PRAGMA table_info(activity_logs)")
        columns = {str(row[1]) for row in cur.fetchall()}
        if "source_context" not in columns:
            cur.execute("ALTER TABLE activity_logs ADD COLUMN source_context TEXT NOT NULL DEFAULT 'bot'")
            con.commit()
    except sqlite3.OperationalError:
        return


def infer_activity_source_context(source_context: str = "", action_key: str = "", details: str = "") -> str:
    normalized = str(source_context or "").strip().lower()
    if normalized == "web":
        return "web"
    action_value = str(action_key or "").strip().lower()
    details_value = str(details or "").strip().lower()
    if action_value.startswith("web_") or "from_web" in details_value or "via_account_security" in details_value:
        return "web"
    return "bot"


def query_activity_logs_page(
    *,
    action_filter: str = "",
    user_filter: str = "",
    source_filter: str = "",
    sort_by: str = "newest",
    page: int = 1,
    per_page: int = 30,
) -> Dict[str, Any]:
    conditions: List[str] = []
    params: List[Any] = []
    if action_filter:
        conditions.append("action_key = ?")
        params.append(action_filter)
    if user_filter:
        conditions.append("COALESCE(CAST(user_id AS TEXT), '') LIKE ?")
        params.append(f"%{user_filter}%")
    normalized_source_filter = str(source_filter or "").strip().lower()
    if normalized_source_filter in {"web", "bot"}:
        inferred_web_sql = """
        (
            LOWER(COALESCE(source_context, '')) = 'web'
            OR SUBSTR(LOWER(COALESCE(action_key, '')), 1, 4) = 'web_'
            OR LOWER(COALESCE(details, '')) LIKE ?
            OR LOWER(COALESCE(details, '')) LIKE ?
        )
        """
        if normalized_source_filter == "web":
            conditions.append(inferred_web_sql)
        else:
            conditions.append(f"NOT {inferred_web_sql}")
        params.extend(["%from_web%", "%via_account_security%"])
    where_sql = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    normalized_sort = str(sort_by or "").strip().lower()
    order_sql = {
        "oldest": "ORDER BY id ASC",
        "user_asc": "ORDER BY LOWER(COALESCE(user_name, '')) ASC, id DESC",
        "action_asc": "ORDER BY LOWER(COALESCE(action_key, '')) ASC, id DESC",
    }.get(normalized_sort, "ORDER BY id DESC")
    page = max(page, 1)
    per_page = max(per_page, 1)
    offset = (page - 1) * per_page
    con = get_conn()
    cur = con.cursor()
    _ensure_activity_source_context_column(con, cur)
    cur.execute(f"SELECT COUNT(*) FROM activity_logs {where_sql}", tuple(params))
    total = int(cur.fetchone()[0] or 0)
    rows = _fetch_all_dicts(
        cur,
        f"""
        SELECT id, user_id, user_name, action_key, entity_type, entity_id, details, source_context, created_at
        FROM activity_logs
        {where_sql}
        {order_sql}
        LIMIT ? OFFSET ?
        """,
        tuple(params + [per_page, offset]),
    )
    action_options = [row["action_key"] for row in _fetch_all_dicts(cur, "SELECT DISTINCT action_key FROM activity_logs ORDER BY action_key ASC")]
    user_options = [str(row["user_id"]) for row in _fetch_all_dicts(cur, "SELECT DISTINCT user_id FROM activity_logs WHERE user_id IS NOT NULL ORDER BY user_id DESC")]
    source_options = [
        row["source_context"]
        for row in _fetch_all_dicts(
            cur,
            """
            SELECT DISTINCT LOWER(TRIM(source_context)) AS source_context
            FROM activity_logs
            WHERE TRIM(COALESCE(source_context, '')) IN ('web', 'bot')
            ORDER BY source_context ASC
            """,
        )
    ]
    con.close()
    return {
        "rows": rows,
        "total": total,
        "page": page,
        "per_page": per_page,
        "action_options": action_options,
        "user_options": user_options,
        "source_options": source_options,
    }


def query_deleted_items_page(
    *,
    entity_type: str = "",
    deleted_via: str = "",
    deleted_by: str = "",
    search_text: str = "",
    page: int = 1,
    per_page: int = 20,
) -> Dict[str, Any]:
    conditions = ["restored_at IS NULL"]
    params: List[Any] = []
    if entity_type:
        conditions.append("entity_type = ?")
        params.append(entity_type)
    if deleted_via:
        conditions.append("deleted_via = ?")
        params.append(deleted_via)
    if deleted_by:
        like_value = f"%{deleted_by.strip().lower()}%"
        conditions.append("(lower(COALESCE(deleted_by_name, '')) LIKE ? OR CAST(COALESCE(deleted_by_id, '') AS TEXT) LIKE ?)")
        params.extend([like_value, like_value])
    if search_text:
        like_value = f"%{search_text.strip().lower()}%"
        conditions.append(
            """
            (
                lower(COALESCE(display_name, '')) LIKE ?
                OR lower(COALESCE(entity_type, '')) LIKE ?
                OR lower(COALESCE(deleted_by_name, '')) LIKE ?
                OR lower(COALESCE(deleted_via, '')) LIKE ?
                OR CAST(COALESCE(entity_id, '') AS TEXT) LIKE ?
                OR CAST(COALESCE(deleted_by_id, '') AS TEXT) LIKE ?
            )
            """
        )
        params.extend([like_value, like_value, like_value, like_value, like_value, like_value])
    where_sql = f"WHERE {' AND '.join(conditions)}"
    page = max(page, 1)
    per_page = max(per_page, 1)
    offset = (page - 1) * per_page
    con = get_conn()
    cur = con.cursor()
    try:
        cur.execute(f"SELECT COUNT(*) FROM deleted_items {where_sql}", tuple(params))
        total = int(cur.fetchone()[0] or 0)
        rows = _fetch_all_dicts(
            cur,
            f"""
            SELECT
                id,
                entity_type,
                entity_id,
                display_name,
                deleted_by_id,
                deleted_by_name,
                deleted_via,
                deleted_at,
                restored_at,
                restored_by_id,
                restored_by_name
            FROM deleted_items
            {where_sql}
            ORDER BY id DESC
            LIMIT ? OFFSET ?
            """,
            tuple(params + [per_page, offset]),
        )
    except sqlite3.OperationalError:
        total = 0
        rows = []
    con.close()
    return {"rows": rows, "total": total, "page": page, "per_page": per_page}


def update_withdrawal(withdrawal_id: int, *, amount=None, reason=None, created_at=None):
    existing = get_withdrawal(withdrawal_id)
    if not existing:
        raise ValueError("withdrawal_not_found")
    con = get_conn()
    cur = con.cursor()
    sets = []
    vals = []
    if amount is not None:
        normalized_amount = round(float(amount or 0), 2)
        if normalized_amount <= 0:
            con.close()
            raise ValueError("invalid_withdrawal_amount")
        if normalized_amount > available_balance_for_withdrawal(withdrawal_id):
            con.close()
            raise ValueError("insufficient_balance")
        sets.append("amount=?")
        vals.append(normalized_amount)
    if reason is not None:
        normalized_reason = (reason or "").strip()
        if len(normalized_reason) < 2:
            con.close()
            raise ValueError("invalid_withdrawal_reason")
        sets.append("reason=?")
        vals.append(normalized_reason)
    if created_at is not None:
        normalized_created_at = str(created_at or "").strip()
        if not normalized_created_at:
            con.close()
            raise ValueError("invalid_withdrawal_date")
        sets.append("created_at=?")
        vals.append(normalized_created_at)
    if not sets:
        con.close()
        return
    vals.append(withdrawal_id)
    cur.execute(f"UPDATE withdrawals SET {', '.join(sets)} WHERE id=?", vals)
    con.commit()
    con.close()

def total_members_amount() -> float:
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT SUM(COALESCE(collected_amount, amount, 0)) FROM members")
    val = cur.fetchone()[0] or 0
    con.close()
    return float(val)


def total_income_entries_amount(source_type: Optional[str] = None) -> float:
    con = get_conn()
    cur = con.cursor()
    if source_type:
        cur.execute("SELECT COALESCE(SUM(amount), 0) FROM income_entries WHERE source_type=?", (source_type,))
    else:
        cur.execute("SELECT COALESCE(SUM(amount), 0) FROM income_entries")
    val = cur.fetchone()[0] or 0
    con.close()
    return float(val)


def income_entries_amount_between(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    source_type: Optional[str] = None,
) -> float:
    con = get_conn()
    cur = con.cursor()
    query = "SELECT COALESCE(SUM(amount), 0) FROM income_entries WHERE 1=1"
    params = []
    if source_type:
        query += " AND source_type=?"
        params.append(source_type)
    if start_date:
        query += " AND substr(created_at, 1, 10) >= ?"
        params.append(start_date.isoformat())
    if end_date:
        query += " AND substr(created_at, 1, 10) < ?"
        params.append(end_date.isoformat())
    cur.execute(query, params)
    val = cur.fetchone()[0] or 0
    con.close()
    return float(val)


def total_renewals_amount() -> float:
    return total_income_entries_amount("renewal")


def total_deposits_amount() -> float:
    return total_income_entries_amount("deposit")


def total_sales_amount() -> float:
    return total_income_entries_amount("sale")


def total_income_amount() -> float:
    return total_income_entries_amount()

def total_withdrawals_amount() -> float:
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT SUM(amount) FROM withdrawals")
    val = cur.fetchone()[0] or 0
    con.close()
    return float(val)

def net_balance() -> float:
    return total_income_amount() - total_withdrawals_amount()


def record_invoice(
    *,
    member_id: int,
    invoice_number: str,
    invoice_kind: str,
    amount: float,
    payment_method: Optional[str],
    duration_days: Optional[int],
    period_start: Optional[date],
    period_end: Optional[date],
    email_to: Optional[str],
    file_name: Optional[str],
    source_context: str,
    sent_email: bool,
) -> int:
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        INSERT INTO invoice_records (
            member_id, invoice_number, invoice_kind, amount, payment_method,
            duration_days, period_start, period_end, email_to, file_name,
            source_context, sent_email, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            member_id,
            invoice_number,
            invoice_kind,
            round(float(amount or 0), 2),
            payment_method,
            duration_days,
            period_start.isoformat() if isinstance(period_start, date) else (period_start or None),
            period_end.isoformat() if isinstance(period_end, date) else (period_end or None),
            email_to,
            file_name,
            source_context,
            1 if sent_email else 0,
            _now_iso(),
        ),
    )
    invoice_id = int(cur.lastrowid or 0)
    _finalize_write(con)
    return invoice_id


def update_invoice_record_delivery(
    invoice_number: str,
    *,
    file_name: Optional[str] = None,
    email_to: Optional[str] = None,
    sent_email: Optional[bool] = None,
) -> bool:
    normalized_invoice = str(invoice_number or "").strip()
    if not normalized_invoice:
        return False
    sets = []
    values: list[Any] = []
    if file_name is not None:
        sets.append("file_name=?")
        values.append(file_name)
    if email_to is not None:
        sets.append("email_to=?")
        values.append(email_to)
    if sent_email is not None:
        sets.append("sent_email=?")
        values.append(1 if sent_email else 0)
    if not sets:
        return False

    con = get_conn()
    cur = con.cursor()
    values.append(normalized_invoice)
    cur.execute(
        f"UPDATE invoice_records SET {', '.join(sets)} WHERE invoice_number=?",
        tuple(values),
    )
    updated = cur.rowcount > 0
    _finalize_write(con)
    return updated


def sync_member_sale_invoice_period(member_id: int, joined_at: date, duration_days: int) -> bool:
    period_start = joined_at
    period_end = joined_at + timedelta(days=duration_days or 30)
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT id
        FROM invoice_records
        WHERE member_id=?
          AND (
              lower(COALESCE(invoice_kind, ''))='sale'
              OR lower(COALESCE(source_context, ''))='member_created'
          )
        ORDER BY created_at ASC, id ASC
        LIMIT 1
        """,
        (member_id,),
    )
    row = cur.fetchone()
    if not row:
        con.close()
        return False
    cur.execute(
        """
        UPDATE invoice_records
        SET duration_days=?, period_start=?, period_end=?
        WHERE id=?
        """,
        (
            int(duration_days or 30),
            period_start.isoformat(),
            period_end.isoformat(),
            int(row[0]),
        ),
    )
    updated = cur.rowcount > 0
    _finalize_write(con)
    return updated


def list_member_invoices(member_id: int) -> List[Dict[str, Any]]:
    con = get_conn()
    cur = con.cursor()
    rows = _fetch_all_dicts(
        cur,
        """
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
        WHERE member_id=?
        ORDER BY created_at DESC, id DESC
        """,
        (member_id,),
    )
    con.close()
    return rows


def delete_resend_invoice(member_id: int, invoice_number: str) -> Dict[str, Any]:
    normalized_invoice = str(invoice_number or "").strip()
    if not normalized_invoice:
        return {"deleted": False, "reason": "missing_invoice"}

    con = get_conn()
    cur = con.cursor()
    row = _fetch_one_dict(
        cur,
        """
        SELECT
            id,
            member_id,
            invoice_number,
            invoice_kind,
            file_name,
            source_context
        FROM invoice_records
        WHERE member_id=? AND invoice_number=?
        """,
        (member_id, normalized_invoice),
    )
    if not row:
        con.close()
        return {"deleted": False, "reason": "not_found"}

    invoice_kind = str(row.get("invoice_kind") or "").strip().lower()
    source_context = str(row.get("source_context") or "").strip().lower()
    if invoice_kind != "resend" and source_context != "member_invoice_resend":
        con.close()
        return {"deleted": False, "reason": "not_resend"}

    file_name = str(row.get("file_name") or "").strip()
    cur.execute("DELETE FROM invoice_records WHERE id=?", (int(row["id"]),))
    _finalize_write(con)
    return {
        "deleted": True,
        "invoice_number": normalized_invoice,
        "file_name": file_name,
    }


def soft_delete_resend_invoice(
    member_id: int,
    invoice_number: str,
    deleted_by_id: Optional[int] = None,
    deleted_by_name: str = "",
    deleted_via: str = "system",
) -> Dict[str, Any]:
    normalized_invoice = str(invoice_number or "").strip()
    if not normalized_invoice:
        return {"deleted": False, "reason": "missing_invoice"}

    con = get_conn()
    cur = con.cursor()
    row = _fetch_one_dict(
        cur,
        """
        SELECT *
        FROM invoice_records
        WHERE member_id=? AND invoice_number=?
        """,
        (member_id, normalized_invoice),
    )
    if not row:
        con.close()
        return {"deleted": False, "reason": "not_found"}

    invoice_kind = str(row.get("invoice_kind") or "").strip().lower()
    source_context = str(row.get("source_context") or "").strip().lower()
    if invoice_kind != "resend" and source_context != "member_invoice_resend":
        con.close()
        return {"deleted": False, "reason": "not_resend"}

    deleted_item_id = _insert_deleted_item(
        cur,
        entity_type="invoice_resend",
        entity_id=int(row.get("id") or 0) or None,
        display_name=normalized_invoice,
        payload={"invoice_record": row},
        deleted_by_id=deleted_by_id,
        deleted_by_name=deleted_by_name,
        deleted_via=deleted_via,
    )
    cur.execute("DELETE FROM invoice_records WHERE id=?", (int(row["id"]),))
    if int(cur.rowcount or 0) <= 0:
        con.rollback()
        con.close()
        return {"deleted": False, "reason": "not_found"}
    _finalize_write(con)
    return {
        "deleted": True,
        "invoice_number": normalized_invoice,
        "file_name": str(row.get("file_name") or "").strip(),
        "deleted_item_id": deleted_item_id,
    }


def find_member_by_invoice_number(invoice_number: str) -> Optional[Tuple[Any, ...]]:
    normalized_invoice = (invoice_number or "").strip()
    if not normalized_invoice:
        return None
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT id FROM members WHERE invoice_number=?", (normalized_invoice,))
    row = cur.fetchone()
    if not row:
        cur.execute("SELECT member_id FROM invoice_records WHERE invoice_number=?", (normalized_invoice,))
        row = cur.fetchone()
    con.close()
    if not row:
        return None
    return get_member(int(row[0]))


def list_bot_users(active_only: bool = False):
    con = get_conn()
    cur = con.cursor()
    query = """
        SELECT
            user_id, name, role, is_active, web_username, web_enabled,
            failed_login_attempts, locked_until, created_at, updated_at,
            last_login_at, last_login_ip, password_reset_required, password_changed_at
        FROM bot_users
    """
    params = []
    if active_only:
        query += " WHERE is_active=1"
    query += " ORDER BY role DESC, name COLLATE NOCASE ASC"
    try:
        con.rollback()
    except Exception:
        pass
    cur.execute(query, params)
    rows = cur.fetchall()
    con.close()
    return rows


def get_bot_user(user_id: int):
    con = get_conn()
    cur = con.cursor()
    _reset_connection_state_for_read(con)
    cur.execute(
        """
        SELECT
            user_id, name, role, is_active, web_username, password_hash, web_enabled,
            failed_login_attempts, locked_until, created_at, updated_at,
            last_login_at, last_login_ip, password_reset_required, password_changed_at
        FROM bot_users
        WHERE user_id=?
        """,
        (user_id,),
    )
    row = cur.fetchone()
    con.close()
    return row


def get_web_user_by_username(username: str):
    normalized_username = normalize_web_username(username)
    if not normalized_username:
        return None
    con = get_conn()
    cur = con.cursor()
    _reset_connection_state_for_read(con)
    cur.execute(
        """
        SELECT
            user_id, name, role, is_active, web_username, password_hash, web_enabled,
            failed_login_attempts, locked_until, created_at, updated_at,
            last_login_at, last_login_ip, password_reset_required, password_changed_at
        FROM bot_users
        WHERE web_username=?
        """,
        (normalized_username,),
    )
    row = cur.fetchone()
    con.close()
    return row


def set_web_credentials(
    user_id: int,
    web_username: str,
    password_hash: Optional[str],
    web_enabled: bool = True,
    require_password_change: bool = False,
):
    normalized_username = normalize_web_username(web_username)
    con = get_conn()
    cur = con.cursor()
    if password_hash:
        cur.execute(
            """
            UPDATE bot_users
            SET web_username=?, password_hash=?, web_enabled=?, failed_login_attempts=0, locked_until=NULL,
                password_reset_required=?, password_changed_at=?, updated_at=?
            WHERE user_id=?
            """,
            (
                normalized_username,
                password_hash,
                1 if web_enabled else 0,
                1 if require_password_change else 0,
                _now_iso(),
                _now_iso(),
                user_id,
            ),
        )
    else:
        cur.execute(
            """
            UPDATE bot_users
            SET web_username=?, web_enabled=?, failed_login_attempts=0, locked_until=NULL,
                password_reset_required=?, updated_at=?
            WHERE user_id=?
            """,
            (normalized_username, 1 if web_enabled else 0, 1 if require_password_change else 0, _now_iso(), user_id),
        )
    con.commit()
    con.close()


def set_web_access_enabled(user_id: int, web_enabled: bool):
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        UPDATE bot_users
        SET web_enabled=?, updated_at=?
        WHERE user_id=?
        """,
        (1 if web_enabled else 0, _now_iso(), user_id),
    )
    con.commit()
    con.close()


def register_failed_web_login(user_id: int):
    user = get_bot_user(user_id)
    if not user:
        return
    current_attempts = int(user[7] or 0) + 1
    locked_until = None
    if current_attempts >= WEB_LOGIN_MAX_ATTEMPTS:
        locked_until = (datetime.now(tz=LOCAL_TZ) + timedelta(minutes=WEB_LOGIN_LOCK_MINUTES)).isoformat(timespec="seconds")
        current_attempts = 0
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        UPDATE bot_users
        SET failed_login_attempts=?, locked_until=?, updated_at=?
        WHERE user_id=?
        """,
        (current_attempts, locked_until, _now_iso(), user_id),
    )
    con.commit()
    con.close()


def reset_web_login_failures(user_id: int):
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        UPDATE bot_users
        SET failed_login_attempts=0, locked_until=NULL, updated_at=?
        WHERE user_id=?
        """,
        (_now_iso(), user_id),
    )
    con.commit()
    con.close()


def record_web_login_success(user_id: int, login_ip: str = ""):
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        UPDATE bot_users
        SET failed_login_attempts=0,
            locked_until=NULL,
            last_login_at=?,
            last_login_ip=?,
            updated_at=?
        WHERE user_id=?
        """,
        (_now_iso(), (login_ip or "").strip(), _now_iso(), user_id),
    )
    con.commit()
    con.close()


def authenticate_web_user(username: str, password: str, login_ip: str = ""):
    user = get_web_user_by_username(username)
    if not user:
        return None, "invalid_credentials"
    if not user[3] or not user[6]:
        return None, "web_access_disabled"
    locked_until_raw = user[8]
    if locked_until_raw:
        try:
            locked_until = datetime.fromisoformat(locked_until_raw)
        except Exception:
            locked_until = None
        if locked_until and locked_until > datetime.now(tz=LOCAL_TZ):
            return None, "account_locked"
    if not verify_password(password, user[5]):
        register_failed_web_login(user[0])
        return None, "invalid_credentials"
    record_web_login_success(user[0], login_ip=login_ip)
    refreshed_user = get_web_user_by_username(username)
    return refreshed_user or user, "ok"


def list_admin_choices():
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT user_id, name
        FROM bot_users
        WHERE is_active=1 AND role='admin'
        ORDER BY name COLLATE NOCASE ASC
        """
    )
    rows = cur.fetchall()
    con.close()
    return rows or [(admin_id, str(admin_id)) for admin_id in ADMINS]


def get_user_permissions(user_id: int) -> List[str]:
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        "SELECT permission_key FROM user_permissions WHERE user_id=? AND is_allowed=1 ORDER BY permission_key",
        (user_id,),
    )
    rows = [str(row[0] or "").strip() for row in cur.fetchall()]
    con.close()
    return migrate_legacy_user_permissions(user_id, rows)


def set_user_permission(user_id: int, permission_key: str, allowed: bool):
    normalized_permissions = normalize_permission_keys([permission_key])
    if not normalized_permissions:
        return
    con = get_conn()
    cur = con.cursor()
    for normalized_key in normalized_permissions:
        cur.execute(
            """
            INSERT INTO user_permissions (user_id, permission_key, is_allowed)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id, permission_key) DO UPDATE SET is_allowed=excluded.is_allowed
            """,
            (user_id, normalized_key, 1 if allowed else 0),
        )
    cur.execute(
        "UPDATE bot_users SET updated_at=? WHERE user_id=?",
        (datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds"), user_id),
    )
    con.commit()
    con.close()


def replace_user_permissions(user_id: int, permissions: List[str]):
    normalized_permissions = normalize_permission_keys(permissions or [])
    con = get_conn()
    cur = con.cursor()
    cur.execute("DELETE FROM user_permissions WHERE user_id=?", (user_id,))
    for permission_key in normalized_permissions:
        cur.execute(
            "INSERT INTO user_permissions (user_id, permission_key, is_allowed) VALUES (?, ?, 1)",
            (user_id, permission_key),
        )
    cur.execute(
        "UPDATE bot_users SET updated_at=? WHERE user_id=?",
        (datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds"), user_id),
    )
    con.commit()
    con.close()


def upsert_bot_user(user_id: int, name: str, role: str = "user", is_active: bool = True):
    now_iso = datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds")
    permissions = normalize_permission_keys(DEFAULT_ROLE_PERMISSIONS.get(role, []))
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        INSERT INTO bot_users (user_id, name, role, is_active, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            name=excluded.name,
            role=excluded.role,
            is_active=excluded.is_active,
            updated_at=excluded.updated_at
        """,
        (user_id, name, role, 1 if is_active else 0, now_iso, now_iso),
    )
    cur.execute("DELETE FROM user_permissions WHERE user_id=?", (user_id,))
    for permission_key in permissions:
        cur.execute(
            "INSERT INTO user_permissions (user_id, permission_key, is_allowed) VALUES (?, ?, 1)",
            (user_id, permission_key),
        )
    cur.execute("UPDATE bot_users SET updated_at=? WHERE user_id=?", (now_iso, user_id))
    con.commit()
    con.close()


def _user_delete_snapshot(cur, user_id: int) -> Optional[Dict[str, Any]]:
    user_row = _fetch_one_dict(
        cur,
        """
        SELECT
            user_id,
            name,
            role,
            is_active,
            web_username,
            password_hash,
            web_enabled,
            failed_login_attempts,
            locked_until,
            created_at,
            updated_at
        FROM bot_users
        WHERE user_id=?
        """,
        (user_id,),
    )
    if not user_row:
        return None
    permissions = _fetch_all_dicts(
        cur,
        """
        SELECT user_id, permission_key, is_allowed
        FROM user_permissions
        WHERE user_id=?
        ORDER BY permission_key
        """,
        (user_id,),
    )
    return {"user": user_row, "permissions": permissions}


def delete_bot_user(
    user_id: int,
    deleted_by_id: Optional[int] = None,
    deleted_by_name: str = "",
    deleted_via: str = "system",
):
    if int(user_id) == int(WEB_BOOTSTRAP_USER_ID):
        raise ValueError("cannot_delete_bootstrap_user")
    con = get_conn()
    cur = con.cursor()
    snapshot = _user_delete_snapshot(cur, user_id)
    if not snapshot:
        con.close()
        return None
    user = snapshot["user"]
    if (user.get("role") or "").strip().lower() == "admin":
        cur.execute("SELECT COUNT(*) FROM bot_users WHERE role='admin' AND is_active=1 AND user_id<>?", (user_id,))
        remaining_admins = int(cur.fetchone()[0] or 0)
        if remaining_admins <= 0:
            con.close()
            raise ValueError("cannot_delete_last_admin")
    deleted_item_id = _insert_deleted_item(
        cur,
        entity_type="user",
        entity_id=user_id,
        display_name=user.get("name") or f"#{user_id}",
        payload=snapshot,
        deleted_by_id=deleted_by_id,
        deleted_by_name=deleted_by_name,
        deleted_via=deleted_via,
    )
    cur.execute("DELETE FROM user_permissions WHERE user_id=?", (user_id,))
    cur.execute("DELETE FROM bot_users WHERE user_id=?", (user_id,))
    con.commit()
    con.close()
    return deleted_item_id


def set_user_role(user_id: int, role: str):
    permissions = normalize_permission_keys(DEFAULT_ROLE_PERMISSIONS.get(role, []))
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        "UPDATE bot_users SET role=?, updated_at=? WHERE user_id=?",
        (role, datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds"), user_id),
    )
    con.commit()
    con.close()
    replace_user_permissions(user_id, permissions)


def set_user_active(user_id: int, is_active: bool):
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        "UPDATE bot_users SET is_active=?, updated_at=? WHERE user_id=?",
        (1 if is_active else 0, datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds"), user_id),
    )
    con.commit()
    con.close()


def can_access_bot(user_id: int) -> bool:
    row = get_bot_user(user_id)
    if row:
        return bool(row[3])
    if user_id in get_telegram_authorized_ids():
        return True
    return user_id in ADMINS


def is_admin(user_id: int) -> bool:
    row = get_bot_user(user_id)
    if row:
        return bool(row[3]) and row[2] == "admin"
    if user_id in get_telegram_authorized_ids():
        return True
    return user_id in ADMINS


def has_permission(user_id: int, permission_key: str) -> bool:
    if is_admin(user_id):
        return True
    row = get_bot_user(user_id)
    if not row or not row[3]:
        return False
    return permission_key in get_user_permissions(user_id)


def log_activity(
    user_id: int,
    user_name: str,
    action_key: str,
    entity_type: str = "",
    entity_id: Optional[str] = None,
    details: str = "",
    source_context: str = "bot",
):
    normalized_source = str(source_context or "").strip().lower()
    if normalized_source not in {"bot", "web"}:
        normalized_source = "bot"
    con = get_conn()
    cur = con.cursor()
    _ensure_activity_source_context_column(con, cur)
    cur.execute(
        """
        INSERT INTO activity_logs (user_id, user_name, action_key, entity_type, entity_id, details, source_context, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            user_name,
            action_key,
            entity_type,
            entity_id,
            details,
            normalized_source,
            datetime.now(tz=LOCAL_TZ).isoformat(timespec="seconds"),
        ),
    )
    _prune_activity_logs(cur, keep_last=ACTIVITY_LOG_RETENTION_LIMIT)
    con.commit()
    con.close()


def list_activity_logs(limit: int = 200, include_source_context: bool = False):
    con = get_conn()
    cur = con.cursor()
    try:
        if include_source_context:
            _ensure_activity_source_context_column(con, cur)
        source_select = ", source_context" if include_source_context else ""
        cur.execute(
            f"""
            SELECT id, user_id, user_name, action_key, entity_type, entity_id, details{source_select}, created_at
            FROM activity_logs
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        )
        rows = cur.fetchall()
    except sqlite3.OperationalError:
        rows = []
    con.close()
    return rows


def list_deleted_items(limit: int = 200, entity_type: str = "", include_restored: bool = False) -> List[Dict[str, Any]]:
    con = get_conn()
    cur = con.cursor()
    query = """
        SELECT
            id,
            entity_type,
            entity_id,
            display_name,
            deleted_by_id,
            deleted_by_name,
            deleted_via,
            deleted_at,
            restored_at,
            restored_by_id,
            restored_by_name
        FROM deleted_items
        WHERE 1=1
    """
    params: List[Any] = []
    if entity_type:
        query += " AND entity_type=?"
        params.append(entity_type)
    if not include_restored:
        query += " AND restored_at IS NULL"
    query += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    try:
        rows = _fetch_all_dicts(cur, query, tuple(params))
    except sqlite3.OperationalError:
        rows = []
    con.close()
    return rows


def get_deleted_item(deleted_item_id: int, include_restored: bool = True) -> Optional[Dict[str, Any]]:
    con = get_conn()
    cur = con.cursor()
    query = """
        SELECT
            id,
            entity_type,
            entity_id,
            display_name,
            payload,
            deleted_by_id,
            deleted_by_name,
            deleted_via,
            deleted_at,
            restored_at,
            restored_by_id,
            restored_by_name
        FROM deleted_items
        WHERE id=?
    """
    params: List[Any] = [deleted_item_id]
    if not include_restored:
        query += " AND restored_at IS NULL"
    try:
        row = _fetch_one_dict(cur, query, tuple(params))
    except sqlite3.OperationalError:
        row = None
    con.close()
    return row


def permanently_delete_deleted_item(deleted_item_id: int) -> Tuple[bool, str, str, Optional[int]]:
    con = get_conn()
    cur = con.cursor()
    item = _fetch_one_dict(cur, "SELECT id, entity_type, entity_id, restored_at, payload FROM deleted_items WHERE id=?", (deleted_item_id,))
    if not item:
        con.close()
        return False, "العنصر المحذوف غير موجود.", "", None
    if item.get("restored_at"):
        con.close()
        return False, "لا يمكن حذف عنصر تمت استعادته مسبقًا من هذا العرض.", item.get("entity_type") or "", item.get("entity_id")
    if item.get("entity_type") == "invoice_resend":
        try:
            payload = _decode_deleted_item_payload(item.get("payload"))
        except Exception:
            payload = {}
        invoice_record = payload.get("invoice_record") or {}
        file_name = str(invoice_record.get("file_name") or "").strip()
        if file_name:
            try:
                file_path = (Path(EXPORT_DIR) / Path(file_name).name).resolve()
                export_root = Path(EXPORT_DIR).resolve()
                if export_root in file_path.parents or file_path == export_root:
                    file_path.unlink(missing_ok=True)
            except Exception:
                pass
    cur.execute("DELETE FROM deleted_items WHERE id=?", (deleted_item_id,))
    con.commit()
    con.close()
    return True, "تم حذف العنصر نهائيًا.", item.get("entity_type") or "", item.get("entity_id")


def set_web_password_reset_required(user_id: int, required: bool):
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        UPDATE bot_users
        SET password_reset_required=?, updated_at=?
        WHERE user_id=?
        """,
        (1 if required else 0, _now_iso(), user_id),
    )
    con.commit()
    con.close()


def set_web_password(user_id: int, password_hash: str, require_password_change: bool = False):
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        UPDATE bot_users
        SET password_hash=?, failed_login_attempts=0, locked_until=NULL,
            password_reset_required=?, password_changed_at=?, updated_at=?
        WHERE user_id=?
        """,
        (
            password_hash,
            1 if require_password_change else 0,
            _now_iso(),
            _now_iso(),
            user_id,
        ),
    )
    con.commit()
    con.close()


def restore_deleted_item(
    deleted_item_id: int,
    restored_by_id: Optional[int] = None,
    restored_by_name: str = "",
) -> Tuple[bool, str, str, Optional[int]]:
    con = get_conn()
    cur = con.cursor()
    item = _fetch_one_dict(cur, "SELECT * FROM deleted_items WHERE id=?", (deleted_item_id,))
    if not item:
        con.close()
        return False, "العنصر المحذوف غير موجود.", "", None
    if item.get("restored_at"):
        con.close()
        return False, "تمت استعادة هذا العنصر سابقًا.", item["entity_type"], item.get("entity_id")
    try:
        payload = _decode_deleted_item_payload(item.get("payload"))
    except Exception:
        con.close()
        return False, "بيانات الاستعادة تالفة ولا يمكن استخدامها.", item["entity_type"], item.get("entity_id")

    entity_type = item["entity_type"]
    entity_id = item.get("entity_id")

    try:
        if entity_type == "member":
            member = payload.get("member") or {}
            income_entries = payload.get("income_entries") or []
            invoice_records = payload.get("invoice_records") or []
            member_id = member.get("id")
            team_id = member.get("team_id")
            if not member_id:
                raise ValueError("member_payload_invalid")
            if team_id is not None and not _row_exists(cur, "teams", team_id):
                con.close()
                return False, "تعذر استعادة العضو لأن فريقه الأصلي غير موجود. استعد الفريق أولًا.", entity_type, entity_id
            if _row_exists(cur, "members", member_id):
                con.close()
                return False, "العضو موجود بالفعل ولا يمكن استعادته مرة ثانية.", entity_type, entity_id
            _insert_record(cur, "members", member)
            for entry in income_entries:
                if not _row_exists(cur, "income_entries", entry.get("id")):
                    _insert_record(cur, "income_entries", entry)
            for invoice in invoice_records:
                if not _row_exists(cur, "invoice_records", invoice.get("id")):
                    _insert_record(cur, "invoice_records", invoice)

        elif entity_type == "team":
            team = payload.get("team") or {}
            members = payload.get("members") or []
            income_entries = payload.get("income_entries") or []
            invoice_records = payload.get("invoice_records") or []
            team_id = team.get("id")
            if not team_id:
                raise ValueError("team_payload_invalid")
            if _row_exists(cur, "teams", team_id):
                con.close()
                return False, "الفريق موجود بالفعل ولا يمكن استعادته مرة ثانية.", entity_type, entity_id
            conflicting_member = next((member for member in members if _row_exists(cur, "members", member.get("id"))), None)
            if conflicting_member:
                con.close()
                return False, f"تعذر استعادة الفريق لأن العضو #{conflicting_member.get('id')} موجود بالفعل.", entity_type, entity_id
            _insert_record(cur, "teams", team)
            for member in members:
                _insert_record(cur, "members", member)
            for entry in income_entries:
                if not _row_exists(cur, "income_entries", entry.get("id")):
                    _insert_record(cur, "income_entries", entry)
            for invoice in invoice_records:
                if not _row_exists(cur, "invoice_records", invoice.get("id")):
                    _insert_record(cur, "invoice_records", invoice)

        elif entity_type == "deposit":
            deposit = payload.get("deposit") or {}
            deposit_id = deposit.get("id")
            if not deposit_id:
                raise ValueError("deposit_payload_invalid")
            if _row_exists(cur, "income_entries", deposit_id):
                con.close()
                return False, "عملية التوريد موجودة بالفعل ولا يمكن استعادتها مرة ثانية.", entity_type, entity_id
            _insert_record(cur, "income_entries", deposit)

        elif entity_type == "invoice_resend":
            invoice_record = payload.get("invoice_record") or {}
            invoice_id = invoice_record.get("id")
            if not invoice_id:
                raise ValueError("invoice_payload_invalid")
            if _row_exists(cur, "invoice_records", invoice_id):
                con.close()
                return False, "الفاتورة موجودة بالفعل ولا يمكن استعادتها مرة ثانية.", entity_type, entity_id
            _insert_record(cur, "invoice_records", invoice_record)

        elif entity_type == "supplier":
            supplier = payload.get("supplier") or {}
            supplier_id = supplier.get("id")
            if not supplier_id:
                raise ValueError("supplier_payload_invalid")
            conflicting_supplier = _fetch_one_dict(
                cur,
                """
                SELECT id
                FROM suppliers
                WHERE normalized_name=? AND id<>? AND COALESCE(is_deleted, 0)=0
                LIMIT 1
                """,
                (supplier.get("normalized_name"), supplier_id),
            )
            if conflicting_supplier:
                con.close()
                return False, "تعذر استعادة المورد لأن اسم المورد مستخدم حاليًا في مورد آخر نشط.", entity_type, entity_id
            if _row_exists(cur, "suppliers", supplier_id):
                cur.execute(
                    """
                    UPDATE suppliers
                    SET name=?, normalized_name=?, phone_or_username=?, contact_method=?, notes=?,
                        is_deleted=0, deleted_at=NULL, created_at=?, updated_at=?
                    WHERE id=?
                    """,
                    (
                        supplier.get("name"),
                        supplier.get("normalized_name"),
                        supplier.get("phone_or_username"),
                        supplier.get("contact_method"),
                        supplier.get("notes"),
                        supplier.get("created_at"),
                        _now_iso(),
                        supplier_id,
                    ),
                )
            else:
                supplier["is_deleted"] = 0
                supplier["deleted_at"] = None
                supplier["updated_at"] = _now_iso()
                _insert_record(cur, "suppliers", supplier)

        elif entity_type == "user":
            user = payload.get("user") or {}
            permissions = payload.get("permissions") or []
            target_user_id = user.get("user_id")
            if not target_user_id:
                raise ValueError("user_payload_invalid")
            if _row_exists(cur, "bot_users", target_user_id):
                con.close()
                return False, "المستخدم موجود بالفعل ولا يمكن استعادته مرة ثانية.", entity_type, entity_id
            _insert_record(cur, "bot_users", user)
            for permission in permissions:
                _insert_record(cur, "user_permissions", permission)

        elif entity_type == "withdrawal":
            withdrawal = payload.get("withdrawal") or {}
            withdrawal_id = withdrawal.get("id")
            if not withdrawal_id:
                raise ValueError("withdrawal_payload_invalid")
            if _row_exists(cur, "withdrawals", withdrawal_id):
                con.close()
                return False, "عملية السحب موجودة بالفعل ولا يمكن استعادتها مرة ثانية.", entity_type, entity_id
            _insert_record(cur, "withdrawals", withdrawal)

        else:
            con.close()
            return False, "هذا النوع غير مدعوم في الاستعادة حاليًا.", entity_type, entity_id
    except sqlite3.IntegrityError as exc:
        con.close()
        return False, f"تعذر الاستعادة بسبب تعارض في البيانات: {exc}", entity_type, entity_id
    except ValueError:
        con.close()
        return False, "بيانات الاستعادة غير مكتملة.", entity_type, entity_id

    cur.execute(
        """
        UPDATE deleted_items
        SET restored_at=?, restored_by_id=?, restored_by_name=?
        WHERE id=?
        """,
        (_now_iso(), restored_by_id, restored_by_name, deleted_item_id),
    )
    con.commit()
    con.close()
    return True, "تمت الاستعادة بنجاح.", entity_type, entity_id


