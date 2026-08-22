"""Retry with exponential backoff.

Browser automation fails transiently for reasons that have nothing to do with the code
under test: a slow render, a re-attached DOM node, a driver that briefly stops answering.
Retrying those is not papering over a bug, it is acknowledging that the browser is a
concurrent system.

**This module contains the only ``time.sleep`` in AutoPilot.** It is used to space out
retry attempts, never to wait for the page - that is always an explicit wait. The audit in
``tests/unit/test_conventions.py`` enforces the distinction.
"""

from __future__ import annotations

import functools
import random
import time
from typing import Any, Callable, Final, Iterable, TypeVar, cast

from selenium.common.exceptions import (
    ElementClickInterceptedException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)

from autopilot.core.exceptions import ElementNotFoundError
from autopilot.core.logging import get_logger, log_step

_log = get_logger(__name__)

F = TypeVar("F", bound=Callable[..., Any])

#: Failures that are worth another attempt.
#:
#: ``WebDriverException`` is the base of most Selenium errors and so is deliberately broad;
#: a genuinely permanent failure still costs only ``attempts`` tries before it surfaces
#: unchanged.
RETRYABLE_EXCEPTIONS: Final[tuple[type[BaseException], ...]] = (
    TimeoutException,
    StaleElementReferenceException,
    ElementClickInterceptedException,
    WebDriverException,
    ElementNotFoundError,
)


def compute_delay(
    attempt: int,
    base_delay: float,
    max_delay: float,
    jitter: float,
    rng: random.Random | None = None,
) -> float:
    """Return the backoff delay before ``attempt``.

    The delay doubles per attempt and is capped at ``max_delay``, then has uniform jitter
    added. Jitter matters when several jobs retry in lockstep: without it they re-collide
    on exactly the same schedule.

    Args:
        attempt: 1-based number of the attempt that just failed.
        base_delay: Seconds before the first retry.
        max_delay: Ceiling on the exponential part of the delay.
        jitter: Fraction of the delay added as uniform random noise.
        rng: Random source, injectable so tests are deterministic.

    Returns:
        Seconds to wait before the next attempt.
    """
    # 2.0 rather than 2: int ** int is typed as Any (a negative exponent yields a
    # float), which would silently widen this function's return type.
    exponential = base_delay * (2.0 ** (attempt - 1))
    capped = min(exponential, max_delay)
    if jitter <= 0:
        return capped
    source = rng or random
    return capped + source.uniform(0, capped * jitter)


def retry(
    attempts: int = 3,
    base_delay: float = 0.5,
    max_delay: float = 8.0,
    jitter: float = 0.1,
    exceptions: Iterable[type[BaseException]] = RETRYABLE_EXCEPTIONS,
    rng: random.Random | None = None,
) -> Callable[[F], F]:
    """Retry the wrapped callable on transient browser failures.

    Works on plain functions and on methods alike, and preserves the wrapped callable's
    name, docstring and signature metadata.

    Args:
        attempts: Total attempts including the first. ``1`` disables retrying.
        base_delay: Seconds before the first retry.
        max_delay: Ceiling on the exponential delay.
        jitter: Fraction of the delay added as uniform random noise.
        exceptions: Exception types worth retrying. Anything else propagates immediately.
        rng: Random source for the jitter, injectable for deterministic tests.

    Returns:
        A decorator.

    Raises:
        ValueError: If ``attempts`` is less than 1.
    """
    if attempts < 1:
        raise ValueError(f"attempts must be at least 1, got {attempts}")

    retryable = tuple(exceptions)

    def decorator(func: F) -> F:
        """Wrap ``func`` in the retry loop."""

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            """Call the wrapped function, retrying transient failures."""
            last_exception: BaseException | None = None

            for attempt in range(1, attempts + 1):
                try:
                    return func(*args, **kwargs)
                except retryable as exc:
                    last_exception = exc
                    if attempt == attempts:
                        log_step(
                            _log,
                            "retry.exhausted",
                            level=40,
                            target=func.__qualname__,
                            attempts=attempts,
                            error=f"{type(exc).__name__}: {exc}",
                        )
                        raise
                    delay = compute_delay(attempt, base_delay, max_delay, jitter, rng)
                    log_step(
                        _log,
                        "retry.attempt_failed",
                        level=30,
                        target=func.__qualname__,
                        attempt=attempt,
                        of=attempts,
                        delay=round(delay, 3),
                        error=f"{type(exc).__name__}: {exc}",
                    )
                    # The only sleep in AutoPilot: spacing out retries, never waiting
                    # for the page. See the module docstring.
                    time.sleep(delay)

            # Unreachable: the loop either returns or re-raises on the final attempt.
            raise cast(BaseException, last_exception)

        return cast(F, wrapper)

    return decorator


def retry_from_config(config: Any) -> Callable[[F], F]:
    """Build a :func:`retry` decorator from a run configuration.

    Args:
        config: A :class:`~autopilot.core.config.Config` whose ``retry`` section supplies
            the policy.

    Returns:
        A decorator configured from ``config.retry``.
    """
    policy = config.retry
    return retry(
        attempts=policy.attempts,
        base_delay=policy.base_delay,
        max_delay=policy.max_delay,
        jitter=policy.jitter,
    )
