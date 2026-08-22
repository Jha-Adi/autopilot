"""Email notifier.

Sends an HTML email over SMTP with the diff attached as CSV.

Every credential comes from the environment through
:meth:`~autopilot.core.config.Config.credential`, and is read at *send* time rather than at
construction. That ordering matters: it means someone running the scraper with no SMTP
configured never sees an error about email, while someone who configured email badly finds
out the moment they try to send.
"""

from __future__ import annotations

import smtplib
from email.message import EmailMessage
from typing import Any, Final

from autopilot.core.exceptions import ConfigError, NotificationError
from autopilot.core.logging import get_logger, log_step
from autopilot.notify.base import Message, Notifier

_log = get_logger(__name__)

#: Default SMTP submission port (STARTTLS).
DEFAULT_SMTP_PORT: Final[int] = 587


class EmailNotifier(Notifier):
    """Deliver notifications by email.

    Args:
        config: The run configuration.
        smtp_factory: Callable returning an SMTP client, injectable for tests.
    """

    name = "email"

    def __init__(self, config: Any, smtp_factory: Any = None) -> None:
        """Store the configuration and the SMTP client factory."""
        super().__init__(config)
        self._smtp_factory = smtp_factory or smtplib.SMTP

    def send(self, message: Message) -> bool:
        """Send the message over SMTP.

        Args:
            message: The notification to send.

        Returns:
            ``True`` when the message was accepted by the server.

        Raises:
            NotificationError: If SMTP settings are missing or delivery failed.
        """
        try:
            settings = self._settings()
        except ConfigError as exc:
            raise NotificationError(f"Email is not configured: {exc}") from exc

        email = self._build(message, settings)

        try:
            with self._smtp_factory(settings["host"], settings["port"], timeout=30) as client:
                if settings["use_tls"]:
                    client.starttls()
                if settings["username"]:
                    client.login(settings["username"], settings["password"])
                client.send_message(email)
        except (smtplib.SMTPException, OSError) as exc:
            raise NotificationError(
                f"Could not send email via {settings['host']}:{settings['port']}: {exc}"
            ) from exc

        log_step(
            _log,
            "notify.email_sent",
            subject=message.subject,
            to=settings["to"],
            attachments=len(message.attachments),
        )
        return True

    def _settings(self) -> dict[str, Any]:
        """Resolve the SMTP settings from the environment.

        Returns:
            Host, port, credentials and addresses.

        Raises:
            ConfigError: If a required setting is missing.
        """
        credential = self.config.credential
        return {
            "host": credential("SMTP_HOST"),
            "port": int(
                credential("SMTP_PORT", str(DEFAULT_SMTP_PORT), required=False) or DEFAULT_SMTP_PORT
            ),
            "username": credential("SMTP_USERNAME", "", required=False),
            "password": credential("SMTP_PASSWORD", "", required=False),
            "from": credential("SMTP_FROM"),
            "to": credential("SMTP_TO"),
            "use_tls": str(credential("SMTP_USE_TLS", "true", required=False)).lower()
            in ("1", "true", "yes", "on"),
        }

    @staticmethod
    def _build(message: Message, settings: dict[str, Any]) -> EmailMessage:
        """Assemble the MIME message.

        A plain-text alternative is always included: an HTML-only email is what makes an
        alert unreadable in a terminal mail client or a notification preview.

        Args:
            message: The notification to send.
            settings: Resolved SMTP settings.

        Returns:
            The MIME message, ready to send.
        """
        email = EmailMessage()
        email["Subject"] = message.subject
        email["From"] = settings["from"]
        email["To"] = settings["to"]

        email.set_content(_strip_html(message.body))
        email.add_alternative(message.body, subtype="html")

        for attachment in message.attachments:
            maintype, _, subtype = attachment.mime_type.partition("/")
            email.add_attachment(
                attachment.content,
                maintype=maintype or "application",
                subtype=subtype or "octet-stream",
                filename=attachment.filename,
            )
        return email


def _strip_html(html: str) -> str:
    """Produce a readable plain-text fallback from an HTML body.

    Deliberately crude: this is a fallback for mail clients that cannot render HTML, not an
    HTML parser. Block-level tags become newlines and everything else is dropped.

    Args:
        html: The HTML body.

    Returns:
        A plain-text approximation.
    """
    import re

    text = re.sub(r"<\s*br\s*/?>", "\n", html, flags=re.IGNORECASE)
    text = re.sub(r"</\s*(p|div|tr|h[1-6]|li)\s*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</\s*(td|th)\s*>", "\t", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
