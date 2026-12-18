"""SMTP 邮件发送网关（CI2：发送失败仅记日志/重试，不回滚业务事务）。"""
from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage

from app.config import settings

logger = logging.getLogger(__name__)


def send_mail(to_addr: str, subject: str, body_text: str) -> bool:
    if not settings.smtp_enabled or not to_addr:
        return False
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg.set_content(body_text, subtype="plain", charset="utf-8")
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as client:
            if settings.smtp_use_tls:
                client.starttls()
            if settings.smtp_user and settings.smtp_password:
                client.login(settings.smtp_user, settings.smtp_password)
            client.send_message(msg)
        return True
    except Exception as exc:
        logger.warning("SMTP send failed to %s (%s): %s", to_addr, subject, exc)
        return False
