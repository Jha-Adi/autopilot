"""WebDriver construction.

This is the **only** module in AutoPilot permitted to instantiate a WebDriver. Everything
else receives a driver it did not create and must not create one of its own — that is what
keeps driver lifetime a single, auditable concern (see ``CLAUDE.md`` section 6).

Driver binaries are resolved by ``webdriver-manager``. When that cannot reach the network,
the factory falls back to Selenium Manager, which ships with Selenium 4 and can resolve the
binary from a local cache — so a run on an air-gapped CI box still works if the driver was
cached earlier.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Final, Iterator, cast

from selenium import webdriver
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.edge.options import Options as EdgeOptions
from selenium.webdriver.edge.service import Service as EdgeService
from selenium.webdriver.remote.webdriver import WebDriver

from autopilot.core.config import Config
from autopilot.core.exceptions import ConfigError
from autopilot.core.logging import get_logger, log_step

_log = get_logger(__name__)

#: Arguments applied to every Chromium-based browser. ``--no-sandbox`` and
#: ``--disable-dev-shm-usage`` are what make the driver survive inside a container.
COMMON_ARGUMENTS: Final[tuple[str, ...]] = (
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu",
    "--disable-extensions",
    "--disable-notifications",
    "--disable-popup-blocking",
    # See PASSWORD_MANAGER_PREFS. Chrome honours only the last --disable-features switch,
    # so any further feature to disable must be appended to this one, not added beside it.
    "--disable-features=PasswordLeakDetection",
)

#: Preferences that switch off Chrome's password manager and its breach check. Logging in
#: to saucedemo with its public demo password makes Chrome open a "Change your password"
#: bubble. The bubble is browser UI, not page DOM: it never shows in a screenshot or the
#: page source, and Selenium raises no "click intercepted" error, but while it is open
#: clicks on the page silently do nothing. Every flow that clicks after a login breaks.
PASSWORD_MANAGER_PREFS: Final[dict[str, bool]] = {
    "credentials_enable_service": False,
    "profile.password_manager_enabled": False,
    "profile.password_manager_leak_detection": False,
}

#: Selenium 4's headless mode. The old ``--headless`` is a different, less capable
#: implementation that mis-renders some pages.
HEADLESS_ARGUMENT: Final[str] = "--headless=new"


@dataclass(frozen=True)
class _BrowserSpec:
    """How to build one browser.

    Attributes:
        options_cls: The ``Options`` class for this browser.
        service_cls: The ``Service`` class for this browser.
        driver_attr: Attribute on :mod:`selenium.webdriver` naming the driver class.
            Resolved by name at call time so tests can patch ``webdriver.Chrome``.
        manager_factory: Callable returning a ``webdriver-manager`` manager.
    """

    options_cls: type[Any]
    service_cls: type[Any]
    driver_attr: str
    manager_factory: Callable[[], Any]


def _chrome_manager() -> Any:
    """Return a ``webdriver-manager`` manager for Chrome.

    Imported lazily so that importing this module never touches the network or requires
    ``webdriver-manager`` to be importable in a unit-test environment.

    Returns:
        A ``ChromeDriverManager`` instance.
    """
    from webdriver_manager.chrome import ChromeDriverManager

    return ChromeDriverManager()


def _edge_manager() -> Any:
    """Return a ``webdriver-manager`` manager for Edge.

    Returns:
        An ``EdgeChromiumDriverManager`` instance.
    """
    from webdriver_manager.microsoft import EdgeChromiumDriverManager

    return EdgeChromiumDriverManager()


#: Browsers the factory knows how to build.
SUPPORTED_BROWSERS: Final[tuple[str, ...]] = ("chrome", "edge")


def browser_spec(name: str) -> _BrowserSpec:
    """Return the build recipe for a browser.

    The spec is assembled **inside** this function rather than in a module-level table so
    that every class and callable it names is looked up in module globals at call time.
    A table built at import time would freeze those references and make the whole module
    impossible to patch in a test - which is exactly how a unit test ends up quietly
    downloading a real chromedriver.

    Args:
        name: Value of ``browser.name`` from the configuration, case-insensitive.

    Returns:
        The matching :class:`_BrowserSpec`.

    Raises:
        ConfigError: If the browser is not supported.
    """
    normalised = name.lower()
    if normalised == "chrome":
        return _BrowserSpec(ChromeOptions, ChromeService, "Chrome", _chrome_manager)
    if normalised == "edge":
        return _BrowserSpec(EdgeOptions, EdgeService, "Edge", _edge_manager)
    raise ConfigError(f"Unsupported browser {name!r}; expected one of {sorted(SUPPORTED_BROWSERS)}")


class DriverFactory:
    """Builds configured WebDriver instances.

    Args:
        config: The resolved run configuration.
    """

    def __init__(self, config: Config) -> None:
        """Store the configuration used for every driver this factory builds."""
        self._config = config

    def create(self) -> WebDriver:
        """Build a driver with the configured options and timeouts.

        The returned driver always has its implicit wait pinned to zero. Every wait in
        AutoPilot is explicit; mixing the two produces compounding timeouts.

        Returns:
            A live WebDriver. The caller is responsible for quitting it, which in practice
            means going through :class:`~autopilot.core.context.RunContext`.

        Raises:
            ConfigError: If ``browser.name`` names a browser this factory cannot build.
        """
        spec = self._spec()
        options = self.build_options()
        service = self._build_service(spec)

        driver_cls = getattr(webdriver, spec.driver_attr)
        driver = cast(WebDriver, driver_cls(service=service, options=options))

        # From here on a real browser process exists. If configuring it fails, this method
        # raises before any caller receives the driver - and RunContext.__exit__ never runs
        # because __enter__ never completed - so the process would be orphaned. Clean it up
        # here, where it is still reachable.
        browser = self._config.browser
        try:
            driver.implicitly_wait(browser.implicit_wait)
            driver.set_page_load_timeout(browser.page_load_timeout)
        except Exception:
            quit_driver(driver)
            raise

        log_step(
            _log,
            "driver.created",
            browser=browser.name,
            headless=browser.headless,
            window_size=f"{browser.window_size[0]}x{browser.window_size[1]}",
        )
        return driver

    @contextlib.contextmanager
    def session(self) -> Iterator[WebDriver]:
        """Yield a driver and guarantee it is quit.

        Yields:
            A live WebDriver, closed when the block exits by any route.
        """
        driver = self.create()
        try:
            yield driver
        finally:
            quit_driver(driver)

    def build_options(self) -> Any:
        """Assemble the browser options from the configuration.

        Returns:
            A populated ``ChromeOptions`` or ``EdgeOptions``.

        Raises:
            ConfigError: If ``browser.name`` is not supported.
        """
        spec = self._spec()
        browser = self._config.browser
        options = spec.options_cls()

        if browser.headless:
            options.add_argument(HEADLESS_ARGUMENT)

        for argument in COMMON_ARGUMENTS:
            options.add_argument(argument)

        width, height = browser.window_size
        options.add_argument(f"--window-size={width},{height}")

        if browser.user_agent:
            options.add_argument(f"--user-agent={browser.user_agent}")

        download_dir = Path(browser.download_dir).resolve()
        download_dir.mkdir(parents=True, exist_ok=True)
        options.add_experimental_option(
            "prefs",
            {
                "download.default_directory": str(download_dir),
                "download.prompt_for_download": False,
                "download.directory_upgrade": True,
                "safebrowsing.enabled": True,
                "profile.default_content_setting_values.notifications": 2,
                **PASSWORD_MANAGER_PREFS,
            },
        )
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        return options

    def _spec(self) -> _BrowserSpec:
        """Look up the spec for the configured browser.

        Returns:
            The matching :class:`_BrowserSpec`.

        Raises:
            ConfigError: If the browser is not supported.
        """
        return browser_spec(self._config.browser.name)

    def _build_service(self, spec: _BrowserSpec) -> Any:
        """Resolve the driver binary and wrap it in a ``Service``.

        Args:
            spec: The browser spec to build a service for.

        Returns:
            A ``Service`` pointing at the resolved binary, or a bare ``Service`` that lets
            Selenium Manager resolve the binary itself.
        """
        try:
            executable_path = spec.manager_factory().install()
        except Exception as exc:  # noqa: BLE001 - webdriver-manager raises many types
            # Network failure, a proxy, a locked cache directory, a missing browser: any of
            # these should degrade to Selenium Manager rather than fail the whole run.
            log_step(
                _log,
                "driver.webdriver_manager_unavailable",
                error=f"{type(exc).__name__}: {exc}",
                fallback="selenium-manager",
            )
            return spec.service_cls()

        log_step(_log, "driver.binary_resolved", path=str(executable_path))
        return spec.service_cls(executable_path=executable_path)


def quit_driver(driver: WebDriver | None) -> None:
    """Quit a driver, swallowing errors from an already-dead session.

    Teardown must never mask the exception that caused the teardown, so a failure to quit
    is logged and dropped rather than raised.

    Args:
        driver: The driver to quit. ``None`` is accepted so callers do not have to guard.
    """
    if driver is None:
        return
    try:
        driver.quit()
    except Exception as exc:  # noqa: BLE001 - teardown must not mask the original error
        log_step(_log, "driver.quit_failed", error=f"{type(exc).__name__}: {exc}")
    else:
        log_step(_log, "driver.quit")
