"""Unit tests for the driver factory.

Every test here patches ``selenium.webdriver.Chrome``/``Edge``, so no browser is launched
and the suite passes on a machine with no Chrome installed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from autopilot.core.config import BrowserConfig, Config
from autopilot.core.driver import (
    COMMON_ARGUMENTS,
    HEADLESS_ARGUMENT,
    PASSWORD_MANAGER_PREFS,
    DriverFactory,
    quit_driver,
)
from autopilot.core.exceptions import ConfigError
from tests.unit.conftest import FAKE_DRIVER_PATH


@pytest.fixture()
def config(tmp_path: Path) -> Config:
    """A config whose downloads land in a temporary directory."""
    return Config(browser=BrowserConfig(download_dir=tmp_path / "downloads"))


@pytest.fixture()
def fake_chrome(mocker: Any) -> MagicMock:
    """Patch ``webdriver.Chrome``, returning the driver mock it will hand back."""
    driver = MagicMock(name="driver")
    mocker.patch("autopilot.core.driver.webdriver.Chrome", return_value=driver)
    return driver


def arguments_of(options: Any) -> list[str]:
    """Return the command-line arguments recorded on an ``Options`` object."""
    return list(options.arguments)


class TestOptions:
    """The options object is the whole configuration surface of the browser."""

    def test_headless_is_the_default(self, config: Config) -> None:
        options = DriverFactory(config).build_options()

        assert HEADLESS_ARGUMENT in arguments_of(options)

    def test_headless_can_be_disabled(self, tmp_path: Path) -> None:
        config = Config(browser=BrowserConfig(headless=False, download_dir=tmp_path / "downloads"))

        options = DriverFactory(config).build_options()

        assert HEADLESS_ARGUMENT not in arguments_of(options)

    def test_container_safe_arguments_are_present(self, config: Config) -> None:
        arguments = arguments_of(DriverFactory(config).build_options())

        for expected in COMMON_ARGUMENTS:
            assert expected in arguments

    def test_window_size_is_applied(self, tmp_path: Path) -> None:
        config = Config(browser=BrowserConfig(window_size=(1366, 768), download_dir=tmp_path / "d"))

        assert "--window-size=1366,768" in arguments_of(DriverFactory(config).build_options())

    def test_user_agent_is_applied_when_set(self, tmp_path: Path) -> None:
        config = Config(
            browser=BrowserConfig(user_agent="AutoPilot/1.0", download_dir=tmp_path / "d")
        )

        assert "--user-agent=AutoPilot/1.0" in arguments_of(DriverFactory(config).build_options())

    def test_no_user_agent_argument_when_unset(self, config: Config) -> None:
        arguments = arguments_of(DriverFactory(config).build_options())

        assert not any(argument.startswith("--user-agent=") for argument in arguments)

    def test_download_directory_is_configured_and_created(self, tmp_path: Path) -> None:
        target = tmp_path / "downloads"
        config = Config(browser=BrowserConfig(download_dir=target))

        options = DriverFactory(config).build_options()

        prefs = options.experimental_options["prefs"]
        assert prefs["download.default_directory"] == str(target.resolve())
        assert prefs["download.prompt_for_download"] is False
        assert target.is_dir()

    @pytest.mark.parametrize("browser", ["chrome", "edge"])
    def test_password_manager_and_breach_check_are_disabled(
        self, browser: str, tmp_path: Path
    ) -> None:
        # Chrome's breach-warning bubble swallows every click made after a saucedemo login.
        config = Config(browser=BrowserConfig(name=browser, download_dir=tmp_path / "d"))

        options = DriverFactory(config).build_options()

        prefs = options.experimental_options["prefs"]
        assert prefs["credentials_enable_service"] is False
        assert prefs["profile.password_manager_enabled"] is False
        assert prefs["profile.password_manager_leak_detection"] is False
        assert PASSWORD_MANAGER_PREFS.items() <= prefs.items()
        assert "--disable-features=PasswordLeakDetection" in arguments_of(options)

    def test_only_one_disable_features_switch(self, config: Config) -> None:
        # Chrome keeps only the last --disable-features switch, silently dropping the rest.
        arguments = arguments_of(DriverFactory(config).build_options())

        assert sum(argument.startswith("--disable-features=") for argument in arguments) == 1

    def test_edge_options_are_built_for_edge(self, tmp_path: Path) -> None:
        config = Config(browser=BrowserConfig(name="edge", download_dir=tmp_path / "d"))

        options = DriverFactory(config).build_options()

        assert type(options).__module__.startswith("selenium.webdriver.edge")
        assert HEADLESS_ARGUMENT in arguments_of(options)

    def test_unknown_browser_raises(self, tmp_path: Path) -> None:
        config = Config(browser=BrowserConfig(name="netscape", download_dir=tmp_path / "d"))

        with pytest.raises(ConfigError, match="Unsupported browser"):
            DriverFactory(config).build_options()


class TestCreate:
    """Creating a driver must pin the timeouts every time."""

    def test_returns_the_driver(self, config: Config, fake_chrome: MagicMock) -> None:
        assert DriverFactory(config).create() is fake_chrome

    def test_implicit_wait_is_pinned_to_zero(self, config: Config, fake_chrome: MagicMock) -> None:
        DriverFactory(config).create()

        fake_chrome.implicitly_wait.assert_called_once_with(0)

    def test_page_load_timeout_is_applied(self, tmp_path: Path, mocker: Any) -> None:
        driver = MagicMock()
        mocker.patch("autopilot.core.driver.webdriver.Chrome", return_value=driver)
        config = Config(browser=BrowserConfig(page_load_timeout=45, download_dir=tmp_path / "d"))

        DriverFactory(config).create()

        driver.set_page_load_timeout.assert_called_once_with(45)

    def test_service_uses_the_resolved_binary(
        self, config: Config, fake_chrome: MagicMock, mocker: Any
    ) -> None:
        service_cls = mocker.patch("autopilot.core.driver.ChromeService")
        chrome = mocker.patch("autopilot.core.driver.webdriver.Chrome", return_value=fake_chrome)

        DriverFactory(config).create()

        service_cls.assert_called_once_with(executable_path=FAKE_DRIVER_PATH)
        assert chrome.call_args.kwargs["service"] is service_cls.return_value

    def test_unknown_browser_raises_before_launching(self, tmp_path: Path) -> None:
        config = Config(browser=BrowserConfig(name="lynx", download_dir=tmp_path / "d"))

        with pytest.raises(ConfigError, match="Unsupported browser"):
            DriverFactory(config).create()


class TestWebdriverManagerFallback:
    """A machine with no network must still be able to start a cached driver."""

    def test_falls_back_to_selenium_manager(
        self, config: Config, mocker: Any, capsys: pytest.CaptureFixture[str]
    ) -> None:
        driver = MagicMock()
        mocker.patch("autopilot.core.driver.webdriver.Chrome", return_value=driver)
        mocker.patch(
            "autopilot.core.driver._chrome_manager",
            side_effect=OSError("no route to host"),
        )
        service_cls = mocker.patch("autopilot.core.driver.ChromeService")

        assert DriverFactory(config).create() is driver

        service_cls.assert_called_once_with()

    def test_install_failure_also_falls_back(self, config: Config, mocker: Any) -> None:
        mocker.patch("autopilot.core.driver.webdriver.Chrome", return_value=MagicMock())
        mocker.patch(
            "autopilot.core.driver._chrome_manager",
            return_value=MagicMock(install=MagicMock(side_effect=ValueError("checksum"))),
        )
        service_cls = mocker.patch("autopilot.core.driver.ChromeService")

        DriverFactory(config).create()

        service_cls.assert_called_once_with()


class TestSession:
    """The session context manager is the guaranteed-teardown primitive."""

    def test_driver_is_quit_on_success(self, config: Config, fake_chrome: MagicMock) -> None:
        with DriverFactory(config).session() as driver:
            assert driver is fake_chrome

        fake_chrome.quit.assert_called_once()

    def test_driver_is_quit_on_exception(self, config: Config, fake_chrome: MagicMock) -> None:
        with pytest.raises(RuntimeError, match="boom"):
            with DriverFactory(config).session():
                raise RuntimeError("boom")

        fake_chrome.quit.assert_called_once()


class TestQuitDriver:
    """Teardown must never mask the error that caused it."""

    def test_none_is_accepted(self) -> None:
        quit_driver(None)

    def test_quit_is_called(self) -> None:
        driver = MagicMock()

        quit_driver(driver)

        driver.quit.assert_called_once()

    def test_failure_to_quit_is_swallowed(self) -> None:
        driver = MagicMock()
        driver.quit.side_effect = RuntimeError("session already gone")

        quit_driver(driver)

        driver.quit.assert_called_once()


class TestDriverIsolation:
    """Only this module may build a WebDriver."""

    def test_no_other_module_instantiates_a_driver(self) -> None:
        source_root = Path(__file__).resolve().parents[2] / "src" / "autopilot"
        offenders = [
            path
            for path in source_root.rglob("*.py")
            if path.name != "driver.py" and "webdriver.Chrome(" in path.read_text(encoding="utf-8")
        ]

        assert offenders == [], f"WebDriver built outside core/driver.py: {offenders}"
