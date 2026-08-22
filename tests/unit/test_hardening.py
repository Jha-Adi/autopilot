"""Regression tests from the pre-merge hardening audit.

Each test here corresponds to a finding, and exists so the finding cannot come back
silently. They are grouped by the failure they prevent rather than by the module they
touch, because that is how they will be read when one of them goes red.
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from selenium.common.exceptions import (
    InvalidSessionIdException,
    NoSuchWindowException,
    TimeoutException,
    WebDriverException,
)

import autopilot.pages
from autopilot.core.config import BrowserConfig, Config, PathsConfig, RetryConfig
from autopilot.core.context import RunContext
from autopilot.core.driver import DriverFactory
from autopilot.core.exceptions import ElementNotFoundError
from autopilot.flows.base import STATUS_FAILED, BaseFlow
from autopilot.flows.scrape import ScrapeCatalogFlow
from autopilot.pages.base import BasePage


@pytest.fixture(autouse=True)
def no_sleep(mocker: Any) -> MagicMock:
    """Keep retry backoff from actually sleeping."""
    return mocker.patch("autopilot.core.retry.time.sleep")


class TestNoOrphanedBrowserProcesses:
    """H1: a browser process must never outlive the call that started it.

    ``driver_cls(...)`` spawns a real browser. If configuring it afterwards raises, the
    caller never receives the driver, ``RunContext.__exit__`` never runs (because
    ``__enter__`` never completed), and the process is orphaned - which shows up later as
    a machine covered in chromedriver processes.
    """

    @pytest.fixture()
    def config(self, tmp_path: Path) -> Config:
        return Config(browser=BrowserConfig(download_dir=tmp_path / "downloads"))

    def test_a_failure_setting_the_implicit_wait_quits_the_driver(
        self, config: Config, mocker: Any
    ) -> None:
        driver = MagicMock()
        driver.implicitly_wait.side_effect = WebDriverException("session died during startup")
        mocker.patch("autopilot.core.driver.webdriver.Chrome", return_value=driver)

        with pytest.raises(WebDriverException):
            DriverFactory(config).create()

        driver.quit.assert_called_once()

    def test_a_failure_setting_the_page_load_timeout_quits_the_driver(
        self, config: Config, mocker: Any
    ) -> None:
        driver = MagicMock()
        driver.set_page_load_timeout.side_effect = WebDriverException("no such session")
        mocker.patch("autopilot.core.driver.webdriver.Chrome", return_value=driver)

        with pytest.raises(WebDriverException):
            DriverFactory(config).create()

        driver.quit.assert_called_once()

    def test_the_original_error_is_not_masked_by_teardown(
        self, config: Config, mocker: Any
    ) -> None:
        driver = MagicMock()
        driver.implicitly_wait.side_effect = WebDriverException("the real problem")
        driver.quit.side_effect = RuntimeError("and quitting failed too")
        mocker.patch("autopilot.core.driver.webdriver.Chrome", return_value=driver)

        with pytest.raises(WebDriverException, match="the real problem"):
            DriverFactory(config).create()

    def test_a_failure_before_the_browser_starts_leaks_nothing(
        self, config: Config, mocker: Any
    ) -> None:
        chrome = mocker.patch(
            "autopilot.core.driver.webdriver.Chrome",
            side_effect=WebDriverException("chromedriver not executable"),
        )

        with pytest.raises(WebDriverException):
            DriverFactory(config).create()

        chrome.assert_called_once()

    def test_run_context_quits_when_the_flow_body_raises(self, tmp_path: Path) -> None:
        driver = MagicMock()
        factory = MagicMock(create=MagicMock(return_value=driver))
        config = Config(paths=PathsConfig(artifacts=tmp_path / "artifacts"))

        with pytest.raises(WebDriverException):
            with RunContext(config, factory=factory):
                raise WebDriverException("the browser vanished mid-flow")

        driver.quit.assert_called_once()

    def test_every_driver_creation_site_is_guarded(self) -> None:
        """Only RunContext and DriverFactory.session may call create()."""
        import ast

        from tests.audit import SOURCE_ROOT, python_files

        # Asserted on the *file*, not the line: pinning line numbers would make this
        # guard fail on any edit above the call, which teaches people to update the
        # expectation rather than think about it.
        callers: set[str] = set()
        for path in python_files():
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "create"
                ):
                    callers.add(path.relative_to(SOURCE_ROOT).as_posix())

        assert callers == {"core/context.py", "core/driver.py"}, (
            "a new caller of DriverFactory.create() appeared; it must guarantee teardown "
            f"the way RunContext and session() do. Callers: {sorted(callers)}"
        )


class TestNetworkFailureMidFlow:
    """A connection that dies halfway through must produce a failed run, not a crash."""

    @pytest.fixture()
    def ctx(self) -> MagicMock:
        context = MagicMock()
        context.run_id = "hard0001"
        return context

    @pytest.fixture()
    def config(self) -> Config:
        return Config(retry=RetryConfig(attempts=1))

    def test_a_dropped_connection_becomes_a_failed_result(
        self, ctx: MagicMock, config: Config, mocker: Any
    ) -> None:
        catalog = mocker.patch("autopilot.flows.scrape.CatalogPage").return_value
        pager = mocker.patch("autopilot.flows.scrape.PaginationPage").return_value
        catalog.records.side_effect = [
            [{"title": "Book 0", "price": 10.0, "in_stock": True}],
            WebDriverException("net::ERR_CONNECTION_RESET"),
        ]
        pager.iter_pages.return_value = iter([1, 2])

        result = ScrapeCatalogFlow(config).run(ctx)

        assert result.status == STATUS_FAILED
        assert "ERR_CONNECTION_RESET" in (result.error or "")
        ctx.capture_artifacts.assert_called_once_with("failure")

    def test_a_dropped_connection_is_retried_when_retries_are_enabled(
        self, ctx: MagicMock, mocker: Any
    ) -> None:
        config = Config(retry=RetryConfig(attempts=3, base_delay=0.01, jitter=0))
        catalog = mocker.patch("autopilot.flows.scrape.CatalogPage").return_value
        pager = mocker.patch("autopilot.flows.scrape.PaginationPage").return_value

        attempts = {"n": 0}

        def flaky() -> list[dict[str, Any]]:
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise WebDriverException("net::ERR_NAME_NOT_RESOLVED")
            return [{"title": "Book 0", "price": 10.0, "in_stock": True}]

        catalog.records.side_effect = flaky
        pager.iter_pages.side_effect = lambda max_pages=None: iter([1])

        result = ScrapeCatalogFlow(config).run(ctx)

        assert result.succeeded is True
        assert attempts["n"] == 2

    def test_a_page_load_timeout_becomes_a_failed_result(
        self, ctx: MagicMock, config: Config, mocker: Any
    ) -> None:
        catalog = mocker.patch("autopilot.flows.scrape.CatalogPage").return_value
        mocker.patch("autopilot.flows.scrape.PaginationPage")
        catalog.open_page.side_effect = TimeoutException("page load timed out")

        result = ScrapeCatalogFlow(config).run(ctx)

        assert result.status == STATUS_FAILED


class TestSessionTimeout:
    """A browser session that dies is a failure, and it must be reported as one."""

    @pytest.fixture()
    def ctx(self) -> MagicMock:
        context = MagicMock()
        context.run_id = "hard0002"
        return context

    @pytest.mark.parametrize(
        "exception",
        [
            InvalidSessionIdException("invalid session id"),
            NoSuchWindowException("target window already closed"),
            WebDriverException("chrome not reachable"),
        ],
    )
    def test_a_dead_session_produces_a_failed_result(
        self, ctx: MagicMock, exception: Exception
    ) -> None:
        class DyingFlow(BaseFlow):
            """A flow whose session dies mid-run."""

            name = "dying"
            description = "session dies"

            def execute(self, ctx: Any) -> tuple[list[dict[str, Any]], dict[str, Any]]:
                raise exception

        result = DyingFlow(Config(retry=RetryConfig(attempts=1))).run(ctx)

        assert result.status == STATUS_FAILED
        assert type(exception).__name__ in (result.error or "") or str(exception) in (
            result.error or ""
        )

    def test_artifact_capture_survives_a_dead_session(self, tmp_path: Path) -> None:
        # The session is gone, so both the screenshot and the page source will fail. That
        # must degrade to "no artifacts", never to a second exception replacing the first.
        driver = MagicMock()
        driver.save_screenshot.side_effect = InvalidSessionIdException("gone")
        type(driver).page_source = property(
            lambda self: (_ for _ in ()).throw(InvalidSessionIdException("gone"))
        )
        factory = MagicMock(create=MagicMock(return_value=driver))
        config = Config(paths=PathsConfig(artifacts=tmp_path / "artifacts"))

        try:
            with pytest.raises(ValueError, match="the real failure"):
                with RunContext(config, run_id="dead01", factory=factory):
                    raise ValueError("the real failure")
        finally:
            del type(driver).page_source

        driver.quit.assert_called_once()

    def test_a_dead_session_still_lets_the_driver_be_quit(self) -> None:
        from autopilot.core.driver import quit_driver

        driver = MagicMock()
        driver.quit.side_effect = InvalidSessionIdException("already gone")

        quit_driver(driver)  # must not raise


class TestElementNotPresent:
    """Asking whether something is there must never be the same as requiring it."""

    def test_is_visible_answers_no_instead_of_raising(self) -> None:
        from autopilot.core.politeness import Politeness

        class Page(BasePage):
            """A page whose element never appears."""

            BASE_URL = "https://books.toscrape.com"
            PATH = "/"

        page = Page(MagicMock(), Config(), politeness=MagicMock(spec=Politeness))
        page.wait = MagicMock()  # type: ignore[assignment]
        page.wait.visible.side_effect = ElementNotFoundError(("id", "gone"), 10)

        assert page.is_visible(("id", "gone")) is False

    def test_find_all_returns_empty_instead_of_raising(self) -> None:
        from autopilot.core.politeness import Politeness

        class Page(BasePage):
            """A page whose elements never appear."""

            BASE_URL = "https://books.toscrape.com"
            PATH = "/"

        page = Page(MagicMock(), Config(), politeness=MagicMock(spec=Politeness))
        page.wait = MagicMock()  # type: ignore[assignment]
        page.wait.all_present.side_effect = ElementNotFoundError(("css selector", ".x"), 10)

        assert page.find_all(("css selector", ".x")) == []


class TestLocatorHygiene:
    """M1: a selector must live in exactly one place."""

    def _locators(self) -> dict[tuple[str, str], list[str]]:
        """Map every locator to the page classes that *declare* it."""
        owners: dict[tuple[str, str], list[str]] = {}
        for module_info in pkgutil.iter_modules(autopilot.pages.__path__):
            module = importlib.import_module(f"autopilot.pages.{module_info.name}")
            for _name, obj in vars(module).items():
                if not (inspect.isclass(obj) and issubclass(obj, BasePage)):
                    continue
                # vars() rather than dir(): only locators declared *on this class*, so a
                # locator inherited from a shared component is not counted twice.
                for attribute, value in vars(obj).items():
                    if attribute.isupper() and isinstance(value, tuple) and len(value) == 2:
                        owners.setdefault(value, []).append(f"{obj.__name__}.{attribute}")
        return owners

    def test_no_selector_is_declared_by_two_page_classes(self) -> None:
        # Generic tag names scoped to a parent element are not duplicated selectors: they
        # are "the first cell of this row", and mean different things in different tables.
        generic = {("tag name", "td"), ("tag name", "th")}

        duplicated = {
            locator: pages
            for locator, pages in self._locators().items()
            if len(pages) > 1 and locator not in generic
        }

        assert duplicated == {}, (
            "these selectors are declared by more than one page class; extract a shared "
            f"component instead:\n{duplicated}"
        )

    def test_the_shared_components_are_actually_shared(self) -> None:
        from autopilot.pages.saucedemo import (
            CartPage,
            CheckoutPage,
            ErrorBannerComponent,
            InventoryPage,
            LoginPage,
            ProductComponent,
        )

        assert issubclass(InventoryPage, ProductComponent)
        assert issubclass(CartPage, ProductComponent)
        assert issubclass(LoginPage, ErrorBannerComponent)
        assert issubclass(CheckoutPage, ErrorBannerComponent)
        assert InventoryPage.ITEM_NAME is CartPage.ITEM_NAME
        assert LoginPage.ERROR is CheckoutPage.ERROR


class TestPolitenessIsActuallyApplied:
    """The bot must consult robots.txt and rate-limit itself on every navigation."""

    def test_every_navigation_goes_through_politeness(self) -> None:
        import ast

        source = Path(BasePage.__module__.replace(".", "/"))
        base_path = Path(inspect.getfile(BasePage))
        tree = ast.parse(base_path.read_text(encoding="utf-8"))

        open_method = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "open"
        )
        calls = [
            node.func.attr
            for node in ast.walk(open_method)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        ]

        assert "before_navigation" in calls, f"{source}: open() bypasses politeness"
        assert calls.index("before_navigation") < calls.index(
            "get"
        ), "politeness must be consulted *before* the page is fetched"

    def test_driver_get_is_only_called_from_open(self) -> None:
        import ast

        from tests.audit import SOURCE_ROOT, python_files

        callers: set[str] = set()
        for path in python_files():
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "get"
                    and isinstance(node.func.value, ast.Attribute)
                    and node.func.value.attr == "driver"
                ):
                    callers.add(path.relative_to(SOURCE_ROOT).as_posix())

        assert callers == {"pages/base.py"}, (
            "driver.get() must only be called from BasePage.open(), which is what applies "
            f"robots.txt and rate limiting. Found: {sorted(callers)}"
        )

    def test_the_rate_limiter_is_built_from_config(self) -> None:
        from autopilot.core.config import PolitenessConfig
        from autopilot.core.politeness import Politeness

        politeness = Politeness(
            Config(politeness=PolitenessConfig(request_delay=2.5, respect_robots=True))
        )

        assert politeness.limiter.min_interval == 2.5
        assert politeness.robots.enabled is True
