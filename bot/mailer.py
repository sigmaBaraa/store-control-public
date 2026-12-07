import os
import smtplib
from email import policy
from email.message import EmailMessage
from email.utils import formataddr
from html import escape
from typing import Tuple

from .config import (
    SMTP_FROM_EMAIL,
    SMTP_FROM_NAME,
    SMTP_HOST,
    SMTP_PASSWORD,
    SMTP_PORT,
    SMTP_USERNAME,
    SMTP_USE_TLS,
    logger,
)
from .database import (
    email_notifications_enabled,
    get_contact_phone,
    get_contact_whatsapp,
    get_invoice_footer,
    get_invoice_template,
    get_reminder_template,
    get_sender_email,
    get_sender_name,
    get_store_email,
    get_store_use_global_email,
    get_store_name,
    get_store_smtp_host,
    get_store_smtp_password,
    get_store_smtp_port,
    get_store_smtp_use_tls,
    get_store_smtp_username,
)


def _contact_lines() -> tuple[str, str]:
    phone = get_contact_phone()
    whatsapp = get_contact_whatsapp()
    text_parts = []
    html_parts = []
    if phone:
        text_parts.append(f"هاتف التواصل: {phone}")
        html_parts.append(
            f'<div style="margin-top:6px; color:#5b6a91;">هاتف التواصل: <strong>{escape(phone)}</strong></div>'
        )
    if whatsapp:
        text_parts.append(f"واتساب التواصل: {whatsapp}")
        html_parts.append(
            f'<div style="margin-top:6px; color:#5b6a91;">واتساب التواصل: <strong>{escape(whatsapp)}</strong></div>'
        )
    return ("\n".join(text_parts), "".join(html_parts))


def _get_setting(name: str, default: str = "") -> str:
    value = os.environ.get(name, "").strip()
    if value:
        return value
    return default


def _clean_header_value(value: str) -> str:
    return " ".join(str(value or "").replace("\r", " ").replace("\n", " ").split()).strip()


def _clean_email_address(value: str) -> str:
    cleaned = _clean_header_value(value)
    if "," in cleaned:
        cleaned = cleaned.split(",", 1)[0].strip()
    if "<" in cleaned and ">" in cleaned:
        cleaned = cleaned.split("<", 1)[1].split(">", 1)[0].strip()
    return cleaned


def _smtp_config() -> dict:
    use_global_email = get_store_use_global_email()
    store_host = get_store_smtp_host()
    store_port_text = get_store_smtp_port()
    store_username = get_store_smtp_username()
    store_password = get_store_smtp_password()
    store_tls_text = get_store_smtp_use_tls()

    if use_global_email:
        host = _clean_header_value(_get_setting("SMTP_HOST", SMTP_HOST) or "")
        username = _clean_email_address(_get_setting("SMTP_USERNAME", SMTP_USERNAME) or "")
        password = _get_setting("SMTP_PASSWORD", SMTP_PASSWORD)
        from_email = _clean_email_address(_get_setting("SMTP_FROM_EMAIL", SMTP_FROM_EMAIL) or "")
        from_name = _clean_header_value(_get_setting("SMTP_FROM_NAME", SMTP_FROM_NAME or "AI ZONE") or "")
        port_text = _get_setting("SMTP_PORT", str(SMTP_PORT or 587))
        tls_text = _get_setting("SMTP_USE_TLS", "1" if SMTP_USE_TLS else "0")
        source = "global"
    else:
        store_sender_email = get_sender_email()
        store_sender_name = get_sender_name()
        host = _clean_header_value(store_host or "")
        username = _clean_email_address(store_username or "")
        password = store_password
        from_email = _clean_email_address(store_sender_email or "")
        from_name = _clean_header_value(store_sender_name or "")
        port_text = store_port_text or str(SMTP_PORT or 587)
        tls_text = store_tls_text or "1"
        source = "store"

    try:
        port = int(port_text)
    except ValueError:
        port = 587

    if not from_email and "@" in username:
        from_email = username
    if host.lower().endswith("gmail.com") and "@" not in username and from_email:
        username = from_email
    if not from_name:
        from_name = _clean_header_value(get_store_name()) or "AI ZONE"

    return {
        "host": host,
        "port": port,
        "username": username,
        "password": password,
        "from_email": from_email,
        "from_name": from_name,
        "use_tls": tls_text not in {"0", "false", "False"},
        "source": source,
    }


def email_delivery_is_configured() -> bool:
    cfg = _smtp_config()
    has_required_credentials = bool(cfg["username"] and cfg["password"])
    return bool(cfg["host"] and cfg["port"] and cfg["from_email"] and has_required_credentials)


def resolved_email_delivery_config() -> dict:
    cfg = _smtp_config()
    return {
        "configured": email_delivery_is_configured(),
        "source": cfg.get("source") or "store",
        "from_email": cfg.get("from_email") or "",
        "from_name": cfg.get("from_name") or "",
        "host": cfg.get("host") or "",
        "port": cfg.get("port") or "",
        "username": cfg.get("username") or "",
        "use_tls": bool(cfg.get("use_tls")),
    }


def _encoded_header(value: str) -> str:
    return _clean_header_value(value)


def _encoded_mailbox(display_name: str, email_address: str) -> str:
    clean_email = _clean_email_address(email_address)
    clean_name = _clean_header_value(display_name)
    if not clean_email:
        return ""
    if not clean_name:
        return clean_email
    return formataddr((clean_name, clean_email))


def _deliver_message(message: EmailMessage, cfg: dict) -> Tuple[bool, str]:
    try:
        with smtplib.SMTP(cfg["host"], cfg["port"], timeout=30) as server:
            server.ehlo()
            if cfg["use_tls"]:
                server.starttls()
                server.ehlo()
            if cfg["username"]:
                server.login(cfg["username"], cfg["password"])
            server.send_message(message)
        return True, "sent"
    except Exception as exc:
        logger.exception("Failed to send email")
        return False, str(exc)


def send_invoice_email(
    *,
    to_email: str,
    customer_name: str,
    invoice_number: str,
    invoice_date: str,
    service_label: str,
    duration_label: str,
    end_date: str,
    total_price: str,
    invoice_path: str,
    payment_status_label: str = "مدفوع",
) -> Tuple[bool, str]:
    cfg = _smtp_config()
    if not email_notifications_enabled():
        return False, "Email delivery disabled"
    if not email_delivery_is_configured():
        return False, "SMTP not configured"

    store_name = _clean_header_value(get_store_name())
    contact_phone = get_contact_phone()
    contact_whatsapp = get_contact_whatsapp()
    normalized_payment_status = str(payment_status_label or "").strip()
    text_body = get_invoice_template().format(
        customer_name=customer_name,
        store_name=store_name,
        invoice_number=invoice_number,
        invoice_date=invoice_date,
        service_label=service_label,
        duration_label=duration_label,
        end_date=end_date,
        total_price=total_price,
        payment_status_label=normalized_payment_status,
        contact_phone=contact_phone,
        contact_whatsapp=contact_whatsapp,
    )
    if normalized_payment_status == "غير دافع" and normalized_payment_status not in text_body:
        text_body = text_body.rstrip() + f"\nحالة السداد: {normalized_payment_status}\n"

    message = EmailMessage(policy=policy.SMTP)
    message["Subject"] = _encoded_header(f"فاتورة اشتراكك لدى {store_name} | {invoice_number}")
    message["From"] = _encoded_mailbox(cfg["from_name"], cfg["from_email"])
    message["To"] = _clean_email_address(to_email)
    message.set_content(text_body, charset="utf-8")

    safe_customer_name = escape(customer_name)
    safe_store_name = escape(store_name)
    safe_invoice_number = escape(invoice_number)
    safe_invoice_date = escape(invoice_date)
    safe_service_label = escape(service_label)
    safe_duration_label = escape(duration_label)
    safe_end_date = escape(end_date)
    safe_total_price = escape(total_price)
    safe_payment_status_label = escape(normalized_payment_status)
    payment_status_color = "#b42318" if normalized_payment_status == "غير دافع" else "#1d4ed8"
    payment_status_row = (
        f"""
        <tr>
          <td style="padding:14px 18px; background:#f8fbff; color:#64739b; border-top:1px solid #e8eef8;">حالة السداد</td>
          <td style="padding:14px 18px; font-weight:800; color:{payment_status_color}; border-top:1px solid #e8eef8;">{safe_payment_status_label}</td>
        </tr>
        """
        if safe_payment_status_label
        else ""
    )
    safe_footer = escape(get_invoice_footer() or f"هذه رسالة فاتورة تلقائية صادرة من نظام {store_name}.")
    safe_sender_name = escape(cfg["from_name"])
    _, contact_html = _contact_lines()

    html_body = f"""\
<html lang="ar" dir="rtl">
  <body style="margin:0; padding:24px; font-family: Tahoma, Arial, sans-serif; background:#f3f6fb; color:#16224b;">
  <div style="max-width:720px; margin:0 auto; background:#ffffff; border-radius:24px; overflow:hidden; border:1px solid #dbe5f4; box-shadow:0 18px 40px rgba(22,34,75,0.08);">
    <div style="background:linear-gradient(135deg,#1b2550,#1d4ed8); color:#ffffff; padding:28px 32px;">
      <div style="font-size:13px; opacity:0.85; letter-spacing:.8px;">{safe_sender_name}</div>
      <h1 style="margin:10px 0 0; font-size:30px; line-height:1.4; color:#ffffff;">فاتورة اشتراكك</h1>
      <p style="margin:10px 0 0; font-size:15px; color:rgba(255,255,255,0.75);">
        رسالة تأكيد رسمية تتضمن تفاصيل اشتراكك المسجل لدينا.
      </p>
    </div>
    <div style="padding:32px;">
      <p style="margin:0 0 14px; font-size:17px;">مرحبًا <strong>{safe_customer_name}</strong>،</p>
      <p style="margin:0 0 20px; line-height:1.9; color:#46557f;">
        نشكرك على ثقتك بنا. تم إصدار فاتورة اشتراكك بنجاح، وفيما يلي تفاصيل العملية المسجلة على حسابك لدى
        <strong>{safe_store_name}</strong>.
      </p>
      <div style="background:#f8fbff; border:1px solid #e1eaf7; border-radius:18px; padding:18px 20px; margin-bottom:24px;">
        <div style="font-size:13px; color:#6a789d; margin-bottom:8px;">بيانات الفاتورة</div>
        <div style="font-size:24px; font-weight:700; color:#1b2550;">{safe_invoice_number}</div>
        <div style="margin-top:6px; color:#5b6a91;">
          تاريخ الإصدار: <strong>{safe_invoice_date}</strong>
        </div>
      </div>
      <table style="width:100%; border-collapse:separate; border-spacing:0; overflow:hidden; border:1px solid #e1eaf7; border-radius:18px;">
        <tr>
          <td style="padding:14px 18px; background:#f8fbff; color:#64739b; width:38%;">الخدمة</td>
          <td style="padding:14px 18px; font-weight:700;">{safe_service_label}</td>
        </tr>
        <tr>
          <td style="padding:14px 18px; background:#f8fbff; color:#64739b; border-top:1px solid #e8eef8;">مدة الاشتراك</td>
          <td style="padding:14px 18px; font-weight:700; border-top:1px solid #e8eef8;">{safe_duration_label}</td>
        </tr>
        <tr>
          <td style="padding:14px 18px; background:#f8fbff; color:#64739b; border-top:1px solid #e8eef8;">تاريخ انتهاء الاشتراك</td>
          <td style="padding:14px 18px; font-weight:700; border-top:1px solid #e8eef8;">{safe_end_date}</td>
        </tr>
        <tr>
          <td style="padding:14px 18px; background:#f8fbff; color:#64739b; border-top:1px solid #e8eef8;">الإجمالي المستحق</td>
          <td style="padding:14px 18px; font-weight:800; color:#1d4ed8; border-top:1px solid #e8eef8;">{safe_total_price}</td>
        </tr>
        {payment_status_row}
      </table>
      <p style="margin:24px 0 0; color:#1b2550; font-weight:700;">
        مع خالص التحية،<br>{safe_sender_name}
      </p>
      {f'<div style="margin-top:14px; color:#5b6a91; line-height:1.9;">{contact_html}</div>' if contact_html else ''}
    </div>
    <div style="padding:16px 32px; background:#f8fbff; color:#7483a8; font-size:13px; border-top:1px solid #e6edf8;">
      {safe_footer}
    </div>
  </div>
</body>
</html>
"""
    message.add_alternative(html_body, subtype="html", charset="utf-8")
    return _deliver_message(message, cfg)


def send_expiry_warning_email(
    *,
    to_email: str,
    customer_name: str,
    store_name: str,
    service_label: str,
    team_name: str,
    end_date: str,
    days_left: int,
    invoice_number: str,
) -> Tuple[bool, str]:
    cfg = _smtp_config()
    if not email_notifications_enabled():
        return False, "Email delivery disabled"
    if not email_delivery_is_configured():
        return False, "SMTP not configured"

    message = EmailMessage(policy=policy.SMTP)
    message["Subject"] = _encoded_header(f"تنبيه قرب انتهاء اشتراكك | {store_name}")
    message["From"] = _encoded_mailbox(cfg["from_name"], cfg["from_email"])
    message["To"] = _clean_email_address(to_email)

    safe_customer_name = escape(customer_name)
    safe_store_name = escape(store_name)
    safe_service_label = escape(service_label)
    safe_team_name = escape(team_name)
    safe_end_date = escape(end_date)
    safe_invoice_number = escape(invoice_number or "-")
    safe_sender_name = escape(cfg["from_name"])
    contact_phone = get_contact_phone().strip()
    safe_contact_phone = escape(contact_phone)

    text_body = get_reminder_template().format(
        customer_name=customer_name,
        store_name=store_name,
        service_label=service_label,
        team_name=team_name,
        invoice_number=invoice_number or "-",
        end_date=end_date,
        days_left=days_left,
        contact_phone=get_contact_phone(),
        contact_whatsapp=get_contact_whatsapp(),
    )
    if contact_phone:
        text_body = f"{text_body}\n\nهاتف التواصل: {contact_phone}"
    html_body = f"""\
<html lang="ar" dir="rtl">
  <body style="margin:0; padding:24px; font-family: Tahoma, Arial, sans-serif; background:#f3f6fb; color:#16224b;">
    <div style="max-width:720px; margin:0 auto; background:#ffffff; border-radius:24px; overflow:hidden; border:1px solid #dbe5f4; box-shadow:0 18px 40px rgba(22,34,75,0.08);">
      <div style="background:linear-gradient(135deg,#7c2d12,#ea580c); color:#ffffff; padding:28px 32px;">
        <div style="font-size:13px; opacity:0.88; letter-spacing:.8px;">{safe_store_name}</div>
        <h1 style="margin:10px 0 0; font-size:28px; line-height:1.4;">تنبيه قرب انتهاء الاشتراك</h1>
        <p style="margin:10px 0 0; font-size:15px; color:#ffedd5;">نذكرك بموعد انتهاء الاشتراك حتى تتمكن من التجديد في الوقت المناسب.</p>
      </div>
      <div style="padding:32px;">
        <p style="margin:0 0 14px; font-size:17px;">مرحبًا <strong>{safe_customer_name}</strong>،</p>
        <p style="margin:0 0 20px; line-height:1.9; color:#46557f;">
          نود تذكيرك بموعد انتهاء الاشتراك حتى تتمكن من التجديد في الوقت المناسب.
        </p>
        <div style="background:#fff7ed; border:1px solid #fed7aa; border-radius:18px; padding:18px 20px; margin-bottom:24px;">
          <div style="font-size:13px; color:#9a3412; margin-bottom:8px;">المتبقي على انتهاء الاشتراك</div>
          <div style="font-size:26px; font-weight:800; color:#c2410c;">{days_left} يوم</div>
          <div style="margin-top:6px; color:#9a3412;">تاريخ الانتهاء: <strong>{safe_end_date}</strong></div>
        </div>
        <table style="width:100%; border-collapse:separate; border-spacing:0; overflow:hidden; border:1px solid #e1eaf7; border-radius:18px;">
          <tr>
            <td style="padding:14px 18px; background:#f8fbff; color:#64739b; width:38%;">الخدمة</td>
            <td style="padding:14px 18px; font-weight:700;">{safe_service_label}</td>
          </tr>
          <tr>
            <td style="padding:14px 18px; background:#f8fbff; color:#64739b; border-top:1px solid #e8eef8;">الفريق</td>
            <td style="padding:14px 18px; font-weight:700; border-top:1px solid #e8eef8;">{safe_team_name}</td>
          </tr>
          <tr>
            <td style="padding:14px 18px; background:#f8fbff; color:#64739b; border-top:1px solid #e8eef8;">رقم الفاتورة</td>
            <td style="padding:14px 18px; font-weight:700; border-top:1px solid #e8eef8;">{safe_invoice_number}</td>
          </tr>
        </table>
        <div style="margin-top:24px; padding:18px 20px; background:#fcfdff; border:1px dashed #d5e1f4; border-radius:16px; color:#566582; line-height:1.9;">
          إذا رغبت في التجديد، يرجى الرد على هذه الرسالة أو التواصل معنا فورًا حتى نتمكن من مساعدتك بسرعة.
        </div>
        <p style="margin:24px 0 0; color:#1b2550; font-weight:700;">مع خالص التحية،<br>{safe_sender_name}</p>
        {f'<div style="margin-top:12px; color:#5b6a91; line-height:1.9;">هاتف التواصل: <strong>{safe_contact_phone}</strong></div>' if contact_phone else ''}
      </div>
    </div>
  </body>
</html>
"""
    message.set_content(text_body, charset="utf-8")
    message.add_alternative(html_body, subtype="html", charset="utf-8")
    return _deliver_message(message, cfg)


def send_custom_email(
    *,
    to_email: str,
    subject: str,
    text_body: str,
    html_body: str | None = None,
) -> Tuple[bool, str]:
    cfg = _smtp_config()
    if not email_notifications_enabled():
        return False, "Email delivery disabled"
    if not email_delivery_is_configured():
        return False, "SMTP not configured"

    clean_subject = (subject or "").strip()
    clean_text = (text_body or "").strip()
    if not clean_subject:
        return False, "Missing subject"
    if not clean_text:
        return False, "Missing message body"

    message = EmailMessage(policy=policy.SMTP)
    message["Subject"] = _encoded_header(clean_subject)
    message["From"] = _encoded_mailbox(cfg["from_name"], cfg["from_email"])
    message["To"] = _clean_email_address(to_email)
    message.set_content(clean_text, charset="utf-8")

    if html_body:
        message.add_alternative(html_body, subtype="html", charset="utf-8")
    else:
        safe_subject = escape(clean_subject)
        safe_sender_name = escape(cfg["from_name"])
        safe_store_name = escape(get_store_name())
        safe_body = escape(clean_text).replace("\n", "<br>")
        message.add_alternative(
            f"""\
<html lang="ar" dir="rtl">
  <body style="margin:0; padding:24px; font-family:Tahoma, Arial, sans-serif; background:#f3f6fb; color:#16224b;">
    <div style="max-width:720px; margin:0 auto; background:#ffffff; border-radius:24px; overflow:hidden; border:1px solid #dbe5f4; box-shadow:0 18px 40px rgba(22,34,75,0.08);">
      <div style="background:linear-gradient(135deg,#1b2550,#1d4ed8); color:#ffffff; padding:24px 28px;">
        <div style="font-size:13px; opacity:.82;">{safe_sender_name}</div>
        <h1 style="margin:10px 0 0; font-size:28px; color:#ffffff;">{safe_subject}</h1>
      </div>
      <div style="padding:28px; line-height:1.9; color:#46557f; font-size:16px;">
        {safe_body}
      </div>
      <div style="padding:16px 28px; background:#f8fbff; color:#7483a8; font-size:13px; border-top:1px solid #e6edf8;">
        هذه رسالة مرسلة من {safe_store_name}.
      </div>
    </div>
  </body>
</html>
""",
            subtype="html",
            charset="utf-8",
        )
    return _deliver_message(message, cfg)
