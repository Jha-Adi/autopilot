"""Unit tests for the explicit-wait helper.

``WebDriverWait`` is patched throughout, so nothing here polls or sleeps: the tests assert
which expected condition was handed to it and how failures are reported.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By

from autopilot.core.config import Config, WaitsConfig
from autopilot.core.exceptions import ElementNotFoundError
from autopilot.core.waits import WaitHelper

LOCATOR = (By.ID, "login-button")


@pytest.fixture()
def wait_cls(mocker: Any) -> MagicMock:
    """Patch ``WebDriverWait`` and return the patched class."""
    return mocker.patch("autopilot.core.waits.WebDriverWait")


@pytest.fixture()
def helper() -> WaitHelper:
    """A helper over a mocked driver with a known timeout."""
    config = Config(waits=WaitsConfig(default_timeout=7, poll_frequency=0.25))
    return WaitHelper(MagicMock(name="driver"), config)


def condition_passed_to(wait_cls: MagicMock) -> Any:
    """Return the expected condition handed to ``WebDriverWait.until``."""
    return wait_cls.return_value.until.call_args.args[0]


class TestUntil:
    """``until`` is the only place a WebDriverWait is built."""

    def test_uses_the_configured_timeout_and_poll_frequency(
        self, helper: WaitHelper, wait_cls: MagicMock
    ) -> None:
        driver = helper._driver  # noqa: SLF001 - asserting the wrapped driver is passed on

        helper.present(LOCATOR)

        wait_cls.assert_called_once_with(driver, 7, poll_frequency=0.25)

    def test_timeout_override_wins(self, helper: WaitHelper, wait_cls: MagicMock) -> None:
        helper.present(LOCATOR, timeout=99)

        assert wait_cls.call_args.args[1] == 99

    def test_returns_the_conditions_value(self, helper: WaitHelper, wait_cls: MagicMock) -> None:
        element = MagicMock(name="element")
        wait_cls.return_value.until.return_value = element

        assert helper.present(LOCATOR) is element

    def test_default_timeout_is_exposed(self, helper: WaitHelper) -> None:
        assert helper.default_timeout == 7


class TestConditions:
    """Each helper must pass the right expected condition."""

    @pytest.mark.parametrize(
        ("method", "expected"),
        [
            ("present", "presence_of_element_located"),
            ("visible", "visibility_of_element_located"),
            ("all_present", "presence_of_all_elements_located"),
            ("all_visible", "visibility_of_all_elements_located"),
            ("clickable", "element_to_be_clickable"),
            ("invisible", "invisibility_of_element_located"),
        ],
    )
    def test_locator_conditions(
        self, helper: WaitHelper, wait_cls: MagicMock, method: str, expected: str
    ) -> None:
        getattr(helper, method)(LOCATOR)

        assert condition_passed_to(wait_cls).__qualname__.startswith(expected)

    def test_text_in(self, helper: WaitHelper, wait_cls: MagicMock) -> None:
        helper.text_in(LOCATOR, "Thank you")

        assert "text_to_be_present_in_element" in condition_passed_to(wait_cls).__qualname__

    def test_title_contains(self, helper: WaitHelper, wait_cls: MagicMock) -> None:
        helper.title_contains("Swag Labs")

        assert "title_contains" in condition_passed_to(wait_cls).__qualname__

    def test_url_contains(self, helper: WaitHelper, wait_cls: MagicMock) -> None:
        helper.url_contains("/inventory.html")

        assert "url_contains" in condition_passed_to(wait_cls).__qualname__

    def test_stale(self, helper: WaitHelper, wait_cls: MagicMock) -> None:
        helper.stale(MagicMock(name="element"))

        assert "staleness_of" in condition_passed_to(wait_cls).__qualname__

    def test_frame_and_switch(self, helper: WaitHelper, wait_cls: MagicMock) -> None:
        helper.frame_and_switch(LOCATOR)

        assert (
            "frame_to_be_available_and_switch_to_it" in condition_passed_to(wait_cls).__qualname__
        )

    def test_alert(self, helper: WaitHelper, wait_cls: MagicMock) -> None:
        helper.alert()

        assert "alert_is_present" in condition_passed_to(wait_cls).__qualname__

    def test_custom_passes_the_callable_through(
        self, helper: WaitHelper, wait_cls: MagicMock
    ) -> None:
        def my_condition(driver: Any) -> bool:
            return True

        helper.custom(my_condition, description="my thing")

        assert condition_passed_to(wait_cls) is my_condition

    def test_boolean_conditions_return_bool(self, helper: WaitHelper, wait_cls: MagicMock) -> None:
        wait_cls.return_value.until.return_value = MagicMock(name="truthy")

        assert helper.invisible(LOCATOR) is True
        assert helper.text_in(LOCATOR, "x") is True
        assert helper.url_contains("x") is True


class TestFailureReporting:
    """A timeout must name the locator; a bare TimeoutException is useless."""

    @pytest.fixture()
    def timing_out(self, wait_cls: MagicMock) -> MagicMock:
        """Make every wait time out."""
        wait_cls.return_value.until.side_effect = TimeoutException("")
        return wait_cls

    def test_timeout_becomes_element_not_found(
        self, helper: WaitHelper, timing_out: MagicMock
    ) -> None:
        with pytest.raises(ElementNotFoundError) as excinfo:
            helper.visible(LOCATOR)

        assert excinfo.value.locator == LOCATOR
        assert excinfo.value.timeout == 7
        assert excinfo.value.condition == "visibility"

    def test_message_names_the_locator(self, helper: WaitHelper, timing_out: MagicMock) -> None:
        with pytest.raises(ElementNotFoundError, match="login-button"):
            helper.clickable(LOCATOR)

    def test_original_timeout_is_chained(self, helper: WaitHelper, timing_out: MagicMock) -> None:
        with pytest.raises(ElementNotFoundError) as excinfo:
            helper.present(LOCATOR)

        assert isinstance(excinfo.value.__cause__, TimeoutException)

    def test_non_locator_condition_reports_its_description(
        self, helper: WaitHelper, timing_out: MagicMock
    ) -> None:
        with pytest.raises(ElementNotFoundError) as excinfo:
            helper.title_contains("Swag Labs")

        assert excinfo.value.locator is None
        assert "Swag Labs" in excinfo.value.condition

    def test_override_timeout_is_reported(self, helper: WaitHelper, timing_out: MagicMock) -> None:
        with pytest.raises(ElementNotFoundError) as excinfo:
            helper.visible(LOCATOR, timeout=2)

        assert excinfo.value.timeout == 2
        assert "2s" in str(excinfo.value)


class TestNoSleepAnywhere:
    """The reason this module exists at all."""

    def test_waits_module_never_sleeps(self) -> None:
        from autopilot.core import waits as waits_module
        from tests.audit import find_sleep_calls

        source = Path(waits_module.__file__)
        offenders = [v for v in find_sleep_calls(source.parent) if v.path == source]

        assert offenders == [], f"the wait helper must never sleep: {offenders}"
