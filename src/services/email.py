"""SMTP email delivery service.

Writes directly to standard SMTP without proprietary vendor SDKs. In development,
this points to Mailpit; in production, changing environment variables routes to
any standard SMTP provider without code modifications.
"""

import asyncio
import logging
import smtplib
from email.message import EmailMessage
from typing import Optional

from src.constants.env import (
    SMTP_FROM_EMAIL,
    SMTP_FROM_NAME,
    SMTP_HOST,
    SMTP_PASSWORD,
    SMTP_PORT,
    SMTP_USE_SSL,
    SMTP_USE_TLS,
    SMTP_USERNAME,
)

logger = logging.getLogger(__name__)


class EmailService:
    """Delivers outgoing emails over SMTP asynchronously."""

    @staticmethod
    def _send_sync(
        to_email: str,
        subject: str,
        body: str,
        html_body: Optional[str] = None,
    ) -> None:
        """Synchronous worker executed in a thread pool to avoid blocking the event loop."""
        message = EmailMessage()
        message["Subject"] = subject
        if SMTP_FROM_NAME:
            message["From"] = f"{SMTP_FROM_NAME} <{SMTP_FROM_EMAIL}>"
        else:
            message["From"] = SMTP_FROM_EMAIL
        message["To"] = to_email
        message.set_content(body)

        if html_body:
            message.add_alternative(html_body, subtype="html")

        if SMTP_USE_SSL:
            server: smtplib.SMTP = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=15)
        else:
            server = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15)

        try:
            if SMTP_USE_TLS and not SMTP_USE_SSL:
                server.starttls()

            if SMTP_USERNAME and SMTP_PASSWORD:
                server.login(SMTP_USERNAME, SMTP_PASSWORD)

            server.send_message(message)
        finally:
            try:
                server.quit()
            except (smtplib.SMTPException, OSError):
                server.close()

    @staticmethod
    async def send_email(
        to_email: str,
        subject: str,
        body: str,
        html_body: Optional[str] = None,
    ) -> None:
        """Send an email asynchronously via standard SMTP."""
        await asyncio.to_thread(
            EmailService._send_sync, to_email, subject, body, html_body
        )
