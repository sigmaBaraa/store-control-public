from __future__ import annotations

from pathlib import Path

from .config import BASE_DIR


STORE_LOGO_PREFIX = "/static/uploads/store-logos/"
STORE_LOGO_DIR = (BASE_DIR / "webpanel" / "static" / "uploads" / "store-logos").resolve()
STORE_LOGO_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def normalize_store_logo_path(raw_value: str) -> str:
    normalized = str(raw_value or "").strip().replace("\\", "/")
    if not normalized:
        return ""
    if normalized.startswith(STORE_LOGO_PREFIX):
        file_name = Path(normalized).name
    elif normalized.startswith("/static/"):
        file_name = Path(normalized.removeprefix("/static/")).name
    elif normalized.startswith("static/"):
        file_name = Path(normalized.removeprefix("static/")).name
    elif normalized.startswith("uploads/store-logos/"):
        file_name = Path(normalized).name
    else:
        file_name = Path(normalized).name
    if not file_name or Path(file_name).suffix.lower() not in STORE_LOGO_SUFFIXES:
        return ""
    candidate = (STORE_LOGO_DIR / file_name).resolve()
    try:
        candidate.relative_to(STORE_LOGO_DIR)
    except ValueError:
        return ""
    if not candidate.exists() or not candidate.is_file():
        return ""
    return f"{STORE_LOGO_PREFIX}{file_name}"


def resolve_store_logo_file(raw_value: str) -> Path | None:
    normalized = normalize_store_logo_path(raw_value)
    if not normalized:
        return None
    return (STORE_LOGO_DIR / Path(normalized).name).resolve()
