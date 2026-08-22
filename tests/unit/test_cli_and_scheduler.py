"""Unit tests for the CLI, the runner and the scheduler.

``main(argv)`` is called directly rather than through a subprocess: the exit codes are the
contract a cron job reads, and asserting them in-process keeps the tests fast enough to run
on every commit.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from autopilot.cli import (
    EXIT_FLOW_FAILED,
    EXIT_OK,
    EXIT_USAGE,
    build_parser,
    main,
)
from autopilot.core.config import Config, PathsConfig
from autopilot.core.exceptions import ConfigError
from autopilot.core.scheduler import (
    SUPPORTED_TRIGGERS,
    build_job,
    build_scheduler,
    run_once,
)
from autopilot.flows.base import STATUS_FAILED, STATUS_SUCCESS, FlowResult


def make_result(flow: str = "scrape", status: str = STATUS_SUCCESS, records: int = 3) -> FlowResult:
    """Build a FlowResult for CLI assertions."""
    started = dt.datetime(2026, 8, 22, 10, 0, tzinfo=dt.timezone.utc)
    return FlowResult(
        flow=flow,
        run_id="cli00000001",
        status=status,
        records=[{"title": f"Book {n}", "price": 10.0 + n} for n in range(records)],
        metrics={"pages_visited": 1},
        started_at=started,
        finished_at=started + dt.timedelta(seconds=5),
        error=None if status == STATUS_SUCCESS else "the site changed shape",
    )


@pytest.fixture()
def run_flow(mocker: Any) -> MagicMock:
    """Patch the runner the CLI imports, returning a successful result."""
    return mocker.patch("autopilot.runner.run_flow", return_value=make_result())


class TestParser:
    """Argument parsing is the CLI's public surface."""

    def test_every_documented_subcommand_exists(self) -> None:
        parser = build_parser()

        for command in ("run", "list-flows", "schedule", "report"):
            assert parser.parse_args([command] + (["--flow", "scrape"] if command == "run" else []))

    def test_run_requires_a_flow(self) -> None:
        with pytest.raises(SystemExit):
            build_parser().parse_args(["run"])

    def test_an_unknown_flow_is_rejected_by_the_parser(self) -> None:
        with pytest.raises(SystemExit):
            build_parser().parse_args(["run", "--flow", "nonexistent"])

    def test_headless_defaults_to_unset(self) -> None:
        assert build_parser().parse_args(["run", "--flow", "scrape"]).headless is None

    def test_headless_flags_are_mutually_exclusive(self) -> None:
        parser = build_parser()

        assert parser.parse_args(["run", "--flow", "scrape", "--headless"]).headless is True
        assert parser.parse_args(["run", "--flow", "scrape", "--no-headless"]).headless is False
        with pytest.raises(SystemExit):
            parser.parse_args(["run", "--flow", "scrape", "--headless", "--no-headless"])


class TestExitCodes:
    """0 succeeded, 1 the flow failed, 2 the command could not run."""

    def test_no_command_prints_help_and_returns_two(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main([]) == EXIT_USAGE
        assert "usage:" in capsys.readouterr().out

    def test_a_successful_run_returns_zero(self, run_flow: MagicMock) -> None:
        assert main(["run", "--flow", "scrape"]) == EXIT_OK

    def test_a_failed_flow_returns_one(self, mocker: Any) -> None:
        mocker.patch("autopilot.runner.run_flow", return_value=make_result(status=STATUS_FAILED))

        assert main(["run", "--flow", "scrape"]) == EXIT_FLOW_FAILED

    def test_a_bad_config_returns_two(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        bad = tmp_path / "bad.yaml"
        bad.write_text("browser:\n  headles: true\n", encoding="utf-8")

        assert main(["run", "--flow", "scrape", "--config", str(bad)]) == EXIT_USAGE
        assert "Configuration error" in capsys.readouterr().err

    def test_a_missing_config_returns_two(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["run", "--flow", "scrape", "--config", str(tmp_path / "gone.yaml")]) == (
            EXIT_USAGE
        )
        assert "not found" in capsys.readouterr().err

    def test_an_absent_default_config_falls_back_to_defaults(
        self, run_flow: MagicMock, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.chdir(tmp_path)

        assert main(["run", "--flow", "scrape"]) == EXIT_OK


class TestRunCommand:
    """The run command is the one people actually type."""

    def test_prints_a_summary(
        self, run_flow: MagicMock, capsys: pytest.CaptureFixture[str]
    ) -> None:
        main(["run", "--flow", "scrape"])

        assert "scrape success 3 records" in capsys.readouterr().out

    def test_json_output(self, run_flow: MagicMock, capsys: pytest.CaptureFixture[str]) -> None:
        import json

        main(["run", "--flow", "scrape", "--json"])

        payload = json.loads(capsys.readouterr().out)
        assert payload["flow"] == "scrape"
        assert payload["record_count"] == 3

    def test_flow_settings_are_forwarded(self, run_flow: MagicMock) -> None:
        main(["run", "--flow", "scrape", "--max-pages", "5"])

        assert run_flow.call_args.kwargs["max_pages"] == 5

    def test_export_is_forwarded(self, run_flow: MagicMock, tmp_path: Path) -> None:
        main(["run", "--flow", "scrape", "--export", "--output", str(tmp_path)])

        assert run_flow.call_args.kwargs["export"] is True
        assert run_flow.call_args.kwargs["output"] == str(tmp_path)

    def test_no_headless_overrides_the_config(self, run_flow: MagicMock) -> None:
        main(["run", "--flow", "scrape", "--no-headless"])

        assert run_flow.call_args.args[1].browser.headless is False

    def test_headless_is_left_alone_when_unspecified(self, run_flow: MagicMock) -> None:
        main(["run", "--flow", "scrape"])

        assert run_flow.call_args.args[1].browser.headless is True


class TestListFlows:
    """Every registered flow must be discoverable from the CLI."""

    def test_lists_every_flow(self, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["list-flows"]) == EXIT_OK

        out = capsys.readouterr().out
        for name in ("login", "purchase", "scrape", "form", "monitor"):
            assert name in out

    def test_shows_each_description(self, capsys: pytest.CaptureFixture[str]) -> None:
        main(["list-flows"])

        assert "books.toscrape" in capsys.readouterr().out


class TestScheduleCommand:
    """--once is the smoke test for a schedules block."""

    @pytest.fixture()
    def config_file(self, tmp_path: Path) -> Path:
        path = tmp_path / "sched.yaml"
        path.write_text(
            "schedules:\n"
            "  - name: nightly\n"
            "    flow: scrape\n"
            "    trigger: cron\n"
            "    hour: 2\n",
            encoding="utf-8",
        )
        return path

    def test_once_runs_every_job(
        self, config_file: Path, mocker: Any, capsys: pytest.CaptureFixture[str]
    ) -> None:
        mocker.patch("autopilot.core.scheduler.run_once", return_value=[make_result()])

        assert main(["schedule", "--config", str(config_file), "--once"]) == EXIT_OK
        assert "scrape success" in capsys.readouterr().out

    def test_once_returns_one_when_a_job_failed(self, config_file: Path, mocker: Any) -> None:
        mocker.patch(
            "autopilot.core.scheduler.run_once",
            return_value=[make_result(status=STATUS_FAILED)],
        )

        assert main(["schedule", "--config", str(config_file), "--once"]) == EXIT_FLOW_FAILED

    def test_once_returns_one_when_a_job_could_not_run(
        self, config_file: Path, mocker: Any
    ) -> None:
        mocker.patch("autopilot.core.scheduler.run_once", return_value=[None])

        assert main(["schedule", "--config", str(config_file), "--once"]) == EXIT_FLOW_FAILED

    def test_no_jobs_configured_returns_two(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        empty = tmp_path / "empty.yaml"
        empty.write_text("browser:\n  headless: true\n", encoding="utf-8")

        assert main(["schedule", "--config", str(empty)]) == EXIT_USAGE
        assert "No jobs configured" in capsys.readouterr().err

    def test_the_blocking_scheduler_is_started(self, config_file: Path, mocker: Any) -> None:
        scheduler = MagicMock()
        mocker.patch("autopilot.core.scheduler.build_scheduler", return_value=scheduler)

        assert main(["schedule", "--config", str(config_file)]) == EXIT_OK

        scheduler.start.assert_called_once()

    def test_ctrl_c_shuts_the_scheduler_down(self, config_file: Path, mocker: Any) -> None:
        scheduler = MagicMock()
        scheduler.start.side_effect = KeyboardInterrupt
        mocker.patch("autopilot.core.scheduler.build_scheduler", return_value=scheduler)

        assert main(["schedule", "--config", str(config_file)]) == EXIT_OK

        scheduler.shutdown.assert_called_once_with(wait=False)


class TestReportCommand:
    """Re-exporting a stored run."""

    @pytest.fixture()
    def stored(self, tmp_path: Path) -> Path:
        """A config whose database already holds one run."""
        from autopilot.storage.repository import Repository

        database = tmp_path / "runs.db"
        repository = Repository(f"sqlite:///{database}")
        repository.init_db()
        repository.save_run(make_result())

        config = tmp_path / "cfg.yaml"
        config.write_text(
            f"paths:\n"
            f"  database_url: 'sqlite:///{database.as_posix()}'\n"
            f"  reports: '{(tmp_path / 'reports').as_posix()}'\n",
            encoding="utf-8",
        )
        return config

    def test_lists_recent_runs(self, stored: Path, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["report", "--config", str(stored), "--list"]) == EXIT_OK

        out = capsys.readouterr().out
        assert "cli00000001" in out
        assert "scrape" in out

    def test_listing_with_no_runs_is_not_an_error(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        config = tmp_path / "empty.yaml"
        config.write_text(
            f"paths:\n  database_url: 'sqlite:///{(tmp_path / 'e.db').as_posix()}'\n",
            encoding="utf-8",
        )

        assert main(["report", "--config", str(config), "--list"]) == EXIT_OK
        assert "No runs stored yet" in capsys.readouterr().out

    def test_exports_the_latest_run_of_a_flow(
        self, stored: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        out_dir = tmp_path / "out"

        assert (
            main(["report", "--config", str(stored), "--flow", "scrape", "--output", str(out_dir)])
            == EXIT_OK
        )

        assert (out_dir / "report-cli00000001.csv").is_file()
        assert "csv:" in capsys.readouterr().out

    def test_exports_both_formats(self, stored: Path, tmp_path: Path) -> None:
        out_dir = tmp_path / "both"

        main(
            [
                "report",
                "--config",
                str(stored),
                "--run-id",
                "cli00000001",
                "--format",
                "both",
                "--output",
                str(out_dir),
            ]
        )

        assert (out_dir / "report-cli00000001.csv").is_file()
        assert (out_dir / "report-cli00000001.xlsx").is_file()

    def test_an_unknown_flow_returns_two(
        self, stored: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["report", "--config", str(stored), "--flow", "nope"]) == EXIT_USAGE
        assert "No runs stored" in capsys.readouterr().err

    def test_an_unknown_run_id_returns_two(
        self, stored: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["report", "--config", str(stored), "--run-id", "nope"]) == EXIT_USAGE
        assert "no records" in capsys.readouterr().err


class TestSchedulerJobs:
    """A failing job must never kill the scheduler thread."""

    def test_a_job_runs_the_flow(self) -> None:
        runner = MagicMock(return_value=make_result())

        result = build_job("scrape", Config(), {"max_pages": 2}, runner)()

        assert result.flow == "scrape"
        runner.assert_called_once_with("scrape", Config(), max_pages=2)

    def test_a_raising_job_is_swallowed(self, capsys: pytest.CaptureFixture[str]) -> None:
        runner = MagicMock(side_effect=RuntimeError("the browser died"))

        assert build_job("scrape", Config(), None, runner)() is None

    def test_a_failed_result_is_still_returned(self) -> None:
        runner = MagicMock(return_value=make_result(status=STATUS_FAILED))

        assert build_job("scrape", Config(), None, runner)().status == STATUS_FAILED

    def test_the_job_is_named_after_its_flow(self) -> None:
        assert build_job("scrape", Config(), None, MagicMock()).__name__ == "run_scrape"


class TestBuildScheduler:
    """Triggers are registered exactly as the YAML describes them."""

    def test_registers_a_cron_job(self) -> None:
        config = Config(
            schedules=[
                {"name": "nightly", "flow": "scrape", "trigger": "cron", "hour": 2, "minute": 30}
            ]
        )

        scheduler = build_scheduler(config, blocking=False, runner=MagicMock())

        job = scheduler.get_job("nightly")
        assert job is not None
        assert "cron" in str(type(job.trigger)).lower()
        assert "hour='2'" in str(job.trigger)

    def test_registers_an_interval_job(self) -> None:
        config = Config(
            schedules=[{"name": "monitor", "flow": "monitor", "trigger": "interval", "hours": 6}]
        )

        scheduler = build_scheduler(config, blocking=False, runner=MagicMock())

        job = scheduler.get_job("monitor")
        assert "interval" in str(type(job.trigger)).lower()
        assert "6:00:00" in str(job.trigger)

    def test_registers_every_job(self) -> None:
        config = Config(
            schedules=[
                {"name": "a", "flow": "scrape", "trigger": "interval", "minutes": 5},
                {"name": "b", "flow": "monitor", "trigger": "interval", "hours": 1},
            ]
        )

        scheduler = build_scheduler(config, blocking=False, runner=MagicMock())

        assert len(scheduler.get_jobs()) == 2

    def test_a_job_without_a_flow_raises(self) -> None:
        config = Config(schedules=[{"name": "broken", "trigger": "interval", "hours": 1}])

        with pytest.raises(ConfigError, match="missing a 'flow'"):
            build_scheduler(config, blocking=False, runner=MagicMock())

    def test_an_unsupported_trigger_raises(self) -> None:
        config = Config(schedules=[{"flow": "scrape", "trigger": "whenever"}])

        with pytest.raises(ConfigError, match="unsupported trigger"):
            build_scheduler(config, blocking=False, runner=MagicMock())

    def test_a_non_mapping_job_raises(self) -> None:
        config = Config(schedules=["just a string"])  # type: ignore[list-item]

        with pytest.raises(ConfigError, match="must be a mapping"):
            build_scheduler(config, blocking=False, runner=MagicMock())

    def test_supported_triggers_are_documented(self) -> None:
        assert SUPPORTED_TRIGGERS == frozenset({"cron", "interval", "date"})

    def test_a_job_gets_a_default_name(self) -> None:
        config = Config(schedules=[{"flow": "scrape", "trigger": "interval", "minutes": 1}])

        scheduler = build_scheduler(config, blocking=False, runner=MagicMock())

        assert scheduler.get_job("scrape-0") is not None


class TestRunOnce:
    """Running every job immediately is how a schedules block gets smoke-tested."""

    def test_runs_each_job(self) -> None:
        runner = MagicMock(return_value=make_result())
        config = Config(
            schedules=[
                {"flow": "scrape", "trigger": "interval", "hours": 1},
                {"flow": "monitor", "trigger": "interval", "hours": 6},
            ]
        )

        results = run_once(config, runner=runner)

        assert len(results) == 2
        assert [call.args[0] for call in runner.call_args_list] == ["scrape", "monitor"]

    def test_a_failing_job_contributes_none(self) -> None:
        runner = MagicMock(side_effect=RuntimeError("boom"))
        config = Config(schedules=[{"flow": "scrape", "trigger": "interval", "hours": 1}])

        assert run_once(config, runner=runner) == [None]

    def test_a_job_without_a_flow_raises(self) -> None:
        config = Config(schedules=[{"trigger": "interval", "hours": 1}])

        with pytest.raises(ConfigError, match="missing a 'flow'"):
            run_once(config, runner=MagicMock())


class TestRunner:
    """One code path for both the CLI and the scheduler."""

    @pytest.fixture()
    def context(self, mocker: Any) -> MagicMock:
        """Patch RunContext so no browser is started."""
        ctx = MagicMock()
        ctx.run_id = "runner001"
        cls = mocker.patch("autopilot.runner.RunContext")
        cls.return_value.__enter__.return_value = ctx
        return ctx

    def test_runs_the_flow_and_persists_it(self, context: MagicMock, mocker: Any) -> None:
        from autopilot.runner import run_flow as real_run_flow

        flow_cls = MagicMock()
        flow_cls.return_value.run.return_value = make_result()
        mocker.patch("autopilot.runner.get_flow", return_value=flow_cls)
        repository = MagicMock()

        result = real_run_flow("scrape", Config(), repository=repository)

        assert result.flow == "scrape"
        repository.save_run.assert_called_once_with(result)

    def test_exports_when_asked(self, context: MagicMock, mocker: Any, tmp_path: Path) -> None:
        from autopilot.runner import run_flow as real_run_flow

        flow_cls = MagicMock()
        flow_cls.return_value.run.return_value = make_result()
        mocker.patch("autopilot.runner.get_flow", return_value=flow_cls)

        real_run_flow(
            "scrape",
            Config(paths=PathsConfig(reports=tmp_path)),
            repository=MagicMock(),
            export=True,
        )

        assert (tmp_path / "scrape-cli00000001.csv").is_file()
        assert (tmp_path / "scrape-cli00000001.xlsx").is_file()

    def test_a_failed_run_with_no_records_exports_nothing(
        self, context: MagicMock, mocker: Any, tmp_path: Path
    ) -> None:
        from autopilot.runner import run_flow as real_run_flow

        flow_cls = MagicMock()
        flow_cls.return_value.run.return_value = make_result(status=STATUS_FAILED, records=0)
        mocker.patch("autopilot.runner.get_flow", return_value=flow_cls)

        real_run_flow(
            "scrape",
            Config(paths=PathsConfig(reports=tmp_path)),
            repository=MagicMock(),
            export=True,
        )

        assert list(tmp_path.glob("*.csv")) == []
