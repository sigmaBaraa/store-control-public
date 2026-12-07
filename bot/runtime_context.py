from __future__ import annotations

from contextvars import ContextVar
from typing import Any


_current_store_key: ContextVar[str | None] = ContextVar("current_store_key", default=None)
_current_host: ContextVar[str | None] = ContextVar("current_host", default=None)
_runtime_db_connection: ContextVar[Any | None] = ContextVar("runtime_db_connection", default=None)
_runtime_db_reuse: ContextVar[bool] = ContextVar("runtime_db_reuse", default=False)
_runtime_db_transaction_depth: ContextVar[int] = ContextVar("runtime_db_transaction_depth", default=0)


def set_current_store_key(store_key: str | None) -> None:
    _current_store_key.set((store_key or "").strip() or None)


def get_current_store_key() -> str | None:
    return _current_store_key.get()


def clear_current_store_key() -> None:
    _current_store_key.set(None)


def set_current_host(host: str | None) -> None:
    _current_host.set((host or "").strip().lower() or None)


def enable_runtime_db_reuse(enabled: bool) -> None:
    _runtime_db_reuse.set(bool(enabled))


def runtime_db_reuse_enabled() -> bool:
    return bool(_runtime_db_reuse.get())


def set_runtime_db_connection(conn: Any | None) -> None:
    _runtime_db_connection.set(conn)


def get_runtime_db_connection() -> Any | None:
    return _runtime_db_connection.get()


def runtime_db_transaction_depth() -> int:
    return int(_runtime_db_transaction_depth.get() or 0)


def runtime_db_transaction_active() -> bool:
    return runtime_db_transaction_depth() > 0


def push_runtime_db_transaction() -> int:
    depth = runtime_db_transaction_depth() + 1
    _runtime_db_transaction_depth.set(depth)
    return depth


def pop_runtime_db_transaction() -> int:
    depth = max(runtime_db_transaction_depth() - 1, 0)
    _runtime_db_transaction_depth.set(depth)
    return depth


def clear_runtime_context() -> None:
    conn = _runtime_db_connection.get()
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
    _runtime_db_connection.set(None)
    _runtime_db_reuse.set(False)
    _runtime_db_transaction_depth.set(0)
    clear_current_store_key()
    _current_host.set(None)

