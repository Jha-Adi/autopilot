"""The Page Object base class.

Why the Page Object Model exists at all: a selector is the least stable thing in a browser
test. When a page changes, exactly one file should need editing. Putting every locator in
one class per page - and forbidding ``find_element`` anywhere else - is what makes that
true. Flows then read as business steps rather than as CSS.

Every subclass declares its locators as class constants and inherits the interaction
vocabulary below. No subclass reaches past these methods to the raw driver.
"""

from __future__ import annotations

from abc import ABC
from pathlib import Path
from typing import Any, TypeAlias
from urllib.parse import urlencode, urljoin

from selenium.common.exceptions import (
    NoSuchElementException,
    StaleElementReferenceException,
    WebDriverException,
)
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement
from selenium.webdriver.support.ui import Select

from autopilot.core.config import Config
from autopilot.core.exceptions import ElementNotFoundError, FlowError
from autopilot.core.logging import get_logger, log_step
from autopilot.core.politeness import Politeness
from autopilot.core.waits import WaitHelper

#: A Selenium locator: the ``By`` strategy plus its selector.
Locator: TypeAlias = tuple[str, str]

_log = get_logger(__name__)


class BasePage(ABC):
    """Common behaviour for every page object.

    Subclasses set :attr:`BASE_URL` and :attr:`PATH` and declare their locators as
    class-level constants::

        class LoginPage(BasePage):
            BASE_URL = "https://www.saucedemo.com"
            PATH = "/"
            USERNAME: Locator = (By.ID, "user-name")

    Args:
        driver: The WebDriver for this run. Page objects never create one.
        config: Run configuration, supplying wait tuning and politeness settings.
        politeness: Politeness policy override, injectable for tests.

    Attributes:
        BASE_URL: Origin of the site this page belongs to.
        PATH: Path of this page relative to :attr:`BASE_URL`.
    """

    BASE_URL: str = ""
    PATH: str = ""

    def __init__(
        self,
        driver: WebDriver,
        config: Config,
        politeness: Politeness | None = None,
    ) -> None:
        """Bind the driver and build this page's wait helper."""
        self.driver = driver
        self.config = config
        self.wait = WaitHelper(driver, config)
        self.politeness = politeness or Politeness(config)

    # ----------------------------------------------------------------- navigation

    def url_for(self, path: str | None = None, **query: Any) -> str:
        """Build an absolute URL for this page.

        Args:
            path: Path override. Defaults to :attr:`PATH`.
            **query: Query-string parameters.

        Returns:
            The absolute URL.
        """
        target = urljoin(self.BASE_URL.rstrip("/") + "/", (path or self.PATH).lstrip("/"))
        if query:
            target = f"{target}?{urlencode(query)}"
        return target

    def open(self, path: str | None = None, **query: Any) -> BasePage:
        """Navigate to this page.

        Args:
            path: Path override. Defaults to :attr:`PATH`.
            **query: Query-string parameters.

        Returns:
            This page, so navigation can be chained.

        Raises:
            FlowError: If ``robots.txt`` disallows the URL.
        """
        target = self.url_for(path, **query)
        self.politeness.before_navigation(target)
        log_step(_log, "page.open", page=type(self).__name__, url=target)
        self.driver.get(target)
        return self

    @property
    def current_url(self) -> str:
        """The browser's current URL."""
        return self.driver.current_url

    @property
    def page_title(self) -> str:
        """The browser tab title.

        Named ``page_title`` rather than ``title`` so that a page object is free to expose
        its own content title - a product's name, say - as ``title()`` without silently
        shadowing a property and returning a bound method to a surprised caller.
        """
        return self.driver.title

    @property
    def page_source(self) -> str:
        """The current page's full HTML source."""
        return self.driver.page_source

    # ------------------------------------------------------------------- locating

    def wait_for(self, locator: Locator, timeout: float | None = None) -> WebElement:
        """Wait for an element to be present and return it.

        Args:
            locator: The element's locator.
            timeout: Override for the configured default timeout.

        Returns:
            The located element.
        """
        return self.wait.present(locator, timeout=timeout)

    def find(self, locator: Locator, timeout: float | None = None) -> WebElement:
        """Wait for an element to be visible and return it.

        Args:
            locator: The element's locator.
            timeout: Override for the configured default timeout.

        Returns:
            The visible element.
        """
        return self.wait.visible(locator, timeout=timeout)

    def find_all(self, locator: Locator, timeout: float | None = None) -> list[WebElement]:
        """Wait for at least one match and return every matching element.

        Args:
            locator: The elements' locator.
            timeout: Override for the configured default timeout.

        Returns:
            Every matching element, or an empty list if none appeared in time.
        """
        try:
            return self.wait.all_present(locator, timeout=timeout)
        except ElementNotFoundError:
            return []

    def is_visible(self, locator: Locator, timeout: float | None = None) -> bool:
        """Return whether an element becomes visible within the timeout.

        This is a question, not an assertion: a timeout answers "no" rather than raising.
        Pass a short ``timeout`` when the expected answer is "no", or the check costs the
        full default wait.

        Args:
            locator: The element's locator.
            timeout: Override for the configured default timeout.

        Returns:
            ``True`` if the element became visible in time.
        """
        try:
            self.wait.visible(locator, timeout=timeout)
        except ElementNotFoundError:
            return False
        return True

    # --------------------------------------------------------------- interactions

    def click(self, locator: Locator, timeout: float | None = None) -> None:
        """Click an element once it is clickable.

        Re-locates and retries once on a stale reference: between the wait resolving and
        the click landing, a framework re-render can swap the node out. That single retry
        removes the most common source of flake in this codebase.

        Args:
            locator: The element's locator.
            timeout: Override for the configured default timeout.
        """
        element = self.wait.clickable(locator, timeout=timeout)
        try:
            element.click()
        except StaleElementReferenceException:
            log_step(_log, "page.click.stale_retry", page=type(self).__name__, locator=locator)
            self.wait.clickable(locator, timeout=timeout).click()
        log_step(_log, "page.click", page=type(self).__name__, locator=locator)

    def type_text(
        self,
        locator: Locator,
        text: str,
        clear: bool = True,
        timeout: float | None = None,
    ) -> None:
        """Type into a field, optionally clearing it first.

        Args:
            locator: The field's locator.
            text: The text to type.
            clear: Whether to clear the field before typing.
            timeout: Override for the configured default timeout.
        """
        element = self.wait.visible(locator, timeout=timeout)
        try:
            if clear:
                element.clear()
            element.send_keys(text)
        except StaleElementReferenceException:
            log_step(_log, "page.type.stale_retry", page=type(self).__name__, locator=locator)
            element = self.wait.visible(locator, timeout=timeout)
            if clear:
                element.clear()
            element.send_keys(text)
        log_step(_log, "page.type", page=type(self).__name__, locator=locator, length=len(text))

    def text_of(self, locator: Locator, timeout: float | None = None) -> str:
        """Return an element's visible text, stripped.

        Args:
            locator: The element's locator.
            timeout: Override for the configured default timeout.

        Returns:
            The element's text.
        """
        return self.wait.visible(locator, timeout=timeout).text.strip()

    def texts_of(self, locator: Locator, timeout: float | None = None) -> list[str]:
        """Return the stripped text of every matching element.

        Args:
            locator: The elements' locator.
            timeout: Override for the configured default timeout.

        Returns:
            One string per matching element, in document order.
        """
        return [element.text.strip() for element in self.find_all(locator, timeout=timeout)]

    def attribute_of(self, locator: Locator, name: str, timeout: float | None = None) -> str | None:
        """Return one attribute of an element.

        Args:
            locator: The element's locator.
            name: The attribute name.
            timeout: Override for the configured default timeout.

        Returns:
            The attribute value, or ``None`` when it is absent.
        """
        return self.wait.present(locator, timeout=timeout).get_attribute(name)

    def select_dropdown(
        self,
        locator: Locator,
        value: str | None = None,
        text: str | None = None,
        index: int | None = None,
        timeout: float | None = None,
    ) -> None:
        """Choose an option in a ``<select>``.

        Exactly one of ``value``, ``text`` or ``index`` must be given.

        Args:
            locator: The select element's locator.
            value: Select by the option's ``value`` attribute.
            text: Select by the option's visible text.
            index: Select by zero-based position.
            timeout: Override for the configured default timeout.

        Raises:
            FlowError: If not exactly one selector was given, or the option is absent.
        """
        provided = [criterion for criterion in (value, text, index) if criterion is not None]
        if len(provided) != 1:
            raise FlowError(
                "select_dropdown needs exactly one of value, text or index, "
                f"got {len(provided)}",
                step="select_dropdown",
            )

        select = Select(self.wait.visible(locator, timeout=timeout))
        try:
            if value is not None:
                select.select_by_value(value)
            elif text is not None:
                select.select_by_visible_text(text)
            else:
                select.select_by_index(int(index))  # type: ignore[arg-type]
        except NoSuchElementException as exc:
            raise FlowError(
                f"No option matching value={value!r} text={text!r} index={index!r} "
                f"in dropdown {locator!r}",
                step="select_dropdown",
            ) from exc

        log_step(
            _log,
            "page.select",
            page=type(self).__name__,
            locator=locator,
            value=value,
            text=text,
            index=index,
        )

    def check(self, locator: Locator, checked: bool = True, timeout: float | None = None) -> None:
        """Set a checkbox or radio button to a given state.

        Clicking is skipped when the control is already in the requested state, because
        clicking a checked box unchecks it - the most common way a "fill the form" helper
        silently does the opposite of what it says.

        Args:
            locator: The control's locator.
            checked: The desired state.
            timeout: Override for the configured default timeout.
        """
        element = self.wait.present(locator, timeout=timeout)
        if element.is_selected() == checked:
            log_step(
                _log,
                "page.check.already",
                page=type(self).__name__,
                locator=locator,
                checked=checked,
            )
            return
        self.click_element(element, locator)
        log_step(_log, "page.check", page=type(self).__name__, locator=locator, checked=checked)

    def click_element(self, element: WebElement, locator: Locator | None = None) -> None:
        """Click an already-located element, falling back to a scripted click.

        Some controls are covered by a sticky header or an overlay that a plain click
        cannot reach. A scripted click is the documented workaround, and is far preferable
        to sleeping and hoping the overlay goes away.

        Args:
            element: The element to click.
            locator: The element's locator, for logging.
        """
        try:
            element.click()
        except WebDriverException as exc:
            log_step(
                _log,
                "page.click.scripted_fallback",
                level=30,
                page=type(self).__name__,
                locator=locator,
                error=type(exc).__name__,
            )
            self.driver.execute_script("arguments[0].click();", element)

    def upload_file(self, locator: Locator, path: Path | str, timeout: float | None = None) -> None:
        """Attach a file to a file input.

        Args:
            locator: The ``<input type="file">`` locator.
            path: Path to the file to upload.
            timeout: Override for the configured default timeout.

        Raises:
            FlowError: If the file does not exist. Selenium would otherwise report a
                confusing "invalid argument" from the driver.
        """
        resolved = Path(path).expanduser().resolve()
        if not resolved.is_file():
            raise FlowError(f"Cannot upload missing file: {resolved}", step="upload_file")

        self.wait.present(locator, timeout=timeout).send_keys(str(resolved))
        log_step(_log, "page.upload", page=type(self).__name__, file=str(resolved))

    def scroll_into_view(self, locator: Locator, timeout: float | None = None) -> WebElement:
        """Scroll an element into the middle of the viewport.

        Args:
            locator: The element's locator.
            timeout: Override for the configured default timeout.

        Returns:
            The element that was scrolled to.
        """
        element = self.wait.present(locator, timeout=timeout)
        self.driver.execute_script(
            "arguments[0].scrollIntoView({block: 'center', inline: 'nearest'});", element
        )
        return element

    def screenshot(self, path: Path | str) -> bool:
        """Save a screenshot of the current page.

        Args:
            path: Destination file. Parent directories are created.

        Returns:
            ``True`` if the screenshot was written.
        """
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        return bool(self.driver.save_screenshot(str(target)))
