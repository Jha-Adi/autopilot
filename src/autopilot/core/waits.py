"""Explicit waits.

Every synchronisation point in AutoPilot goes through this module. That is the whole
point: if no call site ever constructs a :class:`~selenium.webdriver.support.ui.WebDriverWait`
itself, then no call site can quietly reach for ``time.sleep`` when a wait is awkward to
express, and a grep for ``time.sleep`` outside ``core/retry.py`` is a reliable audit.

Each helper raises :class:`~autopilot.core.exceptions.ElementNotFoundError` naming the
locator and the condition, because ``TimeoutException: Message:`` with an empty body is
the least useful failure a browser test can produce.
"""

from __future__ import annotations

from typing import Any, Callable, TypeAlias, TypeVar, cast

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support import expected_conditions as ec
from selenium.webdriver.support.ui import WebDriverWait

from autopilot.core.config import Config
from autopilot.core.exceptions import ElementNotFoundError

#: A Selenium locator: the ``By`` strategy plus its selector.
Locator: TypeAlias = tuple[str, str]

T = TypeVar("T")


class WaitHelper:
    """Typed wrapper around Selenium's explicit waits.

    Args:
        driver: The driver to poll.
        config: Run configuration supplying the default timeout and poll frequency.
    """

    def __init__(self, driver: WebDriver, config: Config) -> None:
        """Store the driver and the wait tuning."""
        self._driver = driver
        self._default_timeout = config.waits.default_timeout
        self._poll_frequency = config.waits.poll_frequency

    @property
    def default_timeout(self) -> float:
        """Seconds a wait polls before giving up, when no override is passed."""
        return self._default_timeout

    def until(
        self,
        condition: Callable[[Any], T],
        *,
        locator: Any = None,
        description: str = "condition",
        timeout: float | None = None,
    ) -> T:
        """Poll ``condition`` until it returns a truthy value.

        This is the single place a :class:`WebDriverWait` is constructed. Every other
        method here is a thin, well-named front for it.

        Args:
            condition: An expected condition callable taking the driver.
            locator: Locator to name in the failure message, when there is one.
            description: Human-readable name of the condition, used in the failure message.
            timeout: Override for the configured default timeout.

        Returns:
            Whatever the condition returned.

        Raises:
            ElementNotFoundError: If the condition never became truthy in time.
        """
        effective_timeout = self._default_timeout if timeout is None else timeout
        wait: WebDriverWait[WebDriver] = WebDriverWait(
            self._driver, effective_timeout, poll_frequency=self._poll_frequency
        )
        try:
            return wait.until(condition)
        except TimeoutException as exc:
            raise ElementNotFoundError(locator, effective_timeout, condition=description) from exc

    def _element(
        self,
        condition: Callable[[Any], Any],
        locator: Locator,
        description: str,
        timeout: float | None,
    ) -> WebElement:
        """Wait for a condition that yields a single element.

        Selenium types several conditions as returning ``WebElement | Literal[False]``,
        because they return ``False`` on the polls where the element is not ready yet.
        :meth:`until` only ever returns the *truthy* result, so the ``False`` arm cannot
        reach a caller. Narrowing it once here keeps that reasoning in one place instead
        of scattering casts across every helper.

        Args:
            condition: The expected condition to poll.
            locator: Locator named in the failure message.
            description: Name of the condition, used in the failure message.
            timeout: Override for the configured default timeout.

        Returns:
            The located element.
        """
        return cast(
            WebElement,
            self.until(condition, locator=locator, description=description, timeout=timeout),
        )

    def _elements(
        self,
        condition: Callable[[Any], Any],
        locator: Locator,
        description: str,
        timeout: float | None,
    ) -> list[WebElement]:
        """Wait for a condition that yields a list of elements.

        See :meth:`_element` for why the narrowing is safe.

        Args:
            condition: The expected condition to poll.
            locator: Locator named in the failure message.
            description: Name of the condition, used in the failure message.
            timeout: Override for the configured default timeout.

        Returns:
            The located elements.
        """
        return cast(
            list[WebElement],
            self.until(condition, locator=locator, description=description, timeout=timeout),
        )

    def present(self, locator: Locator, timeout: float | None = None) -> WebElement:
        """Wait for an element to exist in the DOM.

        Args:
            locator: The element's locator.
            timeout: Override for the configured default timeout.

        Returns:
            The located element.
        """
        return self.until(
            ec.presence_of_element_located(locator),
            locator=locator,
            description="presence",
            timeout=timeout,
        )

    def visible(self, locator: Locator, timeout: float | None = None) -> WebElement:
        """Wait for an element to exist and be displayed.

        Args:
            locator: The element's locator.
            timeout: Override for the configured default timeout.

        Returns:
            The visible element.
        """
        return self._element(
            ec.visibility_of_element_located(locator), locator, "visibility", timeout
        )

    def all_present(self, locator: Locator, timeout: float | None = None) -> list[WebElement]:
        """Wait for at least one matching element and return every match.

        Args:
            locator: The elements' locator.
            timeout: Override for the configured default timeout.

        Returns:
            Every matching element.
        """
        return self.until(
            ec.presence_of_all_elements_located(locator),
            locator=locator,
            description="presence of all",
            timeout=timeout,
        )

    def all_visible(self, locator: Locator, timeout: float | None = None) -> list[WebElement]:
        """Wait for every matching element to be displayed.

        Args:
            locator: The elements' locator.
            timeout: Override for the configured default timeout.

        Returns:
            Every visible matching element.
        """
        return self._elements(
            ec.visibility_of_all_elements_located(locator), locator, "visibility of all", timeout
        )

    def clickable(self, locator: Locator, timeout: float | None = None) -> WebElement:
        """Wait for an element to be visible and enabled.

        Args:
            locator: The element's locator.
            timeout: Override for the configured default timeout.

        Returns:
            The clickable element.
        """
        return self._element(ec.element_to_be_clickable(locator), locator, "clickability", timeout)

    def invisible(self, locator: Locator, timeout: float | None = None) -> bool:
        """Wait for an element to become invisible or leave the DOM.

        Args:
            locator: The element's locator.
            timeout: Override for the configured default timeout.

        Returns:
            ``True`` once the element is gone.
        """
        return bool(
            self.until(
                ec.invisibility_of_element_located(locator),
                locator=locator,
                description="invisibility",
                timeout=timeout,
            )
        )

    def text_in(self, locator: Locator, text: str, timeout: float | None = None) -> bool:
        """Wait for an element's text to contain ``text``.

        Args:
            locator: The element's locator.
            text: The substring to wait for.
            timeout: Override for the configured default timeout.

        Returns:
            ``True`` once the text is present.
        """
        return bool(
            self.until(
                ec.text_to_be_present_in_element(locator, text),
                locator=locator,
                description=f"text {text!r}",
                timeout=timeout,
            )
        )

    def title_contains(self, fragment: str, timeout: float | None = None) -> bool:
        """Wait for the page title to contain ``fragment``.

        Args:
            fragment: The substring to wait for.
            timeout: Override for the configured default timeout.

        Returns:
            ``True`` once the title matches.
        """
        return bool(
            self.until(
                ec.title_contains(fragment),
                description=f"title containing {fragment!r}",
                timeout=timeout,
            )
        )

    def url_contains(self, fragment: str, timeout: float | None = None) -> bool:
        """Wait for the current URL to contain ``fragment``.

        Args:
            fragment: The substring to wait for.
            timeout: Override for the configured default timeout.

        Returns:
            ``True`` once the URL matches.
        """
        return bool(
            self.until(
                ec.url_contains(fragment),
                description=f"url containing {fragment!r}",
                timeout=timeout,
            )
        )

    def stale(self, element: WebElement, timeout: float | None = None) -> bool:
        """Wait for an element reference to go stale.

        This is how you wait out a page transition without guessing at a sleep: grab an
        element from the old page, trigger the navigation, then wait for that reference to
        become stale.

        Args:
            element: An element from the page being replaced.
            timeout: Override for the configured default timeout.

        Returns:
            ``True`` once the reference is stale.
        """
        return bool(
            self.until(
                ec.staleness_of(element),
                description="staleness",
                timeout=timeout,
            )
        )

    def frame_and_switch(self, locator: Locator, timeout: float | None = None) -> bool:
        """Wait for a frame to be available and switch the driver into it.

        Args:
            locator: The frame's locator.
            timeout: Override for the configured default timeout.

        Returns:
            ``True`` once the driver is inside the frame.
        """
        return bool(
            self.until(
                ec.frame_to_be_available_and_switch_to_it(locator),
                locator=locator,
                description="frame availability",
                timeout=timeout,
            )
        )

    def alert(self, timeout: float | None = None) -> Any:
        """Wait for a JavaScript alert to appear.

        Args:
            timeout: Override for the configured default timeout.

        Returns:
            The alert handle.
        """
        return self.until(
            ec.alert_is_present(),
            description="alert",
            timeout=timeout,
        )

    def custom(
        self,
        condition: Callable[[Any], T],
        description: str = "custom condition",
        timeout: float | None = None,
    ) -> T:
        """Wait on a caller-supplied condition.

        The escape hatch for the rare page that none of the standard conditions describe.
        It still goes through :meth:`until`, so it still fails with a named error rather
        than a bare timeout.

        Args:
            condition: A callable taking the driver and returning a truthy value.
            description: Name used in the failure message.
            timeout: Override for the configured default timeout.

        Returns:
            Whatever the condition returned.
        """
        return self.until(condition, description=description, timeout=timeout)
