import re
from datetime import date
from typing import Optional


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def clean_text(value: Optional[str]) -> str:
    return (value or "").strip()


def validate_member_name(value: Optional[str]) -> str:
    normalized = clean_text(value)
    if len(normalized) < 2:
        raise ValueError("invalid_name")
    return normalized


def validate_email(value: Optional[str]) -> str:
    normalized = clean_text(value).lower()
    if not EMAIL_RE.fullmatch(normalized):
        raise ValueError("invalid_email")
    return normalized


def validate_payment_method(value: Optional[str]) -> str:
    normalized = clean_text(value)
    if not normalized:
        raise ValueError("invalid_payment_method")
    return normalized


def validate_contact_method(value: Optional[str]) -> str:
    normalized = clean_text(value)
    if not normalized:
        raise ValueError("invalid_contact_method")
    return normalized


def parse_non_negative_amount(value: object, *, allow_zero: bool = True) -> float:
    try:
        amount = float(value)
    except Exception as exc:
        raise ValueError("invalid_amount") from exc
    if amount < 0 or (amount == 0 and not allow_zero):
        raise ValueError("invalid_amount")
    return round(amount, 2)


def parse_positive_amount(value: object) -> float:
    amount = parse_non_negative_amount(value, allow_zero=False)
    if amount <= 0:
        raise ValueError("invalid_amount")
    return amount


def parse_duration_days(value: object) -> int:
    try:
        days = int(float(value))
    except Exception as exc:
        raise ValueError("invalid_duration") from exc
    if days <= 0 or days > 3650:
        raise ValueError("invalid_duration")
    return days


def validate_joined_at(value: object) -> date:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except Exception as exc:
        raise ValueError("invalid_joined_at") from exc


def validate_web_username(value: Optional[str]) -> str:
    normalized = clean_text(value).lower()
    if len(normalized) < 3 or len(normalized) > 64:
        raise ValueError("invalid_web_username")
    if not re.fullmatch(r"[a-z0-9._-]+", normalized):
        raise ValueError("invalid_web_username")
    return normalized
