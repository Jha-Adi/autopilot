"""Structured JSON logging.

Every log line is a single JSON object so that a run can be replayed, filtered or shipped
to a log aggregator without any parsing heuristics. Each line carries the ``run_id`` of the
run that produced it, which is what makes interleaved scheduled runs readable.

Typical use::

    configure_logging(level="INFO", run_id="ab12cd34")
    log = get_logger(__name__)
    log_step(log, "login.submit", user="standard_user")
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import sys
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Final

#: Attributes that :class:`logging.LogRecord` always sets. Anything on a record that is
#: *not* in this set was supplied by the caller through ``extra`` and belongs in the JSON
#: payload.
RESERVED_ATTRS: Final[frozenset[str]] = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "stacklevel",
        "taskName",
        "thread",
        "threadName",
    }
)

#: The run id bound to the current context. Set by :func:`configure_logging` and read by
#: :func:`get_logger`, so call sites never have to thread a run id through their arguments.
_CURRENT_RUN_ID: ContextVar[str] = ContextVar("autopilot_run_id", default="-")

_LOGGER_NAME: Final[str] = "autopilot"


class _CurrentStdout:
    """Write proxy that resolves ``sys.stdout`` at call time.

    :class:`logging.StreamHandler` binds its stream once at construction, which breaks the
    moment something legitimately swaps ``sys.stdout`` afterwards — a CLI redirect, or a
    test harness capturing output. Forwarding on every write keeps the handler pointed at
    the real current stdout.
    """

    def write(self, message: str) -> int:
        """Forward ``message`` to the current ``sys.stdout``.

        Args:
            message: The already-formatted log line.

        Returns:
            The number of characters written.
        """
        return sys.stdout.write(message)

    def flush(self) -> None:
        """Flush the current ``sys.stdout``."""
        sys.stdout.flush()


class JsonFormatter(logging.Formatter):
    """Format a :class:`logging.LogRecord` as one line of JSON.

    The payload always contains ``timestamp``, ``level``, ``logger``, ``run_id`` and
    ``event``; any extra keyword passed through ``extra=`` is merged in alongside them.
    """

    def format(self, record: logging.LogRecord) -> str:
        """Render ``record`` as a compact JSON object.

        Args:
            record: The record emitted by the logging machinery.

        Returns:
            A single-line JSON string, newline free.
        """
        timestamp = dt.datetime.fromtimestamp(record.created, tz=dt.timezone.utc)
        payload: dict[str, Any] = {
            "timestamp": timestamp.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "run_id": str(getattr(record, "run_id", None) or _CURRENT_RUN_ID.get()),
            "event": str(getattr(record, "event", None) or record.getMessage()),
        }

        for key, value in record.__dict__.items():
            if key in RESERVED_ATTRS or key in payload:
                continue
            payload[key] = value

        message = record.getMessage()
        if message and message != payload["event"]:
            payload["message"] = message

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, default=str, ensure_ascii=False)


def configure_logging(
    level: str | int = "INFO",
    run_id: str | None = None,
    log_file: Path | str | None = None,
) -> str:
    """Install the JSON formatter on the ``autopilot`` logger.

    Calling this repeatedly is safe: existing AutoPilot handlers are replaced rather than
    stacked, so a second call does not double every line.

    Args:
        level: Logging level, as a name or a numeric level.
        run_id: Run id stamped on every subsequent line. Defaults to keeping whatever is
            already bound to the current context.
        log_file: Optional path to also write the JSON lines to. Parent directories are
            created if needed.

    Returns:
        The run id now bound to the current context.
    """
    if run_id is not None:
        _CURRENT_RUN_ID.set(run_id)

    logger = logging.getLogger(_LOGGER_NAME)
    logger.setLevel(level)
    logger.propagate = False

    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()

    formatter = JsonFormatter()

    stream_handler = logging.StreamHandler(_CurrentStdout())
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    if log_file is not None:
        path = Path(log_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(path, encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return _CURRENT_RUN_ID.get()


class RunLoggerAdapter(logging.LoggerAdapter[logging.Logger]):
    """A :class:`logging.LoggerAdapter` that stamps the current run id on every record."""

    def process(self, msg: Any, kwargs: Any) -> tuple[Any, Any]:
        """Merge the bound run id into the record's ``extra`` mapping.

        Args:
            msg: The log message.
            kwargs: Keyword arguments destined for the underlying logger.

        Returns:
            The unchanged message and the augmented keyword arguments.
        """
        extra = dict(kwargs.get("extra") or {})
        extra.setdefault("run_id", _CURRENT_RUN_ID.get())
        kwargs["extra"] = extra
        return msg, kwargs


def get_logger(name: str) -> RunLoggerAdapter:
    """Return a logger bound to the current run id.

    Args:
        name: Usually ``__name__``. It is namespaced under ``autopilot`` so that
            configuring the package logger configures every module at once.

    Returns:
        A :class:`RunLoggerAdapter` wrapping the namespaced logger.
    """
    suffix = name.removeprefix(f"{_LOGGER_NAME}.")
    full_name = _LOGGER_NAME if suffix in ("", _LOGGER_NAME) else f"{_LOGGER_NAME}.{suffix}"
    return RunLoggerAdapter(logging.getLogger(full_name), {})


def log_step(
    logger: RunLoggerAdapter, event: str, level: int = logging.INFO, **fields: Any
) -> None:
    """Emit one structured step line.

    This is the call every flow and page object uses, so that each line has the same
    shape: an ``event`` name plus arbitrary structured fields.

    Args:
        logger: The adapter returned by :func:`get_logger`.
        event: A dotted event name, for example ``"scrape.page.done"``.
        level: Logging level for the line.
        **fields: Extra structured fields merged into the JSON payload.
    """
    logger.log(level, event, extra={"event": event, **fields})


def current_run_id() -> str:
    """Return the run id bound to the current context.

    Returns:
        The bound run id, or ``"-"`` when no run is active.
    """
    return _CURRENT_RUN_ID.get()


def bind_run_id(run_id: str) -> str:
    """Bind ``run_id`` to the current context.

    Args:
        run_id: The identifier to stamp on subsequent log lines.

    Returns:
        The run id that was bound.
    """
    _CURRENT_RUN_ID.set(run_id)
    return run_id
