"""Fixtures for the end-to-end suite.

These tests drive a real headless browser against real third-party sites. Two consequences
shape everything here:

* **They skip rather than fail when no browser is installed.** A developer without Chrome
  should still be able to run the whole unit suite and get a green build; being told that
  35 tests "failed" because they have no browser teaches them to ignore red.
* **They are rate limited.** These are free demo sites run by people who did not have to
  publish them. The politeness settings are deliberately more conservative here than the
  defaults.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from autopilot.core.config import (
    BrowserConfig,
    Config,
    PathsConfig,
    PolitenessConfig,
    RetryConfig,
    WaitsConfig,
)
from autopilot.core.context import RunContext

#: Executables that indicate a usable Chromium-family browser is installed.
CHROME_BINARIES = (
    "chrome",
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
)

#: Windows install locations that ``shutil.which`` will not find.
WINDOWS_CHROME_PATHS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)

#: Edge locations, used when ``AUTOPILOT_BROWSER__NAME=edge``.
EDGE_BINARIES = ("msedge", "microsoft-edge", "microsoft-edge-stable")
WINDOWS_EDGE_PATHS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)


def find_browser(name: str = "chrome") -> str | None:
    """Locate an installed browser binary.

    Args:
        name: ``"chrome"`` or ``"edge"``.

    Returns:
        The path to the binary, or ``None`` when none is installed.
    """
    if name == "edge":
        candidates, windows_paths = EDGE_BINARIES, WINDOWS_EDGE_PATHS
    else:
        candidates, windows_paths = CHROME_BINARIES, WINDOWS_CHROME_PATHS

    for candidate in candidates:
        found = shutil.which(candidate)
        if found:
            return found
    for path in windows_paths:
        if Path(path).is_file():
            return path
    return None


@pytest.fixture(scope="session")
def browser_name() -> str:
    """Which browser the e2e suite should drive.

    Returns:
        ``"chrome"`` unless ``AUTOPILOT_BROWSER__NAME`` says otherwise.
    """
    import os

    return os.environ.get("AUTOPILOT_BROWSER__NAME", "chrome").lower()


@pytest.fixture(scope="session", autouse=True)
def require_browser(browser_name: str) -> None:
    """Skip the whole e2e suite when no browser is installed.

    Args:
        browser_name: The browser the suite wants to drive.
    """
    if find_browser(browser_name) is None:
        pytest.skip(
            f"no {browser_name} installation found; "
            "install one or set AUTOPILOT_BROWSER__NAME to a browser you have",
            allow_module_level=True,
        )


@pytest.fixture(scope="session")
def e2e_config(tmp_path_factory: pytest.TempPathFactory, browser_name: str) -> Config:
    """Configuration for end-to-end runs.

    Timeouts are longer and the request delay larger than the shipped defaults: these
    tests cross the public internet to sites nobody is paying to keep fast.

    Args:
        tmp_path_factory: pytest's session-scoped temporary directory factory.
        browser_name: The browser to drive.

    Returns:
        The end-to-end configuration.
    """
    root = tmp_path_factory.mktemp("e2e")
    return Config(
        browser=BrowserConfig(
            name=browser_name,
            headless=True,
            window_size=(1920, 1080),
            download_dir=root / "downloads",
            page_load_timeout=60,
        ),
        waits=WaitsConfig(default_timeout=20, poll_frequency=0.25),
        retry=RetryConfig(attempts=2, base_delay=1.0, max_delay=5.0),
        paths=PathsConfig(
            artifacts=Path("artifacts/screenshots"),
            reports=root / "reports",
            database_url=f"sqlite:///{(root / 'e2e.db').as_posix()}",
        ),
        politeness=PolitenessConfig(request_delay=1.0, respect_robots=True),
        flows={
            "login": {"base_url": "https://www.saucedemo.com"},
            "purchase": {"base_url": "https://www.saucedemo.com", "item_count": 2},
            "scrape": {"base_url": "https://books.toscrape.com", "max_pages": 2},
        },
    )


@pytest.fixture()
def run_context(e2e_config: Config) -> Iterator[RunContext]:
    """Yield an active run context with a real browser.

    Args:
        e2e_config: The end-to-end configuration.

    Yields:
        The active :class:`RunContext`; its driver is quit when the test finishes.
    """
    with RunContext(e2e_config) as ctx:
        yield ctx


@pytest.fixture(scope="session")
def credentials() -> dict[str, Any]:
    """saucedemo's public demo credentials.

    These are published on the site's own login page. They still come through the
    environment first, so the same code path is exercised as in production.

    Returns:
        A username and password.
    """
    import os

    return {
        "username": os.environ.get("SAUCEDEMO_USERNAME", "standard_user"),
        "password": os.environ.get("SAUCEDEMO_PASSWORD", "secret_sauce"),
    }
