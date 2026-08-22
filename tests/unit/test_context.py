"""Unit tests for the run context.

The two properties that matter: the driver is *always* quit, and a failure *always* leaves
evidence behind.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from autopilot.core.config import Config, PathsConfig
from autopilot.core.context import (
    PAGE_SOURCE_NAME,
    SCREENSHOT_NAME,
    RunContext,
    new_run_id,
)


@pytest.fixture()
def config(tmp_path: Path) -> Config:
    """A config whose artifacts land in a temporary directory."""
    return Config(paths=PathsConfig(artifacts=tmp_path / "artifacts"))


@pytest.fixture()
def driver() -> MagicMock:
    """A mocked WebDriver with a usable page source."""
    mock = MagicMock(name="driver")
    mock.page_source = "<html><body>the page at the moment it failed</body></html>"
    return mock


@pytest.fixture()
def factory(driver: MagicMock) -> MagicMock:
    """A driver factory that hands back the mocked driver."""
    return MagicMock(create=MagicMock(return_value=driver))


class TestRunId:
    """The run id ties logs, artifacts and database rows together."""

    def test_is_twelve_hex_characters(self) -> None:
        run_id = new_run_id()

        assert len(run_id) == 12
        int(run_id, 16)

    def test_is_unique(self) -> None:
        assert len({new_run_id() for _ in range(500)}) == 500

    def test_explicit_run_id_is_kept(self, config: Config, factory: MagicMock) -> None:
        assert RunContext(config, run_id="fixed-id", factory=factory).run_id == "fixed-id"


class TestDriverLifetime:
    """CLAUDE.md section 6: a code path that can leak a driver is a bug."""

    def test_driver_is_created_on_entry(
        self, config: Config, factory: MagicMock, driver: MagicMock
    ) -> None:
        with RunContext(config, factory=factory) as ctx:
            assert ctx.driver is driver

        factory.create.assert_called_once()

    def test_driver_is_quit_on_success(
        self, config: Config, factory: MagicMock, driver: MagicMock
    ) -> None:
        with RunContext(config, factory=factory):
            pass

        driver.quit.assert_called_once()

    def test_driver_is_quit_on_exception(
        self, config: Config, factory: MagicMock, driver: MagicMock
    ) -> None:
        with pytest.raises(RuntimeError, match="flow blew up"):
            with RunContext(config, factory=factory):
                raise RuntimeError("flow blew up")

        driver.quit.assert_called_once()

    def test_original_exception_propagates(self, config: Config, factory: MagicMock) -> None:
        class MyError(Exception):
            pass

        with pytest.raises(MyError):
            with RunContext(config, factory=factory):
                raise MyError("keep me")

    def test_driver_is_quit_even_if_artifact_capture_explodes(
        self, config: Config, factory: MagicMock, driver: MagicMock, mocker: Any
    ) -> None:
        mocker.patch.object(RunContext, "capture_artifacts", side_effect=OSError("disk full"))

        with pytest.raises(OSError, match="disk full"):
            with RunContext(config, factory=factory):
                raise RuntimeError("flow blew up")

        driver.quit.assert_called_once()

    def test_driver_is_unavailable_outside_the_block(
        self, config: Config, factory: MagicMock
    ) -> None:
        ctx = RunContext(config, factory=factory)

        with pytest.raises(RuntimeError, match="only available inside"):
            _ = ctx.driver

        with ctx:
            pass

        with pytest.raises(RuntimeError, match="only available inside"):
            _ = ctx.driver

    def test_a_failure_to_quit_does_not_mask_the_flow_error(
        self, config: Config, factory: MagicMock, driver: MagicMock
    ) -> None:
        driver.quit.side_effect = RuntimeError("session already gone")

        with pytest.raises(ValueError, match="the real problem"):
            with RunContext(config, factory=factory):
                raise ValueError("the real problem")


class TestArtifacts:
    """A headless failure with no evidence is a failure you cannot diagnose."""

    def test_failure_writes_a_screenshot_and_page_source(
        self, config: Config, factory: MagicMock, driver: MagicMock
    ) -> None:
        ctx = RunContext(config, run_id="run123", factory=factory)

        with pytest.raises(RuntimeError):
            with ctx:
                raise RuntimeError("boom")

        target = Path(config.paths.artifacts) / "run123" / "failure"
        driver.save_screenshot.assert_called_once_with(str(target / SCREENSHOT_NAME))
        assert (target / PAGE_SOURCE_NAME).read_text(encoding="utf-8") == driver.page_source

    def test_artifacts_are_namespaced_by_run_id(self, config: Config, factory: MagicMock) -> None:
        ctx = RunContext(config, run_id="abc123", factory=factory)

        assert ctx.artifact_dir == Path(config.paths.artifacts) / "abc123"

    def test_success_writes_no_artifacts(
        self, config: Config, factory: MagicMock, driver: MagicMock
    ) -> None:
        with RunContext(config, run_id="clean", factory=factory):
            pass

        driver.save_screenshot.assert_not_called()
        assert not (Path(config.paths.artifacts) / "clean").exists()

    def test_capture_can_be_called_explicitly(
        self, config: Config, factory: MagicMock, driver: MagicMock
    ) -> None:
        with RunContext(config, run_id="mid", factory=factory) as ctx:
            written = ctx.capture_artifacts("before-checkout")

        assert set(written) == {"screenshot", "page_source"}
        assert "before-checkout" in written["screenshot"]

    def test_capture_outside_the_block_is_a_no_op(self, config: Config, factory: MagicMock) -> None:
        assert RunContext(config, factory=factory).capture_artifacts() == {}

    def test_screenshot_failure_still_saves_the_page_source(
        self, config: Config, factory: MagicMock, driver: MagicMock
    ) -> None:
        driver.save_screenshot.side_effect = RuntimeError("no display")

        with RunContext(config, run_id="partial", factory=factory) as ctx:
            written = ctx.capture_artifacts("failure")

        assert "screenshot" not in written
        assert "page_source" in written

    def test_page_source_failure_still_saves_the_screenshot(
        self, config: Config, factory: MagicMock, driver: MagicMock
    ) -> None:
        type(driver).page_source = property(
            lambda self: (_ for _ in ()).throw(RuntimeError("session gone"))
        )
        try:
            with RunContext(config, run_id="partial2", factory=factory) as ctx:
                written = ctx.capture_artifacts("failure")

            assert "screenshot" in written
            assert "page_source" not in written
        finally:
            del type(driver).page_source


class TestTiming:
    """Duration is what turns a run row into a trend."""

    def test_timestamps_are_recorded(self, config: Config, factory: MagicMock) -> None:
        ctx = RunContext(config, factory=factory)
        assert ctx.started_at is None

        with ctx:
            assert ctx.started_at is not None
            assert ctx.finished_at is None

        assert ctx.finished_at is not None
        assert ctx.duration_seconds is not None
        assert ctx.duration_seconds >= 0

    def test_duration_is_none_before_the_run_finishes(
        self, config: Config, factory: MagicMock
    ) -> None:
        assert RunContext(config, factory=factory).duration_seconds is None


class TestLogging:
    """Every run must be reconstructable from its log alone."""

    def test_start_and_finish_are_logged_with_the_run_id(
        self, config: Config, factory: MagicMock, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with RunContext(config, run_id="logged01", factory=factory) as ctx:
            ctx.step("purchase.add_to_cart", item="Sauce Labs Backpack")

        events = [json.loads(line) for line in capsys.readouterr().out.strip().splitlines()]
        by_event = {event["event"]: event for event in events}

        assert "run.start" in by_event
        assert "run.finished" in by_event
        assert by_event["purchase.add_to_cart"]["item"] == "Sauce Labs Backpack"
        assert all(event["run_id"] == "logged01" for event in events)

    def test_failure_is_logged_at_error_level(
        self, config: Config, factory: MagicMock, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with pytest.raises(RuntimeError):
            with RunContext(config, run_id="failed01", factory=factory):
                raise RuntimeError("checkout never confirmed")

        events = [json.loads(line) for line in capsys.readouterr().out.strip().splitlines()]
        failure = next(event for event in events if event["event"] == "run.failed")

        assert failure["level"] == "ERROR"
        assert "checkout never confirmed" in failure["error"]
