import base64
import glob
import html
import os
import secrets
from datetime import datetime

from .branding import normalize_store_logo_path, resolve_store_logo_file
from .config import EXPORT_DIR, LOCAL_TZ


def export_files_make_paths(prefix="aizone"):
    ts = datetime.now(tz=LOCAL_TZ).strftime("%Y%m%d_%H%M%S")
    csv_path = os.path.join(EXPORT_DIR, f"{prefix}_{ts}.csv")
    xls_path = os.path.join(EXPORT_DIR, f"{prefix}_{ts}.xlsx")
    return csv_path, xls_path


def cleanup_old_exports():
    patterns = ["*.csv", "*.xls", "*.xlsx", "*.html"]
    for pat in patterns:
        for path in glob.glob(os.path.join(EXPORT_DIR, pat)):
            try:
                os.remove(path)
            except Exception:
                pass


def invoice_file_make_path(prefix="invoice"):
    ts = datetime.now(tz=LOCAL_TZ).strftime("%Y%m%d_%H%M%S_%f")
    return os.path.join(EXPORT_DIR, f"{prefix}_{ts}_{secrets.token_hex(4)}.html")


def _html_escape(value: object) -> str:
    return html.escape(str(value or ""), quote=True)


def _logo_svg() -> str:
    return """
    <svg viewBox="0 0 320 260" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="AI Zone logo">
      <defs>
        <linearGradient id="halo" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stop-color="#2f3b84"/>
          <stop offset="100%" stop-color="#0f172a"/>
        </linearGradient>
        <linearGradient id="eye" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stop-color="#8ff9f2"/>
          <stop offset="100%" stop-color="#72e9ff"/>
        </linearGradient>
      </defs>
      <circle cx="160" cy="92" r="74" fill="#ffffff" stroke="#243168" stroke-width="7"/>
      <path d="M116 48c19-17 69-17 88 0l9 60c4 25-14 44-41 44h-24c-28 0-45-20-41-44l9-60z" fill="#27315f"/>
      <path d="M140 38h40l8 28-12 34h-32l-12-34z" fill="#ffffff" stroke="#d9dce8" stroke-width="4"/>
      <rect x="120" y="69" width="80" height="58" rx="21" fill="#182448"/>
      <ellipse cx="142" cy="98" rx="12" ry="18" fill="url(#eye)"/>
      <ellipse cx="178" cy="98" rx="12" ry="18" fill="url(#eye)"/>
      <path d="M103 72l-18-15c-8-7-19 3-13 12l12 21c2 5 8 8 13 7l10-2z" fill="#27315f"/>
      <path d="M217 72l18-15c8-7 19 3 13 12l-12 21c-2 5-8 8-13 7l-10-2z" fill="#27315f"/>
      <path d="M89 35c13-14 22-18 37-26" stroke="#27315f" stroke-width="8" stroke-linecap="round" fill="none"/>
      <path d="M231 35c-13-14-22-18-37-26" stroke="#27315f" stroke-width="8" stroke-linecap="round" fill="none"/>
      <path d="M72 57c-17-9-22-15-31-28" stroke="#27315f" stroke-width="8" stroke-linecap="round" fill="none"/>
      <path d="M248 57c17-9 22-15 31-28" stroke="#27315f" stroke-width="8" stroke-linecap="round" fill="none"/>
      <circle cx="160" cy="12" r="10" fill="#ff6b35" stroke="#27315f" stroke-width="5"/>
      <circle cx="83" cy="57" r="8" fill="#ff6b35" stroke="#27315f" stroke-width="5"/>
      <circle cx="237" cy="57" r="8" fill="#ff6b35" stroke="#27315f" stroke-width="5"/>
      <path d="M105 174h110" stroke="#d9dce8" stroke-width="3" stroke-linecap="round"/>
      <text x="160" y="214" text-anchor="middle" font-size="40" font-weight="800" fill="#243168" font-family="Tahoma, Arial, sans-serif">AI ZONE</text>
      <text x="160" y="244" text-anchor="middle" font-size="18" font-weight="700" letter-spacing="3" fill="#243168" font-family="Tahoma, Arial, sans-serif">ARTIFICIAL INTELLIGENCE</text>
    </svg>
    """


def _custom_logo_data_uri(store_logo_path: str) -> str:
    normalized = normalize_store_logo_path(store_logo_path)
    candidate = resolve_store_logo_file(normalized)
    if not normalized or candidate is None:
        return ""
    mime_type = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }.get(candidate.suffix.lower(), "")
    if not mime_type:
        return ""
    try:
        encoded = base64.b64encode(candidate.read_bytes()).decode("ascii")
    except Exception:
        return ""
    return f"data:{mime_type};base64,{encoded}"


def _logo_markup(store_logo_path: str, store_name: str) -> str:
    data_uri = _custom_logo_data_uri(store_logo_path)
    if data_uri:
        return f'<img src="{data_uri}" alt="شعار {store_name}" class="logo-image" />'
    return _logo_svg()


def write_invoice_html(
    *,
    store_name: str,
    store_logo_path: str = "",
    store_email: str = "",
    store_phone: str = "",
    store_whatsapp: str = "",
    invoice_number: str,
    invoice_date: str,
    invoice_kind_label: str = "",
    member_name: str,
    email: str,
    contact_label: str,
    member_id: int,
    team_id: int,
    team_name: str,
    service_label: str,
    duration_label: str,
    joined_at: str,
    ends_at: str,
    price_text: str,
    payment_method: str,
    invoice_footer: str = "",
    payment_status_label: str = "مدفوع",
):
    safe_store_name = _html_escape(store_name)
    safe_store_email = _html_escape(store_email)
    safe_store_phone = _html_escape(store_phone)
    safe_store_whatsapp = _html_escape(store_whatsapp)
    safe_invoice_number = _html_escape(invoice_number)
    safe_invoice_date = _html_escape(invoice_date)
    safe_invoice_title = _html_escape(invoice_kind_label or "فاتورة")
    safe_member_name = _html_escape(member_name)
    safe_email = _html_escape(email)
    safe_contact_label = _html_escape(contact_label)
    safe_service_label = _html_escape(service_label)
    safe_duration_label = _html_escape(duration_label)
    safe_joined_at = _html_escape(joined_at)
    safe_ends_at = _html_escape(ends_at)
    safe_price_text = _html_escape(price_text)
    safe_payment_method = _html_escape(payment_method)
    safe_payment_status_label = _html_escape(payment_status_label)
    active_logo_path = normalize_store_logo_path(store_logo_path)
    logo_markup = _logo_markup(active_logo_path, safe_store_name)
    resolved_team_name = team_name if (team_name and team_name != "-") else ""
    if team_id and resolved_team_name:
        resolved_team_name = f"#{team_id} - {resolved_team_name}"
    invoice_title = invoice_kind_label or "فاتورة"
    period_value = " - ".join(part for part in [joined_at, ends_at] if part)
    safe_resolved_team_name = _html_escape(resolved_team_name)
    safe_period_value = _html_escape(period_value)
    store_contact_items = "".join(
        item
        for item in [
            f'<div class="info-item"><span>البريد</span><strong>{safe_store_email}</strong></div>' if store_email else "",
            f'<div class="info-item"><span>الهاتف</span><strong dir="ltr">{safe_store_phone}</strong></div>' if store_phone else "",
            f'<div class="info-item"><span>واتساب</span><strong dir="ltr">{safe_store_whatsapp}</strong></div>' if store_whatsapp else "",
        ]
        if item
    )
    customer_contact_items = "".join(
        item
        for item in [
            f'<div class="info-item"><span>اسم العميل</span><strong>{safe_member_name}</strong></div>' if member_name else "",
            f'<div class="info-item"><span>البريد الإلكتروني</span><strong>{safe_email}</strong></div>' if email else "",
            f'<div class="info-item"><span>وسيلة التواصل</span><strong>{safe_contact_label}</strong></div>' if contact_label else "",
            f'<div class="info-item"><span>رقم العضو</span><strong>#{member_id}</strong></div>' if member_id else "",
        ]
        if item
    )
    subscription_details = "".join(
        item
        for item in [
            f'<div class="info-item"><span>الخدمة</span><strong>{safe_service_label}</strong></div>' if service_label else "",
            f'<div class="info-item"><span>الفريق</span><strong>{safe_resolved_team_name}</strong></div>' if resolved_team_name else "",
            f'<div class="info-item"><span>طريقة الدفع</span><strong>{safe_payment_method}</strong></div>' if payment_method else "",
            f'<div class="info-item"><span>مدة الاشتراك</span><strong>{safe_duration_label}</strong></div>' if duration_label else "",
            f'<div class="info-item"><span>بداية الاشتراك</span><strong>{safe_joined_at}</strong></div>' if joined_at else "",
            f'<div class="info-item"><span>نهاية الاشتراك</span><strong>{safe_ends_at}</strong></div>' if ends_at else "",
        ]
        if item
    )
    footer_note = (invoice_footer or "").strip()
    safe_footer_note = _html_escape(footer_note).replace("\n", "<br>")
    footer_markup = (
        f"""
      <div class="footer">
        <strong>{safe_store_name}</strong>
        {safe_footer_note}
      </div>
"""
        if footer_note
        else ""
    )
    html_content = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{safe_invoice_title} - {safe_invoice_number}</title>
  <style>
    :root {{
      --ink: #182230;
      --ink-soft: #5b6676;
      --accent: #0f766e;
      --accent-soft: #ccfbf1;
      --line: #d9e1ea;
      --paper: #ffffff;
      --paper-soft: #f7fafc;
      --shadow: 0 24px 60px rgba(15, 23, 42, 0.08);
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 24px;
      font-family: "Segoe UI", Tahoma, Arial, sans-serif;
      background: #eef3f8;
      color: var(--ink);
    }}
    .sheet {{
      max-width: 1024px;
      margin: 0 auto;
      background: var(--paper);
      border-radius: 24px;
      box-shadow: var(--shadow);
      border: 1px solid rgba(15, 23, 42, 0.06);
    }}
    .invoice {{ padding: 34px; }}
    .invoice-header {{
      display: grid;
      grid-template-columns: minmax(240px, 320px) 1fr;
      gap: 28px;
      align-items: stretch;
      padding-bottom: 24px;
      border-bottom: 1px solid var(--line);
    }}
    .brand-card,
    .invoice-meta {{
      border: 1px solid var(--line);
      border-radius: 20px;
      background: var(--paper-soft);
    }}
    .brand-card {{
      padding: 22px;
      display: grid;
      gap: 14px;
      align-content: start;
    }}
    .brand-card .logo {{
      min-height: 108px;
      display: grid;
      place-items: center;
      padding: 14px;
      background: #fff;
      border: 1px solid var(--line);
      border-radius: 18px;
    }}
    .brand-card .logo svg,
    .brand-card .logo-image {{
      width: 100%;
      max-width: 210px;
      max-height: 120px;
      object-fit: contain;
      display: block;
    }}
    .brand-copy {{ display: grid; gap: 6px; }}
    .brand-overline {{
      color: var(--accent);
      font-size: 13px;
      font-weight: 700;
      letter-spacing: .08em;
      text-transform: uppercase;
    }}
    .brand-name {{
      font-size: 28px;
      font-weight: 800;
      line-height: 1.2;
    }}
    .brand-note {{
      color: var(--ink-soft);
      line-height: 1.7;
      font-size: 14px;
    }}
    .invoice-meta {{
      padding: 24px;
      display: grid;
      gap: 20px;
    }}
    .invoice-badge {{
      display: inline-flex;
      align-items: center;
      padding: 8px 14px;
      border-radius: 999px;
      background: var(--accent-soft);
      color: var(--accent);
      font-size: 13px;
      font-weight: 700;
    }}
    h1 {{
      margin: 12px 0 10px;
      font-size: 40px;
      line-height: 1.15;
      color: var(--ink);
    }}
    .hero-subtitle {{
      margin: 0;
      color: var(--ink-soft);
      font-size: 16px;
      line-height: 1.7;
    }}
    .meta {{
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 12px;
    }}
    .meta-box {{
      background: #fff;
      border: 1px solid var(--line);
      border-radius: 16px;
      padding: 14px;
    }}
    .meta-label {{
      font-size: 12px;
      color: var(--ink-soft);
      margin-bottom: 6px;
    }}
    .meta-value {{
      font-size: 18px;
      font-weight: 700;
      color: var(--ink);
      word-break: break-word;
    }}
    .content {{
      display: grid;
      grid-template-columns: 1.18fr .82fr;
      gap: 18px;
      margin-top: 24px;
    }}
    .panel {{
      background: #fff;
      border: 1px solid var(--line);
      border-radius: 20px;
      padding: 22px;
    }}
    .panel-head {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-bottom: 18px;
    }}
    .panel h2 {{
      margin: 0;
      font-size: 24px;
      color: var(--ink);
    }}
    .panel-subtitle {{
      color: var(--ink-soft);
      font-size: 14px;
      line-height: 1.6;
    }}
    .info-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 12px;
    }}
    .info-item {{
      background: var(--paper-soft);
      border: 1px solid var(--line);
      border-radius: 16px;
      padding: 14px;
      min-height: 84px;
    }}
    .info-item span {{
      display: block;
      color: var(--ink-soft);
      font-size: 12px;
      margin-bottom: 8px;
    }}
    .info-item strong {{
      display: block;
      color: var(--ink);
      font-size: 17px;
      font-weight: 700;
      line-height: 1.6;
      word-break: break-word;
    }}
    .aside-stack {{ display: grid; gap: 16px; }}
    .summary {{
      background: linear-gradient(145deg, #12343b, #0f766e);
      color: #fff;
      border-radius: 20px;
      padding: 22px;
      box-shadow: 0 18px 32px rgba(15, 118, 110, 0.24);
    }}
    .summary h3 {{
      margin: 0 0 12px;
      font-size: 24px;
    }}
    .summary-total {{ display: grid; gap: 6px; }}
    .summary-total .label {{
      font-size: 16px;
      color: rgba(255,255,255,0.86);
    }}
    .summary-total .value {{
      font-size: 32px;
      font-weight: 800;
      color: #ccfbf1;
      text-align: end;
    }}
    .footer {{
      margin-top: 22px;
      padding-top: 18px;
      border-top: 1px dashed var(--line);
      color: var(--ink-soft);
      font-size: 14px;
      line-height: 1.8;
    }}
    .footer strong {{
      display: block;
      color: var(--ink);
      margin-bottom: 6px;
    }}
    @media print {{
      body {{
        background: #fff;
        padding: 0;
      }}
      .sheet {{
        box-shadow: none;
        border: none;
        border-radius: 0;
      }}
      .invoice {{
        padding: 18px;
      }}
    }}
    @media (max-width: 900px) {{
      body {{
        padding: 12px;
      }}
      .invoice {{
        padding: 18px;
      }}
      .invoice-header,
      .content,
      .info-grid,
      .meta {{
        grid-template-columns: 1fr;
      }}
      h1 {{
        font-size: 30px;
      }}
    }}
  </style>
</head>
<body>
  <div class="sheet">
    <div class="invoice">
      <section class="invoice-header">
        <div class="brand-card">
          <div class="logo">{logo_markup}</div>
          <div class="brand-copy">
            <div class="brand-overline">INVOICE</div>
            <div class="brand-name">{safe_store_name}</div>
            <div class="brand-note">فاتورة مختصرة وواضحة قابلة للحفظ والطباعة.</div>
          </div>
        </div>
        <div class="invoice-meta">
          <div>
            <div class="invoice-badge">{safe_invoice_title}</div>
            <h1>{safe_invoice_title}</h1>
            <p class="hero-subtitle">تفاصيل العميل والخدمة وقيمة الدفع في تنسيق واضح للمراجعة.</p>
          </div>
          <div class="meta">
            <div class="meta-box">
              <div class="meta-label">رقم الفاتورة</div>
              <div class="meta-value">{safe_invoice_number}</div>
            </div>
            <div class="meta-box">
              <div class="meta-label">التاريخ</div>
              <div class="meta-value">{safe_invoice_date}</div>
            </div>
            <div class="meta-box">
              <div class="meta-label">العميل</div>
              <div class="meta-value">{safe_member_name}</div>
            </div>
            <div class="meta-box">
              <div class="meta-label">المبلغ</div>
              <div class="meta-value">{safe_price_text}</div>
            </div>
          </div>
        </div>
      </section>

      <section class="content">
        <div>
          <div class="panel">
            <div class="panel-head">
              <h2>بيانات العميل والاشتراك</h2>
              <div class="panel-subtitle">المعلومات الأساسية المرتبطة بهذه الفاتورة.</div>
            </div>
            <div class="info-grid">
              {customer_contact_items}
              {subscription_details}
            </div>
          </div>

          <div class="panel" style="margin-top: 18px;">
            <div class="panel-head">
              <h2>بيانات المتجر</h2>
              <div class="panel-subtitle">معلومات التواصل المتوفرة في هوية المتجر.</div>
            </div>
            <div class="info-grid">
              <div class="info-item">
                <span>اسم المتجر</span>
                <strong>{safe_store_name}</strong>
              </div>
              {store_contact_items}
            </div>
          </div>
        </div>

        <div class="aside-stack">
          <div class="summary">
            <h3>إجمالي الفاتورة</h3>
            <div class="summary-total">
              <div class="label">الإجمالي المستحق</div>
              <div class="value">{safe_price_text}</div>
            </div>
          </div>

        </div>
      </section>

      {footer_markup}
    </div>
  </div>
</body>
</html>
"""
    path = invoice_file_make_path()
    with open(path, "w", encoding="utf-8") as f:
        f.write(html_content)
    return path
