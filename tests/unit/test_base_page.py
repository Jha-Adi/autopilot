"""Unit tests for BasePage and the politeness policy.

The driver is a ``MagicMock`` throughout and ``WaitHelper`` is replaced with a stub that
resolves locators against a dict, so these tests exercise the page vocabulary without a
browser, a network or a wait.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from selenium.common.exceptions import (
    NoSuchElementException,
    StaleElementReferenceException,
    WebDriverException,
)
from selenium.webdriver.common.by import By

from autopilot.core.config import Config, PolitenessConfig
from autopilot.core.exceptions import ElementNotFoundError, FlowError
from autopilot.core.politeness import Politeness, RateLimiter, RobotsPolicy
from autopilot.pages.base import BasePage, Locator

USERNAME: Locator = (By.ID, "user-name")
PASSWORD: Locator = (By.ID, "password")
SUBMIT: Locator = (By.ID, "login-button")


class DemoPage(BasePage):
    """A minimal page object used to exercise the base class."""

    BASE_URL = "https://www.saucedemo.com"
    PATH = "/inventory.html"


class StubWait:
    """A WaitHelper stand-in that resolves locators from a dict."""

    def __init__(self, elements: dict[Locator, Any]) -> None:
        self.elements = elements
        self.calls: list[tuple[str, Any]] = []

    def _get(self, kind: str, locator: Locator) -> Any:
        self.calls.append((kind, locator))
        if locator not in self.elements:
            raise ElementNotFoundError(locator, 10, condition=kind)
        return self.elements[locator]

    def present(self, locator: Locator, timeout: float | None = None) -> Any:
        return self._get("presence", locator)

    def visible(self, locator: Locator, timeout: float | None = None) -> Any:
        return self._get("visibility", locator)

    def clickable(self, locator: Locator, timeout: float | None = None) -> Any:
        return self._get("clickability", locator)

    def all_present(self, locator: Locator, timeout: float | None = None) -> list[Any]:
        found = self._get("presence of all", locator)
        return found if isinstance(found, list) else [found]


@pytest.fixture()
def driver() -> MagicMock:
    """A mocked WebDriver."""
    mock = MagicMock(name="driver")
    mock.current_url = "https://www.saucedemo.com/inventory.html"
    mock.title = "Swag Labs"
    mock.page_source = "<html></html>"
    return mock


@pytest.fixture()
def quiet_politeness() -> Politeness:
    """Politeness with robots disabled and no rate limiting, so tests do not wait."""
    config = Config(politeness=PolitenessConfig(request_delay=0, respect_robots=False))
    return Politeness(config)


@pytest.fixture()
def page(driver: MagicMock, quiet_politeness: Politeness) -> DemoPage:
    """A DemoPage over the mocked driver."""
    return DemoPage(driver, Config(), politeness=quiet_politeness)


def with_elements(page: DemoPage, elements: dict[Locator, Any]) -> StubWait:
    """Install a stub wait helper on ``page`` and return it."""
    stub = StubWait(elements)
    page.wait = stub  # type: ignore[assignment]
    return stub


class TestNavigation:
    """URL building and the politeness hook."""

    def test_url_for_joins_base_and_path(self, page: DemoPage) -> None:
        assert page.url_for() == "https://www.saucedemo.com/inventory.html"

    def test_url_for_accepts_a_path_override(self, page: DemoPage) -> None:
        assert page.url_for("/cart.html") == "https://www.saucedemo.com/cart.html"

    def test_url_for_appends_query_parameters(self, page: DemoPage) -> None:
        url = page.url_for(sort="az", page=2)

        assert url == "https://www.saucedemo.com/inventory.html?sort=az&page=2"

    def test_open_navigates(self, page: DemoPage, driver: MagicMock) -> None:
        assert page.open() is page

        driver.get.assert_called_once_with("https://www.saucedemo.com/inventory.html")

    def test_open_consults_politeness_first(
        self, driver: MagicMock, quiet_politeness: Politeness
    ) -> None:
        quiet_politeness.before_navigation = MagicMock()  # type: ignore[method-assign]
        page = DemoPage(driver, Config(), politeness=quiet_politeness)

        page.open()

        quiet_politeness.before_navigation.assert_called_once_with(
            "https://www.saucedemo.com/inventory.html"
        )

    def test_open_is_blocked_by_robots(self, driver: MagicMock) -> None:
        robots = RobotsPolicy(enabled=True)
        robots.allows = MagicMock(return_value=False)  # type: ignore[method-assign]
        politeness = Politeness(Config(), limiter=RateLimiter(0), robots=robots)
        page = DemoPage(driver, Config(), politeness=politeness)

        with pytest.raises(FlowError, match="robots.txt disallows"):
            page.open()

        driver.get.assert_not_called()

    def test_properties_delegate_to_the_driver(self, page: DemoPage) -> None:
        assert page.current_url == "https://www.saucedemo.com/inventory.html"
        assert page.page_title == "Swag Labs"
        assert page.page_source == "<html></html>"


class TestLocating:
    """Finding elements, and answering "is it there?" without raising."""

    def test_wait_for_returns_the_element(self, page: DemoPage) -> None:
        element = MagicMock()
        with_elements(page, {USERNAME: element})

        assert page.wait_for(USERNAME) is element

    def test_find_waits_for_visibility(self, page: DemoPage) -> None:
        element = MagicMock()
        stub = with_elements(page, {USERNAME: element})

        assert page.find(USERNAME) is element
        assert stub.calls == [("visibility", USERNAME)]

    def test_find_all_returns_every_match(self, page: DemoPage) -> None:
        elements = [MagicMock(), MagicMock()]
        with_elements(page, {USERNAME: elements})

        assert page.find_all(USERNAME) == elements

    def test_find_all_returns_empty_when_nothing_appears(self, page: DemoPage) -> None:
        with_elements(page, {})

        assert page.find_all(USERNAME) == []

    def test_is_visible_is_true_when_present(self, page: DemoPage) -> None:
        with_elements(page, {USERNAME: MagicMock()})

        assert page.is_visible(USERNAME) is True

    def test_is_visible_is_false_on_timeout(self, page: DemoPage) -> None:
        with_elements(page, {})

        assert page.is_visible(USERNAME) is False

    def test_text_of_is_stripped(self, page: DemoPage) -> None:
        element = MagicMock()
        element.text = "  Epic sadface: wrong password  "
        with_elements(page, {USERNAME: element})

        assert page.text_of(USERNAME) == "Epic sadface: wrong password"

    def test_texts_of_strips_every_item(self, page: DemoPage) -> None:
        first, second = MagicMock(), MagicMock()
        first.text = " Backpack "
        second.text = "\nBike Light\n"
        with_elements(page, {USERNAME: [first, second]})

        assert page.texts_of(USERNAME) == ["Backpack", "Bike Light"]

    def test_attribute_of_reads_the_attribute(self, page: DemoPage) -> None:
        element = MagicMock()
        element.get_attribute.return_value = "text"
        with_elements(page, {USERNAME: element})

        assert page.attribute_of(USERNAME, "type") == "text"
        element.get_attribute.assert_called_once_with("type")


class TestClick:
    """The stale-element retry is the single most valuable line in this class."""

    def test_click_waits_for_clickable_then_clicks(self, page: DemoPage) -> None:
        element = MagicMock()
        stub = with_elements(page, {SUBMIT: element})

        page.click(SUBMIT)

        element.click.assert_called_once()
        assert stub.calls == [("clickability", SUBMIT)]

    def test_click_retries_once_on_a_stale_reference(self, page: DemoPage) -> None:
        stale = MagicMock()
        stale.click.side_effect = StaleElementReferenceException("re-rendered")
        fresh = MagicMock()

        class ReLocatingStub(StubWait):
            def __init__(self) -> None:
                super().__init__({})
                self.attempts = 0

            def clickable(self, locator: Locator, timeout: float | None = None) -> Any:
                self.attempts += 1
                return stale if self.attempts == 1 else fresh

        stub = ReLocatingStub()
        page.wait = stub  # type: ignore[assignment]

        page.click(SUBMIT)

        assert stub.attempts == 2
        fresh.click.assert_called_once()

    def test_click_propagates_a_second_stale_failure(self, page: DemoPage) -> None:
        element = MagicMock()
        element.click.side_effect = StaleElementReferenceException("still stale")
        with_elements(page, {SUBMIT: element})

        with pytest.raises(StaleElementReferenceException):
            page.click(SUBMIT)

        assert element.click.call_count == 2

    def test_click_element_falls_back_to_a_scripted_click(
        self, page: DemoPage, driver: MagicMock
    ) -> None:
        element = MagicMock()
        element.click.side_effect = WebDriverException("element click intercepted")

        page.click_element(element, SUBMIT)

        driver.execute_script.assert_called_once_with("arguments[0].click();", element)


class TestTyping:
    """Typing clears by default; opting out must actually opt out."""

    def test_type_text_clears_then_types(self, page: DemoPage) -> None:
        element = MagicMock()
        with_elements(page, {USERNAME: element})

        page.type_text(USERNAME, "standard_user")

        element.clear.assert_called_once()
        element.send_keys.assert_called_once_with("standard_user")

    def test_type_text_can_append(self, page: DemoPage) -> None:
        element = MagicMock()
        with_elements(page, {USERNAME: element})

        page.type_text(USERNAME, "_extra", clear=False)

        element.clear.assert_not_called()
        element.send_keys.assert_called_once_with("_extra")

    def test_type_text_retries_once_on_a_stale_reference(self, page: DemoPage) -> None:
        stale = MagicMock()
        stale.clear.side_effect = StaleElementReferenceException("re-rendered")
        fresh = MagicMock()

        class ReLocatingStub(StubWait):
            def __init__(self) -> None:
                super().__init__({})
                self.attempts = 0

            def visible(self, locator: Locator, timeout: float | None = None) -> Any:
                self.attempts += 1
                return stale if self.attempts == 1 else fresh

        page.wait = ReLocatingStub()  # type: ignore[assignment]

        page.type_text(PASSWORD, "secret_sauce")

        fresh.send_keys.assert_called_once_with("secret_sauce")


class TestDropdowns:
    """Exactly one selection criterion, and a clear error when the option is absent."""

    @pytest.fixture()
    def select_cls(self, mocker: Any) -> MagicMock:
        return mocker.patch("autopilot.pages.base.Select")

    def test_select_by_value(self, page: DemoPage, select_cls: MagicMock) -> None:
        with_elements(page, {USERNAME: MagicMock()})

        page.select_dropdown(USERNAME, value="lohi")

        select_cls.return_value.select_by_value.assert_called_once_with("lohi")

    def test_select_by_text(self, page: DemoPage, select_cls: MagicMock) -> None:
        with_elements(page, {USERNAME: MagicMock()})

        page.select_dropdown(USERNAME, text="Price (low to high)")

        select_cls.return_value.select_by_visible_text.assert_called_once_with(
            "Price (low to high)"
        )

    def test_select_by_index(self, page: DemoPage, select_cls: MagicMock) -> None:
        with_elements(page, {USERNAME: MagicMock()})

        page.select_dropdown(USERNAME, index=2)

        select_cls.return_value.select_by_index.assert_called_once_with(2)

    def test_no_criterion_raises(self, page: DemoPage, select_cls: MagicMock) -> None:
        with pytest.raises(FlowError, match="exactly one of value, text or index"):
            page.select_dropdown(USERNAME)

    def test_two_criteria_raise(self, page: DemoPage, select_cls: MagicMock) -> None:
        with pytest.raises(FlowError, match="exactly one of value, text or index"):
            page.select_dropdown(USERNAME, value="a", index=1)

    def test_missing_option_raises_a_flow_error(
        self, page: DemoPage, select_cls: MagicMock
    ) -> None:
        with_elements(page, {USERNAME: MagicMock()})
        select_cls.return_value.select_by_value.side_effect = NoSuchElementException("nope")

        with pytest.raises(FlowError, match="No option matching"):
            page.select_dropdown(USERNAME, value="missing")


class TestCheckboxes:
    """Clicking a checked box unchecks it - the check helper must not do that."""

    def test_checks_an_unchecked_box(self, page: DemoPage) -> None:
        element = MagicMock()
        element.is_selected.return_value = False
        with_elements(page, {USERNAME: element})

        page.check(USERNAME)

        element.click.assert_called_once()

    def test_skips_an_already_checked_box(self, page: DemoPage) -> None:
        element = MagicMock()
        element.is_selected.return_value = True
        with_elements(page, {USERNAME: element})

        page.check(USERNAME)

        element.click.assert_not_called()

    def test_unchecks_a_checked_box(self, page: DemoPage) -> None:
        element = MagicMock()
        element.is_selected.return_value = True
        with_elements(page, {USERNAME: element})

        page.check(USERNAME, checked=False)

        element.click.assert_called_once()

    def test_skips_an_already_unchecked_box(self, page: DemoPage) -> None:
        element = MagicMock()
        element.is_selected.return_value = False
        with_elements(page, {USERNAME: element})

        page.check(USERNAME, checked=False)

        element.click.assert_not_called()


class TestFileUpload:
    """A missing file must fail with our message, not the driver's."""

    def test_uploads_an_existing_file(self, page: DemoPage, tmp_path: Path) -> None:
        target = tmp_path / "upload.txt"
        target.write_text("hello", encoding="utf-8")
        element = MagicMock()
        with_elements(page, {USERNAME: element})

        page.upload_file(USERNAME, target)

        element.send_keys.assert_called_once_with(str(target.resolve()))

    def test_missing_file_raises_a_flow_error(self, page: DemoPage, tmp_path: Path) -> None:
        with pytest.raises(FlowError, match="Cannot upload missing file"):
            page.upload_file(USERNAME, tmp_path / "absent.txt")

    def test_a_directory_is_not_uploadable(self, page: DemoPage, tmp_path: Path) -> None:
        with pytest.raises(FlowError, match="Cannot upload missing file"):
            page.upload_file(USERNAME, tmp_path)


class TestMisc:
    """Scrolling and screenshots."""

    def test_scroll_into_view_runs_the_script(self, page: DemoPage, driver: MagicMock) -> None:
        element = MagicMock()
        with_elements(page, {USERNAME: element})

        assert page.scroll_into_view(USERNAME) is element
        assert "scrollIntoView" in driver.execute_script.call_args.args[0]

    def test_screenshot_creates_parent_directories(
        self, page: DemoPage, driver: MagicMock, tmp_path: Path
    ) -> None:
        target = tmp_path / "nested" / "shot.png"
        driver.save_screenshot.return_value = True

        assert page.screenshot(target) is True
        assert target.parent.is_dir()


class TestRateLimiter:
    """Rate limiting sleeps only the remaining time, and only when it must."""

    def test_first_request_does_not_wait(self) -> None:
        slept: list[float] = []
        limiter = RateLimiter(1.0, clock=lambda: 100.0, sleeper=slept.append)

        assert limiter.wait() == 0.0
        assert slept == []

    def test_waits_the_remaining_interval(self) -> None:
        now = [100.0]
        slept: list[float] = []
        limiter = RateLimiter(1.0, clock=lambda: now[0], sleeper=slept.append)

        limiter.wait()
        now[0] = 100.3
        waited = limiter.wait()

        assert waited == pytest.approx(0.7)
        assert slept == [pytest.approx(0.7)]

    def test_no_wait_when_enough_time_has_passed(self) -> None:
        now = [100.0]
        slept: list[float] = []
        limiter = RateLimiter(1.0, clock=lambda: now[0], sleeper=slept.append)

        limiter.wait()
        now[0] = 105.0

        assert limiter.wait() == 0.0
        assert slept == []

    def test_zero_interval_disables_limiting(self) -> None:
        slept: list[float] = []
        limiter = RateLimiter(0, clock=lambda: 0.0, sleeper=slept.append)

        limiter.wait()
        limiter.wait()

        assert slept == []

    def test_negative_interval_is_clamped(self) -> None:
        assert RateLimiter(-5).min_interval == 0.0


class TestRobotsPolicy:
    """An unreachable robots.txt is not a disallow."""

    def test_disabled_policy_allows_everything(self) -> None:
        assert RobotsPolicy(enabled=False).allows("https://books.toscrape.com/anything") is True

    def test_unreadable_robots_is_permissive(self, mocker: Any) -> None:
        parser = mocker.patch("autopilot.core.politeness.urllib.robotparser.RobotFileParser")
        parser.return_value.read.side_effect = OSError("connection refused")

        assert RobotsPolicy().allows("https://books.toscrape.com/") is True

    def test_disallowed_path_is_blocked(self, mocker: Any) -> None:
        parser = mocker.patch("autopilot.core.politeness.urllib.robotparser.RobotFileParser")
        parser.return_value.can_fetch.return_value = False
        policy = RobotsPolicy(user_agent="autopilot-bot")

        assert policy.allows("https://books.toscrape.com/private") is False
        with pytest.raises(FlowError, match="robots.txt disallows"):
            policy.check("https://books.toscrape.com/private")

    def test_robots_is_fetched_once_per_host(self, mocker: Any) -> None:
        parser = mocker.patch("autopilot.core.politeness.urllib.robotparser.RobotFileParser")
        parser.return_value.can_fetch.return_value = True
        policy = RobotsPolicy()

        for page_number in range(1, 6):
            policy.allows(f"https://books.toscrape.com/catalogue/page-{page_number}.html")

        assert parser.return_value.read.call_count == 1

    def test_each_host_gets_its_own_parser(self, mocker: Any) -> None:
        parser = mocker.patch("autopilot.core.politeness.urllib.robotparser.RobotFileParser")
        parser.return_value.can_fetch.return_value = True
        policy = RobotsPolicy()

        policy.allows("https://books.toscrape.com/")
        policy.allows("https://demoqa.com/")

        assert parser.return_value.read.call_count == 2
