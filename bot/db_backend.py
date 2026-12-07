from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg

from .runtime_context import get_current_store_key


@dataclass(slots=True)
class RuntimeDatabaseConfig:
    sqlite_path: str
    platform_dsn: str
    direct_store_dsn: str
    default_store_key: str


_CACHED_STORE_DSNS: dict[str, str] = {}
_CACHED_HOST_STORE_KEYS: dict[str, str] = {}
_CACHED_BOT_STORE_KEYS: dict[str, str] = {}
_END_EXPR_SQLITE = "date(m.joined_at, printf('+%s day', COALESCE(m.duration_days, 30)))"
_END_EXPR_PG = "((m.joined_at::date + (COALESCE(m.duration_days, 30) * INTERVAL '1 day'))::date)"
_END_EXPR_SQLITE_PLAIN = "date(joined_at, printf('+%s day', COALESCE(duration_days, 30)))"
_END_EXPR_PG_PLAIN = "((joined_at::date + (COALESCE(duration_days, 30) * INTERVAL '1 day'))::date)"


def _load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _normalize_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, list):
        return [_normalize_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_normalize_value(item) for item in value)
    if isinstance(value, dict):
        return {key: _normalize_value(item) for key, item in value.items()}
    return value


def _convert_params(params: Any) -> Any:
    if params is None:
        return None
    if isinstance(params, tuple):
        return tuple(_normalize_value(item) for item in params)
    if isinstance(params, list):
        return [_normalize_value(item) for item in params]
    return (_normalize_value(params),)


def _replace_placeholders(sql: str) -> str:
    result: list[str] = []
    in_single = False
    in_double = False
    for char in sql:
        if char == "'" and not in_double:
            in_single = not in_single
            result.append(char)
            continue
        if char == '"' and not in_single:
            in_double = not in_double
            result.append(char)
            continue
        if char == "?" and not in_single and not in_double:
            result.append("%s")
            continue
        result.append(char)
    return "".join(result)


def _translate_sql(sql: str) -> str:
    translated = sql
    translated = translated.replace(_END_EXPR_SQLITE, _END_EXPR_PG)
    translated = translated.replace(_END_EXPR_SQLITE_PLAIN, _END_EXPR_PG_PLAIN)
    translated = translated.replace("date(t.ends_at)", "(t.ends_at::date)")
    translated = translated.replace("substr(created_at, 1, 10)", "substring(created_at::text from 1 for 10)")
    translated = translated.replace("substr(ops.created_at, 1, 10)", "substring(ops.created_at::text from 1 for 10)")
    translated = translated.replace("substr(ie.created_at, 1, 10)", "substring(ie.created_at::text from 1 for 10)")
    translated = translated.replace(" COLLATE NOCASE", "")
    translated = re.sub(r"julianday\((.+?)\)\s*-\s*julianday\((.+?)\)", r"((\1)::date - (\2)::date)", translated)
    translated = re.sub(r"CAST\((.+?) AS REAL\)", r"CAST(\1 AS NUMERIC)", translated)
    translated = _replace_placeholders(translated)
    return translated


class PgCompatCursor:
    def __init__(self, inner):
        self._inner = inner
        self.lastrowid: int | None = None

    def execute(self, sql: str, params: Any = None):
        translated = _translate_sql(sql)
        bound = _convert_params(params)
        self._inner.execute(translated, bound)
        if translated.lstrip().upper().startswith("INSERT "):
            savepoint_name = "codex_lastval_sp"
            try:
                self._inner.execute(f"SAVEPOINT {savepoint_name}")
                self._inner.execute("SELECT LASTVAL()")
                row = self._inner.fetchone()
                self.lastrowid = int(row[0]) if row else None
                self._inner.execute(f"RELEASE SAVEPOINT {savepoint_name}")
            except Exception:
                try:
                    self._inner.execute(f"ROLLBACK TO SAVEPOINT {savepoint_name}")
                    self._inner.execute(f"RELEASE SAVEPOINT {savepoint_name}")
                except Exception:
                    pass
                self.lastrowid = None
        return self

    def fetchone(self):
        row = self._inner.fetchone()
        if row is None:
            return None
        return tuple(_normalize_value(item) for item in row)

    def fetchall(self):
        rows = self._inner.fetchall()
        return [tuple(_normalize_value(item) for item in row) for row in rows]

    @property
    def description(self):
        return self._inner.description

    @property
    def rowcount(self):
        return self._inner.rowcount

    def close(self):
        self._inner.close()


class PgCompatConnection:
    def __init__(self, dsn: str):
        self._conn = psycopg.connect(dsn)
        self._conn.autocommit = False
        self._is_pg_compat = True

    def cursor(self):
        return PgCompatCursor(self._conn.cursor())

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()

    def execute(self, sql: str, params: Any = None):
        cur = self.cursor()
        cur.execute(sql, params)
        return cur


def is_pg_runtime_connection(conn: Any) -> bool:
    return bool(getattr(conn, "_is_pg_compat", False))


def _read_secret_dsn(secret_ref: str) -> str:
    values = _load_env_file(Path(secret_ref))
    return values.get("POSTGRES_DSN", values.get("STORE_POSTGRES_DSN", "")).strip()


def lookup_store_key_by_host(platform_dsn: str, raw_host: str) -> str | None:
    host = (raw_host or "").strip().lower()
    if host.startswith("[") and "]" in host:
        host = host.split("]", 1)[0] + "]"
    elif ":" in host and host.count(":") == 1:
        host = host.split(":", 1)[0]
    if not host or not platform_dsn:
        return None
    if host in _CACHED_HOST_STORE_KEYS:
        return _CACHED_HOST_STORE_KEYS[host]
    with psycopg.connect(platform_dsn) as platform_conn:
        with platform_conn.cursor() as cur:
            cur.execute(
                """
                SELECT s.store_key
                FROM store_domains d
                JOIN stores s ON s.id = d.store_id
                WHERE lower(d.host) = %s
                  AND d.is_active = TRUE
                  AND s.status = 'active'
                ORDER BY d.is_primary DESC, d.id DESC
                LIMIT 1
                """,
                (host,),
            )
            row = cur.fetchone()
    if not row:
        return None
    store_key = str(row[0]).strip()
    if store_key:
        _CACHED_HOST_STORE_KEYS[host] = store_key
        return store_key
    return None


def resolve_bot_store_key(platform_dsn: str, process_key: str, direct_store_key: str, default_store_key: str) -> str:
    if direct_store_key:
        return direct_store_key.strip()
    normalized_process_key = (process_key or "").strip() or "ai-zone-bot.service"
    if normalized_process_key in _CACHED_BOT_STORE_KEYS:
        return _CACHED_BOT_STORE_KEYS[normalized_process_key]
    if not platform_dsn:
        return default_store_key
    with psycopg.connect(platform_dsn) as platform_conn:
        with platform_conn.cursor() as cur:
            cur.execute(
                """
                SELECT s.store_key
                FROM store_bot_bindings b
                JOIN stores s ON s.id = b.store_id
                WHERE b.process_key = %s
                  AND b.is_active = TRUE
                  AND s.status = 'active'
                ORDER BY b.id DESC
                LIMIT 1
                """,
                (normalized_process_key,),
            )
            row = cur.fetchone()
    if not row:
        return default_store_key
    store_key = str(row[0]).strip() or default_store_key
    _CACHED_BOT_STORE_KEYS[normalized_process_key] = store_key
    return store_key


def resolve_store_dsn(config: RuntimeDatabaseConfig, store_key: str | None = None) -> str:
    selected_store_key = (store_key or get_current_store_key() or config.default_store_key).strip()
    if not selected_store_key:
        return ""
    if selected_store_key in _CACHED_STORE_DSNS:
        return _CACHED_STORE_DSNS[selected_store_key]
    if config.direct_store_dsn:
        _CACHED_STORE_DSNS[selected_store_key] = config.direct_store_dsn
        return _CACHED_STORE_DSNS[selected_store_key]
    if not config.platform_dsn:
        return ""
    with psycopg.connect(config.platform_dsn) as platform_conn:
        with platform_conn.cursor() as cur:
            cur.execute(
                """
                SELECT c.secret_ref
                FROM stores s
                JOIN store_db_connections c ON c.store_id = s.id
                WHERE s.store_key = %s
                  AND s.status = 'active'
                  AND c.is_active = TRUE
                ORDER BY c.id DESC
                LIMIT 1
                """,
                (selected_store_key,),
            )
            row = cur.fetchone()
    if not row:
        return ""
    _CACHED_STORE_DSNS[selected_store_key] = _read_secret_dsn(str(row[0]))
    return _CACHED_STORE_DSNS[selected_store_key] or ""


def create_runtime_connection(config: RuntimeDatabaseConfig):
    dsn = resolve_store_dsn(config)
    if dsn:
        return PgCompatConnection(dsn)
    con = sqlite3.connect(config.sqlite_path)
    con.execute("PRAGMA foreign_keys = ON")
    return con


def init_postgres_runtime(
    con: PgCompatConnection,
    *,
    bootstrap_username: str,
    bootstrap_password_hash: str | None,
    bootstrap_user_id: int,
    now_iso: str,
) -> None:
    cur = con.cursor()
    cur.execute("SELECT 1 FROM bot_users WHERE user_id=%s", (bootstrap_user_id,))
    if cur.fetchone() is None:
        con.close()
        raise RuntimeError("PostgreSQL store database is missing the bootstrap bot user record.")
    if bootstrap_username:
        if bootstrap_password_hash:
            cur.execute(
                """
                UPDATE bot_users
                SET web_username=%s,
                    password_hash=COALESCE(password_hash, %s),
                    web_enabled=1,
                    failed_login_attempts=0,
                    locked_until=NULL,
                    updated_at=%s
                WHERE user_id=%s
                """,
                (bootstrap_username, bootstrap_password_hash, now_iso, bootstrap_user_id),
            )
        else:
            cur.execute(
                """
                UPDATE bot_users
                SET web_username=%s,
                    web_enabled=1,
                    failed_login_attempts=0,
                    locked_until=NULL,
                    updated_at=%s
                WHERE user_id=%s
                """,
                (bootstrap_username, now_iso, bootstrap_user_id),
            )
    con.commit()
    con.close()
