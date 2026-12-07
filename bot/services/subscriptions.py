import html
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Optional

from ..config import CONTACT_METHODS, EXPORT_DIR, LOCAL_TZ
from ..database import (
    add_member,
    add_member_collected_amount,
    add_member_renewal_payment,
    add_member_sale_entry,
    business_transaction,
    format_currency,
    get_contact_phone,
    get_contact_whatsapp,
    get_invoice_footer,
    get_member,
    get_service_label,
    get_store_email,
    get_store_logo_path,
    get_store_name,
    list_member_invoices,
    record_invoice,
    set_member_invoice_number,
    update_invoice_record_delivery,
    update_member,
)
from ..exports import write_invoice_html
from ..mailer import send_invoice_email


def _escape(value: Any) -> str:
    return html.escape(str(value or ""))


def _format_price(amount: float) -> str:
    normalized_amount = max(float(amount or 0), 0.0)
    if normalized_amount <= 0:
        return "FREE"
    return format_currency(normalized_amount)


def _duration_label(selected_days: int, remaining_days: int = 0) -> str:
    if remaining_days > 0:
        return f"{selected_days} يوم + {remaining_days} يوم متبقية"
    return f"{selected_days} يوم"


def _payment_status_label(is_trial: int) -> str:
    return "غير دافع" if is_trial else "مدفوع"


def _build_invoice_number(member_id: int) -> str:
    return f"INV-{member_id}-{datetime.now(tz=LOCAL_TZ).strftime('%Y%m%d%H%M%S%f')}"


def issue_member_invoice(
    *,
    member_id: int,
    member_name: str,
    email: str,
    team_id: Optional[int],
    team_name: str,
    service_label: str,
    period_start: date,
    period_end: date,
    duration_days: int,
    amount: float,
    payment_method: Optional[str],
    contact_method: Optional[str],
    invoice_kind: str,
    source_context: str,
    invoice_number: Optional[str] = None,
    invoice_date: Optional[str] = None,
    force_new_invoice: bool = False,
    persist_member_invoice_number: bool = True,
    record_entry: bool = True,
    is_trial: int = 0,
) -> Dict[str, Any]:
    with business_transaction():
        normalized_invoice = (invoice_number or "").strip()
        if force_new_invoice or not normalized_invoice or normalized_invoice == "-":
            normalized_invoice = _build_invoice_number(member_id)
        resolved_invoice_date = str(invoice_date or datetime.now(tz=LOCAL_TZ).strftime("%Y-%m-%d")).strip()
        if persist_member_invoice_number:
            set_member_invoice_number(member_id, normalized_invoice)

        contact_label = CONTACT_METHODS.get(contact_method or "", contact_method or "-")
        price_text = _format_price(amount)
        payment_status_label = _payment_status_label(is_trial)
        invoice_path = write_invoice_html(
            store_name=_escape(get_store_name()),
            store_logo_path=get_store_logo_path(),
            store_email=_escape(get_store_email()),
            store_phone=_escape(get_contact_phone()),
            store_whatsapp=_escape(get_contact_whatsapp()),
            invoice_number=normalized_invoice,
            invoice_date=resolved_invoice_date,
            invoice_kind_label=_escape({
                "sale": "فاتورة اشتراك",
                "renewal": "فاتورة تجديد",
                "resend": "إعادة إرسال",
            }.get(str(invoice_kind or "").strip().lower(), "فاتورة")),
            member_name=_escape(member_name),
            email=_escape(email),
            contact_label=_escape(contact_label),
            member_id=member_id,
            team_id=team_id or 0,
            team_name=_escape(team_name),
            service_label=_escape(service_label),
            duration_label=_escape(_duration_label(duration_days)),
            joined_at=period_start.isoformat(),
            ends_at=period_end.isoformat(),
            price_text=_escape(price_text),
            payment_method=_escape(payment_method),
            invoice_footer=_escape(get_invoice_footer()),
            payment_status_label=_escape(payment_status_label),
        )
        email_sent, email_status = send_invoice_email(
            to_email=email,
            customer_name=member_name,
            invoice_number=normalized_invoice,
            invoice_date=resolved_invoice_date,
            service_label=service_label,
            duration_label=_duration_label(duration_days),
            end_date=period_end.isoformat(),
            total_price=price_text,
            invoice_path=invoice_path,
            payment_status_label=payment_status_label,
        )
        if record_entry:
            record_invoice(
                member_id=member_id,
                invoice_number=normalized_invoice,
                invoice_kind=invoice_kind,
                amount=amount,
                payment_method=payment_method,
                duration_days=duration_days,
                period_start=period_start,
                period_end=period_end,
                email_to=email,
                file_name=Path(invoice_path).name,
                source_context=source_context,
                sent_email=email_sent,
            )
        return {
            "invoice_number": normalized_invoice,
            "invoice_path": invoice_path,
            "email_sent": email_sent,
            "email_status": email_status,
            "price_text": price_text,
        }


def create_member_subscription(
    *,
    team_id: Optional[int],
    name: str,
    email: str,
    joined_at: date,
    amount: float,
    payment_method: str,
    contact_method: Optional[str],
    role: str,
    is_trial: int,
    duration_days: int,
    team_name: str,
    service_label: str,
    service_key: Optional[str] = None,
    purchase_cost: Optional[float] = None,
    supplier_id: Optional[int] = None,
    operator_id: Optional[int] = None,
    operator_name: Optional[str] = None,
) -> Dict[str, Any]:
    with business_transaction():
        normalized_amount = max(float(amount or 0), 0.0)
        collected_now = normalized_amount > 0 and not bool(is_trial)
        member_id = add_member(
            team_id=team_id,
            name=name,
            email=email,
            joined_at=joined_at,
            amount=int(normalized_amount),
            purchase_cost=purchase_cost,
            payment_method=payment_method,
            contact_method=contact_method,
            role=role,
            is_trial=is_trial,
            duration_days=duration_days,
            service_key=service_key,
            initial_collected_amount=normalized_amount if collected_now else 0,
            supplier_id=supplier_id,
        )
        if collected_now:
            add_member_sale_entry(
                member_id=member_id,
                amount=normalized_amount,
                payment_method=payment_method,
                # The finance operation date must be the actual sale entry time;
                # joined_at remains the subscription period start on the invoice/member.
                created_at=None,
                note=f"بيع {service_label} للعضو #{member_id} ({name})",
                admin_id=operator_id,
                admin_name=operator_name,
            )
        period_end = joined_at + timedelta(days=duration_days or 30)
        invoice_result = issue_member_invoice(
            member_id=member_id,
            member_name=name,
            email=email,
            team_id=team_id,
            team_name=team_name,
            service_label=service_label,
            period_start=joined_at,
            period_end=period_end,
            duration_days=duration_days,
            amount=normalized_amount,
            payment_method=payment_method,
            contact_method=contact_method,
            invoice_kind="sale",
            source_context="member_created",
            force_new_invoice=True,
            is_trial=is_trial,
        )
        return {"member_id": member_id, "period_end": period_end, **invoice_result}


def renew_member_subscription(
    *,
    member_id: int,
    selected_days: int,
    renewal_amount: float,
    operator_id: int,
    operator_name: str,
    team_name: str,
    service_label: str,
    is_trial: Optional[int] = None,
    renewal_start_at: Optional[date] = None,
    payment_method: Optional[str] = None,
) -> Dict[str, Any]:
    with business_transaction():
        member = get_member(member_id)
        if not member:
            raise ValueError("member_not_found")

        (
            _member_id,
            team_id,
            name,
            email,
            joined_iso,
            amount,
            existing_payment_method,
            contact_method,
            _role,
            current_is_trial,
            duration_days,
            invoice_number,
            _expiry_notice_sent_for,
            _expiry_notice_sent_at,
            _service_key,
        ) = member
        effective_payment_method = (payment_method or existing_payment_method or "").strip() or existing_payment_method
        joined_date = date.fromisoformat(str(joined_iso)[:10])
        current_end = joined_date + timedelta(days=duration_days or 30)
        today = date.today()
        if renewal_start_at is None:
            renewal_start = current_end if current_end > today else today
        else:
            if not isinstance(renewal_start_at, date):
                raise ValueError("invalid_renewal_start_at")
            if renewal_start_at < joined_date:
                raise ValueError("renewal_start_before_joined_at")
            if renewal_start_at < today:
                raise ValueError("renewal_start_before_today")
            if current_end > today and renewal_start_at < current_end:
                raise ValueError("renewal_start_before_current_end")
            renewal_start = renewal_start_at
        remaining_days = max((current_end - today).days, 0)
        new_end = renewal_start + timedelta(days=selected_days)
        new_duration_days = max((new_end - joined_date).days, selected_days)
        normalized_amount = max(float(renewal_amount or 0), 0.0)
        current_amount = float(amount or 0)

        update_kwargs: Dict[str, Any] = {
            "duration_days": new_duration_days,
            "expiry_notice_sent_for": "",
            "expiry_notice_sent_at": "",
        }
        if is_trial is not None:
            update_kwargs["is_trial"] = 1 if is_trial else 0
        if int(normalized_amount) != int(current_amount):
            update_kwargs["amount"] = int(normalized_amount)
            if normalized_amount > 0 and is_trial is None:
                update_kwargs["is_trial"] = 0
        update_member(member_id, **update_kwargs)

        if normalized_amount > 0:
            add_member_renewal_payment(
                member_id=member_id,
                amount=normalized_amount,
                payment_method=effective_payment_method,
                admin_id=operator_id,
                admin_name=operator_name,
                duration_days=selected_days,
            )
            add_member_collected_amount(member_id, normalized_amount)

        invoice_result = issue_member_invoice(
            member_id=member_id,
            member_name=name,
            email=email,
            team_id=team_id,
            team_name=team_name,
            service_label=service_label,
            period_start=renewal_start,
            period_end=new_end,
            duration_days=selected_days,
            amount=normalized_amount,
            payment_method=effective_payment_method,
            contact_method=contact_method,
            invoice_kind="renewal",
            source_context="member_renewed",
            invoice_number=invoice_number,
            force_new_invoice=True,
            is_trial=(current_is_trial if is_trial is None else is_trial),
        )
        return {
            "name": name,
            "email": email,
            "new_ends_at": new_end,
            "remaining_days": remaining_days,
            "renewed_label": _duration_label(selected_days, remaining_days),
            **invoice_result,
        }


def refresh_member_invoice_file(
    *,
    member_id: int,
    team_name: str,
    service_label: str,
) -> Dict[str, Any]:
    member = get_member(member_id)
    if not member:
        raise ValueError("member_not_found")
    (
        _member_id,
        team_id,
        name,
        email,
        joined_iso,
        amount,
        payment_method,
        contact_method,
        _role,
        is_trial,
        duration_days,
        invoice_number,
        _expiry_notice_sent_for,
        _expiry_notice_sent_at,
        _service_key,
    ) = member
    current_invoice_number = str(invoice_number or "").strip()
    if not current_invoice_number or current_invoice_number == "-":
        raise ValueError("invoice_not_found")
    joined_date = date.fromisoformat(str(joined_iso)[:10])
    period_end = joined_date + timedelta(days=duration_days or 30)
    invoice_records = list_member_invoices(member_id)
    canonical_record = next(
        (
            record
            for record in invoice_records
            if str(record.get("invoice_number") or "").strip() == current_invoice_number
        ),
        None,
    )
    invoice_date = ""
    if canonical_record and canonical_record.get("created_at"):
        invoice_date = str(canonical_record["created_at"])[:10]
    invoice_kind = str((canonical_record or {}).get("invoice_kind") or "sale").strip().lower() or "sale"
    invoice_path = write_invoice_html(
        store_name=_escape(get_store_name()),
        store_logo_path=get_store_logo_path(),
        store_email=_escape(get_store_email()),
        store_phone=_escape(get_contact_phone()),
        store_whatsapp=_escape(get_contact_whatsapp()),
        invoice_number=current_invoice_number,
        invoice_date=invoice_date or joined_date.isoformat(),
        invoice_kind_label=_escape({
            "sale": "فاتورة اشتراك",
            "renewal": "فاتورة تجديد",
            "resend": "إعادة إرسال",
        }.get(invoice_kind, "فاتورة")),
        member_name=_escape(name),
        email=_escape(email),
        contact_label=_escape(CONTACT_METHODS.get(contact_method or "", contact_method or "-")),
        member_id=member_id,
        team_id=team_id or 0,
        team_name=_escape(team_name),
        service_label=_escape(service_label),
        duration_label=_escape(_duration_label(duration_days or 30)),
        joined_at=joined_date.isoformat(),
        ends_at=period_end.isoformat(),
        price_text=_escape(_format_price(float(amount or 0))),
        payment_method=_escape(payment_method),
        invoice_footer=_escape(get_invoice_footer()),
        payment_status_label=_escape(_payment_status_label(is_trial)),
    )
    update_invoice_record_delivery(
        current_invoice_number,
        file_name=Path(invoice_path).name,
        email_to=email,
    )
    return {
        "invoice_number": current_invoice_number,
        "invoice_path": invoice_path,
        "file_name": Path(invoice_path).name,
    }


def resend_member_invoice(
    *,
    member_id: int,
    team_name: str,
    service_label: str,
) -> Dict[str, Any]:
    member = get_member(member_id)
    if not member:
        raise ValueError("member_not_found")
    (
        _member_id,
        team_id,
        name,
        email,
        joined_iso,
        amount,
        payment_method,
        contact_method,
        _role,
        is_trial,
        duration_days,
        invoice_number,
        _expiry_notice_sent_for,
        _expiry_notice_sent_at,
        _service_key,
    ) = member
    joined_date = date.fromisoformat(str(joined_iso)[:10])
    period_end = joined_date + timedelta(days=duration_days or 30)
    current_invoice_number = str(invoice_number or "").strip()
    invoice_records = list_member_invoices(member_id)
    canonical_record: Optional[Dict[str, Any]] = None
    if current_invoice_number and current_invoice_number != "-":
        canonical_record = next(
            (
                record
                for record in invoice_records
                if str(record.get("invoice_number") or "").strip() == current_invoice_number
                and str(record.get("invoice_kind") or "").strip().lower() != "resend"
                and str(record.get("source_context") or "").strip().lower() != "member_invoice_resend"
            ),
            None,
        )
    if canonical_record is None:
        canonical_record = next(
            (
                record
                for record in invoice_records
                if str(record.get("invoice_kind") or "").strip().lower() != "resend"
                and str(record.get("source_context") or "").strip().lower() != "member_invoice_resend"
            ),
            None,
        )

    canonical_invoice_number = current_invoice_number
    if canonical_record:
        canonical_invoice_number = str(canonical_record.get("invoice_number") or canonical_invoice_number).strip()
    if not canonical_invoice_number or canonical_invoice_number == "-":
        raise ValueError("invoice_not_found")

    invoice_date = ""
    if canonical_record and canonical_record.get("created_at"):
        try:
            invoice_date = str(canonical_record["created_at"])[:10]
        except Exception:
            invoice_date = ""

    existing_file_name = str((canonical_record or {}).get("file_name") or "").strip()
    existing_file_path = Path(EXPORT_DIR) / existing_file_name if existing_file_name else Path()
    if existing_file_name and existing_file_path.exists():
        result = issue_member_invoice(
            member_id=member_id,
            member_name=name,
            email=email,
            team_id=team_id,
            team_name=team_name,
            service_label=service_label,
            period_start=joined_date,
            period_end=period_end,
            duration_days=duration_days or 30,
            amount=float(amount or 0),
            payment_method=payment_method,
            contact_method=contact_method,
            invoice_kind=str((canonical_record or {}).get("invoice_kind") or "sale").strip() or "sale",
            source_context="member_invoice_resend",
            invoice_number=canonical_invoice_number,
            invoice_date=invoice_date or joined_date.isoformat(),
            force_new_invoice=False,
            persist_member_invoice_number=False,
            record_entry=False,
            is_trial=is_trial,
        )
        update_invoice_record_delivery(
            canonical_invoice_number,
            file_name=Path(result["invoice_path"]).name,
            email_to=email,
            sent_email=result.get("email_sent"),
        )
    else:
        result = issue_member_invoice(
            member_id=member_id,
            member_name=name,
            email=email,
            team_id=team_id,
            team_name=team_name,
            service_label=service_label,
            period_start=joined_date,
            period_end=period_end,
            duration_days=duration_days or 30,
            amount=float(amount or 0),
            payment_method=payment_method,
            contact_method=contact_method,
            invoice_kind="resend",
            source_context="member_invoice_resend",
            invoice_number=canonical_invoice_number,
            invoice_date=invoice_date or joined_date.isoformat(),
            force_new_invoice=False,
            persist_member_invoice_number=False,
            record_entry=False,
            is_trial=is_trial,
        )
        update_invoice_record_delivery(
            canonical_invoice_number,
            file_name=Path(result["invoice_path"]).name,
            email_to=email,
            sent_email=result.get("email_sent"),
        )
    return {
        "name": name,
        "email": email,
        "period_end": period_end,
        **result,
    }
