"""SMTP email delivery with optional PDF attachments."""

from __future__ import annotations

from email.message import EmailMessage
import logging
import smtplib

from app.config import settings


logger = logging.getLogger(__name__)


class EmailNotConfigured(RuntimeError):
    """Raised when SMTP settings are missing."""


def smtp_configured() -> bool:
    return bool(settings.smtp_host and settings.smtp_from)


def send_email(
    to_email: str,
    subject: str,
    body: str,
    attachments: list[tuple[str, bytes, str]] | None = None,
) -> None:
    """Send a plain-text email, optionally with (filename, bytes, mimetype) attachments."""
    if not smtp_configured():
        raise EmailNotConfigured(
            "SMTP is not configured. Set SMTP_HOST and SMTP_FROM to enable email delivery."
        )

    message = EmailMessage()
    message["From"] = settings.smtp_from
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content(body)

    for filename, content, mimetype in attachments or []:
        maintype, _, subtype = mimetype.partition("/")
        message.add_attachment(
            content,
            maintype=maintype or "application",
            subtype=subtype or "octet-stream",
            filename=filename,
        )

    if settings.smtp_ssl:
        with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=30) as server:
            if settings.smtp_username:
                server.login(settings.smtp_username, settings.smtp_password)
            server.send_message(message)
    else:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30) as server:
            if settings.smtp_starttls:
                server.starttls()
            if settings.smtp_username:
                server.login(settings.smtp_username, settings.smtp_password)
            server.send_message(message)

    logger.info("Sent email to %s subject=%s", to_email, subject)
