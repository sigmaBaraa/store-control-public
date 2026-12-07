from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from ..database import (
    get_alert_lead_days,
    get_conn,
    income_entries_amount_between,
    net_balance,
    query_finance_operations_page,
    query_members_page,
    query_activity_logs_page,
    total_deposits_amount,
    total_income_amount,
    total_renewals_amount,
    total_sales_amount,
    total_withdrawals_amount,
)


def month_window(day: Optional[date] = None) -> Tuple[date, date]:
    current = day or date.today()
    start = current.replace(day=1)
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return start, end


def previous_month_window(day: Optional[date] = None) -> Tuple[date, date]:
    start, _ = month_window(day)
    previous_start = (start - timedelta(days=1)).replace(day=1)
    return previous_start, start


def withdrawals_amount_between(start_date: date, end_date: date) -> float:
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT COALESCE(SUM(amount), 0)
        FROM withdrawals
        WHERE substr(created_at, 1, 10) >= ? AND substr(created_at, 1, 10) < ?
        """,
        (start_date.isoformat(), end_date.isoformat()),
    )
    amount = float(cur.fetchone()[0] or 0)
    con.close()
    return amount


def finance_chart_snapshot(day: Optional[date] = None) -> Dict[str, Any]:
    current_day = day or date.today()
    month_start, next_month = month_window(current_day)
    last_day = min(current_day, next_month - timedelta(days=1))
    grouped: Dict[str, Dict[str, float]] = {}

    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT
            substr(created_at, 1, 10) AS day_key,
            COALESCE(SUM(CASE WHEN source_type = 'sale' THEN amount ELSE 0 END), 0) AS sales,
            COALESCE(SUM(CASE WHEN source_type = 'renewal' THEN amount ELSE 0 END), 0) AS renewals,
            COALESCE(SUM(CASE WHEN source_type = 'deposit' THEN amount ELSE 0 END), 0) AS deposits
        FROM income_entries
        WHERE substr(created_at, 1, 10) >= ? AND substr(created_at, 1, 10) < ?
        GROUP BY substr(created_at, 1, 10)
        ORDER BY substr(created_at, 1, 10)
        """,
        (month_start.isoformat(), next_month.isoformat()),
    )
    for row in cur.fetchall():
        grouped[row[0]] = {
            "sales": float(row[1] or 0),
            "renewals": float(row[2] or 0),
            "deposits": float(row[3] or 0),
            "withdrawals": 0.0,
        }

    cur.execute(
        """
        SELECT substr(created_at, 1, 10) AS day_key, COALESCE(SUM(amount), 0)
        FROM withdrawals
        WHERE substr(created_at, 1, 10) >= ? AND substr(created_at, 1, 10) < ?
        GROUP BY substr(created_at, 1, 10)
        ORDER BY substr(created_at, 1, 10)
        """,
        (month_start.isoformat(), next_month.isoformat()),
    )
    for row in cur.fetchall():
        grouped.setdefault(row[0], {"sales": 0.0, "renewals": 0.0, "deposits": 0.0, "withdrawals": 0.0})["withdrawals"] = float(row[1] or 0)
    con.close()

    labels: List[str] = []
    sales: List[float] = []
    renewals: List[float] = []
    deposits: List[float] = []
    withdrawals: List[float] = []
    net: List[float] = []
    cursor_day = month_start
    while cursor_day <= last_day:
        day_key = cursor_day.isoformat()
        values = grouped.get(day_key, {"sales": 0.0, "renewals": 0.0, "deposits": 0.0, "withdrawals": 0.0})
        labels.append(str(cursor_day.day))
        sales.append(round(values["sales"], 2))
        renewals.append(round(values["renewals"], 2))
        deposits.append(round(values["deposits"], 2))
        withdrawals.append(round(values["withdrawals"], 2))
        net.append(round(values["sales"] + values["renewals"] + values["deposits"] - values["withdrawals"], 2))
        cursor_day += timedelta(days=1)

    return {
        "labels": labels,
        "sales": sales,
        "renewals": renewals,
        "deposits": deposits,
        "withdrawals": withdrawals,
        "net": net,
        "month_label": f"{month_start.year}-{month_start.month:02d}",
    }


def member_counts_snapshot() -> Dict[str, int]:
    today_iso = date.today().isoformat()
    end_expr = "date(joined_at, printf('+%s day', COALESCE(duration_days, 30)))"
    alert_days = get_alert_lead_days()
    con = get_conn()
    cur = con.cursor()
    cur.execute("SELECT COUNT(*) FROM members")
    members_count = int(cur.fetchone()[0] or 0)
    cur.execute("SELECT COUNT(*) FROM teams")
    teams_count = int(cur.fetchone()[0] or 0)
    cur.execute("SELECT COUNT(*) FROM members WHERE COALESCE(is_trial, 0)=1")
    trials_count = int(cur.fetchone()[0] or 0)
    cur.execute(f"SELECT COUNT(*) FROM members WHERE {end_expr} < ?", (today_iso,))
    expired_members = int(cur.fetchone()[0] or 0)
    cur.execute(
        f"""
        SELECT COUNT(*)
        FROM members
        WHERE {end_expr} >= ? AND (julianday({end_expr}) - julianday(?)) <= ?
        """,
        (today_iso, today_iso, alert_days),
    )
    soon_members = int(cur.fetchone()[0] or 0)
    cur.execute(
        f"""
        SELECT COUNT(*)
        FROM members
        WHERE {end_expr} >= ? AND (julianday({end_expr}) - julianday(?)) > ?
        """,
        (today_iso, today_iso, alert_days),
    )
    active_members = int(cur.fetchone()[0] or 0)
    cur.execute("SELECT COUNT(*) FROM teams WHERE date(ends_at) >= ?", (today_iso,))
    active_teams = int(cur.fetchone()[0] or 0)
    cur.execute("SELECT COUNT(*) FROM teams WHERE date(ends_at) < ?", (today_iso,))
    expired_teams = int(cur.fetchone()[0] or 0)
    con.close()
    return {
        "members_count": members_count,
        "teams_count": teams_count,
        "trials_count": trials_count,
        "active_members": active_members,
        "expired_members": expired_members,
        "soon_members": soon_members,
        "active_teams": active_teams,
        "expired_teams": expired_teams,
    }


def finance_snapshot(day: Optional[date] = None) -> Dict[str, float]:
    month_start, next_month = month_window(day)
    prev_month_start, prev_month_end = previous_month_window(day)

    sales_this_month = income_entries_amount_between(month_start, next_month, "sale")
    sales_last_month = income_entries_amount_between(prev_month_start, prev_month_end, "sale")
    renewals_this_month = income_entries_amount_between(month_start, next_month, "renewal")
    renewals_last_month = income_entries_amount_between(prev_month_start, prev_month_end, "renewal")
    deposits_this_month = income_entries_amount_between(month_start, next_month, "deposit")
    deposits_last_month = income_entries_amount_between(prev_month_start, prev_month_end, "deposit")
    withdrawals_this_month = withdrawals_amount_between(month_start, next_month)
    withdrawals_last_month = withdrawals_amount_between(prev_month_start, prev_month_end)

    income_this_month = sales_this_month + renewals_this_month + deposits_this_month
    income_last_month = sales_last_month + renewals_last_month + deposits_last_month

    return {
        "sales_this_month": sales_this_month,
        "sales_last_month": sales_last_month,
        "renewals_this_month": renewals_this_month,
        "renewals_last_month": renewals_last_month,
        "deposits_this_month": deposits_this_month,
        "deposits_last_month": deposits_last_month,
        "withdrawals_this_month": withdrawals_this_month,
        "withdrawals_last_month": withdrawals_last_month,
        "income_this_month": income_this_month,
        "income_last_month": income_last_month,
        "net_this_month": income_this_month - withdrawals_this_month,
        "net_last_month": income_last_month - withdrawals_last_month,
        "balance": net_balance(),
        "total_income": total_income_amount(),
        "total_sales": total_sales_amount(),
        "total_renewals": total_renewals_amount(),
        "total_deposits": total_deposits_amount(),
        "total_withdrawals": total_withdrawals_amount(),
    }


def growth_ratio(current: float, previous: float) -> Optional[float]:
    if previous == 0:
        return None if current == 0 else 100.0
    return round(((current - previous) / previous) * 100, 1)


def service_rollups() -> List[Dict[str, Any]]:
    con = get_conn()
    cur = con.cursor()
    cur.execute(
        """
        SELECT
            COALESCE(ms.label, ts.label, '-') AS service_label,
            COALESCE(m.service_key, t.service_type, '') AS service_key,
            COUNT(DISTINCT m.id) AS members_count,
            COALESCE(SUM(CASE WHEN ie.source_type IN ('sale', 'renewal') THEN ie.amount ELSE 0 END), 0) AS revenue
        FROM members m
        LEFT JOIN teams t ON t.id = m.team_id
        LEFT JOIN services ms ON ms.key = m.service_key
        LEFT JOIN services ts ON ts.key = t.service_type
        LEFT JOIN income_entries ie ON ie.member_id = m.id
        GROUP BY COALESCE(ms.label, ts.label, '-'), COALESCE(m.service_key, t.service_type, '')
        ORDER BY members_count DESC, revenue DESC, service_label ASC
        """
    )
    rows = cur.fetchall()
    con.close()
    return [
        {
            "label": row[0] or "-",
            "service_key": row[1] or "",
            "members": int(row[2] or 0),
            "revenue": float(row[3] or 0),
        }
        for row in rows
        if row[0] or row[1]
    ]


def latest_finance_operations(limit: int = 8) -> List[Tuple[Any, ...]]:
    return list(query_finance_operations_page(page=1, per_page=limit)["rows"])


def recent_activity(limit: int = 8) -> List[Dict[str, Any]]:
    return list(query_activity_logs_page(page=1, per_page=limit)["rows"])


def expiring_members(limit: int = 8) -> List[Tuple[Any, ...]]:
    return list(query_members_page(status="warning", page=1, per_page=limit)["rows"])
