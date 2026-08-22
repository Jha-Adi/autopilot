"""Unit tests for FlowResult, BaseFlow and the flow registry."""

from __future__ import annotations

import datetime as dt
import json
from typing import Any
from unittest.mock import MagicMock

import pytest
from selenium.common.exceptions import TimeoutException

from autopilot.core.config import Config, RetryConfig
from autopilot.core.exceptions import FlowError
from autopilot.flows.base import (
    FLOWS,
    STATUS_FAILED,
    STATUS_SUCCESS,
    BaseFlow,
    FlowResult,
    available_flows,
    get_flow,
    register_flow,
)


@pytest.fixture()
def ctx() -> MagicMock:
    """A stand-in run context."""
    context = MagicMock()
    context.run_id = "run0001"
    return context


@pytest.fixture()
def no_sleep(mocker: Any) -> MagicMock:
    """Stop the retry decorator from actually sleeping."""
    return mocker.patch("autopilot.core.retry.time.sleep")


class RecordingFlow(BaseFlow):
    """A flow that returns fixed records."""

    name = "recording"
    description = "returns two records"

    def execute(self, ctx: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        return [{"a": 1}, {"a": 2}], {"count": 2}


class ExplodingFlow(BaseFlow):
    """A flow that always raises a non-retryable error."""

    name = "exploding"
    description = "always fails"

    def execute(self, ctx: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        raise ValueError("the site changed shape")


class FlakyFlow(BaseFlow):
    """A flow that fails with a retryable error until its third attempt."""

    name = "flaky"
    description = "fails twice then succeeds"

    def __init__(self, config: Config, **settings: Any) -> None:
        super().__init__(config, **settings)
        self.attempts = 0

    def execute(self, ctx: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        self.attempts += 1
        if self.attempts < 3:
            raise TimeoutException("not yet")
        return [{"ok": True}], {"attempts": self.attempts}


class TestFlowResult:
    """The result object is what reaches the database, the CSV and the CLI."""

    def test_defaults_are_a_successful_empty_run(self) -> None:
        result = FlowResult("scrape", "run1")

        assert result.succeeded is True
        assert result.record_count == 0
        assert result.duration_seconds is None

    def test_as_dict_is_json_serialisable(self) -> None:
        started = dt.datetime(2026, 8, 22, 10, 0, tzinfo=dt.timezone.utc)
        finished = started + dt.timedelta(seconds=42.5)
        result = FlowResult(
            "scrape",
            "run1",
            records=[{"title": "A Light in the Attic"}],
            metrics={"pages": 50},
            started_at=started,
            finished_at=finished,
        )

        data = result.as_dict()
        json.dumps(data)

        assert data["flow"] == "scrape"
        assert data["run_id"] == "run1"
        assert data["status"] == STATUS_SUCCESS
        assert data["record_count"] == 1
        assert data["metrics"] == {"pages": 50}
        assert data["duration_seconds"] == pytest.approx(42.5)
        assert data["started_at"].startswith("2026-08-22T10:00")
        assert data["error"] is None

    def test_failed_result_carries_the_error(self) -> None:
        result = FlowResult("purchase", "run1", status=STATUS_FAILED, error="no confirmation")

        assert result.succeeded is False
        assert result.as_dict()["error"] == "no confirmation"

    def test_raise_for_status_raises_only_on_failure(self) -> None:
        FlowResult("scrape", "run1").raise_for_status()

        with pytest.raises(FlowError, match="no confirmation"):
            FlowResult(
                "purchase", "run1", status=STATUS_FAILED, error="no confirmation"
            ).raise_for_status()

    def test_summary_is_one_line(self) -> None:
        started = dt.datetime(2026, 8, 22, 10, 0, tzinfo=dt.timezone.utc)
        result = FlowResult(
            "scrape",
            "run1",
            records=[{}] * 1000,
            started_at=started,
            finished_at=started + dt.timedelta(seconds=42.1),
        )

        assert result.summary() == "scrape success 1000 records in 42.10s"
        assert "\n" not in result.summary()

    def test_failed_summary_includes_the_error(self) -> None:
        summary = FlowResult(
            "purchase", "run1", status=STATUS_FAILED, error="no confirmation"
        ).summary()

        assert "no confirmation" in summary

    def test_repr_is_informative(self) -> None:
        assert "scrape" in repr(FlowResult("scrape", "run1"))


class TestBaseFlowRun:
    """Timing, retrying and error wrapping happen once, here."""

    def test_successful_run_returns_records_and_metrics(
        self, ctx: MagicMock, no_sleep: MagicMock
    ) -> None:
        result = RecordingFlow(Config()).run(ctx)

        assert result.succeeded is True
        assert result.records == [{"a": 1}, {"a": 2}]
        assert result.metrics == {"count": 2}
        assert result.run_id == "run0001"
        assert result.duration_seconds is not None

    def test_a_raising_flow_becomes_a_failed_result(
        self, ctx: MagicMock, no_sleep: MagicMock
    ) -> None:
        result = ExplodingFlow(Config()).run(ctx)

        assert result.status == STATUS_FAILED
        assert result.succeeded is False
        assert "the site changed shape" in (result.error or "")
        assert "[exploding]" in (result.error or "")

    def test_a_failure_captures_artifacts(self, ctx: MagicMock, no_sleep: MagicMock) -> None:
        ExplodingFlow(Config()).run(ctx)

        ctx.capture_artifacts.assert_called_once_with("failure")

    def test_a_success_captures_no_artifacts(self, ctx: MagicMock, no_sleep: MagicMock) -> None:
        RecordingFlow(Config()).run(ctx)

        ctx.capture_artifacts.assert_not_called()

    def test_run_never_raises_for_a_flow_failure(self, ctx: MagicMock, no_sleep: MagicMock) -> None:
        result = ExplodingFlow(Config()).run(ctx)

        with pytest.raises(FlowError):
            result.raise_for_status()

    def test_retryable_failures_are_retried(self, ctx: MagicMock, no_sleep: MagicMock) -> None:
        config = Config(retry=RetryConfig(attempts=3, base_delay=0.01, jitter=0))
        flow = FlakyFlow(config)

        result = flow.run(ctx)

        assert result.succeeded is True
        assert flow.attempts == 3
        assert result.metrics["attempts"] == 3

    def test_retries_are_exhausted_into_a_failed_result(
        self, ctx: MagicMock, no_sleep: MagicMock
    ) -> None:
        config = Config(retry=RetryConfig(attempts=2, base_delay=0.01, jitter=0))
        flow = FlakyFlow(config)

        result = flow.run(ctx)

        assert result.status == STATUS_FAILED
        assert flow.attempts == 2


class TestSettings:
    """Config supplies the defaults; the caller overrides them."""

    def test_settings_come_from_the_config_block(self) -> None:
        config = Config(flows={"recording": {"item_count": 5, "base_url": "https://demoqa.com"}})

        flow = RecordingFlow(config)

        assert flow.setting("item_count") == 5
        assert flow.setting("base_url") == "https://demoqa.com"

    def test_explicit_overrides_win(self) -> None:
        config = Config(flows={"recording": {"item_count": 5}})

        flow = RecordingFlow(config, item_count=2)

        assert flow.setting("item_count") == 2

    def test_none_overrides_are_ignored(self) -> None:
        config = Config(flows={"recording": {"item_count": 5}})

        flow = RecordingFlow(config, item_count=None)

        assert flow.setting("item_count") == 5

    def test_missing_setting_falls_back_to_the_default(self) -> None:
        assert RecordingFlow(Config()).setting("item_count", 3) == 3

    def test_explicit_null_in_yaml_falls_back_to_the_default(self) -> None:
        config = Config(flows={"recording": {"max_pages": None}})

        assert RecordingFlow(config).setting("max_pages", 50) == 50


class TestRegistry:
    """Adding a flow must touch exactly one file: the new flow's own."""

    def test_registry_resolves_every_shipped_flow(self) -> None:
        import autopilot.flows  # noqa: F401 - importing the package registers the flows

        for name in ("login", "purchase"):
            assert name in FLOWS
            assert get_flow(name).name == name

    def test_unknown_flow_raises_a_helpful_error(self) -> None:
        with pytest.raises(FlowError, match="Unknown flow 'nope'"):
            get_flow("nope")

    def test_available_flows_lists_names_and_descriptions(self) -> None:
        import autopilot.flows  # noqa: F401

        catalogue = available_flows()

        assert catalogue["login"]
        assert list(catalogue) == sorted(catalogue)

    def test_registering_without_a_name_is_rejected(self) -> None:
        class Nameless(BaseFlow):
            """A flow that forgot its name."""

            def execute(self, ctx: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
                return [], {}

        with pytest.raises(ValueError, match="must set a class-level 'name'"):
            register_flow(Nameless)

    def test_registering_a_duplicate_name_is_rejected(self) -> None:
        class First(BaseFlow):
            """First claimant of the name."""

            name = "duplicate-name-test"
            description = "first"

            def execute(self, ctx: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
                return [], {}

        class Second(BaseFlow):
            """Second claimant of the same name."""

            name = "duplicate-name-test"
            description = "second"

            def execute(self, ctx: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
                return [], {}

        register_flow(First)
        try:
            with pytest.raises(ValueError, match="already registered"):
                register_flow(Second)
        finally:
            FLOWS.pop("duplicate-name-test", None)

    def test_re_registering_the_same_class_is_idempotent(self) -> None:
        class Once(BaseFlow):
            """Registered twice on purpose."""

            name = "idempotent-name-test"
            description = "once"

            def execute(self, ctx: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
                return [], {}

        try:
            register_flow(Once)
            register_flow(Once)
        finally:
            FLOWS.pop("idempotent-name-test", None)
