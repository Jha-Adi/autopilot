"""Unit tests for the retry decorator.

``time.sleep`` is patched in every test that can reach it, so the suite never actually
waits. A retry test that really sleeps is a retry test nobody runs.
"""

from __future__ import annotations

import random
from typing import Any
from unittest.mock import MagicMock

import pytest
from selenium.common.exceptions import (
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)

from autopilot.core.config import Config, RetryConfig
from autopilot.core.exceptions import ElementNotFoundError, FlowError
from autopilot.core.retry import (
    RETRYABLE_EXCEPTIONS,
    compute_delay,
    retry,
    retry_from_config,
)


@pytest.fixture()
def no_sleep(mocker: Any) -> MagicMock:
    """Patch ``time.sleep`` inside the retry module and return the mock."""
    return mocker.patch("autopilot.core.retry.time.sleep")


class TestComputeDelay:
    """The backoff curve is the whole point of the decorator."""

    def test_delays_grow_exponentially(self) -> None:
        delays = [compute_delay(n, base_delay=1.0, max_delay=100.0, jitter=0) for n in (1, 2, 3, 4)]

        assert delays == [1.0, 2.0, 4.0, 8.0]

    def test_delay_is_capped_at_max_delay(self) -> None:
        delays = [compute_delay(n, base_delay=1.0, max_delay=5.0, jitter=0) for n in range(1, 8)]

        assert max(delays) == 5.0
        assert delays[-1] == 5.0

    def test_jitter_stays_within_bounds(self) -> None:
        rng = random.Random(1234)

        for _ in range(200):
            delay = compute_delay(3, base_delay=1.0, max_delay=100.0, jitter=0.1, rng=rng)
            assert 4.0 <= delay <= 4.4

    def test_zero_jitter_is_deterministic(self) -> None:
        assert compute_delay(2, 0.5, 8.0, jitter=0) == 1.0


class TestRetryBehaviour:
    """Retry the transient, propagate the permanent."""

    def test_success_on_the_first_try_does_not_sleep(self, no_sleep: MagicMock) -> None:
        calls = []

        @retry(attempts=3)
        def works() -> str:
            calls.append(1)
            return "ok"

        assert works() == "ok"
        assert len(calls) == 1
        no_sleep.assert_not_called()

    def test_retries_then_succeeds(self, no_sleep: MagicMock) -> None:
        attempts = []

        @retry(attempts=3, base_delay=0.1)
        def flaky() -> str:
            attempts.append(1)
            if len(attempts) < 3:
                raise StaleElementReferenceException("stale")
            return "recovered"

        assert flaky() == "recovered"
        assert len(attempts) == 3
        assert no_sleep.call_count == 2

    @pytest.mark.parametrize(
        "exception",
        [
            TimeoutException("timed out"),
            StaleElementReferenceException("stale"),
            WebDriverException("driver died"),
            ElementNotFoundError(("id", "x"), 5),
        ],
    )
    def test_every_retryable_exception_is_retried(
        self, exception: Exception, no_sleep: MagicMock
    ) -> None:
        attempts = []

        @retry(attempts=2, base_delay=0.01)
        def always_fails() -> None:
            attempts.append(1)
            raise exception

        with pytest.raises(type(exception)):
            always_fails()

        assert len(attempts) == 2

    def test_gives_up_after_attempts(self, no_sleep: MagicMock) -> None:
        attempts = []

        @retry(attempts=4, base_delay=0.01)
        def always_fails() -> None:
            attempts.append(1)
            raise TimeoutException("nope")

        with pytest.raises(TimeoutException):
            always_fails()

        assert len(attempts) == 4
        assert no_sleep.call_count == 3

    def test_reraises_the_original_exception_object(self, no_sleep: MagicMock) -> None:
        original = TimeoutException("the original message")

        @retry(attempts=2, base_delay=0.01)
        def always_fails() -> None:
            raise original

        with pytest.raises(TimeoutException) as excinfo:
            always_fails()

        assert excinfo.value is original

    def test_non_retryable_exception_propagates_immediately(self, no_sleep: MagicMock) -> None:
        attempts = []

        @retry(attempts=5, base_delay=0.01)
        def raises_value_error() -> None:
            attempts.append(1)
            raise ValueError("permanent")

        with pytest.raises(ValueError, match="permanent"):
            raises_value_error()

        assert len(attempts) == 1
        no_sleep.assert_not_called()

    def test_flow_error_is_not_retried(self, no_sleep: MagicMock) -> None:
        attempts = []

        @retry(attempts=3, base_delay=0.01)
        def business_failure() -> None:
            attempts.append(1)
            raise FlowError("no confirmation", flow="purchase")

        with pytest.raises(FlowError):
            business_failure()

        assert len(attempts) == 1

    def test_single_attempt_disables_retrying(self, no_sleep: MagicMock) -> None:
        attempts = []

        @retry(attempts=1)
        def always_fails() -> None:
            attempts.append(1)
            raise TimeoutException("nope")

        with pytest.raises(TimeoutException):
            always_fails()

        assert len(attempts) == 1
        no_sleep.assert_not_called()

    def test_zero_attempts_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="at least 1"):
            retry(attempts=0)

    def test_custom_exception_list_is_honoured(self, no_sleep: MagicMock) -> None:
        attempts = []

        @retry(attempts=3, base_delay=0.01, exceptions=(KeyError,))
        def raises_key_error() -> None:
            attempts.append(1)
            raise KeyError("missing")

        with pytest.raises(KeyError):
            raises_key_error()

        assert len(attempts) == 3


class TestDelaysUsed:
    """The decorator must actually apply the computed backoff."""

    def test_sleeps_grow_exponentially(self, no_sleep: MagicMock) -> None:
        @retry(attempts=4, base_delay=1.0, max_delay=100.0, jitter=0)
        def always_fails() -> None:
            raise TimeoutException("nope")

        with pytest.raises(TimeoutException):
            always_fails()

        assert [call.args[0] for call in no_sleep.call_args_list] == [1.0, 2.0, 4.0]

    def test_sleeps_are_capped(self, no_sleep: MagicMock) -> None:
        @retry(attempts=6, base_delay=1.0, max_delay=3.0, jitter=0)
        def always_fails() -> None:
            raise TimeoutException("nope")

        with pytest.raises(TimeoutException):
            always_fails()

        assert [call.args[0] for call in no_sleep.call_args_list] == [1.0, 2.0, 3.0, 3.0, 3.0]


class TestDecoratorMechanics:
    """The decorator must be transparent to everything that inspects it."""

    def test_preserves_metadata(self) -> None:
        @retry()
        def documented(a: int, b: str = "x") -> str:
            """A docstring that must survive."""
            return f"{a}{b}"

        assert documented.__name__ == "documented"
        assert documented.__doc__ == "A docstring that must survive."

    def test_arguments_are_passed_through(self, no_sleep: MagicMock) -> None:
        @retry(attempts=2)
        def add(a: int, b: int = 0, *, c: int = 0) -> int:
            return a + b + c

        assert add(1, 2, c=3) == 6

    def test_works_on_methods(self, no_sleep: MagicMock) -> None:
        class Page:
            def __init__(self) -> None:
                self.calls = 0

            @retry(attempts=3, base_delay=0.01)
            def click(self) -> str:
                self.calls += 1
                if self.calls < 2:
                    raise StaleElementReferenceException("stale")
                return "clicked"

        page = Page()

        assert page.click() == "clicked"
        assert page.calls == 2

    def test_retryable_set_covers_the_documented_exceptions(self) -> None:
        assert TimeoutException in RETRYABLE_EXCEPTIONS
        assert StaleElementReferenceException in RETRYABLE_EXCEPTIONS
        assert WebDriverException in RETRYABLE_EXCEPTIONS
        assert ElementNotFoundError in RETRYABLE_EXCEPTIONS


class TestRetryFromConfig:
    """The policy comes from configuration, not from magic numbers at call sites."""

    def test_uses_the_configured_attempts(self, no_sleep: MagicMock) -> None:
        config = Config(retry=RetryConfig(attempts=5, base_delay=0.01, jitter=0))
        attempts = []

        @retry_from_config(config)
        def always_fails() -> None:
            attempts.append(1)
            raise TimeoutException("nope")

        with pytest.raises(TimeoutException):
            always_fails()

        assert len(attempts) == 5

    def test_uses_the_configured_backoff(self, no_sleep: MagicMock) -> None:
        config = Config(retry=RetryConfig(attempts=3, base_delay=2.0, max_delay=50.0, jitter=0))

        @retry_from_config(config)
        def always_fails() -> None:
            raise TimeoutException("nope")

        with pytest.raises(TimeoutException):
            always_fails()

        assert [call.args[0] for call in no_sleep.call_args_list] == [2.0, 4.0]


class TestSleepIsIsolated:
    """CLAUDE.md section 4: this is the only module allowed to sleep."""

    def test_sleep_only_appears_in_the_two_allowed_modules(self) -> None:
        from tests.audit import SOURCE_ROOT, find_sleep_calls

        allowed = {SOURCE_ROOT / "core" / "retry.py", SOURCE_ROOT / "core" / "politeness.py"}
        offenders = [v for v in find_sleep_calls() if v.path not in allowed]

        assert offenders == [], f"sleep found outside the allowed modules: {offenders}"

    def test_the_sleep_is_in_the_backoff_path(self) -> None:
        from tests.audit import SOURCE_ROOT, find_sleep_calls

        sleeps = [v for v in find_sleep_calls() if v.path == SOURCE_ROOT / "core" / "retry.py"]

        assert len(sleeps) == 1, f"expected exactly one sleep in retry.py, found {sleeps}"
