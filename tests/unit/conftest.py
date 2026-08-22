"""Shared fixtures and safety rails for the unit suite.

``CLAUDE.md`` requires the unit suite to pass with no browser installed and no network.
The autouse fixture below enforces that: ``webdriver-manager`` is stubbed out for every
unit test, so an accidental real driver download fails fast instead of hanging on a
socket. Tests that exercise the fallback path simply patch over the stub.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

#: Path handed back by the stubbed driver manager.
FAKE_DRIVER_PATH = "/tmp/fake-driver-binary"


@pytest.fixture(autouse=True)
def no_real_driver_downloads(mocker: Any) -> None:
    """Stub ``webdriver-manager`` so no unit test can reach the network.

    Args:
        mocker: The ``pytest-mock`` fixture.
    """
    for factory in ("_chrome_manager", "_edge_manager"):
        mocker.patch(
            f"autopilot.core.driver.{factory}",
            return_value=MagicMock(install=MagicMock(return_value=FAKE_DRIVER_PATH)),
        )
