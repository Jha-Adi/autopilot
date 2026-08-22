"""Console notifier.

The default backend, and the one that runs in tests and dry runs. It writes a structured
log line rather than printing, so an alert raised during a scheduled run lands in the same
JSON stream as everything else that run did.
"""

from __future__ import annotations

from autopilot.core.logging import get_logger, log_step
from autopilot.notify.base import Message, Notifier

_log = get_logger(__name__)


class ConsoleNotifier(Notifier):
    """Emit notifications as structured log lines."""

    name = "console"

    def send(self, message: Message) -> bool:
        """Log the message.

        Args:
            message: The notification to send.

        Returns:
            ``True`` always - a log line cannot fail to be delivered in any way the caller
            could act on.
        """
        log_step(
            _log,
            "notify.console",
            subject=message.subject,
            body=message.body,
            attachments=[attachment.filename for attachment in message.attachments],
            **message.metadata,
        )
        return True
