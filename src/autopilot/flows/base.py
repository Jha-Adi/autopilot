"""Flow scaffolding.

A *flow* is one business task expressed in terms of page objects: log in, buy three things,
scrape a catalogue. Flows never touch the driver directly - that is what page objects are
for - and they never decide their own retry policy or logging shape, which is what this
base class is for.

:meth:`BaseFlow.run` deliberately does **not** raise when the flow fails. A failed run is a
result, not an exception: it has a duration, a partial record set and an error message, all
of which belong in the database next to the successful runs. Callers that want an exception
ask for one with :meth:`FlowResult.raise_for_status`.
"""

from __future__ import annotations

import datetime as dt
from abc import ABC, abstractmethod
from typing import Any, Callable, ClassVar, Final

from autopilot.core.config import Config
from autopilot.core.context import RunContext
from autopilot.core.exceptions import FlowError
from autopilot.core.logging import get_logger, log_step
from autopilot.core.retry import retry_from_config

_log = get_logger(__name__)

#: Status of a run that completed its task.
STATUS_SUCCESS: Final[str] = "success"

#: Status of a run that did not.
STATUS_FAILED: Final[str] = "failed"


class FlowResult:
    """The outcome of one flow run.

    Args:
        flow: The flow's registry name.
        run_id: The run this result belongs to.
        status: :data:`STATUS_SUCCESS` or :data:`STATUS_FAILED`.
        records: The rows the flow produced, as plain dicts.
        metrics: Scalar measurements worth keeping, for example item counts or totals.
        started_at: When the flow started.
        finished_at: When the flow finished.
        error: The failure message, when there was one.
    """

    def __init__(
        self,
        flow: str,
        run_id: str,
        status: str = STATUS_SUCCESS,
        records: list[dict[str, Any]] | None = None,
        metrics: dict[str, Any] | None = None,
        started_at: dt.datetime | None = None,
        finished_at: dt.datetime | None = None,
        error: str | None = None,
    ) -> None:
        """Store the outcome."""
        self.flow = flow
        self.run_id = run_id
        self.status = status
        self.records = records or []
        self.metrics = metrics or {}
        self.started_at = started_at or dt.datetime.now(dt.timezone.utc)
        self.finished_at = finished_at
        self.error = error

    @property
    def succeeded(self) -> bool:
        """Whether the flow completed its task."""
        return self.status == STATUS_SUCCESS

    @property
    def record_count(self) -> int:
        """How many rows the flow produced."""
        return len(self.records)

    @property
    def duration_seconds(self) -> float | None:
        """How long the flow took, or ``None`` if it has not finished."""
        if self.finished_at is None:
            return None
        return (self.finished_at - self.started_at).total_seconds()

    def raise_for_status(self) -> FlowResult:
        """Raise if the flow failed.

        Returns:
            This result, so the call can be chained.

        Raises:
            FlowError: If the status is :data:`STATUS_FAILED`.
        """
        if not self.succeeded:
            raise FlowError(self.error or "flow failed", flow=self.flow)
        return self

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly view of the result.

        Returns:
            The result with timestamps rendered as ISO-8601 strings.
        """
        return {
            "flow": self.flow,
            "run_id": self.run_id,
            "status": self.status,
            "record_count": self.record_count,
            "metrics": self.metrics,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "duration_seconds": self.duration_seconds,
            "error": self.error,
            "records": self.records,
        }

    def summary(self) -> str:
        """Return a one-line human-readable summary.

        Returns:
            Something like ``"scrape success 1000 records in 42.10s"``.
        """
        duration = f"{self.duration_seconds:.2f}s" if self.duration_seconds else "?"
        head = f"{self.flow} {self.status} {self.record_count} records in {duration}"
        return f"{head} - {self.error}" if self.error else head

    def __repr__(self) -> str:
        """Return a debugging representation."""
        return f"<FlowResult {self.flow} {self.status} records={self.record_count}>"


class BaseFlow(ABC):
    """Base class for every flow.

    Subclasses implement :meth:`execute` and declare :attr:`name` and :attr:`description`.
    Timing, retrying, logging, artifact capture and error wrapping all happen here, once.

    Args:
        config: The resolved run configuration.
        **settings: Per-run overrides merged over the flow's ``flows.<name>`` config block.

    Attributes:
        name: The flow's registry name, used by the CLI and the scheduler.
        description: One line shown by ``autopilot list-flows``.
    """

    name: ClassVar[str] = ""
    description: ClassVar[str] = ""

    def __init__(self, config: Config, **settings: Any) -> None:
        """Merge configured settings with per-run overrides."""
        self.config = config
        self.settings: dict[str, Any] = {
            **config.flow_settings(self.name),
            **{key: value for key, value in settings.items() if value is not None},
        }

    def setting(self, key: str, default: Any = None) -> Any:
        """Read one of this flow's settings.

        Args:
            key: The setting name.
            default: Value to use when the setting is absent or explicitly null.

        Returns:
            The setting's value.
        """
        value = self.settings.get(key, default)
        return default if value is None else value

    @abstractmethod
    def execute(self, ctx: RunContext) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Do the flow's actual work.

        Args:
            ctx: The active run context, supplying the driver and the run id.

        Returns:
            A ``(records, metrics)`` pair.
        """

    def run(self, ctx: RunContext) -> FlowResult:
        """Execute the flow, with retries, timing and failure capture.

        Args:
            ctx: The active run context.

        Returns:
            A :class:`FlowResult`. A failed flow returns a result with status
            :data:`STATUS_FAILED` rather than raising, so the failure can be persisted and
            reported like any other run.
        """
        started_at = dt.datetime.now(dt.timezone.utc)
        log_step(_log, "flow.start", flow=self.name, settings=self.settings)

        attempt: Callable[[], tuple[list[dict[str, Any]], dict[str, Any]]] = retry_from_config(
            self.config
        )(lambda: self.execute(ctx))

        try:
            records, metrics = attempt()
        except Exception as exc:  # noqa: BLE001 - every failure becomes a persisted result
            ctx.capture_artifacts("failure")
            log_step(
                _log,
                "flow.failed",
                level=40,
                flow=self.name,
                error=f"{type(exc).__name__}: {exc}",
            )
            return FlowResult(
                flow=self.name,
                run_id=ctx.run_id,
                status=STATUS_FAILED,
                started_at=started_at,
                finished_at=dt.datetime.now(dt.timezone.utc),
                error=str(FlowError(str(exc), flow=self.name)),
            )

        result = FlowResult(
            flow=self.name,
            run_id=ctx.run_id,
            status=STATUS_SUCCESS,
            records=records,
            metrics=metrics,
            started_at=started_at,
            finished_at=dt.datetime.now(dt.timezone.utc),
        )
        log_step(
            _log,
            "flow.finished",
            flow=self.name,
            records=result.record_count,
            duration_seconds=result.duration_seconds,
            **result.metrics,
        )
        return result


#: Every registered flow, keyed by its ``name``.
FLOWS: dict[str, type[BaseFlow]] = {}


def register_flow(flow_cls: type[BaseFlow]) -> type[BaseFlow]:
    """Register a flow so the CLI and the scheduler can find it by name.

    Using a registry rather than an ``if/elif`` chain means adding a flow touches exactly
    one file - the new flow's own.

    Args:
        flow_cls: The flow class to register.

    Returns:
        The class, unchanged, so this works as a decorator.

    Raises:
        ValueError: If the class has no ``name``, or the name is already taken.
    """
    if not flow_cls.name:
        raise ValueError(f"{flow_cls.__name__} must set a class-level 'name' to be registered")
    if flow_cls.name in FLOWS and FLOWS[flow_cls.name] is not flow_cls:
        raise ValueError(
            f"Flow name {flow_cls.name!r} is already registered to "
            f"{FLOWS[flow_cls.name].__name__}"
        )
    FLOWS[flow_cls.name] = flow_cls
    return flow_cls


def get_flow(name: str) -> type[BaseFlow]:
    """Look up a registered flow.

    Args:
        name: The flow's registry name.

    Returns:
        The flow class.

    Raises:
        FlowError: If no flow is registered under that name.
    """
    try:
        return FLOWS[name]
    except KeyError as exc:
        raise FlowError(
            f"Unknown flow {name!r}; available flows: {sorted(FLOWS)}", flow=name
        ) from exc


def available_flows() -> dict[str, str]:
    """Return every registered flow name and its description.

    Returns:
        A name to description mapping, sorted by name.
    """
    return {name: FLOWS[name].description for name in sorted(FLOWS)}
