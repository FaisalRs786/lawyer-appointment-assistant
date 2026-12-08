"""Email sending (SMTP). Failures never break a booking; they are reported back as text."""
import html
import smtplib
import ssl
from email.message import EmailMessage
from typing import Optional, Tuple

from lawyer_agent.config.settings import (
    APP_NAME, SMTP_FROM, SMTP_HOST, SMTP_PASSWORD, SMTP_PORT, SMTP_USE_SSL, SMTP_USER,
)


def email_configured() -> bool:
    return bool(SMTP_HOST and SMTP_USER and SMTP_PASSWORD)


def send_email(to: str, subject: str, text_body: str, html_body: Optional[str] = None) -> Tuple[bool, str]:
    """Send one email. Returns (ok, error_message)."""
    if not email_configured():
        return False, "Email is not configured (SMTP settings missing in .env)."

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{APP_NAME} <{SMTP_FROM}>"
    msg["To"] = to
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    try:
        if SMTP_USE_SSL:
            with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=15, context=ssl.create_default_context()) as s:
                s.login(SMTP_USER, SMTP_PASSWORD)
                s.send_message(msg)
        else:
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as s:
                s.starttls(context=ssl.create_default_context())
                s.login(SMTP_USER, SMTP_PASSWORD)
                s.send_message(msg)
        return True, ""
    except Exception as exc:  # network, login, TLS... never crash the caller
        return False, f"{exc.__class__.__name__}: {exc}"


def _html_card(
    title: str,
    first_name: str,
    rows: list,
    footer: str,
    intro: Optional[str] = None,
    header_color: str = "#1f4788",
) -> str:
    cells = "".join(
        f"<tr><td style='padding:6px 12px;color:#666'>{html.escape(k)}</td>"
        f"<td style='padding:6px 12px;font-weight:600'>{html.escape(v)}</td></tr>"
        for k, v in rows
    )
    intro_html = f"<p style='margin-top:0'>{html.escape(intro)}</p>" if intro else ""
    return (
        "<div style='font-family:Arial,sans-serif;max-width:520px;margin:auto;"
        "border:1px solid #e0e6ef;border-radius:10px;overflow:hidden'>"
        f"<div style='background:{header_color};color:#fff;padding:16px 20px;font-size:18px'>{html.escape(title)}</div>"
        f"<div style='padding:20px'><p>Hello {html.escape(first_name)},</p>{intro_html}"
        f"<table style='border-collapse:collapse;width:100%;background:#f5f7fa;border-radius:8px'>{cells}</table>"
        f"<p style='color:#666;font-size:13px;margin-top:20px'>{html.escape(footer)}</p></div></div>"
    )


def send_appointment_email(
    user: dict,
    action: str,
    rows: list,
    intro: Optional[str] = None,
) -> Tuple[bool, str]:
    """action: 'booked' | 'cancelled' | 'rescheduled' | 'emergency_cancelled' | 'admin_rescheduled'."""
    titles = {
        "booked": "Appointment Confirmed",
        "cancelled": "Appointment Cancelled",
        "rescheduled": "Appointment Rescheduled",
        "emergency_cancelled": "Urgent: Appointment Cancelled (Lawyer Unavailable)",
        "admin_rescheduled": "Appointment Updated by Administration",
    }
    title = titles.get(action, "Appointment Update")
    header_color = "#b91c1c" if action == "emergency_cancelled" else "#1f4788"
    first = user.get("first_name", "")
    intro_text = f"{intro}\n\n" if intro else ""
    text_body = (
        f"Hello {first},\n\n{title}\n\n{intro_text}"
        + "\n".join(f"{k}: {v}" for k, v in rows)
        + f"\n\nThank you for using {APP_NAME}."
    )
    html_body = _html_card(
        title, first, rows, f"Thank you for using {APP_NAME}.",
        intro=intro, header_color=header_color,
    )
    return send_email(user["email"], f"{APP_NAME}: {title}", text_body, html_body)


def send_welcome_email(user: dict) -> Tuple[bool, str]:
    first = user.get("first_name", "")
    text_body = (
        f"Hello {first},\n\nYour {APP_NAME} account (username: {user['username']}) is ready. "
        "You can now log in and book appointments with our lawyers."
    )
    html_body = _html_card(
        f"Welcome to {APP_NAME}", first,
        [("Username", user["username"])],
        "You can now log in and book appointments with our lawyers.",
    )
    return send_email(user["email"], f"Welcome to {APP_NAME}", text_body, html_body)
