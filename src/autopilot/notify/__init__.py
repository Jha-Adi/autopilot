"""Notifiers: pluggable delivery for alerts.

The registry below is what makes ``notify.backend: email`` in the YAML enough to change how
alerts are delivered. Adding Telegram or Slack later means writing one class and adding one
line here - no flow changes.
"""

from __future__ import annotations

from typing import Any, Final

from autopilot.core.exceptions import NotificationError
from autopilot.notify.base import Attachment, Message, Notifier
from autopilot.notify.console import ConsoleNotifier
from autopilot.notify.email import EmailNotifier

#: Every available backend, keyed by the name used in ``notify.backend``.
NOTIFIERS: Final[dict[str, type[Notifier]]] = {
    ConsoleNotifier.name: ConsoleNotifier,
    EmailNotifier.name: EmailNotifier,
}


def get_notifier(name: str, config: Any, **kwargs: Any) -> Notifier:
    """Build a notifier by name.

    Args:
        name: The backend name, for example ``"console"`` or ``"email"``.
        config: The run configuration.
        **kwargs: Extra arguments passed to the notifier's constructor.

    Returns:
        The constructed notifier.

    Raises:
        NotificationError: If no backend is registered under that name.
    """
    try:
        notifier_cls = NOTIFIERS[name]
    except KeyError as exc:
        raise NotificationError(
            f"Unknown notifier {name!r}; available backends: {sorted(NOTIFIERS)}"
        ) from exc
    return notifier_cls(config, **kwargs)


def notifier_from_config(config: Any, **kwargs: Any) -> Notifier:
    """Build the notifier named by the configuration.

    Args:
        config: The run configuration.
        **kwargs: Extra arguments passed to the notifier's constructor.

    Returns:
        The configured notifier.
    """
    return get_notifier(config.notify.backend, config, **kwargs)


__all__ = [
    "NOTIFIERS",
    "Attachment",
    "ConsoleNotifier",
    "EmailNotifier",
    "Message",
    "Notifier",
    "get_notifier",
    "notifier_from_config",
]
