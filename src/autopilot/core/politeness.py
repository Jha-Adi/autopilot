"""Being a well-behaved bot.

Two obligations, both owed to the site being automated rather than to our own code:

* **Rate limiting** - do not hammer a free demo site faster than a human would.
* **robots.txt** - do not fetch a path the operator has asked crawlers to leave alone.

This module is the second of the two places in AutoPilot allowed to call ``time.sleep``
(see ``CLAUDE.md`` section 4). The sleep here is not synchronisation: it is not waiting for
the page to be ready, it is waiting because we said we would not ask again this soon.
"""

from __future__ import annotations

import time
import urllib.error
import urllib.robotparser
from typing import Callable
from urllib.parse import urlparse, urlunparse

from autopilot.core.config import Config
from autopilot.core.exceptions import FlowError
from autopilot.core.logging import get_logger, log_step

_log = get_logger(__name__)


class RateLimiter:
    """Enforce a minimum interval between requests.

    Only the *remaining* time is slept, so a step that already took longer than the
    interval costs nothing extra.

    Args:
        min_interval: Minimum seconds between successive requests. ``0`` disables it.
        clock: Monotonic clock, injectable for tests.
        sleeper: Sleep function, injectable for tests.
    """

    def __init__(
        self,
        min_interval: float,
        clock: Callable[[], float] | None = None,
        sleeper: Callable[[float], None] | None = None,
    ) -> None:
        """Store the interval and the injectable time functions."""
        self._min_interval = max(0.0, min_interval)
        self._clock = clock or time.monotonic
        self._sleeper = sleeper or time.sleep
        self._last_request: float | None = None

    @property
    def min_interval(self) -> float:
        """Minimum seconds between successive requests."""
        return self._min_interval

    def wait(self) -> float:
        """Block until the minimum interval since the last request has elapsed.

        Returns:
            The number of seconds actually slept, which is ``0`` when no wait was needed.
        """
        now = self._clock()
        if self._min_interval <= 0 or self._last_request is None:
            self._last_request = now
            return 0.0

        elapsed = now - self._last_request
        remaining = self._min_interval - elapsed
        if remaining <= 0:
            self._last_request = now
            return 0.0

        # Rate limiting, not synchronisation: we are pacing our own requests, not
        # guessing how long the page needs. See the module docstring.
        self._sleeper(remaining)
        self._last_request = self._clock()
        return remaining


class RobotsPolicy:
    """Consult ``robots.txt`` before fetching a URL.

    The parser is cached per host, so a 50-page catalogue walk fetches ``robots.txt``
    exactly once. A host whose ``robots.txt`` cannot be fetched is treated as permissive,
    which matches the convention every mainstream crawler follows: an unreachable
    ``robots.txt`` is not a disallow.

    Args:
        user_agent: The agent string rules are evaluated against.
        enabled: Whether to consult ``robots.txt`` at all.
    """

    def __init__(self, user_agent: str = "*", enabled: bool = True) -> None:
        """Store the policy settings and prepare the per-host cache."""
        self._user_agent = user_agent
        self._enabled = enabled
        self._parsers: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    @property
    def enabled(self) -> bool:
        """Whether this policy consults ``robots.txt``."""
        return self._enabled

    def allows(self, url: str) -> bool:
        """Return whether ``url`` may be fetched.

        Args:
            url: The absolute URL about to be requested.

        Returns:
            ``True`` when the fetch is permitted, or when the policy is disabled or
            ``robots.txt`` could not be read.
        """
        if not self._enabled:
            return True

        parser = self._parser_for(url)
        if parser is None:
            return True
        return parser.can_fetch(self._user_agent, url)

    def check(self, url: str) -> None:
        """Raise if ``url`` is disallowed by ``robots.txt``.

        Args:
            url: The absolute URL about to be requested.

        Raises:
            FlowError: If the site's ``robots.txt`` disallows this path.
        """
        if not self.allows(url):
            raise FlowError(
                f"robots.txt disallows fetching {url} for user agent {self._user_agent!r}",
                flow="politeness",
                step="robots",
            )

    def _parser_for(self, url: str) -> urllib.robotparser.RobotFileParser | None:
        """Return the cached parser for a URL's host, fetching it on first use.

        Args:
            url: Any URL on the host.

        Returns:
            The parser, or ``None`` when ``robots.txt`` could not be read.
        """
        parts = urlparse(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin in self._parsers:
            return self._parsers[origin]

        robots_url = urlunparse((parts.scheme, parts.netloc, "/robots.txt", "", "", ""))
        parser = urllib.robotparser.RobotFileParser()
        parser.set_url(robots_url)
        try:
            parser.read()
        except (urllib.error.URLError, OSError, ValueError) as exc:
            # An unreachable robots.txt is not a disallow - that is the convention every
            # mainstream crawler follows, and the alternative would make the bot fail
            # closed on any transient network blip.
            log_step(
                _log,
                "robots.unreadable",
                level=30,
                url=robots_url,
                error=f"{type(exc).__name__}: {exc}",
            )
            self._parsers[origin] = None
            return None

        log_step(_log, "robots.loaded", url=robots_url)
        self._parsers[origin] = parser
        return parser


class Politeness:
    """Rate limiting and robots policy, bundled for the page layer.

    Args:
        config: Run configuration supplying the ``politeness`` section.
        limiter: Rate limiter override, injectable for tests.
        robots: Robots policy override, injectable for tests.
    """

    def __init__(
        self,
        config: Config,
        limiter: RateLimiter | None = None,
        robots: RobotsPolicy | None = None,
    ) -> None:
        """Build the limiter and robots policy from configuration."""
        settings = config.politeness
        self.limiter = limiter or RateLimiter(settings.request_delay)
        self.robots = robots or RobotsPolicy(
            user_agent=settings.user_agent_contact,
            enabled=settings.respect_robots,
        )

    def before_navigation(self, url: str) -> None:
        """Check robots and apply the rate limit, in that order.

        Robots is checked first so a disallowed URL fails immediately instead of after a
        pointless wait.

        Args:
            url: The absolute URL about to be loaded.

        Raises:
            FlowError: If ``robots.txt`` disallows the URL.
        """
        self.robots.check(url)
        slept = self.limiter.wait()
        if slept:
            log_step(_log, "politeness.throttled", seconds=round(slept, 3), url=url)
