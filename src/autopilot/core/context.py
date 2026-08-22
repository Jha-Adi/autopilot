"""Run lifecycle.

A :class:`RunContext` owns one run from end to end: it stamps a run id, configures
structured logging, builds the driver, and - whatever happens next - quits that driver and
captures evidence if something went wrong.

The evidence part matters more than it looks. A headless failure with no screenshot and no
page source is a failure you cannot diagnose without reproducing it, and the failures worth
diagnosing are exactly the ones that do not reproduce.
"""

from __future__ import annotations

import datetime as dt
import types
import uuid
from pathlib import Path
from typing import Any, Literal

from selenium.webdriver.remote.webdriver import WebDriver

from autopilot.core.config import Config
from autopilot.core.driver import DriverFactory, quit_driver
from autopilot.core.logging import bind_run_id, configure_logging, get_logger, log_step

#: Files written when a run fails.
SCREENSHOT_NAME = "screenshot.png"
PAGE_SOURCE_NAME = "page_source.html"


def new_run_id() -> str:
    """Return a short, unique identifier for one run.

    Returns:
        Twelve hex characters - long enough to be unique in a log, short enough to paste.
    """
    return uuid.uuid4().hex[:12]


class RunContext:
    """Own the driver, the run id and the failure artifacts for a single run.

    Args:
        config: Resolved run configuration.
        run_id: Explicit run id. Defaults to a freshly generated one.
        log_level: Logging level for this run.
        factory: Driver factory to use. Injectable for tests.

    Attributes:
        config: The configuration this run was started with.
        run_id: This run's identifier, stamped on every log line and artifact path.
    """

    def __init__(
        self,
        config: Config,
        run_id: str | None = None,
        log_level: str | int = "INFO",
        factory: DriverFactory | None = None,
    ) -> None:
        """Prepare a run without starting a browser yet."""
        self.config = config
        self.run_id = run_id or new_run_id()
        self._log_level = log_level
        self._factory = factory or DriverFactory(config)
        self._driver: WebDriver | None = None
        self._started_at: dt.datetime | None = None
        self._finished_at: dt.datetime | None = None
        self.log = get_logger(__name__)

    @property
    def driver(self) -> WebDriver:
        """The live WebDriver for this run.

        Returns:
            The driver created on entry.

        Raises:
            RuntimeError: If accessed outside the ``with`` block, which would mean a page
                object had captured a driver that is already closed.
        """
        if self._driver is None:
            raise RuntimeError(
                "RunContext.driver is only available inside the context manager; "
                "the driver is created on entry and quit on exit"
            )
        return self._driver

    @property
    def started_at(self) -> dt.datetime | None:
        """When the run started, or ``None`` before entry."""
        return self._started_at

    @property
    def finished_at(self) -> dt.datetime | None:
        """When the run finished, or ``None`` before exit."""
        return self._finished_at

    @property
    def duration_seconds(self) -> float | None:
        """How long the run took, or ``None`` if it has not finished."""
        if self._started_at is None or self._finished_at is None:
            return None
        return (self._finished_at - self._started_at).total_seconds()

    @property
    def artifact_dir(self) -> Path:
        """Directory this run's artifacts are written to."""
        return Path(self.config.paths.artifacts) / self.run_id

    def __enter__(self) -> RunContext:
        """Configure logging, start the driver and stamp the start time.

        Returns:
            This context.
        """
        configure_logging(level=self._log_level, run_id=self.run_id)
        bind_run_id(self.run_id)
        self.log = get_logger(__name__)
        self._started_at = dt.datetime.now(dt.timezone.utc)

        log_step(
            self.log,
            "run.start",
            browser=self.config.browser.name,
            headless=self.config.browser.headless,
            config_source=str(self.config.source) if self.config.source else None,
        )
        self._driver = self._factory.create()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: types.TracebackType | None,
    ) -> Literal[False]:
        """Capture artifacts on failure, then always quit the driver.

        The driver is quit in a ``finally``, so an exception raised while capturing
        artifacts cannot leak a browser process.

        Args:
            exc_type: Type of the escaping exception, if any.
            exc: The escaping exception, if any.
            traceback: The exception's traceback, if any.

        Returns:
            ``False`` always. The type is ``Literal[False]`` rather than ``bool`` so the
            type checker can prove this context manager never swallows an exception -
            doing so would turn a failed run into a silently successful one.
        """
        self._finished_at = dt.datetime.now(dt.timezone.utc)
        try:
            if exc is not None:
                log_step(
                    self.log,
                    "run.failed",
                    level=40,
                    error=f"{type(exc).__name__}: {exc}",
                    duration_seconds=self.duration_seconds,
                )
                self.capture_artifacts("failure")
            else:
                log_step(
                    self.log,
                    "run.finished",
                    duration_seconds=self.duration_seconds,
                )
        finally:
            quit_driver(self._driver)
            self._driver = None
        return False

    def capture_artifacts(self, label: str = "artifact") -> dict[str, str]:
        """Write a screenshot and the page source for the current page.

        Failures here are logged and swallowed: artifact capture is diagnostic, and a
        broken screenshot must never replace the real error with its own.

        Args:
            label: Sub-directory name under the run's artifact directory.

        Returns:
            A mapping of artifact name to the path written, empty if nothing could be
            captured.
        """
        if self._driver is None:
            log_step(self.log, "artifacts.skipped", reason="no active driver")
            return {}

        target = self.artifact_dir / label
        written: dict[str, str] = {}
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            log_step(self.log, "artifacts.failed", level=40, error=str(exc))
            return {}

        screenshot_path = target / SCREENSHOT_NAME
        try:
            self._driver.save_screenshot(str(screenshot_path))
            written["screenshot"] = str(screenshot_path)
        except Exception as exc:  # noqa: BLE001 - diagnostics must not mask the real error
            log_step(self.log, "artifacts.screenshot_failed", level=30, error=str(exc))

        source_path = target / PAGE_SOURCE_NAME
        try:
            source_path.write_text(self._driver.page_source, encoding="utf-8")
            written["page_source"] = str(source_path)
        except Exception as exc:  # noqa: BLE001 - diagnostics must not mask the real error
            log_step(self.log, "artifacts.page_source_failed", level=30, error=str(exc))

        if written:
            log_step(self.log, "artifacts.captured", label=label, artifacts=written)
        return written

    def step(self, event: str, **fields: Any) -> None:
        """Log one step of the run.

        Args:
            event: A dotted event name, for example ``"purchase.checkout"``.
            **fields: Structured fields merged into the log line.
        """
        log_step(self.log, event, **fields)
