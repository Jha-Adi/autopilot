"""AutoPilot — a Selenium browser-automation bot.

The package is organised so that only :mod:`autopilot.core.driver` ever creates a
WebDriver, only :mod:`autopilot.pages` ever touches one, and flows compose page objects
into business tasks.
"""

from __future__ import annotations

__version__ = "0.1.0"

__all__ = ["__version__"]
