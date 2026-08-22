"""Exception hierarchy for AutoPilot.

Every error the package raises deliberately derives from :class:`AutoPilotError`, so a
caller can catch the whole family with one ``except`` clause while still being able to
discriminate on the specific type.
"""

from __future__ import annotations

from typing import Any


class AutoPilotError(Exception):
    """Base class for every error raised by AutoPilot."""


class ConfigError(AutoPilotError):
    """Raised when configuration is missing, malformed or internally inconsistent."""


class ElementNotFoundError(AutoPilotError):
    """Raised when an explicit wait expires before its condition became true.

    This wraps Selenium's :class:`~selenium.common.exceptions.TimeoutException` so that
    call sites get the locator in the message instead of an opaque stack trace.

    Attributes:
        locator: The ``(By, selector)`` tuple that could not be resolved.
        timeout: The number of seconds waited before giving up.
        condition: Name of the expected condition that never became true.
    """

    def __init__(
        self,
        locator: Any,
        timeout: float,
        condition: str = "presence",
        message: str | None = None,
    ) -> None:
        """Initialise the error.

        Args:
            locator: The ``(By, selector)`` tuple that could not be resolved.
            timeout: The number of seconds waited before giving up.
            condition: Name of the expected condition that never became true.
            message: Optional override for the generated message.
        """
        self.locator = locator
        self.timeout = timeout
        self.condition = condition
        super().__init__(
            message or f"Timed out after {timeout}s waiting for {condition} of locator {locator!r}"
        )


class FlowError(AutoPilotError):
    """Raised when a flow cannot complete its business task.

    Attributes:
        flow: Name of the flow that failed.
        step: The step within the flow that failed, when known.
    """

    def __init__(self, message: str, flow: str = "", step: str = "") -> None:
        """Initialise the error.

        Args:
            message: Human-readable description of what went wrong.
            flow: Name of the flow that failed.
            step: The step within the flow that failed.
        """
        self.flow = flow
        self.step = step
        prefix = f"[{flow}{'/' + step if step else ''}] " if flow else ""
        super().__init__(f"{prefix}{message}")


class StorageError(AutoPilotError):
    """Raised when persisting or reading run data fails."""


class NotificationError(AutoPilotError):
    """Raised when a notifier cannot deliver its message."""
