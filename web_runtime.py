from __future__ import annotations

import math
from html import escape
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from fastapi import Form, Query, Request
from fastapi.responses import RedirectResponse, Response

from bot.database import (
    add_system_deposit,
    add_withdrawal,
    business_transaction,
    count_team_members,
    delete_bot_user,
    fetch_member_row,
    fetch_team_row,
    find_member_by_invoice_number,
    get_conn,
    get_contact_method_label,
    get_web_user_by_username,
    list_bot_users,
    list_contact_method_options,
    list_customer_profiles,
    list_member_invoices,
    list_payment_method_options,
    move_member_to_team,
    query_activity_logs_page,
    query_deleted_items_page,
    query_finance_operations_page,
    query_members_page,
    query_teams_page,
    set_web_access_enabled,
    set_web_credentials,
    set_web_password_reset_required,
    sync_member_sale_invoice_period,
    sync_member_sale_amount,
    upsert_bot_user,
    update_member,
    update_withdrawal,
)
from bot.security import hash_password
from bot.services.metrics import (
    expiring_members,
    finance_chart_snapshot,
    finance_snapshot,
    growth_ratio,
    latest_finance_operations,
    member_counts_snapshot,
    recent_activity,
    service_rollups,
)
from bot.services.subscriptions import (
    create_member_subscription,
    refresh_member_invoice_file,
    renew_member_subscription,
    resend_member_invoice,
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
    validate_joined_at,
)

MEMBER_SORT_OPTIONS = {"newest", "oldest", "name_asc", "name_desc", "amount_high", "amount_low", "ending_soon"}
TEAM_SORT_OPTIONS = {"newest", "oldest", "name_asc", "name_desc", "members_high", "cost_high", "ending_soon"}
WITHDRAWAL_SORT_OPTIONS = {"newest", "oldest", "amount_high", "amount_low"}
ACTIVITY_SORT_OPTIONS = {"newest", "oldest", "user_asc", "action_asc"}
TRASH_SORT_OPTIONS = {"newest", "oldest", "name_asc", "type_asc"}


FORM_ERROR_MESSAGES = {
    "invalid_name": "الاسم غير صالح.",
    "invalid_email": "البريد الإلكتروني غير صالح.",
    "service_required": "يجب اختيار الخدمة قبل إضافة البيع.",
    "team_required": "يجب اختيار الفريق قبل إضافة البيع.",
    "service_and_team_required": "يجب اختيار الخدمة والفريق قبل إضافة البيع.",
    "invalid_payment_method": "طريقة الدفع غير صالحة.",
    "invalid_contact_method": "طريقة التواصل غير صالحة.",
    "invalid_amount": "المبلغ غير صالح.",
    "invalid_duration": "عدد الأيام غير صالح.",
    "invalid_joined_at": "تاريخ الانضمام غير صالح.",
    "invalid_web_username": "اسم دخول الويب غير صالح.",
    "invalid_withdrawal_amount": "مبلغ السحب غير صالح.",
    "invalid_withdrawal_reason": "سبب السحب قصير جدًا.",
    "invalid_withdrawal_date": "تاريخ السحب غير صالح.",
    "insufficient_balance": "الرصيد غير كافٍ لإتمام العملية.",
    "invalid_income_amount": "مبلغ التوريد غير صالح.",
    "invalid_renewal_start_at": "تاريخ بدء التجديد غير صالح.",
    "renewal_start_before_joined_at": "تاريخ بدء التجديد لا يمكن أن يكون قبل تاريخ انضمام العضو.",
    "renewal_start_before_today": "تاريخ بدء التجديد لا يمكن أن يكون في الماضي.",
    "renewal_start_before_current_end": "تاريخ بدء التجديد لا يمكن أن يكون قبل نهاية الاشتراك الحالية.",
    "purchase_cost_required": "يجب إدخال سعر الشراء عند اختيار بدون فريق.",
    "invalid_purchase_cost": "سعر الشراء غير صالح.",
    "supplier_required": "يجب اختيار المورد عند اختيار بدون فريق.",
    "member_financial_fields_locked": "لا يمكن تعديل مبلغ العضو أو حالة الاشتراك من شاشة التعديل العادية. استخدم التجديد أو إجراءً ماليًا مستقلاً.",
    "duplicate_recent_submission": "تم استلام طلب مماثل مؤخرًا. انتظر لحظات قليلة قبل إعادة المحاولة.",
    "invalid_submit_section": "اختر زر الحفظ الخاص بالقسم الذي تريد تعديله.",
}


def _error_text(exc: Exception, fallback: str) -> str:
    return FORM_ERROR_MESSAGES.get(str(exc), fallback)


def _member_unpaid_flag(raw_value: Optional[str]) -> int:
    normalized = str(raw_value or "").strip().lower()
    return 1 if normalized in {"1", "true", "on", "yes", "trial", "unpaid", "غير مدفوع", "غير دافع", "تجريبي", "مجاني"} else 0


def _pages_bundle(web, total: int, page: int, per_page: int) -> Dict[str, Any]:
    pages = max(1, math.ceil((total or 0) / max(per_page, 1)))
    safe_page = min(max(page, 1), pages)
    return {"pages": pages, "page": safe_page, "page_links": web.page_links(safe_page, pages)}


def _parse_date_value(web, value: Any, *, fallback: date) -> date:
    parsed = web.parse_iso_date(str(value or ""))
    return parsed or fallback


def _format_audit_amount(value: Any) -> str:
    try:
        numeric = float(value or 0)
    except Exception:
        numeric = 0.0
    if abs(numeric - round(numeric)) < 0.0001:
        return str(int(round(numeric)))
    return f"{numeric:.2f}"


def _short_invoice_number(invoice_number: Any) -> str:
    normalized = str(invoice_number or "").strip()
    if not normalized or normalized == "-":
        return "-"
    if "-" not in normalized:
        return normalized
    return normalized.rsplit("-", 1)[-1].strip() or normalized


def _member_dict(web, row: Optional[Tuple[Any, ...]], contact_labels: Optional[Dict[str, str]] = None) -> Optional[Dict[str, Any]]:
    if not row:
        return None
    (
        member_id,
        name,
        email,
        joined_at,
        amount,
        payment_method,
        contact_method,
        role,
        is_trial,
        duration_days,
        invoice_number,
        customer_id,
        team_id,
        team_name,
        service_label,
        service_key,
        team_cost,
        purchase_cost,
        team_member_count,
        direct_supplier_id,
        direct_supplier_name,
        team_supplier_id,
        team_supplier_name,
    ) = row
    status = web.compute_member_status(joined_at, duration_days or 30)
    effective_purchase_cost, purchase_cost_source = web.resolve_member_purchase_costs(team_id, team_cost, purchase_cost, team_member_count)
    contact_method_value = contact_method or ""
    direct_supplier_id = int(direct_supplier_id or 0)
    team_supplier_id = int(team_supplier_id or 0)
    direct_supplier_name = direct_supplier_name or ""
    team_supplier_name = team_supplier_name or ""
    invoice_value = (invoice_number or "-").strip() or "-"
    return {
        "id": int(member_id),
        "name": name or "-",
        "email": email or "-",
        "joined_at": web.format_date_value(joined_at),
        "activity_date_label": web.format_date_value(joined_at),
        "amount": float(amount or 0),
        "payment_method": payment_method or "-",
        "contact_method": contact_method or "",
        "contact_label": (contact_labels or {}).get(contact_method_value) or get_contact_method_label(contact_method_value),
        "role": role or "Member",
        "is_trial": bool(is_trial),
        "duration_days": int(duration_days or 30),
        "invoice_number": invoice_value,
        "invoice_number_short": _short_invoice_number(invoice_value),
        "customer_id": int(customer_id or 0),
        "team_id": int(team_id or 0),
        "team_name": team_name or "بدون فريق",
        "service_label": service_label or "-",
        "service_key": service_key or "",
        "team_cost": float(team_cost or 0),
        "purchase_cost": float(purchase_cost or 0),
        "team_member_count": int(team_member_count or 0),
        "effective_purchase_cost": float(effective_purchase_cost or 0),
        "purchase_cost_source": purchase_cost_source,
        "purchase_cost_source_label": "حصة تكلفة الفريق" if purchase_cost_source == "team" else "سعر شراء فردي",
        "direct_supplier_id": direct_supplier_id,
        "direct_supplier_name": direct_supplier_name,
        "team_supplier_id": team_supplier_id,
        "team_supplier_name": team_supplier_name,
        "effective_supplier_id": direct_supplier_id or team_supplier_id,
        "effective_supplier_name": direct_supplier_name or team_supplier_name,
        "supplier_source": "member" if direct_supplier_id else ("team" if team_supplier_id else ""),
        "supplier_source_label": "مباشر" if direct_supplier_id else ("من الفريق" if team_supplier_id else "-"),
        "estimated_profit": web.calculate_member_estimated_profit(amount, effective_purchase_cost, is_trial),
        "status": status,
        "entry_kind": "sale",
        "entry_kind_label": "بيع",
        "entry_badge_label": "",
        "sort_created_at": str(joined_at or ""),
    }


def _member_activity_items(web, member: Dict[str, Any], invoices_by_member: Optional[Dict[int, list[Dict[str, Any]]]] = None) -> list[Dict[str, Any]]:
    items: list[Dict[str, Any]] = []
    if invoices_by_member is None:
        invoices = list_member_invoices(int(member["id"]))
    else:
        invoices = invoices_by_member.get(int(member["id"]), [])
    base_item = dict(member)
    sale_invoice = next(
        (
            invoice
            for invoice in reversed(invoices)
            if str(invoice.get("invoice_kind") or "").strip().lower() == "sale"
            or str(invoice.get("source_context") or "").strip().lower() == "member_created"
        ),
        None,
    )
    if sale_invoice:
        sale_invoice_number = str(sale_invoice.get("invoice_number") or base_item.get("invoice_number") or "-").strip() or "-"
        sale_amount_raw = sale_invoice.get("amount")
        sale_amount = float(base_item.get("amount") if sale_amount_raw in (None, "") else sale_amount_raw or 0)
        sale_payment_method = str(sale_invoice.get("payment_method") or base_item.get("payment_method") or "-").strip() or "-"
        base_item.update(
            {
                "amount": sale_amount,
                "payment_method": sale_payment_method,
                "invoice_number": sale_invoice_number,
                "invoice_number_short": _short_invoice_number(sale_invoice_number),
                "activity_date_label": web.format_date_value(sale_invoice.get("period_start") or sale_invoice.get("created_at")),
                "sort_created_at": str(sale_invoice.get("created_at") or base_item.get("sort_created_at") or ""),
            }
        )
    base_item["entry_kind"] = "sale"
    base_item["entry_kind_label"] = "بيع"
    base_item["entry_badge_label"] = ""
    web.apply_member_estimated_profit(base_item)
    items.append(base_item)

    for invoice in invoices:
        if str(invoice.get("invoice_kind") or "").strip().lower() != "renewal":
            continue
        renewal_item = dict(member)
        renewal_invoice = str(invoice.get("invoice_number") or "-").strip() or "-"
        renewal_amount_raw = invoice.get("amount")
        renewal_amount = float(member.get("amount") if renewal_amount_raw in (None, "") else renewal_amount_raw or 0)
        renewal_payment_method = str(invoice.get("payment_method") or member.get("payment_method") or "-").strip() or "-"
        created_label = web.format_date_value(invoice.get("created_at"))
        renewal_item.update(
            {
                "amount": renewal_amount,
                "payment_method": renewal_payment_method,
                "invoice_number": renewal_invoice,
                "invoice_number_short": _short_invoice_number(renewal_invoice),
                "activity_date_label": created_label,
                "entry_kind": "renewal",
                "entry_kind_label": "تجديد",
                "entry_badge_label": "تجديد",
                "sort_created_at": str(invoice.get("created_at") or member.get("sort_created_at") or ""),
            }
        )
        web.apply_member_estimated_profit(renewal_item)
        items.append(renewal_item)
    return items


def _team_dict(web, row: Optional[Tuple[Any, ...]]) -> Optional[Dict[str, Any]]:
    if not row:
        return None
    team_id, name, created_at, ends_at, notes, team_cost, service_label, service_key, members_count, supplier_id, supplier_name = row
    ends_date = web.parse_iso_date(ends_at)
    status_class = "active" if ends_date and ends_date >= date.today() else "expired"
    return {
        "id": int(team_id),
        "name": name or "-",
        "created_at": web.format_date_value(created_at),
        "ends_at": web.format_date_value(ends_at),
        "notes": notes or "",
        "team_cost": float(team_cost or 0),
        "service_label": service_label or "-",
        "service_type": service_key or "",
        "service_key": service_key or "",
        "members_count": int(members_count or 0),
        "supplier_id": int(supplier_id or 0),
        "supplier_name": supplier_name or "",
        "status_class": status_class,
        "status_label": "نشط" if status_class == "active" else "منتهي",
    }


def _operation_dict(row: Tuple[Any, ...]) -> Dict[str, Any]:
    return {
        "id": row[0],
        "raw_id": int(row[1]),
        "kind": row[2],
        "kind_label": row[3],
        "amount": float(row[4] or 0),
        "note": row[5] or "-",
        "admin_id": row[6],
        "admin_name": row[7] or "-",
        "created_at": row[8],
        "can_edit": bool(row[9]),
        "can_delete": bool(row[10]),
        "source_type": row[11] if len(row) > 11 else row[2],
    }


def install_web_runtime(app, web) -> None:
    def fetch_member_for_edit(member_id: int) -> Optional[Dict[str, Any]]:
        return _member_dict(web, fetch_member_row(member_id))

    def fetch_member_detail(member_id: int) -> Optional[Dict[str, Any]]:
        return _member_dict(web, fetch_member_row(member_id))

    def fetch_filtered_members(*, team_id: str = "", service_key: str = "", status: str = "", is_trial: str = "", search_text: str = "", sort_by: str = "newest", page: int = 1, per_page: int = 25) -> Dict[str, Any]:
        payment_status_filter = web.normalize_member_payment_status_filter(is_trial)
        data = query_members_page(team_id=team_id, service_key=service_key, status=status, is_trial=payment_status_filter, search_text="", page=1, per_page=5000)
        contact_labels = {key: label for key, label, _is_active in list_contact_method_options(active_only=False)}
        member_ids = [int(row[0] or 0) for row in data["rows"] if int(row[0] or 0) > 0]
        invoices_by_member = web.list_member_invoices_map(member_ids)
        items: list[Dict[str, Any]] = []
        for row in data["rows"]:
            member = _member_dict(web, row, contact_labels)
            if not member:
                continue
            for activity_item in _member_activity_items(web, member, invoices_by_member):
                haystack = " ".join(
                    [
                        str(activity_item.get("id") or ""),
                        str(activity_item.get("name") or ""),
                        str(activity_item.get("email") or ""),
                        str(activity_item.get("team_name") or ""),
                        str(activity_item.get("service_label") or ""),
                        str(activity_item.get("effective_supplier_name") or ""),
                        str(activity_item.get("invoice_number") or ""),
                        str(activity_item.get("entry_kind_label") or ""),
                    ]
                ).strip().lower()
                query = (search_text or "").strip().lower()
                if query and query not in haystack:
                    continue
                items.append(activity_item)
        if sort_by not in MEMBER_SORT_OPTIONS:
            sort_by = "newest"
        if sort_by == "oldest":
            items.sort(key=lambda item: int(item["id"]))
        elif sort_by == "name_asc":
            items.sort(key=lambda item: ((item.get("name") or "").strip().lower(), int(item["id"])))
        elif sort_by == "name_desc":
            items.sort(key=lambda item: ((item.get("name") or "").strip().lower(), int(item["id"])), reverse=True)
        elif sort_by == "amount_high":
            items.sort(key=lambda item: (float(item.get("amount") or 0), int(item["id"])), reverse=True)
        elif sort_by == "amount_low":
            items.sort(key=lambda item: (float(item.get("amount") or 0), int(item["id"])))
        elif sort_by == "ending_soon":
            items.sort(key=lambda item: (_parse_date_value(web, item.get("status", {}).get("ends_at"), fallback=date.max), int(item["id"])))
        else:
            items.sort(key=lambda item: (str(item.get("sort_created_at") or ""), int(item["id"])), reverse=True)
        total = len(items)
        page_data = _pages_bundle(web, total, page, per_page)
        start = max(page_data["page"] - 1, 0) * per_page
        end = start + per_page
        return {"items": items[start:end], "total": total, "sort_by": sort_by, **page_data}

    def fetch_team_for_edit(team_id: int) -> Optional[Dict[str, Any]]:
        return _team_dict(web, fetch_team_row(team_id))

    def fetch_team_detail(team_id: int) -> Optional[Dict[str, Any]]:
        team = fetch_team_for_edit(team_id)
        if not team:
            return None
        first_page = query_members_page(team_id=str(team_id), page=1, per_page=1)
        total_members = max(int(first_page.get("total") or 0), 1)
        members_data = query_members_page(team_id=str(team_id), page=1, per_page=total_members)
        members = [_member_dict(web, row) for row in members_data["rows"]]
        detail = dict(team)
        detail["members"] = members
        detail["active_members"] = sum(1 for member in members if member["status"]["class_name"] == "active")
        detail["expired_members"] = sum(1 for member in members if member["status"]["class_name"] == "expired")
        detail["total_profit"] = round(sum(float(member.get("estimated_profit") or 0) for member in members), 2)
        return detail

    def fetch_paginated_teams(*, service_key: str = "", status: str = "", search_text: str = "", sort_by: str = "newest", page: int = 1, per_page: int = 25) -> Dict[str, Any]:
        data = query_teams_page(service_key=service_key, status=status, search_text=search_text, page=page, per_page=per_page)
        items = [_team_dict(web, row) for row in data["rows"]]
        if sort_by not in TEAM_SORT_OPTIONS:
            sort_by = "newest"
        if sort_by == "oldest":
            items.sort(key=lambda item: int(item["id"]))
        elif sort_by == "name_asc":
            items.sort(key=lambda item: ((item.get("name") or "").strip().lower(), int(item["id"])))
        elif sort_by == "name_desc":
            items.sort(key=lambda item: ((item.get("name") or "").strip().lower(), int(item["id"])), reverse=True)
        elif sort_by == "members_high":
            items.sort(key=lambda item: (int(item.get("members_count") or 0), int(item["id"])), reverse=True)
        elif sort_by == "cost_high":
            items.sort(key=lambda item: (float(item.get("team_cost") or 0), int(item["id"])), reverse=True)
        elif sort_by == "ending_soon":
            items.sort(key=lambda item: (_parse_date_value(web, item.get("ends_at"), fallback=date.max), int(item["id"])))
        else:
            items.sort(key=lambda item: int(item["id"]), reverse=True)
        page_data = _pages_bundle(web, data["total"], data["page"], data["per_page"])
        return {"items": items, "total": data["total"], "sort_by": sort_by, **page_data}

    def fetch_paginated_withdrawals(*, op_type: str = "", search_text: str = "", sort_by: str = "newest", page: int = 1, per_page: int = 25) -> Dict[str, Any]:
        data = query_finance_operations_page(op_type=op_type, search_text=search_text, page=page, per_page=per_page)
        items = [_operation_dict(row) for row in data["rows"]]
        if sort_by not in WITHDRAWAL_SORT_OPTIONS:
            sort_by = "newest"
        if sort_by == "oldest":
            items.sort(key=lambda item: (str(item.get("created_at") or ""), str(item.get("id") or "")))
        elif sort_by == "amount_high":
            items.sort(key=lambda item: (float(item.get("amount") or 0), str(item.get("created_at") or ""), str(item.get("id") or "")), reverse=True)
        elif sort_by == "amount_low":
            items.sort(key=lambda item: (float(item.get("amount") or 0), str(item.get("created_at") or ""), str(item.get("id") or "")))
        else:
            items.sort(key=lambda item: (str(item.get("created_at") or ""), str(item.get("id") or "")), reverse=True)
        page_data = _pages_bundle(web, data["total"], data["page"], data["per_page"])
        return {"items": items, "total": data["total"], "sort_by": sort_by, **page_data}

    def fetch_withdrawal_for_edit(withdrawal_id: int) -> Optional[Dict[str, Any]]:
        con = get_conn()
        cur = con.cursor()
        cur.execute("SELECT id, amount, reason, admin_id, admin_name, created_at FROM withdrawals WHERE id=?", (withdrawal_id,))
        row = cur.fetchone()
        con.close()
        if not row:
            return None
        created_at_value = str(row[5] or "").strip()
        return {
            "id": int(row[0]),
            "amount": float(row[1] or 0),
            "reason": row[2] or "",
            "admin_id": row[3],
            "admin_name": row[4] or "-",
            "created_at": row[5],
            "created_date": created_at_value[:10],
        }

    def fetch_member_invoices(member_id: int, current_invoice_number: str = "", member_amount: float = 0) -> list[Dict[str, Any]]:
        invoices = []
        for row in list_member_invoices(member_id):
            file_name = (row.get("file_name") or "").strip()
            is_current = (row.get("invoice_number") or "") == (current_invoice_number or "")
            has_file = bool(file_name)
            invoices.append({
                "invoice_number": row.get("invoice_number") or "-",
                "created_at": row.get("created_at"),
                "created_at_label": web.format_date_value(row.get("created_at")),
                "source_label": {"sale": "بيع", "renewal": "تجديد", "resend": "إعادة إرسال"}.get(row.get("invoice_kind") or "", row.get("source_context") or "-"),
                "amount": float(member_amount or 0),
                "amount_label": web.format_money(member_amount) if member_amount else "FREE",
                "file_name": file_name,
                "file_url": f"/invoice-files/{file_name}" if file_name else "",
                "is_current": is_current,
                "status_label": "الحالية" if is_current else ("محفوظة" if has_file else "بدون ملف"),
                "status_tone": "active" if is_current else ("success" if has_file else "warning"),
            })
        return invoices


    def resend_member_invoice_result(member_id: int) -> tuple[bool, str]:
        member = fetch_member_detail(member_id)
        if not member:
            return False, "سجل البيع غير موجود."
        try:
            result = resend_member_invoice(member_id=member_id, team_name=member["team_name"], service_label=member["service_label"])
        except Exception as exc:
            return False, f"تعذر إعادة إرسال الفاتورة: {exc}"
        if result.get("email_sent"):
            return True, "تمت إعادة إرسال الفاتورة بنجاح."
        return False, f"تم حفظ إعادة الإرسال في سجل الفواتير، لكن تعذر إرسال البريد: {web.readable_email_delivery_error(result.get('email_status'))}"

    def fetch_invoice_result(invoice_number: str) -> Optional[Dict[str, Any]]:
        member = find_member_by_invoice_number(invoice_number)
        if not member:
            return None
        return fetch_member_detail(int(member[0]))

    def run_search(query: str) -> Dict[str, list[Dict[str, Any]]]:
        members = fetch_filtered_members(search_text=query, page=1, per_page=30)["items"]
        teams = fetch_paginated_teams(search_text=query, page=1, per_page=30)["items"]
        return {"members": members, "teams": teams}

    def fetch_recent_activity(limit: int = 8) -> list[Dict[str, Any]]:
        return list(recent_activity(limit=limit))

    def unpaid_members_summary() -> Dict[str, Any]:
        con = get_conn()
        cur = con.cursor()
        cur.execute(
            '''
            SELECT
                COUNT(*) AS unpaid_count,
                COALESCE(SUM(
                    CASE
                        WHEN COALESCE(amount, 0) > COALESCE(collected_amount, 0)
                            THEN COALESCE(amount, 0) - COALESCE(collected_amount, 0)
                        ELSE 0
                    END
                ), 0) AS unpaid_amount
            FROM members
            WHERE COALESCE(amount, 0) > COALESCE(collected_amount, 0)
            '''
        )
        row = cur.fetchone() or (0, 0)
        con.close()
        return {"count": int(row[0] or 0), "amount": float(row[1] or 0)}

    def fetch_expiry_reminders(limit: int = 8) -> list[Dict[str, Any]]:
        return [_member_dict(web, row) for row in expiring_members(limit=limit)]

    def fetch_dashboard_data() -> Dict[str, Any]:
        counts = member_counts_snapshot()
        finance = finance_snapshot()
        unpaid_summary = unpaid_members_summary()
        finance_chart = finance_chart_snapshot()
        services = service_rollups()
        customers_count = len(list_customer_profiles(include_deleted=False))
        top_service = max(services, key=lambda item: (item["members"], item["revenue"]), default=None)
        top_revenue_service = max(services, key=lambda item: (item["revenue"], item["members"]), default=None)
        stats = {
            "teams_count": counts["teams_count"],
            "members_count": counts["members_count"],
            "customers_count": customers_count,
            "trials_count": counts["trials_count"],
            "sales_count": counts["members_count"],
            "balance": finance["balance"],
            "unpaid_balance": unpaid_summary["amount"],
            "unpaid_count": unpaid_summary["count"],
            "revenue_this_month": finance["sales_this_month"] + finance["renewals_this_month"],
            "revenue_last_month": finance["sales_last_month"] + finance["renewals_last_month"],
            "deposits_this_month": finance["deposits_this_month"],
            "deposits_last_month": finance["deposits_last_month"],
            "withdrawals_this_month": finance["withdrawals_this_month"],
            "withdrawals_last_month": finance["withdrawals_last_month"],
            "net_this_month": finance["net_this_month"],
            "net_last_month": finance["net_last_month"],
            "active_count": counts["active_members"],
            "ending_soon_count": counts["soon_members"],
            "expired_count": counts["expired_members"],
        }
        return {
            "stats": stats,
            "finance_chart": finance_chart,
            "quick_actions": web.quick_action_cards(),
            "expiry_reminders": fetch_expiry_reminders(limit=6),
            "latest_operations": [_operation_dict(row) for row in latest_finance_operations(limit=8)],
            "top_service": top_service,
            "top_revenue_service": top_revenue_service,
        }

    def fetch_statistics_data() -> Dict[str, Any]:
        counts = member_counts_snapshot()
        finance = finance_snapshot()
        services = service_rollups()
        overview = {
            "teams_count": counts["teams_count"],
            "members_count": counts["members_count"],
            "active_members": counts["active_members"],
            "expired_members": counts["expired_members"],
            "soon_members": counts["soon_members"],
            "trials_count": counts["trials_count"],
            "balance": finance["balance"],
            "growth": growth_ratio(finance["income_this_month"], finance["income_last_month"]),
            "sales_this_month": finance["sales_this_month"],
            "sales_last_month": finance["sales_last_month"],
            "renewals_this_month": finance["renewals_this_month"],
            "renewals_last_month": finance["renewals_last_month"],
            "deposits_this_month": finance["deposits_this_month"],
            "deposits_last_month": finance["deposits_last_month"],
            "withdrawals_this_month": finance["withdrawals_this_month"],
            "withdrawals_last_month": finance["withdrawals_last_month"],
            "net_this_month": finance["net_this_month"],
            "net_last_month": finance["net_last_month"],
            "total_income": finance["total_income"],
            "total_sales": finance["total_sales"],
            "total_renewals": finance["total_renewals"],
            "total_deposits": finance["total_deposits"],
            "total_withdrawals": finance["total_withdrawals"],
            "active_teams": counts["active_teams"],
            "expired_teams": counts["expired_teams"],
        }
        top_service = max(services, key=lambda item: (item["members"], item["revenue"]), default=None)
        top_revenue_service = max(services, key=lambda item: (item["revenue"], item["members"]), default=None)
        return {"overview": overview, "top_service": top_service, "top_revenue_service": top_revenue_service, "top_services": services[:3], "services": services[:8]}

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
            "member_financial_corrected": "تصحيح مالي للعضو",
            "member_added": "إضافة بيع",
            "member_updated": "تحديث عضو",
            "member_expiry_reminder_sent": "إعادة إرسال تنبيه انتهاء العضوية",
            "member_custom_email_sent": "إرسال رسالة بريد للعضو",
            "member_deleted": "حذف عضو",
            "member_restored": "استعادة عضو",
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

        def activity_source_display_label(entity_type: str, action_key: str) -> str:
            normalized = str(entity_type or "").strip().lower()
            if not normalized or normalized == "-":
                action_value = str(action_key or "").strip().lower()
                if action_value.startswith("web_"):
                    normalized = "auth"
                elif "settings" in action_value or "template" in action_value:
                    normalized = "settings"
                else:
                    normalized = "system"
            source_labels = {
                "auth": "المصادقة",
                "settings": "الإعدادات",
                "system": "النظام",
                "member": "الأعضاء",
                "team": "الفرق",
                "deposit": "التوريد",
                "withdrawal": "السحوبات",
                "withdraw": "السحوبات",
                "user": "المستخدمون",
            }
            return source_labels.get(normalized, normalized.replace("_", " ") if normalized else "-")

        def activity_context_value(source_context: Any, action_key: Any, details_text: Any) -> str:
            normalized = str(source_context or "").strip().lower()
            action_value = str(action_key or "").strip().lower()
            details_value = str(details_text or "").strip().lower()
            if normalized == "web" or action_value.startswith("web_") or "from_web" in details_value or "via_account_security" in details_value:
                return "web"
            if normalized in {"web", "bot"}:
                return normalized
            return ""

        def activity_context_label(source_context: Any) -> str:
            normalized = str(source_context or "").strip().lower()
            if normalized == "web":
                return "الويب"
            if normalized == "bot":
                return "البوت"
            return "غير محدد"

        def format_activity_datetime(value: Any) -> str:
            raw = str(value or "").strip()
            if not raw:
                return "-"
            try:
                formatted = web.format_datetime_local(raw)
                if formatted:
                    return formatted
            except Exception:
                pass
            return raw.replace("T", " ")

        def split_activity_details(details_text: Any) -> Tuple[list[Dict[str, str]], str]:
            metadata = []
            raw = str(details_text or "").strip()
            if not raw or raw == "-":
                return metadata, "-"
            residual_parts = []
            for raw_part in [segment.strip() for segment in raw.split(",")]:
                if not raw_part:
                    continue
                if "=" in raw_part:
                    key, value = raw_part.split("=", 1)
                    key = key.strip()
                    value = value.strip()
                    if key and value:
                        normalized_key = key.lower().replace(" ", "_")
                        if normalized_key == "store_key":
                            continue
                        metadata.append({"key": key, "label": key.replace("_", " "), "value": value})
                        continue
                normalized_part = raw_part.lower().replace(" ", "_")
                if normalized_part.startswith("store_key="):
                    continue
                residual_parts.append(raw_part.replace("_", " "))
            return metadata, "، ".join(residual_parts) if residual_parts else "-"

        def activity_meta_label(key: str) -> str:
            labels = {
                "type": "النوع",
                "name": "الاسم",
                "email": "البريد الإلكتروني",
                "joined_at": "تاريخ الانضمام",
                "contact_method": "طريقة التواصل",
                "duration_days": "المدة بالأيام",
                "team_id": "الفريق",
                "service": "الخدمة",
                "difference": "الفرق",
                "amount": "المبلغ",
                "payment_method": "طريقة الدفع",
                "is_trial": "حالة الدفع",
                "web_username": "اسم دخول الويب",
                "web_enabled": "دخول الويب",
                "role": "الدور",
                "permissions": "الصلاحيات",
                "is_active": "نشط",
                "reason": "السبب",
                "note": "الملاحظة",
                "created_at": "تاريخ الإنشاء",
                "ends_at": "تاريخ الانتهاء",
                "notes": "الملاحظات",
                "ip": "IP",
                "deleted_item_id": "معرّف الحذف",
            }
            normalized = str(key or "").strip().lower().replace(" ", "_")
            return labels.get(normalized, normalized.replace("_", " "))

        def activity_meta_value(key: str, value: Any) -> str:
            normalized = str(key or "").strip().lower().replace(" ", "_")
            text = str(value or "-").strip() or "-"
            if normalized in {"old_is_trial", "new_is_trial"}:
                return "غير دافع" if text in {"1", "true", "True"} else "مدفوع"
            if normalized in {"old_web_enabled", "new_web_enabled", "old_is_active", "new_is_active"}:
                return "نعم" if text in {"1", "true", "True"} else "لا"
            if normalized == "type" and text == "financial_correction":
                return "تصحيح مالي"
            if normalized == "team_id" and text == "none":
                return "-"
            return text.replace("_", " ")

        per_page = min(max(limit, 1), 30)
        source_filter = source_filter if source_filter in {"web", "bot"} else ""
        data = query_activity_logs_page(
            action_filter=action_filter,
            user_filter=user_filter,
            source_filter=source_filter,
            sort_by=sort_by,
            page=page,
            per_page=per_page,
        )
        rows = list(data["rows"])
        for row in rows:
            metadata_items, description_text = split_activity_details(row.get("details"))
            old_values: Dict[str, str] = {}
            new_values: Dict[str, str] = {}
            prepared_meta_items = []
            change_items = []
            for item in metadata_items:
                key = str(item.get("key") or "").strip()
                normalized = key.lower().replace(" ", "_")
                value = activity_meta_value(normalized, item.get("value"))
                if normalized.startswith("old_"):
                    old_values[normalized[4:]] = value
                    continue
                if normalized.startswith("new_"):
                    new_values[normalized[4:]] = value
                    continue
                prepared_meta_items.append({"label": activity_meta_label(normalized), "value": value})
            for field_name in sorted(set(old_values) | set(new_values)):
                old_value = old_values.get(field_name, "-")
                new_value = new_values.get(field_name, "-")
                if old_value == new_value:
                    continue
                change_items.append(
                    {
                        "field_key": field_name,
                        "field_label": activity_meta_label(field_name),
                        "old_value": old_value,
                        "new_value": new_value,
                    }
                )
            row["action_label"] = activity_action_label(str(row.get("action_key") or ""))
            row["created_at_label"] = format_activity_datetime(row.get("created_at"))
            row["change_items"] = change_items
            row["changed_fields_text"] = "، ".join(item["field_label"] for item in change_items)
            row["details_text"] = description_text if description_text != "-" else (f"تم تعديل: {row['changed_fields_text']}" if change_items else "-")
            row["metadata_items"] = prepared_meta_items
            row["source_display_label"] = activity_source_display_label(str(row.get("entity_type") or ""), str(row.get("action_key") or ""))
            row["source_context"] = activity_context_value(row.get("source_context"), row.get("action_key"), row.get("details"))
            row["source_context_label"] = activity_context_label(row["source_context"])
            row["user_name"] = str(row.get("user_name") or "").strip() or "-"
        if sort_by not in ACTIVITY_SORT_OPTIONS:
            sort_by = "newest"
        page_data = _pages_bundle(web, data["total"], data["page"], data["per_page"])
        return {
            "logs": rows,
            "activity_total": data["total"],
            "activity_pages": page_data["pages"],
            "activity_page": page_data["page"],
            "activity_links": page_data["page_links"],
            "action_options": [
                {"value": action_key, "label": activity_action_label(action_key)}
                for action_key in data["action_options"]
            ],
            "user_options": data["user_options"],
            "source_options": [
                {"value": "web", "label": activity_context_label("web")},
                {"value": "bot", "label": activity_context_label("bot")},
            ],
            "selected_action": action_filter,
            "selected_action_label": activity_action_label(action_filter) if action_filter else "",
            "selected_user_filter": user_filter,
            "selected_source_filter": source_filter,
            "selected_source_filter_label": activity_context_label(source_filter) if source_filter else "",
            "selected_sort_by": sort_by,
            "sort_options": [
                {"value": "newest", "label": "الأحدث"},
                {"value": "oldest", "label": "الأقدم"},
                {"value": "user_asc", "label": "اسم المستخدم أ-ي"},
                {"value": "action_asc", "label": "نوع الإجراء أ-ي"},
            ],
        }

    def fetch_trash_data(*, entity_type: str = "", deleted_via: str = "", deleted_by: str = "", search_text: str = "", sort_by: str = "newest", page: int = 1, limit: int = 500) -> Dict[str, Any]:
        per_page = min(max(limit, 1), 20)
        data = query_deleted_items_page(
            entity_type=entity_type,
            deleted_via=deleted_via,
            deleted_by=deleted_by,
            search_text=search_text,
            page=page,
            per_page=per_page,
        )
        rows = list(data["rows"])
        if sort_by not in TRASH_SORT_OPTIONS:
            sort_by = "newest"
        if sort_by == "oldest":
            rows.sort(key=lambda row: int(row.get("id") or 0))
        elif sort_by == "name_asc":
            rows.sort(key=lambda row: (((row.get("display_name") or row.get("entity_name") or "").strip().lower()), int(row.get("id") or 0)))
        elif sort_by == "type_asc":
            rows.sort(key=lambda row: (((row.get("entity_type") or "").strip().lower()), ((row.get("display_name") or row.get("entity_name") or "").strip().lower()), int(row.get("id") or 0)))
        else:
            rows.sort(key=lambda row: int(row.get("id") or 0), reverse=True)
        member_count = 0
        team_count = 0
        withdrawal_count = 0
        deposit_count = 0
        user_count = 0
        via_rows: List[Dict[str, Any]] = []
        deleted_by_options: List[Dict[str, Any]] = []
        con = get_conn()
        cur = con.cursor()
        try:
            cur.execute("SELECT entity_type, COUNT(*) FROM deleted_items WHERE restored_at IS NULL GROUP BY entity_type")
            for row in cur.fetchall():
                entity_key = row[0] or ""
                count_value = int(row[1] or 0)
                if entity_key == "member":
                    member_count = count_value
                elif entity_key == "team":
                    team_count = count_value
                elif entity_key == "withdrawal":
                    withdrawal_count = count_value
                elif entity_key == "deposit":
                    deposit_count = count_value
                elif entity_key == "user":
                    user_count = count_value
        except Exception:
            member_count = 0
            team_count = 0
            withdrawal_count = 0
            deposit_count = 0
            user_count = 0

        try:
            cur.execute(
                """
                SELECT COALESCE(deleted_via, '') AS deleted_via, COUNT(*) AS count
                FROM deleted_items
                WHERE restored_at IS NULL
                GROUP BY COALESCE(deleted_via, '')
                ORDER BY count DESC, deleted_via ASC
                """
            )
            via_rows = [
                {"deleted_via": row[0] or "", "count": int(row[1] or 0)}
                for row in cur.fetchall()
            ]
        except Exception:
            via_rows = []

        try:
            cur.execute(
                """
                SELECT
                    COALESCE(deleted_by_name, '') AS deleted_by_name,
                    COALESCE(deleted_by_id, '') AS deleted_by_id,
                    COUNT(*) AS count
                FROM deleted_items
                WHERE restored_at IS NULL
                GROUP BY COALESCE(deleted_by_name, ''), COALESCE(deleted_by_id, '')
                ORDER BY count DESC, deleted_by_name ASC
                """
            )
            deleted_by_options = [
                {
                    "deleted_by_name": row[0] or "",
                    "deleted_by_id": row[1] or "",
                    "count": int(row[2] or 0),
                }
                for row in cur.fetchall()
            ]
        except Exception:
            deleted_by_options = []
        finally:
            con.close()
        type_labels = {
            "member": "الأعضاء",
            "team": "الفرق",
            "withdrawal": "السحوبات",
            "deposit": "التوريدات",
            "user": "المستخدمون",
        }
        type_counts = {
            "member": member_count,
            "team": team_count,
            "withdrawal": withdrawal_count,
            "deposit": deposit_count,
            "user": user_count,
        }
        if data.get("total") and not any(type_counts.values()):
            for row in rows:
                entity_key = row.get("entity_type") or ""
                if entity_key in type_counts:
                    type_counts[entity_key] += 1
        visible_types = {row.get("entity_type") for row in rows if row.get("entity_type")}
        if entity_type:
            visible_types.add(entity_type)
        available_types = [
            {"value": value, "label": type_labels[value], "count": type_counts.get(value, 0)}
            for value in ("member", "team", "withdrawal", "deposit", "user")
            if type_counts.get(value, 0) or value in visible_types
        ]
        if not via_rows:
            fallback_via: Dict[str, int] = {}
            for row in rows:
                key = (row.get("deleted_via") or "").strip()
                fallback_via[key] = fallback_via.get(key, 0) + 1
            via_rows = [{"deleted_via": key, "count": count} for key, count in fallback_via.items()]
        deleted_by_counts: Dict[tuple[str, str], int] = {}
        for row in deleted_by_options:
            key = (str(row.get("deleted_by_name") or ""), str(row.get("deleted_by_id") or ""))
            deleted_by_counts[key] = int(row.get("count") or 0)
        if not deleted_by_counts:
            for row in rows:
                key = (str(row.get("deleted_by_name") or ""), str(row.get("deleted_by_id") or ""))
                deleted_by_counts[key] = deleted_by_counts.get(key, 0) + 1
        for user in list_bot_users(active_only=False):
            user_id = str(user[0] or "")
            user_name = str(user[1] or "")
            key = (user_name, user_id)
            deleted_by_counts.setdefault(key, 0)
        deleted_by_options = [
            {"deleted_by_name": key[0], "deleted_by_id": key[1], "count": count}
            for key, count in sorted(
                deleted_by_counts.items(),
                key=lambda item: ((item[0][0] or item[0][1] or "").strip().lower(), -item[1]),
            )
            if key[0] or key[1]
        ]
        via_options = [
            {
                "value": row["deleted_via"] or "",
                "label": row["deleted_via"] or "غير محدد",
                "count": int(row["count"] or 0),
            }
            for row in via_rows
        ]
        page_data = _pages_bundle(web, data["total"], data["page"], data["per_page"])
        return {
            "trash_items": rows,
            "trash_total": data["total"],
            "trash_pages": page_data["pages"],
            "trash_page": page_data["page"],
            "trash_links": page_data["page_links"],
            "selected_trash_type": entity_type,
            "selected_deleted_via": deleted_via,
            "selected_deleted_by": deleted_by,
            "selected_search_text": search_text,
            "selected_sort_by": sort_by,
            "trash_counts": {
                "member": member_count,
                "team": team_count,
                "withdrawal": withdrawal_count,
                "deposit": deposit_count,
                "user": user_count,
            },
            "trash_type_options": available_types,
            "trash_via_options": via_options,
            "trash_deleted_by_options": deleted_by_options,
            "sort_options": [
                {"value": "newest", "label": "الأحدث"},
                {"value": "oldest", "label": "الأقدم"},
                {"value": "name_asc", "label": "الاسم أ-ي"},
                {"value": "type_asc", "label": "النوع أ-ي"},
            ],
        }


    def _ensure_payment_method_allowed(method: str) -> str:
        normalized_method = validate_payment_method(method)
        allowed = {name for name, _is_active in list_payment_method_options(active_only=True)}
        if normalized_method not in allowed:
            raise ValueError("invalid_payment_method")
        return normalized_method

    def _ensure_contact_method_allowed(method: str) -> str:
        normalized_method = validate_contact_method(method)
        allowed_methods = {key for key, _label, _is_active in list_contact_method_options(active_only=True)}
        if normalized_method not in allowed_methods:
            raise ValueError("invalid_contact_method")
        return normalized_method

    def _activity_detail_parts(pairs: list[tuple[str, Any]]) -> str:
        parts = []
        for key, value in pairs:
            text = str(value if value is not None else "-").strip() or "-"
            parts.append(f"{key}={text}")
        return ", ".join(parts)

    def _append_change_pair(parts: list[tuple[str, Any]], field: str, old_value: Any, new_value: Any) -> None:
        old_text = str(old_value if old_value is not None else "-").strip() or "-"
        new_text = str(new_value if new_value is not None else "-").strip() or "-"
        if old_text == new_text:
            return
        parts.append((f"old_{field}", old_text))
        parts.append((f"new_{field}", new_text))


    def user_add_submit_secure(request: Request, user_id: int = Form(...), name: str = Form(...), role: str = Form("user")) -> Response:
        redirect = web.require_auth(request)
        if redirect:
            return redirect
        try:
            clean_name = validate_member_name(name)
            normalized_role = (role or "user").strip().lower()
            if normalized_role not in {"admin", "staff", "user"}:
                normalized_role = "user"
            upsert_bot_user(user_id, clean_name, role=normalized_role, is_active=True)
            operator_id, operator_name = web.web_operator(request)
            web.log_activity(operator_id, operator_name, "user_added", "user", str(user_id), f"name={clean_name}, role={normalized_role}")
            web.flash(request, "success", "تمت إضافة المستخدم.")
        except Exception as exc:
            web.flash(request, "danger", _error_text(exc, "تعذر إضافة المستخدم."))
        return RedirectResponse(f"/users?selected_user_id={user_id}", status_code=303)

    @app.post("/users/{user_id}/delete")
    def user_delete_submit(request: Request, user_id: int) -> Response:
        redirect = web.require_auth(request)
        if redirect:
            return redirect
        operator_id, operator_name = web.web_operator(request)
        if web.current_user_id(request) == int(user_id):
            web.flash(request, "danger", "لا يمكنك حذف المستخدم الحالي أثناء تسجيل الدخول.")
            return RedirectResponse(f"/users?selected_user_id={user_id}", status_code=303)
        try:
            deleted_item_id = delete_bot_user(user_id, operator_id, operator_name, "web")
            if not deleted_item_id:
                web.flash(request, "danger", "المستخدم غير موجود.")
                return RedirectResponse("/users", status_code=303)
            web.log_activity(operator_id, operator_name, "user_deleted", "user", str(user_id), f"deleted_from_web, deleted_item_id={deleted_item_id}")
            web.flash(request, "success", "تم حذف المستخدم وإلغاء أي وصول مرتبط به بنجاح.")
            return RedirectResponse("/users", status_code=303)
        except Exception as exc:
            message = {
                "cannot_delete_bootstrap_user": "لا يمكن حذف المستخدم الأساسي المسؤول عن النظام.",
                "cannot_delete_last_admin": "لا يمكن حذف آخر مدير موجود في النظام.",
            }.get(str(exc), _error_text(exc, "تعذر حذف المستخدم."))
            web.flash(request, "danger", message)
            return RedirectResponse(f"/users?selected_user_id={user_id}", status_code=303)

    @app.post("/users/{user_id}/web-access")
    def user_web_access_submit(
        request: Request,
        user_id: int,
        web_username: str = Form(""),
        web_password: str = Form(""),
        web_password_touched: str = Form("0"),
        web_enabled: str = Form("1"),
        password_reset_required: str = Form("0"),
    ) -> Response:
        redirect = web.require_auth(request)
        if redirect:
            return redirect
        user = next((item for item in web.fetch_users_data(user_id)["users"] if item["user_id"] == user_id), None)
        if not user:
            web.flash(request, "danger", "المستخدم غير موجود.")
            return RedirectResponse("/users", status_code=303)
        try:
            enabled = str(web_enabled).strip() == "1"
            current_web_username = str(user.get("web_username") or "").strip() or "-"
            current_web_enabled = "1" if bool(user.get("web_enabled")) else "0"
            current_password_reset_required = "1" if bool(user.get("password_reset_required")) else "0"
            target_username = (web_username or "").strip() or user.get("web_username", "")
            password_hash = None
            require_password_change = str(password_reset_required).strip() == "1"
            
            if target_username:
                target_username = validate_web_username(target_username)
                # التحقق من عدم تكرار اسم المستخدم لحساب آخر
                existing = get_web_user_by_username(target_username)
                if existing and int(existing[0]) != user_id:
                    web.flash(request, "danger", "اسم دخول الويب هذا محجوز بالفعل لحساب آخر.")
                    return RedirectResponse(f"/users?selected_user_id={user_id}", status_code=303)
                    
            password_touched = str(web_password_touched).strip() == "1"
            if password_touched and web_password:
                if len(web_password) < 8:
                    raise ValueError("invalid_web_password")
                password_hash = hash_password(web_password)
                
            if target_username:
                set_web_credentials(
                    user_id,
                    target_username,
                    password_hash,
                    web_enabled=enabled,
                    require_password_change=require_password_change,
                )
            else:
                set_web_access_enabled(user_id, enabled)
                set_web_password_reset_required(user_id, require_password_change)
                
            operator_id, operator_name = web.web_operator(request)
            detail_parts: list[tuple[str, Any]] = []
            _append_change_pair(detail_parts, "web_username", current_web_username, target_username or "-")
            _append_change_pair(detail_parts, "web_enabled", current_web_enabled, "1" if enabled else "0")
            _append_change_pair(
                detail_parts,
                "password_reset_required",
                current_password_reset_required,
                "1" if require_password_change else "0",
            )
            if password_touched and web_password:
                detail_parts.append(("password_changed", "yes"))
            web.log_activity(operator_id, operator_name, "user_permission_updated", "user", str(user_id), _activity_detail_parts(detail_parts) if detail_parts else "web_access_saved")
            web.flash(request, "success", "تم حفظ إعدادات دخول الويب.")
        except Exception as exc:
            message = "كلمة مرور الويب يجب أن تكون 8 أحرف على الأقل." if str(exc) == "invalid_web_password" else _error_text(exc, "تعذر حفظ إعدادات الويب.")
            web.flash(request, "danger", message)
        return RedirectResponse(f"/users?selected_user_id={user_id}", status_code=303)


    def members_add_secure(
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
        redirect = web.require_auth(request)
        if redirect:
            return redirect
        action_fingerprint = ""
        action_claimed = False
        member_created = False
        try:
            clean_name = validate_member_name(name)
            clean_email = validate_email(email)
            normalized_service_hint = (service_hint or "").strip()
            normalized_team_value = str(team_id or "").strip()
            if not normalized_service_hint and not normalized_team_value:
                raise ValueError("service_and_team_required")
            if not normalized_service_hint:
                raise ValueError("service_required")
            if not normalized_team_value:
                raise ValueError("team_required")
            joined_date = validate_joined_at(joined_at)
            trial_flag = _member_unpaid_flag(is_trial)
            submitted_amount = parse_non_negative_amount(amount)
            normalized_amount = submitted_amount
            no_team_selected = normalized_team_value == "__other__"
            normalized_purchase_cost: Optional[float] = None
            resolved_supplier_id: Optional[int] = None
            if no_team_selected:
                if not str(purchase_cost or "").strip():
                    raise ValueError("purchase_cost_required")
                try:
                    normalized_purchase_cost = parse_non_negative_amount(purchase_cost)
                except ValueError as exc:
                    raise ValueError("invalid_purchase_cost") from exc
                try:
                    resolved_supplier_id = web.resolve_supplier_selection(supplier_id, supplier_name, require_value=True)
                except ValueError as exc:
                    raise ValueError("supplier_required") from exc
            normalized_payment = _ensure_payment_method_allowed(payment_method)
            normalized_contact = _ensure_contact_method_allowed(contact_method)
            resolved_days = parse_duration_days(duration_days_custom or duration_days)
            resolved_team_id = web.resolve_member_team_id(team_id, normalized_service_hint)
            team = fetch_team_for_edit(resolved_team_id) if resolved_team_id > 0 else None
            team_name = team["name"] if team else "بدون فريق"
            service_label = team["service_label"] if team else web.get_service_label(normalized_service_hint)
            service_key = team["service_key"] if team else normalized_service_hint
            if no_team_selected:
                effective_purchase_cost = float(normalized_purchase_cost or 0)
            else:
                existing_team_members = count_team_members(resolved_team_id)[0] if resolved_team_id else 0
                effective_purchase_cost, _purchase_cost_source = web.resolve_member_purchase_costs(
                    resolved_team_id,
                    team.get("team_cost") if team else 0,
                    0,
                    existing_team_members + 1,
                )
            operator_id, operator_name = web.web_operator(request)
            action_fingerprint = f"{operator_id}:{clean_email.lower()}:{joined_date.isoformat()}:{normalized_amount:.2f}:{resolved_days}:{resolved_team_id or 0}:{trial_flag}"
            if not web.begin_recent_action("member_add", action_fingerprint):
                raise ValueError("duplicate_recent_submission")
            action_claimed = True
            result = create_member_subscription(
                team_id=resolved_team_id or None,
                name=clean_name,
                email=clean_email,
                joined_at=joined_date,
                amount=normalized_amount,
                payment_method=normalized_payment,
                contact_method=normalized_contact,
                role=(role or "Member").strip() or "Member",
                is_trial=trial_flag,
                duration_days=resolved_days,
                team_name=team_name,
                service_label=service_label,
                service_key=service_key,
                purchase_cost=normalized_purchase_cost if no_team_selected else None,
                supplier_id=resolved_supplier_id,
                operator_id=operator_id,
                operator_name=operator_name,
            )
            member_created = True
            if normalized_purchase_cost is not None and normalized_purchase_cost > 0:
                withdrawal_reason = f"اشتراك {service_label} للعضو #{result['member_id']} ({clean_name})"
                add_withdrawal(normalized_purchase_cost, withdrawal_reason, operator_id, operator_name, allow_negative_balance=True)
                web.log_activity(operator_id, operator_name, "withdraw_added", "withdrawal", str(result["member_id"]), withdrawal_reason)
            net_profit = web.calculate_member_estimated_profit(normalized_amount, effective_purchase_cost, trial_flag)
            web.log_activity(operator_id, operator_name, "member_added", "member", str(result["member_id"]), f"name={clean_name}, team_id={resolved_team_id or 'none'}, service={service_key or '-'}, supplier_id={resolved_supplier_id or 0}, gross_amount={normalized_amount}, purchase_cost={float(effective_purchase_cost or 0)}, purchase_cost_source={'member' if no_team_selected else 'team_share'}, net_profit={net_profit}")
            if result.get("email_sent"):
                web.flash(request, "success", "تمت إضافة سجل البيع وإرسال الفاتورة إلى البريد بنجاح.")
            else:
                web.flash(request, "success", f"تمت إضافة سجل البيع، لكن البريد لم يرسل: {web.readable_email_delivery_error(result.get('email_status'))}")
            return RedirectResponse(f"/members?page=1&selected_member_id={result['member_id']}#selected-member-card", status_code=303)
        except Exception as exc:
            if action_claimed and not member_created:
                web.release_recent_action("member_add", action_fingerprint)
            web.flash(request, "danger", _error_text(exc, "تعذر إضافة سجل البيع."))
            if return_to.startswith("/members"):
                return RedirectResponse(return_to, status_code=303)
            return RedirectResponse("/members/add", status_code=303)

    def member_edit_submit_secure(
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
        redirect = web.require_auth(request)
        if redirect:
            return redirect
        request.state.inline_flash_context = str(inline_context or "").strip()
        existing_member = fetch_member_for_edit(member_id)
        redirect_url = f"/members/{member_id}/edit" + web.build_query_string(page=page, team_id=team_id_filter, service_key=service_key, status=status, is_trial=is_trial_filter, search_text=search_text)
        if not existing_member:
            web.flash(request, "danger", "سجل البيع غير موجود.")
            return RedirectResponse("/members", status_code=303)
        try:
            selected_section = str(submit_section or "").strip().lower()
            if selected_section not in {"customer", "subscription", "payment"}:
                raise ValueError("invalid_submit_section")

            current_name = str(existing_member.get("name") or "").strip()
            current_email = str(existing_member.get("email") or "").strip()
            current_joined_at = str(existing_member.get("joined_at") or "").strip()
            current_contact_method = str(existing_member.get("contact_method") or "").strip()
            current_duration_days = str(existing_member.get("duration_days") or "").strip()
            current_team_id = str(existing_member.get("team_id") or "none").strip() or "none"
            current_service_key = str(existing_member.get("service_key") or "-").strip() or "-"
            current_amount = round(float(existing_member.get("amount") or 0), 2)
            current_trial = bool(existing_member.get("is_trial"))
            current_payment_method = (existing_member.get("payment_method") or "").strip()

            clean_name = current_name
            clean_email = current_email
            normalized_contact = current_contact_method
            joined_date = web.parse_iso_date(current_joined_at) or date.today()
            resolved_days = parse_duration_days(current_duration_days or "30")
            normalized_amount = current_amount
            normalized_payment = current_payment_method
            submitted_trial = current_trial
            resolved_team_id = int(existing_member.get("team_id") or 0) or None
            normalized_service_key = (existing_member.get("service_key") or "").strip() or None

            if selected_section in {"all", "customer"}:
                clean_name = validate_member_name(name)
                clean_email = validate_email(email)
                normalized_contact = _ensure_contact_method_allowed(contact_method)
                update_member(
                    member_id,
                    name=clean_name,
                    email=clean_email,
                    contact_method=normalized_contact,
                )

            if selected_section in {"all", "subscription"}:
                joined_date = validate_joined_at(joined_at)
                resolved_days = parse_duration_days(duration_days_custom or duration_days)
                resolved_team_id = web.resolve_member_team_id(team_id, service_hint, existing_member.get("service_key", ""))
                normalized_service_key = (service_hint or existing_member.get("service_key") or "").strip() or None
                no_team_selected = not resolved_team_id
                normalized_purchase_cost = 0.0
                resolved_supplier_id: Optional[int] = None
                if no_team_selected:
                    if not str(purchase_cost or "").strip():
                        raise ValueError("purchase_cost_required")
                    try:
                        normalized_purchase_cost = parse_non_negative_amount(purchase_cost)
                    except ValueError as exc:
                        raise ValueError("invalid_purchase_cost") from exc
                    try:
                        resolved_supplier_id = web.resolve_supplier_selection(supplier_id, supplier_name, require_value=True)
                    except ValueError as exc:
                        raise ValueError("supplier_required") from exc
                move_member_to_team(member_id, resolved_team_id or None, normalized_service_key, supplier_id=resolved_supplier_id)
                update_member(
                    member_id,
                    joined_at=joined_date,
                    duration_days=resolved_days,
                    purchase_cost=normalized_purchase_cost if no_team_selected else 0,
                )
                sync_member_sale_invoice_period(member_id, joined_date, resolved_days)

            if selected_section in {"all", "payment"}:
                submitted_amount = parse_non_negative_amount(amount)
                normalized_payment = _ensure_payment_method_allowed(payment_method)
                submitted_trial = _member_unpaid_flag(is_trial)
                normalized_amount = submitted_amount
                update_member(
                    member_id,
                    payment_method=normalized_payment,
                    is_trial=1 if submitted_trial else 0,
                )
                sync_member_sale_amount(member_id, normalized_amount)
                refreshed_member = fetch_member_detail(member_id)
                if refreshed_member and str(refreshed_member.get("invoice_number") or "").strip() not in {"", "-"}:
                    refresh_member_invoice_file(
                        member_id=member_id,
                        team_name=str(refreshed_member.get("team_name") or "-"),
                        service_label=str(refreshed_member.get("service_label") or "-"),
                    )

            amount_changed = round(normalized_amount, 2) != current_amount
            trial_changed = bool(submitted_trial) != current_trial
            payment_method_changed = normalized_payment != current_payment_method
            is_financial_correction = selected_section in {"all", "payment"} and (amount_changed or trial_changed or payment_method_changed)
            operator_id, operator_name = web.web_operator(request)
            if is_financial_correction:
                difference = round(normalized_amount - current_amount, 2)
                web.log_activity(
                    operator_id,
                    operator_name,
                    "member_financial_corrected",
                    "member",
                    str(member_id),
                    (
                        f"type=financial_correction, "
                        f"old_amount={_format_audit_amount(current_amount)}, "
                        f"new_amount={_format_audit_amount(normalized_amount)}, "
                        f"difference={_format_audit_amount(difference)}, "
                        f"old_is_trial={int(current_trial)}, "
                        f"new_is_trial={int(bool(submitted_trial))}, "
                        f"old_payment_method={current_payment_method or '-'}, "
                        f"new_payment_method={normalized_payment or '-'}, "
                        f"name={clean_name}, "
                        f"team_id={resolved_team_id or 'none'}, "
                        f"service={service_hint.strip() or existing_member.get('service_key', '-')}"
                    ),
                )
            else:
                detail_parts: list[tuple[str, Any]] = []
                if selected_section in {"all", "customer"}:
                    _append_change_pair(detail_parts, "name", current_name, clean_name)
                    _append_change_pair(detail_parts, "email", current_email, clean_email)
                    _append_change_pair(detail_parts, "contact_method", current_contact_method or "-", normalized_contact or "-")
                if selected_section in {"all", "subscription"}:
                    _append_change_pair(detail_parts, "joined_at", current_joined_at, joined_date.isoformat())
                    _append_change_pair(detail_parts, "duration_days", current_duration_days or "-", resolved_days)
                    _append_change_pair(detail_parts, "team_id", current_team_id, resolved_team_id or "none")
                    _append_change_pair(detail_parts, "service", current_service_key, normalized_service_key or "-")
                web.log_activity(
                    operator_id,
                    operator_name,
                    "member_updated",
                    "member",
                    str(member_id),
                    _activity_detail_parts(detail_parts) if detail_parts else f"section={selected_section}",
                )
            success_messages = {
                "customer": "تم حفظ بيانات العميل والسجل.",
                "subscription": "تم حفظ بيانات الاشتراك.",
                "payment": "تم حفظ بيانات الدفع.",
                "all": "تم تعديل بيانات سجل البيع.",
            }
            web.flash(request, "success", success_messages.get(selected_section, success_messages["all"]))
        except Exception as exc:
            web.flash(request, "danger", _error_text(exc, "تعذر تعديل سجل البيع."))
        return RedirectResponse(f"{redirect_url}#member-form-card", status_code=303)

    def member_renew_submit_secure(
        request: Request,
        member_id: int,
        page: int = 1,
        team_id: str = "",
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
        redirect = web.require_auth(request)
        if redirect:
            return redirect
        request.state.inline_flash_context = str(inline_context or "").strip()
        redirect_url = f"/members/{member_id}/renew" + web.build_query_string(page=page, team_id=team_id, service_key=service_key, status=status, is_trial=is_trial, search_text=search_text)
        member = fetch_member_detail(member_id)
        if not member:
            web.flash(request, "danger", "سجل البيع غير موجود.")
            return RedirectResponse("/members#members-list-card", status_code=303)
        action_fingerprint = ""
        action_claimed = False
        renewal_committed = False
        try:
            selected_days = parse_duration_days(extra_days)
            renewal_amount_value = member["amount"] if renew_amount_mode != "custom" else parse_non_negative_amount(renewal_amount)
            normalized_renewal_start_raw = (renewal_start_at or "").strip()
            resolved_renewal_start = None
            if normalized_renewal_start_raw:
                resolved_renewal_start = web.parse_iso_date(normalized_renewal_start_raw)
                if resolved_renewal_start is None:
                    raise ValueError("invalid_renewal_start_at")
            operator_id, operator_name = web.web_operator(request)
            normalized_service_hint = str(service_hint or member.get("service_key") or "").strip()
            normalized_team_value = str(renew_team_id or "").strip()
            if not normalized_team_value:
                current_team_id = int(member.get("team_id") or 0)
                normalized_team_value = str(current_team_id) if current_team_id > 0 else "__other__"
            no_team_selected = normalized_team_value == "__other__"
            if no_team_selected and not normalized_service_hint:
                raise ValueError("service_required")

            resolved_team_id = web.resolve_member_team_id(normalized_team_value, normalized_service_hint, member.get("service_key") or "")
            selected_team = web.fetch_team_for_edit(resolved_team_id) if resolved_team_id > 0 else None
            normalized_service_key = ((selected_team.get("service_key") or selected_team.get("service_type")) if selected_team else normalized_service_hint) or normalized_service_hint
            normalized_purchase_cost: Optional[float] = None
            resolved_supplier_id: Optional[int] = None
            if no_team_selected:
                if not str(purchase_cost or "").strip():
                    raise ValueError("purchase_cost_required")
                try:
                    normalized_purchase_cost = parse_non_negative_amount(purchase_cost)
                except ValueError as exc:
                    raise ValueError("invalid_purchase_cost") from exc
                try:
                    resolved_supplier_id = web.resolve_supplier_selection(supplier_id, supplier_name, require_value=True)
                except ValueError as exc:
                    raise ValueError("supplier_required") from exc
            if no_team_selected:
                effective_purchase_cost = float(normalized_purchase_cost or 0)
            else:
                existing_team_members = count_team_members(resolved_team_id)[0] if resolved_team_id else 0
                current_team_id = int(member.get("team_id") or 0)
                target_team_members = existing_team_members if current_team_id == int(resolved_team_id or 0) else existing_team_members + 1
                effective_purchase_cost, _purchase_cost_source = web.resolve_member_purchase_costs(
                    resolved_team_id,
                    selected_team.get("team_cost") if selected_team else 0,
                    0,
                    target_team_members,
                )

            action_fingerprint = f"{operator_id}:{member_id}:{selected_days}:{float(renewal_amount_value or 0):.2f}:{resolved_renewal_start.isoformat() if resolved_renewal_start else 'auto'}:{resolved_team_id or 0}:{normalized_service_key or '-'}:{float(normalized_purchase_cost or 0):.2f}:{resolved_supplier_id or 0}"
            if not web.begin_recent_action("member_renew", action_fingerprint, window_seconds=300.0):
                raise ValueError("duplicate_recent_submission")
            action_claimed = True
            with business_transaction():
                move_member_to_team(
                    member_id,
                    resolved_team_id or None,
                    normalized_service_key or None,
                    supplier_id=resolved_supplier_id,
                )
                update_member(member_id, purchase_cost=normalized_purchase_cost if no_team_selected else 0)
                result = web.perform_member_renewal(
                    member_id=member_id,
                    selected_days=selected_days,
                    renewal_amount=renewal_amount_value,
                    operator_id=operator_id,
                    operator_name=operator_name,
                    renewal_start_at=resolved_renewal_start,
                    payment_method=renewal_payment_method.strip() or None,
                )
                if normalized_purchase_cost is not None and normalized_purchase_cost > 0:
                    service_label = str(result.get("service_label") or web.get_service_label(normalized_service_key) or normalized_service_key or "-").strip() or "-"
                    withdrawal_reason = f"تجديد {service_label} للعضو #{member_id} ({member.get('name') or '-'})"
                    add_withdrawal(normalized_purchase_cost, withdrawal_reason, operator_id, operator_name, allow_negative_balance=True)
                    web.log_activity(operator_id, operator_name, "withdraw_added", "withdrawal", str(member_id), withdrawal_reason)
                net_profit = web.calculate_member_estimated_profit(renewal_amount_value, effective_purchase_cost, member.get("is_trial"))
                web.log_activity(operator_id, operator_name, "member_updated", "member", str(member_id), f"renewed={selected_days}, amount={renewal_amount_value}, invoice={result['invoice_number']}, team_id={resolved_team_id or 'none'}, service={normalized_service_key or '-'}, supplier_id={resolved_supplier_id or 0}, purchase_cost={float(effective_purchase_cost or 0)}, purchase_cost_source={'member' if no_team_selected else 'team_share'}, net_profit={net_profit}")
            renewal_committed = True
            email_note = " وتم إرسال الفاتورة إلى البريد." if result.get("email_sent") else f" تم حفظ التجديد لكن تعذر إرسال البريد: {web.readable_email_delivery_error(result.get('email_status'))}."
            web.flash(request, "success", f"تم تجديد الاشتراك حتى {result['new_ends_at'].isoformat()} بمبلغ {result['price_text']}.{email_note}")
        except Exception as exc:
            if action_claimed and not renewal_committed:
                web.release_recent_action("member_renew", action_fingerprint)
            web.flash(request, "danger", _error_text(exc, "تعذر تجديد الاشتراك."))
        return RedirectResponse(f"{redirect_url}#member-renew-card", status_code=303)

    def member_resend_invoice_submit_secure(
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
        redirect = web.require_auth(request)
        if redirect:
            return redirect
        operator_id, operator_name = web.web_operator(request)
        action_fingerprint = f"{operator_id}:{member_id}:{return_mode or 'view'}"
        if not web.begin_recent_action("member_resend_invoice", action_fingerprint):
            web.flash(request, "danger", _error_text(ValueError("duplicate_recent_submission"), "تم استلام طلب مماثل مؤخرًا."))
        else:
            ok, message = resend_member_invoice_result(member_id)
            if not ok:
                web.release_recent_action("member_resend_invoice", action_fingerprint)
            web.log_activity(operator_id, operator_name, "member_updated", "member", str(member_id), "invoice_resent")
            web.flash(request, "success" if ok else "danger", message)
        if return_mode == "edit":
            redirect_url = f"/members/{member_id}/edit" + web.build_query_string(page=page, team_id=team_id, service_key=service_key, status=status, is_trial=is_trial, search_text=search_text)
            return RedirectResponse(f"{redirect_url}#selected-member-card", status_code=303)
        redirect_url = "/members" + web.build_query_string(page=page, team_id=team_id, service_key=service_key, status=status, is_trial=is_trial, search_text=search_text, selected_member_id=member_id)
        return RedirectResponse(f"{redirect_url}#selected-member-card", status_code=303)

    def member_send_expiry_reminder_submit_secure(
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
        redirect = web.require_auth(request)
        if redirect:
            return redirect
        member = web.fetch_member_detail(member_id)
        if not member:
            web.flash(request, "danger", "سجل البيع غير موجود.")
        else:
            member_email = str(member.get("email") or "").strip().lower()
            if not member_email:
                web.flash(request, "danger", "لا يوجد بريد إلكتروني محفوظ لهذا العميل.")
            else:
                status_info = member.get("status") or {}
                ends_at_value = str(status_info.get("ends_at") or "").strip()
                parsed_end_date = web.parse_iso_date(ends_at_value)
                days_left_raw = status_info.get("days_left")
                try:
                    days_left = int(days_left_raw)
                except Exception:
                    days_left = 0
                try:
                    ok, message = web.send_expiry_warning_email(
                        to_email=member_email,
                        customer_name=str(member.get("name") or "العميل"),
                        store_name=web.get_store_name(),
                        service_label=str(member.get("service_label") or member.get("service_key") or "-"),
                        team_name=str(member.get("team_name") or "-"),
                        end_date=ends_at_value or "-",
                        days_left=days_left,
                        invoice_number=str(member.get("invoice_number") or "-"),
                    )
                except Exception as exc:
                    ok, message = False, f"تعذر إرسال تنبيه الانتهاء: {exc}"
                if not ok:
                    message = web.readable_email_delivery_error(message)
                operator_id, operator_name = web.web_operator(request)
                if ok and parsed_end_date:
                    web.mark_member_expiry_notice(member_id, parsed_end_date)
                    web.log_activity(
                        operator_id,
                        operator_name,
                        "member_expiry_reminder_sent",
                        "member",
                        str(member_id),
                        f"email={member_email}, ends_at={ends_at_value or '-'}, days_left={days_left}",
                    )
                web.flash(request, "success" if ok else "danger", message)
        if return_mode == "edit":
            redirect_url = f"/members/{member_id}/edit" + web.build_query_string(page=page, team_id=team_id, service_key=service_key, status=status, is_trial=is_trial, search_text=search_text)
            return RedirectResponse(f"{redirect_url}#selected-member-card", status_code=303)
        redirect_url = "/members" + web.build_query_string(page=page, team_id=team_id, service_key=service_key, status=status, is_trial=is_trial, search_text=search_text, selected_member_id=member_id)
        return RedirectResponse(f"{redirect_url}#selected-member-card", status_code=303)

    def member_send_email_submit_secure(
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
        redirect = web.require_auth(request)
        if redirect:
            return redirect
        member = web.fetch_member_detail(member_id)
        if not member:
            web.flash(request, "danger", "سجل البيع غير موجود.")
        else:
            customer_group = web.fetch_customer_group(member_id)
            allowed_emails = {
                str(email).strip().lower()
                for email in ((customer_group or {}).get("emails") or [])
                if str(email or "").strip()
            }
            member_email = str(recipient_email or "").strip().lower() or str(member.get("email") or "").strip().lower()
            clean_subject = str(subject or "").strip()
            clean_message = str(message_body or "").strip()
            if not member_email:
                web.flash(request, "danger", "لا يوجد بريد إلكتروني محفوظ لهذا العميل.")
            elif allowed_emails and member_email not in allowed_emails:
                web.flash(request, "danger", "البريد المختار غير متاح لهذا العميل.")
            elif not clean_subject:
                web.flash(request, "danger", "اكتب عنوان الرسالة أولًا.")
            elif not clean_message:
                web.flash(request, "danger", "اكتب نص الرسالة أولًا.")
            else:
                ok, mail_status = web.send_custom_email(
                    to_email=member_email,
                    subject=clean_subject,
                    text_body=clean_message,
                )
                operator_id, operator_name = web.web_operator(request)
                if ok:
                    web.log_activity(
                        operator_id,
                        operator_name,
                        "member_custom_email_sent",
                        "member",
                        str(member_id),
                        f"email={member_email}, subject={clean_subject}",
                    )
                web.flash(request, "success" if ok else "danger", "تم إرسال الرسالة بنجاح." if ok else web.readable_email_delivery_error(mail_status))
        if return_to.startswith("/members") or return_to.startswith("/customers"):
            return RedirectResponse(return_to, status_code=303)
        if return_mode == "edit":
            redirect_url = f"/members/{member_id}/edit" + web.build_query_string(page=page, team_id=team_id, service_key=service_key, status=status, is_trial=is_trial, search_text=search_text)
            return RedirectResponse(f"{redirect_url}#member-custom-email-card", status_code=303)
        redirect_url = "/members" + web.build_query_string(page=page, team_id=team_id, service_key=service_key, status=status, is_trial=is_trial, search_text=search_text, selected_member_id=member_id)
        return RedirectResponse(f"{redirect_url}#member-custom-email-card", status_code=303)

    def member_cancel_submit_secure(
        request: Request,
        member_id: int,
        return_to: str = Form(""),
        purchase_refund_mode: str = Form("without_purchase_refund"),
    ) -> Response:
        redirect = web.require_permission(request, "members_delete", action=True)
        if redirect:
            return redirect
        operator_id, operator_name = web.web_operator(request)
        con = get_conn()
        cur = con.cursor()
        cur.execute(
            """
            SELECT
                m.id,
                m.name,
                m.email,
                m.amount,
                COALESCE(m.collected_amount, 0),
                m.payment_method,
                m.invoice_number,
                m.service_key,
                m.team_id,
                COALESCE(t.team_cost, 0),
                COALESCE(m.purchase_cost, 0),
                COALESCE((SELECT COUNT(*) FROM members mt WHERE mt.team_id = m.team_id), 0)
            FROM members m
            LEFT JOIN teams t ON t.id = m.team_id
            WHERE m.id=?
            """,
            (member_id,),
        )
        row = cur.fetchone()
        if not row:
            con.close()
            web.flash(request, "danger", "سجل البيع غير موجود أو تم إلغاؤه مسبقًا.")
            if return_to.startswith("/members") or return_to.startswith("/search") or return_to.startswith("/customers"):
                return RedirectResponse(return_to, status_code=303)
            return RedirectResponse("/members#members-list-card", status_code=303)
        member_name = str(row[1] or "-").strip() or "-"
        member_email = str(row[2] or "-").strip() or "-"
        member_amount = round(float(row[3] or 0), 2)
        collected_amount = round(float(row[4] or 0), 2)
        payment_method = str(row[5] or "-").strip() or "-"
        invoice_number = str(row[6] or "-").strip() or "-"
        service_key = str(row[7] or "").strip()
        team_id = int(row[8] or 0)
        team_cost = float(row[9] or 0)
        purchase_cost = float(row[10] or 0)
        team_member_count = int(row[11] or 0)
        effective_purchase_cost, purchase_cost_source = web.resolve_member_purchase_costs(
            team_id,
            team_cost,
            purchase_cost,
            team_member_count,
        )
        service_label = str(web.get_service_label(service_key) or service_key or "-").strip() or "-"
        cur.execute("SELECT COALESCE(SUM(amount), 0) FROM income_entries WHERE member_id=? AND source_type IN ('sale', 'renewal')", (member_id,))
        income_total = round(float((cur.fetchone() or [0])[0] or 0), 2)
        con.close()
        purchase_refund_mode = str(purchase_refund_mode or "without_purchase_refund").strip()
        if purchase_refund_mode not in {"with_purchase_refund", "without_purchase_refund"}:
            purchase_refund_mode = "without_purchase_refund"
        refund_amount = round(max(collected_amount, income_total), 2)
        purchase_refund_amount = (
            round(float(effective_purchase_cost or 0), 2)
            if purchase_refund_mode == "with_purchase_refund"
            else 0.0
        )
        deleted_item_id = web.delete_member(member_id, operator_id, operator_name, "cancel_subscription")
        if not deleted_item_id:
            web.flash(request, "danger", "تعذر إلغاء الاشتراك لأن سجل البيع لم يعد موجودًا.")
            if return_to.startswith("/members") or return_to.startswith("/search") or return_to.startswith("/customers"):
                return RedirectResponse(return_to, status_code=303)
            return RedirectResponse("/members#members-list-card", status_code=303)
        purchase_refund_entry_id = None
        if purchase_refund_amount > 0:
            purchase_refund_entry_id = add_system_deposit(
                purchase_refund_amount,
                f"purchase_refund_for_cancelled_member, member_id={member_id}, invoice={invoice_number}",
                operator_id,
                operator_name,
            )
        web.log_activity(operator_id, operator_name, "member_cancelled", "member", str(member_id), f"cancel_subscription, deleted_item_id={deleted_item_id or '-'}, amount={member_amount}, reversed_income={refund_amount}, purchase_refund_mode={purchase_refund_mode}, purchase_refund_amount={purchase_refund_amount}, purchase_refund_entry_id={purchase_refund_entry_id or '-'}, purchase_cost_source={purchase_cost_source}, withdrawal_added=0, name={member_name}, email={member_email}, invoice={invoice_number}")
        def _u(raw: str) -> str:
            return "".join(chr(int(part, 16)) for part in raw.split())
        cancel_title = _u("062a 0645 0020 0625 0644 063a 0627 0621 0020 0627 0634 062a 0631 0627 0643 0643 0020 0628 0646 062c 0627 062d")
        dear_customer = _u("0639 0645 064a 0644 0646 0627 0020 0627 0644 0639 0632 064a 0632")
        hello = _u("0645 0631 062d 0628 064b 0627")
        body_text = _u("0646 0648 062f 0020 0625 0628 0644 0627 063a 0643 0020 0628 0623 0646 0647 0020 062a 0645 0020 0625 0644 063a 0627 0621 0020 0627 0634 062a 0631 0627 0643 0643 0020 0628 0646 062c 0627 062d 0020 0648 062a 0645 0020 062a 0633 062c 064a 0644 0020 0627 0644 0627 0633 062a 0631 062f 0627 062f 0020 0641 064a 0020 0627 0644 0646 0638 0627 0645") + "."
        details_label = _u("062a 0641 0627 0635 064a 0644 0020 0627 0644 0625 0644 063a 0627 0621")
        service_text = _u("0627 0644 062e 062f 0645 0629")
        refund_text = _u("0627 0644 0645 0628 0644 063a 0020 0627 0644 0645 0633 062a 0631 062f")
        cancel_date_text = _u("062a 0627 0631 064a 062e 0020 0627 0644 0625 0644 063a 0627 0621")
        thanks_text = _u("0634 0643 0631 064b 0627 0020 0644 0627 0633 062a 062e 062f 0627 0645 0643 0020 062e 062f 0645 0627 062a 0646 0627") + "."
        recorded_text = _u("062a 0645 0020 062a 0633 062c 064a 0644 0020 0639 0645 0644 064a 0629 0020 0627 0644 0625 0644 063a 0627 0621 0020 0648 0627 0644 0627 0633 062a 0631 062f 0627 062f 0020 0641 064a 0020 0627 0644 0646 0638 0627 0645") + "."
        auto_footer = _u("0647 0630 0647 0020 0631 0633 0627 0644 0629 0020 062a 0644 0642 0627 0626 064a 0629 0020 0644 062a 0623 0643 064a 062f 0020 0625 0644 063a 0627 0621 0020 0627 0644 0627 0634 062a 0631 0627 0643") + "."
        arabic_comma = _u("060c")
        cancel_date = web.now_local().strftime("%Y-%m-%d %H:%M")
        refund_display = web.format_money(refund_amount)
        email_sent = False
        email_status = ""
        if member_email and member_email != "-" and "@" in member_email:
            display_name = member_name if member_name != "-" else ""
            greeting_name = display_name or dear_customer
            safe_name = escape(greeting_name)
            safe_service = escape(service_label)
            safe_refund = escape(refund_display)
            safe_cancel_date = escape(cancel_date)
            safe_store_name = escape(str(web.get_store_name() or "AI ZONE"))
            text_body = (
                f"{cancel_title}\n\n"
                f"{hello} {greeting_name}{arabic_comma}\n\n"
                f"{body_text}\n\n"
                f"{details_label}:\n"
                f"- {service_text}: {service_label}\n"
                f"- {refund_text}: {refund_display}\n"
                f"- {cancel_date_text}: {cancel_date}\n\n"
                f"{thanks_text}"
            )
            html_body = f'''\
<html lang="ar" dir="rtl">
  <body style="margin:0; padding:24px; font-family:Tahoma, Arial, sans-serif; background:#fff5f5; color:#1f2937;">
    <div style="max-width:720px; margin:0 auto; background:#ffffff; border-radius:22px; overflow:hidden; border:1px solid #fecaca; box-shadow:0 18px 42px rgba(127,29,29,0.12);">
      <div style="background:linear-gradient(135deg,#991b1b,#ef4444); color:#ffffff; padding:28px 32px;">
        <div style="font-size:13px; opacity:.88; letter-spacing:.4px;">{safe_store_name}</div>
        <h1 style="margin:10px 0 0; font-size:28px; line-height:1.45; color:#ffffff;">{cancel_title}</h1>
        <p style="margin:10px 0 0; font-size:15px; color:#fee2e2;">{recorded_text}</p>
      </div>
      <div style="padding:32px;">
        <p style="margin:0 0 14px; font-size:17px;">{hello} <strong>{safe_name}</strong>{arabic_comma}</p>
        <p style="margin:0 0 22px; line-height:1.9; color:#4b5563;">{body_text}</p>
        <div style="background:#fff7f7; border:1px solid #fecaca; border-radius:18px; padding:20px; margin-bottom:22px;">
          <div style="font-size:13px; color:#991b1b; margin-bottom:10px; font-weight:700;">{details_label}</div>
          <table style="width:100%; border-collapse:collapse;">
            <tr><td style="padding:12px 0; color:#6b7280; width:36%; border-bottom:1px solid #fee2e2;">{service_text}</td><td style="padding:12px 0; font-weight:800; border-bottom:1px solid #fee2e2;">{safe_service}</td></tr>
            <tr><td style="padding:12px 0; color:#6b7280; border-bottom:1px solid #fee2e2;">{refund_text}</td><td style="padding:12px 0; font-weight:900; color:#b91c1c; border-bottom:1px solid #fee2e2;">{safe_refund}</td></tr>
            <tr><td style="padding:12px 0; color:#6b7280;">{cancel_date_text}</td><td style="padding:12px 0; font-weight:800;">{safe_cancel_date}</td></tr>
          </table>
        </div>
        <p style="margin:0; line-height:1.9; color:#4b5563;">{thanks_text}</p>
      </div>
      <div style="padding:16px 32px; background:#fff7f7; color:#7f1d1d; font-size:13px; border-top:1px solid #fee2e2;">{auto_footer}</div>
    </div>
  </body>
</html>
'''
            email_sent, email_status = web.send_custom_email(
                to_email=member_email,
                subject=f"{cancel_title} | {service_label}",
                text_body=text_body,
                html_body=html_body,
            )
            web.log_activity(
                operator_id,
                operator_name,
                "member_cancel_email_sent" if email_sent else "member_cancel_email_failed",
                "member",
                str(member_id),
                f"email={member_email}, service={service_label}, refund={refund_display}, status={email_status}",
            )
        if refund_amount > 0:
            message = f"{_u('062a 0645 0020 0625 0644 063a 0627 0621 0020 0627 0644 0627 0634 062a 0631 0627 0643 0020 0648 0639 0643 0633 0020 0623 062b 0631 0020 0627 0644 0628 064a 0639 0020 0645 0646 0020 0627 0644 0625 064a 0631 0627 062f 0627 062a')}: {refund_display}. {_u('0644 0645 0020 064a 062a 0645 0020 062a 0633 062c 064a 0644 0020 0633 062d 0628 0020 0625 0636 0627 0641 064a 0020 062d 062a 0649 0020 0644 0627 0020 064a 062a 0645 0020 062e 0635 0645 0020 0627 0644 0645 0628 0644 063a 0020 0645 0631 062a 064a 0646')}."
        else:
            message = _u("062a 0645 0020 0625 0644 063a 0627 0621 0020 0627 0644 0627 0634 062a 0631 0627 0643 002e 0020 0644 0627 0020 064a 0648 062c 062f 0020 0645 0628 0644 063a 0020 0645 062f 0641 0648 0639 0020 0644 0639 0643 0633 0647 0020 0645 0646 0020 0627 0644 0631 0635 064a 062f 002e")
        if purchase_refund_amount > 0:
            message += f" {_u('062a 0645 0020 0627 0633 062a 0631 062c 0627 0639 0020 0633 0639 0631 0020 0627 0644 0634 0631 0627 0621 0020 0641 064a 0020 0627 0644 062d 0633 0627 0628 0627 062a')}: {web.format_money(purchase_refund_amount)}."
        if member_email and member_email != "-" and "@" in member_email:
            message += " " + (_u("062a 0645 0020 0625 0631 0633 0627 0644 0020 0625 064a 0645 064a 0644 0020 0627 0644 0625 0644 063a 0627 0621 0020 0644 0644 0639 0645 064a 0644 002e") if email_sent else f"{_u('0644 0643 0646 0020 062a 0639 0630 0631 0627 0644 0020 0625 064a 0645 064a 0644 0020 0627 0644 0625 0644 063a 0627 0621')}: {web.readable_email_delivery_error(email_status)}")
        web.flash(request, "success" if (not member_email or member_email == "-" or "@" not in member_email or email_sent) else "warning", message)
        if return_to.startswith("/members") or return_to.startswith("/search") or return_to.startswith("/customers"):
            return RedirectResponse(return_to, status_code=303)
        return RedirectResponse("/members#members-list-card", status_code=303)

    def member_delete_submit_secure(request: Request, member_id: int, return_to: str = Form("")) -> Response:
        redirect = web.require_auth(request)
        if redirect:
            return redirect
        operator_id, operator_name = web.web_operator(request)
        deleted_item_id = web.delete_member(member_id, operator_id, operator_name, "web")
        if not deleted_item_id:
            web.flash(request, "danger", "سجل البيع غير موجود أو لم يتم حذفه.")
            if return_to.startswith("/members") or return_to.startswith("/search"):
                return RedirectResponse(return_to, status_code=303)
            return RedirectResponse("/members#members-list-card", status_code=303)
        web.log_activity(
            operator_id,
            operator_name,
            "member_deleted",
            "member",
            str(member_id),
            f"deleted_from_web, deleted_item_id={deleted_item_id or '-'}",
        )
        web.flash(request, "success", "تم نقل سجل البيع إلى سلة المحذوفات ويمكن استعادته لاحقًا.")
        if return_to.startswith("/members") or return_to.startswith("/search"):
            return RedirectResponse(return_to, status_code=303)
        return RedirectResponse("/members#members-list-card", status_code=303)

    def member_delete_invoice_submit_secure(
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
        redirect = web.require_auth(request)
        if redirect:
            return redirect

        normalized_invoice = str(invoice_number or "").strip()
        redirect_url = "/members" + web.build_query_string(
            page=page,
            team_id=team_id,
            service_key=service_key,
            status=status,
            is_trial=is_trial,
            search_text=search_text,
            selected_member_id=member_id,
        )
        if not normalized_invoice:
            web.flash(request, "danger", "رقم الفاتورة غير صالح.")
            return RedirectResponse(f"{redirect_url}#member-invoices-card", status_code=303)

        operator_id, operator_name = web.web_operator(request)
        result = web.soft_delete_resend_invoice(
            member_id,
            normalized_invoice,
            deleted_by_id=operator_id,
            deleted_by_name=operator_name,
            deleted_via="web",
        )
        if not result.get("deleted"):
            reason = str(result.get("reason") or "")
            if reason == "not_resend":
                web.flash(request, "danger", "يمكن حذف الفواتير المعاد إرسالها فقط.")
            elif reason == "not_found":
                web.flash(request, "danger", "الفاتورة غير موجودة أو تم حذفها بالفعل.")
            else:
                web.flash(request, "danger", "تعذر حذف الفاتورة.")
            return RedirectResponse(f"{redirect_url}#member-invoices-card", status_code=303)

        web.log_activity(
            operator_id,
            operator_name,
            "member_invoice_deleted",
            "member",
            str(member_id),
            f"invoice_number={normalized_invoice}, type=resend, moved_to_trash=1, deleted_item_id={result.get('deleted_item_id') or '-'}",
        )
        web.flash(request, "success", "تم حذف الفاتورة المعاد إرسالها.")
        web.flash(request, "success", "تم نقل الفاتورة المعاد إرسالها إلى سلة المحذوفات.")
        return RedirectResponse(f"{redirect_url}#member-invoices-card", status_code=303)

    def customer_edit_submit_secure(
        request: Request,
        customer_id: int,
        page: int = 1,
        search_text: str = "",
        sort_by: str = "latest_activity",
        name: str = Form(...),
        return_to: str = Form(""),
    ) -> Response:
        redirect = web.require_permission(request, "customers_edit", action=True)
        if redirect:
            return redirect
        clean_name = str(name or "").strip()
        safe_return_to = web.normalize_context_return_to(return_to)
        redirect_url = f"/customers/{customer_id}/edit" + web.build_query_string(page=page, search_text=search_text, sort_by=sort_by, return_to=safe_return_to)
        try:
            validated_name = validate_member_name(clean_name)
            web.update_customer_profile_name(customer_id, validated_name)
        except ValueError as exc:
            error_code = str(exc)
            if error_code == "customer_name_conflict":
                web.flash(request, "danger", "يوجد عميل آخر مسجل بالفعل بهذا الاسم. تم إيقاف التعديل لتجنب دمج غير مقصود.")
            elif error_code == "customer_not_found":
                web.flash(request, "danger", "العميل غير موجود.")
                return RedirectResponse("/customers", status_code=303)
            else:
                web.flash(request, "danger", "اسم العميل غير صالح.")
            return RedirectResponse(f"{redirect_url}#customer-edit-card", status_code=303)
        operator_id, operator_name = web.web_operator(request)
        web.log_activity(operator_id, operator_name, "customer_updated", "customer", str(customer_id), f"name={validated_name}")
        web.flash(request, "success", "تم تحديث هوية العميل وتحديث جميع السجلات المرتبطة به بالاسم الجديد.")
        representative_member_id = web.customer_representative_member_id(customer_id)
        if not representative_member_id:
            return RedirectResponse("/customers#customers-list-card", status_code=303)
        if safe_return_to:
            return RedirectResponse(safe_return_to, status_code=303)
        return RedirectResponse(
            "/members" + web.build_query_string(selected_member_id=representative_member_id) + "#selected-member-card",
            status_code=303,
        )

    def customer_delete_submit_secure(
        request: Request,
        customer_id: int,
        page: int = 1,
        search_text: str = "",
        sort_by: str = "latest_activity",
    ) -> Response:
        redirect = web.require_permission(request, "customers_delete", action=True)
        if redirect:
            return redirect
        customer = web.get_customer_profile(customer_id)
        if not customer:
            web.flash(request, "danger", "العميل غير موجود أو سبق حذفه.")
            return RedirectResponse("/customers", status_code=303)
        archived = web.soft_delete_customer_profile(customer_id)
        if not archived:
            web.flash(request, "danger", "تعذر حذف ملف العميل.")
            return RedirectResponse("/customers", status_code=303)
        operator_id, operator_name = web.web_operator(request)
        web.log_activity(operator_id, operator_name, "customer_deleted", "customer", str(customer_id), "profile_archived_history_preserved")
        web.flash(request, "success", "تم حذف ملف العميل من صفحة العملاء مع الحفاظ على جميع الاشتراكات والفواتير التاريخية دون تعديل.")
        return RedirectResponse(
            "/customers" + web.build_query_string(page=page, search_text=search_text, sort_by=sort_by) + "#customers-list-card",
            status_code=303,
        )

    def withdrawals_add_secure(request: Request, amount: str = Form(...), reason: str = Form(...), admin_id: int = Form(...), return_to: str = Form("")) -> Response:
        redirect = web.require_auth(request)
        if redirect:
            return redirect
        action_fingerprint = ""
        action_claimed = False
        try:
            normalized_amount = parse_positive_amount(amount)
            normalized_reason = (reason or "").strip()
            if len(normalized_reason) < 2:
                raise ValueError("invalid_withdrawal_reason")
            operator_id, operator_name = web.web_operator(request)
            action_fingerprint = f"{operator_id}:{admin_id}:{normalized_amount:.2f}:{normalized_reason}"
            if not web.begin_recent_action("withdraw_add", action_fingerprint):
                raise ValueError("duplicate_recent_submission")
            action_claimed = True
            add_withdrawal(normalized_amount, normalized_reason, admin_id, web.admin_name_by_id(admin_id))
            web.log_activity(operator_id, operator_name, "withdraw_added", "withdrawal", None, f"amount={normalized_amount}, admin_id={admin_id}")
            web.flash(request, "success", "تمت إضافة السحب.")
        except Exception as exc:
            if action_claimed:
                web.release_recent_action("withdraw_add", action_fingerprint)
            web.flash(request, "danger", _error_text(exc, "تعذر تسجيل السحب."))
            if return_to.startswith("/withdrawals"):
                return RedirectResponse(return_to, status_code=303)
            return RedirectResponse("/withdrawals/add", status_code=303)
        return RedirectResponse("/withdrawals#withdrawals-list-card", status_code=303)

    def withdrawals_deposit_secure(request: Request, amount: str = Form(...), note: str = Form(""), admin_id: int = Form(0), return_to: str = Form("")) -> Response:
        redirect = web.require_auth(request)
        if redirect:
            return redirect
        operator_id, operator_name = web.web_operator(request)
        action_fingerprint = ""
        action_claimed = False
        try:
            normalized_amount = parse_positive_amount(amount)
            normalized_note = (note or "").strip() or "web_deposit"
            responsible_id = admin_id or operator_id
            responsible_name = web.admin_name_by_id(responsible_id) if admin_id else operator_name
            action_fingerprint = f"{operator_id}:{responsible_id}:{normalized_amount:.2f}:{normalized_note}"
            if not web.begin_recent_action("deposit_add", action_fingerprint):
                raise ValueError("duplicate_recent_submission")
            action_claimed = True
            add_system_deposit(normalized_amount, normalized_note, responsible_id, responsible_name)
            web.log_activity(operator_id, operator_name, "deposit_added", "deposit", None, f"amount={normalized_amount}, note={normalized_note}")
            web.flash(request, "success", "تم تسجيل التوريد بنجاح.")
        except Exception as exc:
            if action_claimed:
                web.release_recent_action("deposit_add", action_fingerprint)
            web.flash(request, "danger", _error_text(exc, "تعذر تسجيل التوريد."))
            if return_to.startswith("/withdrawals"):
                return RedirectResponse(return_to, status_code=303)
            return RedirectResponse("/withdrawals/deposit/new", status_code=303)
        return RedirectResponse("/withdrawals#withdrawals-list-card", status_code=303)

    def withdrawal_edit_submit_secure(request: Request, withdrawal_id: int, page: int = 1, op_type: str = "", search_text: str = "", amount: str = Form(...), reason: str = Form(...), withdrawal_date: str = Form(""), modal_mode: str = Form("")) -> Response:
        redirect = web.require_auth(request)
        if redirect:
            return redirect
        redirect_url = f"/withdrawals/{withdrawal_id}/edit" + web.build_query_string(page=page, op_type=op_type, search_text=search_text)
        try:
            existing_withdrawal = fetch_withdrawal_for_edit(withdrawal_id)
            if not existing_withdrawal:
                raise ValueError("withdrawal_not_found")
            normalized_amount = parse_positive_amount(amount)
            normalized_reason = (reason or "").strip()
            if len(normalized_reason) < 2:
                raise ValueError("invalid_withdrawal_reason")
            parsed_withdrawal_date = None
            normalized_created_at = None
            if str(withdrawal_date or "").strip():
                parsed_withdrawal_date = web.parse_iso_date(str(withdrawal_date or "").strip())
                if not parsed_withdrawal_date:
                    raise ValueError("invalid_withdrawal_date")
                normalized_created_at = datetime.combine(parsed_withdrawal_date, datetime.min.time(), tzinfo=web.LOCAL_TZ).isoformat(timespec="seconds")
            update_withdrawal(withdrawal_id, amount=normalized_amount, reason=normalized_reason, created_at=normalized_created_at)
            operator_id, operator_name = web.web_operator(request)
            detail_parts: list[tuple[str, Any]] = []
            _append_change_pair(detail_parts, "amount", existing_withdrawal.get("amount"), normalized_amount)
            _append_change_pair(detail_parts, "reason", existing_withdrawal.get("reason") or "-", normalized_reason)
            if parsed_withdrawal_date is not None:
                _append_change_pair(detail_parts, "created_at", existing_withdrawal.get("created_date") or str(existing_withdrawal.get("created_at") or "")[:10], parsed_withdrawal_date.isoformat())
            web.log_activity(operator_id, operator_name, "withdraw_updated", "withdrawal", str(withdrawal_id), _activity_detail_parts(detail_parts) if detail_parts else "withdrawal_saved")
            web.flash(request, "success", "تم تعديل السحب.")
        except Exception as exc:
            web.flash(request, "danger", _error_text(exc, "تعذر تعديل السحب."))
        if modal_mode == "1":
            return RedirectResponse(
                "/withdrawals" + web.build_query_string(page=page, op_type=op_type, search_text=search_text) + "#withdrawals-list-card",
                status_code=303,
            )
        return RedirectResponse(f"{redirect_url}#withdraw-form-card", status_code=303)

    web.fetch_member_for_edit = fetch_member_for_edit
    web.fetch_member_detail = fetch_member_detail
    web.fetch_filtered_members = fetch_filtered_members
    web.fetch_team_for_edit = fetch_team_for_edit
    web.fetch_team_detail = fetch_team_detail
    web.fetch_paginated_teams = fetch_paginated_teams
    web.fetch_paginated_withdrawals = fetch_paginated_withdrawals
    web.fetch_withdrawal_for_edit = fetch_withdrawal_for_edit
    web.fetch_member_invoices = fetch_member_invoices
    web.resend_member_invoice = resend_member_invoice_result
    web.fetch_invoice_result = fetch_invoice_result
    web.run_search = run_search
    web.fetch_recent_activity = fetch_recent_activity
    web.fetch_expiry_reminders = fetch_expiry_reminders
    web.fetch_dashboard_data = fetch_dashboard_data
    web.fetch_statistics_data = fetch_statistics_data
    web.fetch_activity_data = fetch_activity_data
    web.fetch_trash_data = fetch_trash_data

    web._members_add_impl = members_add_secure
    web._member_edit_submit_impl = member_edit_submit_secure
    web._member_renew_submit_impl = member_renew_submit_secure
    web._member_resend_invoice_submit_impl = member_resend_invoice_submit_secure
    web._member_send_expiry_reminder_submit_impl = member_send_expiry_reminder_submit_secure
    web._member_send_email_submit_impl = member_send_email_submit_secure
    web._member_delete_submit_impl = member_delete_submit_secure
    web._member_cancel_submit_impl = member_cancel_submit_secure
    web._member_delete_invoice_submit_impl = member_delete_invoice_submit_secure
    web._customer_edit_submit_impl = customer_edit_submit_secure
    web._customer_delete_submit_impl = customer_delete_submit_secure
    web._withdrawals_add_impl = withdrawals_add_secure
    web._withdrawals_deposit_impl = withdrawals_deposit_secure
    web._withdrawal_edit_submit_impl = withdrawal_edit_submit_secure
    web._user_add_submit_impl = user_add_submit_secure
