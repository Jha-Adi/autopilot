"""Scheduled runs.

Turns the YAML ``schedules:`` block into APScheduler jobs.

The single most important property here is that **a failing job must not kill the
scheduler**. APScheduler runs jobs on a worker thread; an exception that escapes a job
takes down that execution, and a scheduler that silently stops running its nightly scrape
is worse than one that never ran it, because nobody notices. Every job is therefore wrapped
so it logs its failure and returns.
"""

from __future__ import annotations

from typing import Any, Callable, Final

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.schedulers.blocking import BlockingScheduler

from autopilot.core.config import Config
from autopilot.core.exceptions import ConfigError
from autopilot.core.logging import get_logger, log_step

_log = get_logger(__name__)

#: Trigger types the YAML may name.
SUPPORTED_TRIGGERS: Final[frozenset[str]] = frozenset({"cron", "interval", "date"})

#: Keys consumed by AutoPilot itself rather than passed to the trigger.
_RESERVED_KEYS: Final[frozenset[str]] = frozenset({"name", "flow", "trigger", "settings"})


def build_job(
    flow_name: str,
    config: Config,
    settings: dict[str, Any] | None = None,
    runner: Callable[..., Any] | None = None,
) -> Callable[[], Any]:
    """Wrap a flow run so that a failure never escapes onto the scheduler thread.

    Args:
        flow_name: The flow's registry name.
        config: The run configuration.
        settings: Per-job overrides for the flow's settings.
        runner: Callable that actually performs the run. Injectable for tests; defaults to
            :func:`autopilot.runner.run_flow`.

    Returns:
        A zero-argument callable suitable for handing to APScheduler.
    """

    def job() -> Any:
        """Run the flow, logging and swallowing any failure."""
        log_step(_log, "scheduler.job_start", flow=flow_name)
        try:
            execute = runner or _default_runner()
            result = execute(flow_name, config, **(settings or {}))
        except Exception as exc:  # noqa: BLE001 - a job must never kill the scheduler
            log_step(
                _log,
                "scheduler.job_failed",
                level=40,
                flow=flow_name,
                error=f"{type(exc).__name__}: {exc}",
            )
            return None

        log_step(
            _log,
            "scheduler.job_finished",
            flow=flow_name,
            status=getattr(result, "status", "unknown"),
            records=getattr(result, "record_count", 0),
        )
        return result

    job.__name__ = f"run_{flow_name}"
    return job


def _default_runner() -> Callable[..., Any]:
    """Return the real flow runner.

    Imported lazily to avoid a circular import: the runner imports the scheduler for the
    ``schedule`` subcommand.

    Returns:
        The :func:`autopilot.runner.run_flow` callable.
    """
    from autopilot.runner import run_flow

    return run_flow


def build_scheduler(
    config: Config,
    blocking: bool = True,
    runner: Callable[..., Any] | None = None,
) -> BlockingScheduler | BackgroundScheduler:
    """Build a scheduler with every job from the configuration registered.

    Args:
        config: The run configuration, whose ``schedules:`` block defines the jobs.
        blocking: Whether to build a blocking scheduler (for the CLI) or a background one
            (for embedding).
        runner: Callable that performs a run. Injectable for tests.

    Returns:
        The configured scheduler, not yet started.

    Raises:
        ConfigError: If a job is missing a flow or names an unsupported trigger.
    """
    scheduler: BlockingScheduler | BackgroundScheduler = (
        BlockingScheduler() if blocking else BackgroundScheduler()
    )

    for index, definition in enumerate(config.schedules):
        if not isinstance(definition, dict):
            raise ConfigError(
                f"schedules[{index}] must be a mapping, got {type(definition).__name__}"
            )

        flow_name = definition.get("flow")
        if not flow_name:
            raise ConfigError(f"schedules[{index}] is missing a 'flow'")

        trigger = definition.get("trigger", "interval")
        if trigger not in SUPPORTED_TRIGGERS:
            raise ConfigError(
                f"schedules[{index}] has unsupported trigger {trigger!r}; "
                f"expected one of {sorted(SUPPORTED_TRIGGERS)}"
            )

        trigger_args = {
            key: value for key, value in definition.items() if key not in _RESERVED_KEYS
        }
        job_name = definition.get("name", f"{flow_name}-{index}")

        scheduler.add_job(
            build_job(flow_name, config, definition.get("settings"), runner),
            trigger=trigger,
            id=job_name,
            name=job_name,
            replace_existing=True,
            **trigger_args,
        )
        log_step(
            _log,
            "scheduler.job_registered",
            job=job_name,
            flow=flow_name,
            trigger=trigger,
            trigger_args=trigger_args,
        )

    return scheduler


def run_once(config: Config, runner: Callable[..., Any] | None = None) -> list[Any]:
    """Run every configured job immediately, without waiting for its schedule.

    This is the smoke test for a ``schedules:`` block: it proves the jobs are wired up
    correctly without waiting until 02:30 to find out they are not.

    Args:
        config: The run configuration.
        runner: Callable that performs a run. Injectable for tests.

    Returns:
        One result per job, in configuration order. A failed job contributes ``None``.
    """
    results: list[Any] = []
    for index, definition in enumerate(config.schedules):
        flow_name = definition.get("flow")
        if not flow_name:
            raise ConfigError(f"schedules[{index}] is missing a 'flow'")
        job = build_job(flow_name, config, definition.get("settings"), runner)
        results.append(job())
    return results
