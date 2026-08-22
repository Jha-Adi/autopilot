"""Command-line interface.

``python -m autopilot <command>``, or ``autopilot <command>`` once installed.

Exit codes are part of the contract, because this is what a cron job or a CI step reads:

* ``0`` - the command succeeded,
* ``1`` - the flow ran but failed (bad credentials, no confirmation, empty catalogue),
* ``2`` - the command could not run at all (bad usage, unreadable config, unknown flow).

The distinction between 1 and 2 matters: a 1 means "go look at the site", a 2 means "go
look at your configuration".
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Final, Sequence

from autopilot import __version__
from autopilot.core.config import Config
from autopilot.core.exceptions import AutoPilotError, ConfigError
from autopilot.core.logging import configure_logging
from autopilot.flows import available_flows
from autopilot.storage.exporters import export_all
from autopilot.storage.normalise import to_dataframe
from autopilot.storage.repository import Repository

#: Exit code for a command that did what it was asked.
EXIT_OK: Final[int] = 0

#: Exit code for a flow that ran but did not succeed.
EXIT_FLOW_FAILED: Final[int] = 1

#: Exit code for a command that could not run at all.
EXIT_USAGE: Final[int] = 2

#: Default configuration file, used when ``--config`` is not given.
DEFAULT_CONFIG: Final[str] = "configs/default.yaml"


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser.

    Returns:
        The parser, with every subcommand registered.
    """
    parser = argparse.ArgumentParser(
        prog="autopilot",
        description="Selenium browser-automation bot: flows, scheduling and reports.",
        epilog="Run 'autopilot list-flows' to see what is available.",
    )
    parser.add_argument("--version", action="version", version=f"autopilot {__version__}")
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="logging verbosity (default: INFO)",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    run = subparsers.add_parser("run", help="run one flow")
    run.add_argument(
        "--flow",
        required=True,
        choices=sorted(available_flows()),
        help="which flow to run",
    )
    run.add_argument("--config", default=DEFAULT_CONFIG, help="YAML configuration file")
    headless = run.add_mutually_exclusive_group()
    headless.add_argument(
        "--headless",
        dest="headless",
        action="store_true",
        default=None,
        help="run the browser headless (the default)",
    )
    headless.add_argument(
        "--no-headless",
        dest="headless",
        action="store_false",
        help="show the browser window, for debugging",
    )
    run.add_argument("--max-pages", type=int, help="cap the number of pages a scrape walks")
    run.add_argument("--item-count", type=int, help="how many items the purchase flow buys")
    run.add_argument("--output", help="directory for exported reports")
    run.add_argument("--export", action="store_true", help="also write CSV and Excel reports")
    run.add_argument("--json", action="store_true", help="print the result as JSON")

    subparsers.add_parser("list-flows", help="list every registered flow")

    schedule = subparsers.add_parser("schedule", help="run flows on the configured schedule")
    schedule.add_argument("--config", default=DEFAULT_CONFIG, help="YAML configuration file")
    schedule.add_argument(
        "--once",
        action="store_true",
        help="run every configured job immediately instead of waiting for its schedule",
    )

    report = subparsers.add_parser("report", help="re-export a stored run")
    report.add_argument("--config", default=DEFAULT_CONFIG, help="YAML configuration file")
    report.add_argument("--flow", help="export the most recent run of this flow")
    report.add_argument("--run-id", help="export this specific run")
    report.add_argument(
        "--format",
        default="csv",
        choices=["csv", "xlsx", "both"],
        help="output format (default: csv)",
    )
    report.add_argument("--output", help="directory for the exported files")
    report.add_argument("--list", action="store_true", help="list recent runs instead")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI.

    Args:
        argv: Command-line arguments, defaulting to ``sys.argv[1:]``.

    Returns:
        A process exit code.
    """
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return EXIT_USAGE

    configure_logging(level=args.log_level)

    handlers = {
        "run": _command_run,
        "list-flows": _command_list_flows,
        "schedule": _command_schedule,
        "report": _command_report,
    }

    try:
        return handlers[args.command](args)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except AutoPilotError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return EXIT_USAGE


def _command_run(args: argparse.Namespace) -> int:
    """Run one flow.

    Args:
        args: Parsed arguments.

    Returns:
        ``0`` when the flow succeeded, ``1`` when it failed.
    """
    from autopilot.runner import run_flow

    config = _load_config(args.config)
    if args.headless is not None:
        config = _with_headless(config, args.headless)

    result = run_flow(
        args.flow,
        config,
        export=args.export,
        output=args.output,
        max_pages=args.max_pages,
        item_count=args.item_count,
    )

    if args.json:
        print(json.dumps(result.as_dict(), indent=2, default=str))
    else:
        print(result.summary())

    return EXIT_OK if result.succeeded else EXIT_FLOW_FAILED


def _command_list_flows(args: argparse.Namespace) -> int:
    """Print every registered flow.

    Args:
        args: Parsed arguments.

    Returns:
        ``0``.
    """
    catalogue = available_flows()
    width = max((len(name) for name in catalogue), default=0)
    print("Available flows:\n")
    for name, description in catalogue.items():
        print(f"  {name.ljust(width)}  {description}")
    print(f"\nRun one with: autopilot run --flow {next(iter(catalogue), 'NAME')}")
    return EXIT_OK


def _command_schedule(args: argparse.Namespace) -> int:
    """Start the scheduler, or run every job once.

    Args:
        args: Parsed arguments.

    Returns:
        ``0`` when every job succeeded, ``1`` when any failed.
    """
    from autopilot.core.scheduler import build_scheduler, run_once

    config = _load_config(args.config)

    if not config.schedules:
        print("No jobs configured. Add a 'schedules:' block to your config.", file=sys.stderr)
        return EXIT_USAGE

    if args.once:
        results = run_once(config)
        for result in results:
            print(result.summary() if result is not None else "job failed to run")
        failed = [r for r in results if r is None or not r.succeeded]
        return EXIT_FLOW_FAILED if failed else EXIT_OK

    scheduler = build_scheduler(config, blocking=True)
    print(f"Scheduler started with {len(config.schedules)} job(s). Press Ctrl+C to stop.")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        scheduler.shutdown(wait=False)
        print("Scheduler stopped.")
    return EXIT_OK


def _command_report(args: argparse.Namespace) -> int:
    """Re-export a stored run, or list recent runs.

    Args:
        args: Parsed arguments.

    Returns:
        ``0`` on success, ``2`` when the requested run does not exist.
    """
    config = _load_config(args.config)
    repository = Repository(config.paths.database_url)
    repository.init_db()

    if args.list or not (args.flow or args.run_id):
        runs = repository.runs_for(args.flow, limit=20)
        if not runs:
            print("No runs stored yet.")
            return EXIT_OK
        print(f"{'RUN ID':<14} {'FLOW':<10} {'STATUS':<8} {'RECORDS':>8}  STARTED")
        for run in runs:
            started = run.started_at.isoformat(timespec="seconds") if run.started_at else "?"
            print(
                f"{run.run_id:<14} {run.flow:<10} {run.status:<8} "
                f"{run.record_count:>8}  {started}"
            )
        return EXIT_OK

    run_id = args.run_id
    if run_id is None:
        latest = repository.latest_run(args.flow, status=None)
        if latest is None:
            print(f"No runs stored for flow {args.flow!r}.", file=sys.stderr)
            return EXIT_USAGE
        run_id = latest.run_id

    records = repository.records_for(run_id)
    if not records:
        print(f"Run {run_id!r} has no records to export.", file=sys.stderr)
        return EXIT_USAGE

    formats = ("csv", "xlsx") if args.format == "both" else (args.format,)
    written = export_all(
        to_dataframe(records),
        Path(args.output) if args.output else config.paths.reports,
        f"report-{run_id}",
        formats=formats,
    )
    for name, path in written.items():
        print(f"{name}: {path}")
    return EXIT_OK


def _load_config(path: str | None) -> Config:
    """Load configuration, falling back to defaults when the file is absent.

    A missing *default* config is not an error - the built-in defaults are usable. A
    missing config the user explicitly named is.

    Args:
        path: The ``--config`` value.

    Returns:
        The resolved configuration.

    Raises:
        ConfigError: If a user-specified file does not exist.
    """
    if path is None:
        return Config.load()
    if path == DEFAULT_CONFIG and not Path(path).is_file():
        return Config.load()
    return Config.load(path)


def _with_headless(config: Config, headless: bool) -> Config:
    """Return a copy of ``config`` with the headless flag overridden.

    Args:
        config: The loaded configuration.
        headless: The desired headless setting.

    Returns:
        A new configuration; the originals are frozen dataclasses.
    """
    import dataclasses

    browser = dataclasses.replace(config.browser, headless=headless)
    return dataclasses.replace(config, browser=browser)


def _entrypoint() -> Any:
    """Console-script entry point.

    Returns:
        Never returns; exits the process with the CLI's exit code.
    """
    sys.exit(main())


if __name__ == "__main__":
    _entrypoint()
