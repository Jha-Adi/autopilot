"""Running a flow end to end.

One function, used by the CLI and by the scheduler alike, so that "run a flow" means
exactly the same thing however it was triggered: open a run context, execute the flow,
persist the result, and optionally export it.

Keeping this in one place is what stops the scheduled path and the interactive path from
drifting - the classic version of which is a scheduled run that quietly stops persisting
its results because the persistence lived in the CLI.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from autopilot.core.config import Config
from autopilot.core.context import RunContext
from autopilot.core.logging import get_logger, log_step
from autopilot.flows import get_flow
from autopilot.flows.base import FlowResult
from autopilot.storage.exporters import export_all
from autopilot.storage.normalise import to_dataframe
from autopilot.storage.repository import Repository

_log = get_logger(__name__)


def run_flow(
    flow_name: str,
    config: Config,
    repository: Repository | None = None,
    export: bool = False,
    output: Path | str | None = None,
    **settings: Any,
) -> FlowResult:
    """Run one flow and persist the result.

    Args:
        flow_name: The flow's registry name.
        config: The run configuration.
        repository: Storage to persist into. Defaults to one built from
            ``paths.database_url``; pass ``False``-y only in tests.
        export: Whether to also write CSV and Excel reports.
        output: Directory for the reports. Defaults to ``paths.reports``.
        **settings: Per-run overrides for the flow's settings.

    Returns:
        The :class:`~autopilot.flows.base.FlowResult`, successful or not.

    Raises:
        FlowError: If ``flow_name`` is not registered. Everything that goes wrong *during*
            the run becomes a failed result instead.
    """
    flow_cls = get_flow(flow_name)
    store = repository if repository is not None else _default_repository(config)

    with RunContext(config) as ctx:
        flow = flow_cls(config, **settings)
        result = flow.run(ctx)

    if store is not None:
        store.save_run(result)

    if export and result.records:
        frame = to_dataframe(result.records)
        written = export_all(
            frame,
            Path(output) if output else config.paths.reports,
            f"{result.flow}-{result.run_id}",
        )
        log_step(
            _log,
            "runner.exported",
            flow=result.flow,
            run_id=result.run_id,
            files={name: str(path) for name, path in written.items()},
        )

    log_step(
        _log,
        "runner.finished",
        flow=result.flow,
        run_id=result.run_id,
        status=result.status,
        records=result.record_count,
    )
    return result


def _default_repository(config: Config) -> Repository:
    """Build and initialise the repository named by the configuration.

    Args:
        config: The run configuration.

    Returns:
        A repository with its schema created.
    """
    repository = Repository(config.paths.database_url)
    repository.init_db()
    return repository
