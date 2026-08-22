"""Notifier interface.

A flow that finds something worth reporting should not know *how* it gets reported. The
ABC below is what keeps that true: the monitor flow calls :meth:`Notifier.send` and never
learns whether that became an email, a Slack post or a line on the console.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class Attachment:
    """A file to send alongside a notification.

    Held as bytes rather than a path so a notifier can send something that was never
    written to disk - a diff table rendered in memory, for instance.

    Attributes:
        filename: Name the recipient sees.
        content: The file's bytes.
        mime_type: MIME type, defaulting to CSV since that is what diffs are.
    """

    filename: str
    content: bytes
    mime_type: str = "text/csv"

    @classmethod
    def from_text(cls, filename: str, text: str, mime_type: str = "text/csv") -> Attachment:
        """Build an attachment from a string.

        Args:
            filename: Name the recipient sees.
            text: The content.
            mime_type: MIME type.

        Returns:
            The attachment.
        """
        return cls(filename=filename, content=text.encode("utf-8"), mime_type=mime_type)

    @classmethod
    def from_path(cls, path: Path | str, mime_type: str = "application/octet-stream") -> Attachment:
        """Build an attachment by reading a file.

        Args:
            path: The file to attach.
            mime_type: MIME type.

        Returns:
            The attachment.

        Raises:
            FileNotFoundError: If the file does not exist.
        """
        source = Path(path)
        return cls(filename=source.name, content=source.read_bytes(), mime_type=mime_type)


@dataclass
class Message:
    """One notification.

    Attributes:
        subject: The subject line.
        body: The body, as HTML.
        attachments: Files to send alongside.
        metadata: Structured context, for notifiers that can carry it.
    """

    subject: str
    body: str
    attachments: list[Attachment] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


class Notifier(ABC):
    """Delivers notifications somewhere.

    Args:
        config: The run configuration, supplying the subject prefix and any credentials.
    """

    #: Registry name, used by ``notify.backend`` in the YAML.
    name: str = ""

    def __init__(self, config: Any) -> None:
        """Store the configuration."""
        self.config = config

    @abstractmethod
    def send(self, message: Message) -> bool:
        """Deliver one message.

        Args:
            message: The notification to send.

        Returns:
            ``True`` when the message was delivered.

        Raises:
            NotificationError: If delivery failed.
        """

    def notify(
        self,
        subject: str,
        body: str,
        attachments: list[Attachment] | None = None,
        **metadata: Any,
    ) -> bool:
        """Send a message, applying the configured subject prefix.

        Args:
            subject: The subject line, without a prefix.
            body: The body, as HTML.
            attachments: Files to send alongside.
            **metadata: Structured context.

        Returns:
            ``True`` when the message was delivered.
        """
        prefix = getattr(self.config.notify, "subject_prefix", "").strip()
        full_subject = f"{prefix} {subject}".strip() if prefix else subject
        return self.send(
            Message(
                subject=full_subject,
                body=body,
                attachments=list(attachments or []),
                metadata=dict(metadata),
            )
        )
