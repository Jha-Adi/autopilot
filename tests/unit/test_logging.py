"""Unit tests for structured JSON logging and the exception hierarchy."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from autopilot.core.exceptions import (
    AutoPilotError,
    ConfigError,
    ElementNotFoundError,
    FlowError,
    NotificationError,
    StorageError,
)
from autopilot.core.logging import (
    JsonFormatter,
    bind_run_id,
    configure_logging,
    current_run_id,
    get_logger,
    log_step,
)


@pytest.fixture()
def captured(capsys: pytest.CaptureFixture[str]) -> pytest.CaptureFixture[str]:
    """Configure logging to stdout with a known run id."""
    configure_logging(level="DEBUG", run_id="testrun0001")
    return capsys


def _lines(capsys: pytest.CaptureFixture[str]) -> list[dict[str, object]]:
    """Return every stdout line parsed as JSON."""
    out = capsys.readouterr().out.strip()
    assert out, "expected at least one log line"
    return [json.loads(line) for line in out.splitlines()]


class TestJsonFormatter:
    """The formatter is the contract every downstream log consumer relies on."""

    def test_every_line_is_valid_json(self, captured: pytest.CaptureFixture[str]) -> None:
        log = get_logger("autopilot.test")
        log_step(log, "flow.start")
        log_step(log, "flow.finish")

        payloads = _lines(captured)

        assert len(payloads) == 2
        assert [p["event"] for p in payloads] == ["flow.start", "flow.finish"]

    def test_line_carries_run_id_event_and_level(
        self, captured: pytest.CaptureFixture[str]
    ) -> None:
        log_step(get_logger("autopilot.test"), "login.submit")

        payload = _lines(captured)[0]

        assert payload["run_id"] == "testrun0001"
        assert payload["event"] == "login.submit"
        assert payload["level"] == "INFO"
        assert payload["logger"] == "autopilot.test"
        assert str(payload["timestamp"]).endswith("Z")

    def test_extra_fields_survive_into_the_payload(
        self, captured: pytest.CaptureFixture[str]
    ) -> None:
        log_step(
            get_logger("autopilot.test"),
            "scrape.page",
            page=3,
            url="https://books.toscrape.com/catalogue/page-3.html",
            records=20,
            tags=["books", "catalogue"],
        )

        payload = _lines(captured)[0]

        assert payload["page"] == 3
        assert payload["records"] == 20
        assert payload["tags"] == ["books", "catalogue"]
        assert payload["url"].endswith("page-3.html")  # type: ignore[union-attr]

    def test_level_is_honoured(self, captured: pytest.CaptureFixture[str]) -> None:
        log_step(get_logger("autopilot.test"), "retry.attempt", level=logging.WARNING, attempt=2)

        payload = _lines(captured)[0]

        assert payload["level"] == "WARNING"
        assert payload["attempt"] == 2

    def test_non_serialisable_extra_falls_back_to_str(
        self, captured: pytest.CaptureFixture[str]
    ) -> None:
        log_step(get_logger("autopilot.test"), "config.loaded", where=Path("configs/x.yaml"))

        payload = _lines(captured)[0]

        assert "x.yaml" in str(payload["where"])

    def test_exception_info_is_embedded(self, captured: pytest.CaptureFixture[str]) -> None:
        log = get_logger("autopilot.test")
        try:
            raise ValueError("boom")
        except ValueError:
            log.exception("flow.failed", extra={"event": "flow.failed"})

        payload = _lines(captured)[0]

        assert "ValueError: boom" in str(payload["exception"])
        assert payload["level"] == "ERROR"

    def test_plain_message_becomes_the_event(self) -> None:
        record = logging.LogRecord(
            name="autopilot.x",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="hello %s",
            args=("world",),
            exc_info=None,
        )
        payload = json.loads(JsonFormatter().format(record))

        assert payload["event"] == "hello world"
        assert "message" not in payload


class TestRunIdBinding:
    """The run id is what makes concurrent scheduled runs readable."""

    def test_configure_logging_binds_the_run_id(self) -> None:
        assert configure_logging(run_id="abc123") == "abc123"
        assert current_run_id() == "abc123"

    def test_bind_run_id_updates_subsequent_lines(
        self, captured: pytest.CaptureFixture[str]
    ) -> None:
        bind_run_id("second-run")
        log_step(get_logger("autopilot.test"), "flow.start")

        assert _lines(captured)[0]["run_id"] == "second-run"

    def test_configure_logging_is_idempotent(self) -> None:
        configure_logging(run_id="one")
        configure_logging(run_id="two")

        assert len(logging.getLogger("autopilot").handlers) == 1

    def test_get_logger_namespaces_under_autopilot(self) -> None:
        assert get_logger("autopilot.flows.login").logger.name == "autopilot.flows.login"
        assert get_logger("flows.login").logger.name == "autopilot.flows.login"
        assert get_logger("autopilot").logger.name == "autopilot"


class TestFileHandler:
    """A run should be able to leave a durable JSON log behind."""

    def test_log_file_receives_the_same_json(self, tmp_path: Path) -> None:
        log_path = tmp_path / "nested" / "run.log"
        configure_logging(level="INFO", run_id="filerun", log_file=log_path)

        log_step(get_logger("autopilot.test"), "flow.start", step=1)

        for handler in logging.getLogger("autopilot").handlers:
            handler.flush()

        payload = json.loads(log_path.read_text(encoding="utf-8").strip())
        assert payload["run_id"] == "filerun"
        assert payload["step"] == 1


class TestExceptions:
    """The hierarchy has to be catchable as one family."""

    @pytest.mark.parametrize(
        "exc",
        [ConfigError, FlowError, StorageError, NotificationError],
    )
    def test_all_errors_derive_from_the_base(self, exc: type[Exception]) -> None:
        assert issubclass(exc, AutoPilotError)

    def test_element_not_found_names_the_locator(self) -> None:
        err = ElementNotFoundError(("id", "login-button"), timeout=10, condition="clickable")

        assert err.locator == ("id", "login-button")
        assert err.timeout == 10
        assert "login-button" in str(err)
        assert "clickable" in str(err)
        assert isinstance(err, AutoPilotError)

    def test_flow_error_prefixes_flow_and_step(self) -> None:
        err = FlowError("no confirmation", flow="purchase", step="finish")

        assert err.flow == "purchase"
        assert err.step == "finish"
        assert str(err) == "[purchase/finish] no confirmation"

    def test_flow_error_without_context_is_plain(self) -> None:
        assert str(FlowError("something broke")) == "something broke"
