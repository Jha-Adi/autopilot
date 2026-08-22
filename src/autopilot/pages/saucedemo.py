"""Page objects for saucedemo.com.

saucedemo.com is Sauce Labs' public demo storefront, published specifically to be
automated, with documented test accounts. Those accounts are still read through the config
layer rather than inlined here (``CLAUDE.md`` section 7): a flow that hard-codes even a
public credential teaches the next person the wrong habit.

The site deliberately misbehaves for certain accounts - ``locked_out_user`` is rejected,
``problem_user`` renders broken images - which makes it a genuinely useful target for
exercising failure handling rather than only the happy path.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Final

from selenium.webdriver.common.by import By

from autopilot.core.exceptions import ElementNotFoundError, FlowError
from autopilot.core.logging import get_logger, log_step
from autopilot.pages.base import BasePage, Locator

_log = get_logger(__name__)

#: Origin every saucedemo page hangs off.
SAUCEDEMO_URL: Final[str] = "https://www.saucedemo.com"

#: Matches a price like ``$29.99`` or ``-$3.00``. The sign is captured separately
#: because it sits *before* the currency symbol, so a single run of characters is not a
#: valid float.
_PRICE_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"(?P<sign>-)?\s*[$£€]?\s*(?P<number>\d+(?:\.\d+)?)"
)


def parse_price(text: str) -> float:
    """Parse a displayed price into a float.

    Args:
        text: A price as shown, for example ``"$29.99"`` or ``"Total: $58.29"``.

    Returns:
        The numeric value.

    Raises:
        FlowError: If no number could be found, which means the page changed shape and
            silently returning ``0.0`` would corrupt every downstream total.
    """
    match = _PRICE_PATTERN.search(text.replace(",", ""))
    if match is None:
        raise FlowError(f"Could not parse a price from {text!r}", step="parse_price")
    value = float(match.group("number"))
    return -value if match.group("sign") else value


@dataclass(frozen=True, slots=True)
class Product:
    """One item as listed on the inventory or cart page.

    Attributes:
        name: The product's display name.
        price: The product's price in dollars.
        description: The product's blurb, when the page shows one.
        quantity: How many are in the cart; ``1`` on the inventory page.
    """

    name: str
    price: float
    description: str = ""
    quantity: int = 1

    def as_record(self) -> dict[str, Any]:
        """Return a flat mapping suitable for storage and export.

        Returns:
            The product's fields as plain JSON-friendly values.
        """
        return {
            "name": self.name,
            "price": self.price,
            "description": self.description,
            "quantity": self.quantity,
        }


class ProductComponent:
    """Locators for the product card, which saucedemo renders identically in two places.

    The inventory listing and the cart both use ``inventory_item_name`` and
    ``inventory_item_price``. Declaring them once here rather than twice in two page
    classes is what ``CLAUDE.md`` section 3 means by "extract a shared component": when
    saucedemo renames that class, exactly one line changes.
    """

    ITEM_NAME: Locator = (By.CLASS_NAME, "inventory_item_name")
    ITEM_PRICE: Locator = (By.CLASS_NAME, "inventory_item_price")


class ErrorBannerComponent:
    """Locator for the error banner shared by the login and checkout forms."""

    ERROR: Locator = (By.CSS_SELECTOR, '[data-test="error"]')


class LoginPage(ErrorBannerComponent, BasePage):
    """The saucedemo login form."""

    BASE_URL = SAUCEDEMO_URL
    PATH = "/"

    USERNAME: Locator = (By.ID, "user-name")
    PASSWORD: Locator = (By.ID, "password")
    SUBMIT: Locator = (By.ID, "login-button")

    def login(self, username: str, password: str) -> None:
        """Fill the form and submit it.

        This does not assert success: whether the credentials were good is the caller's
        question, and both outcomes are legitimate results for the login flow.

        Args:
            username: The account name.
            password: The account password.
        """
        self.type_text(self.USERNAME, username)
        self.type_text(self.PASSWORD, password)
        self.click(self.SUBMIT)
        log_step(_log, "saucedemo.login.submitted", username=username)

    def is_error_visible(self, timeout: float = 3) -> bool:
        """Return whether the login error banner is showing.

        Args:
            timeout: Seconds to wait. Short by default: the expected answer is often "no",
                and a full default wait would make every happy path slow.

        Returns:
            ``True`` if the error banner appeared.
        """
        return self.is_visible(self.ERROR, timeout=timeout)

    def error_message(self, timeout: float = 3) -> str:
        """Return the login error text, or an empty string when there is none.

        Args:
            timeout: Seconds to wait for the banner.

        Returns:
            The error text as displayed.
        """
        if not self.is_error_visible(timeout=timeout):
            return ""
        return self.text_of(self.ERROR)


class InventoryPage(ProductComponent, BasePage):
    """The product listing shown after a successful login."""

    BASE_URL = SAUCEDEMO_URL
    PATH = "/inventory.html"

    ITEM: Locator = (By.CLASS_NAME, "inventory_item")
    ITEM_DESCRIPTION: Locator = (By.CLASS_NAME, "inventory_item_desc")
    ITEM_BUTTON: Locator = (By.CSS_SELECTOR, "button.btn_inventory")
    CART_LINK: Locator = (By.CLASS_NAME, "shopping_cart_link")
    CART_BADGE: Locator = (By.CLASS_NAME, "shopping_cart_badge")
    SORT_DROPDOWN: Locator = (By.CLASS_NAME, "product_sort_container")
    TITLE: Locator = (By.CLASS_NAME, "title")

    def is_loaded(self, timeout: float | None = None) -> bool:
        """Return whether the inventory list is on screen.

        Args:
            timeout: Override for the configured default timeout.

        Returns:
            ``True`` when at least one product card is visible.
        """
        return self.is_visible(self.ITEM, timeout=timeout)

    def product_names(self) -> list[str]:
        """Return every product name in listing order.

        Returns:
            The product names.
        """
        return self.texts_of(self.ITEM_NAME)

    def product_prices(self) -> list[float]:
        """Return every product price in listing order.

        Returns:
            The prices as floats.
        """
        return [parse_price(text) for text in self.texts_of(self.ITEM_PRICE)]

    def products(self) -> list[Product]:
        """Return every listed product.

        Returns:
            One :class:`Product` per card, in listing order.
        """
        products: list[Product] = []
        for card in self.find_all(self.ITEM):
            products.append(
                Product(
                    name=card.find_element(*self.ITEM_NAME).text.strip(),
                    price=parse_price(card.find_element(*self.ITEM_PRICE).text),
                    description=card.find_element(*self.ITEM_DESCRIPTION).text.strip(),
                )
            )
        return products

    def add_to_cart(self, name: str) -> Product:
        """Add one named product to the cart.

        The button is located *within* the matching card rather than by a derived id, so a
        change to the site's id scheme cannot silently add the wrong product.

        Args:
            name: The product's display name.

        Returns:
            The product that was added.

        Raises:
            FlowError: If no product with that name is listed.
        """
        for card in self.find_all(self.ITEM):
            card_name = card.find_element(*self.ITEM_NAME).text.strip()
            if card_name != name:
                continue
            product = Product(
                name=card_name,
                price=parse_price(card.find_element(*self.ITEM_PRICE).text),
                description=card.find_element(*self.ITEM_DESCRIPTION).text.strip(),
            )
            self.click_element(card.find_element(*self.ITEM_BUTTON), self.ITEM_BUTTON)
            log_step(_log, "saucedemo.cart.added", item=product.name, price=product.price)
            return product

        raise FlowError(
            f"No product named {name!r} on the inventory page; "
            f"available: {self.product_names()}",
            step="add_to_cart",
        )

    def cart_count(self) -> int:
        """Return the number shown on the cart badge.

        Returns:
            The badge count, or ``0`` when the badge is absent - saucedemo hides it
            entirely for an empty cart rather than showing a zero.
        """
        if not self.is_visible(self.CART_BADGE, timeout=2):
            return 0
        return int(self.text_of(self.CART_BADGE))

    def open_cart(self) -> None:
        """Navigate to the cart page."""
        self.click(self.CART_LINK)

    def sort_by(self, option_text: str) -> None:
        """Change the product sort order.

        Args:
            option_text: One of the dropdown's visible labels, for example
                ``"Price (low to high)"``.
        """
        self.select_dropdown(self.SORT_DROPDOWN, text=option_text)


class CartPage(ProductComponent, BasePage):
    """The shopping cart."""

    BASE_URL = SAUCEDEMO_URL
    PATH = "/cart.html"

    ITEM: Locator = (By.CLASS_NAME, "cart_item")
    ITEM_QUANTITY: Locator = (By.CLASS_NAME, "cart_quantity")
    ITEM_REMOVE: Locator = (By.CSS_SELECTOR, "button.cart_button")
    CHECKOUT: Locator = (By.ID, "checkout")
    CONTINUE_SHOPPING: Locator = (By.ID, "continue-shopping")

    def items(self) -> list[Product]:
        """Return everything currently in the cart.

        Returns:
            One :class:`Product` per line, with its quantity.
        """
        items: list[Product] = []
        for row in self.find_all(self.ITEM):
            items.append(
                Product(
                    name=row.find_element(*self.ITEM_NAME).text.strip(),
                    price=parse_price(row.find_element(*self.ITEM_PRICE).text),
                    quantity=int(row.find_element(*self.ITEM_QUANTITY).text.strip() or 1),
                )
            )
        return items

    def item_names(self) -> list[str]:
        """Return the names of everything in the cart.

        Returns:
            The product names, in cart order.
        """
        return self.texts_of(self.ITEM_NAME)

    def is_empty(self) -> bool:
        """Return whether the cart has no lines.

        Returns:
            ``True`` when the cart is empty.
        """
        return not self.is_visible(self.ITEM, timeout=2)

    def remove(self, name: str) -> None:
        """Remove one named product from the cart.

        Args:
            name: The product's display name.

        Raises:
            FlowError: If that product is not in the cart.
        """
        for row in self.find_all(self.ITEM):
            if row.find_element(*self.ITEM_NAME).text.strip() != name:
                continue
            self.click_element(row.find_element(*self.ITEM_REMOVE), self.ITEM_REMOVE)
            log_step(_log, "saucedemo.cart.removed", item=name)
            return

        raise FlowError(
            f"No cart line named {name!r}; cart holds {self.item_names()}", step="remove"
        )

    def checkout(self) -> None:
        """Start the checkout flow."""
        self.click(self.CHECKOUT)


class CheckoutPage(ErrorBannerComponent, BasePage):
    """The three checkout steps: information, overview and confirmation.

    saucedemo splits checkout across ``/checkout-step-one.html``,
    ``/checkout-step-two.html`` and ``/checkout-complete.html``. They share one page object
    because they are one user-visible task, and a flow that had to juggle three objects for
    a single checkout would read worse for no benefit.
    """

    BASE_URL = SAUCEDEMO_URL
    PATH = "/checkout-step-one.html"

    FIRST_NAME: Locator = (By.ID, "first-name")
    LAST_NAME: Locator = (By.ID, "last-name")
    POSTAL_CODE: Locator = (By.ID, "postal-code")
    CONTINUE: Locator = (By.ID, "continue")
    FINISH: Locator = (By.ID, "finish")
    CANCEL: Locator = (By.ID, "cancel")
    SUMMARY_SUBTOTAL: Locator = (By.CLASS_NAME, "summary_subtotal_label")
    SUMMARY_TAX: Locator = (By.CLASS_NAME, "summary_tax_label")
    SUMMARY_TOTAL: Locator = (By.CLASS_NAME, "summary_total_label")
    CONFIRMATION: Locator = (By.CLASS_NAME, "complete-header")
    CONFIRMATION_BODY: Locator = (By.CLASS_NAME, "complete-text")

    def fill_information(self, first_name: str, last_name: str, postal_code: str) -> None:
        """Fill the checkout information form.

        Args:
            first_name: Buyer's first name.
            last_name: Buyer's last name.
            postal_code: Buyer's postal code.
        """
        self.type_text(self.FIRST_NAME, first_name)
        self.type_text(self.LAST_NAME, last_name)
        self.type_text(self.POSTAL_CODE, postal_code)
        log_step(_log, "saucedemo.checkout.information_filled")

    def continue_to_overview(self) -> None:
        """Submit the information form and move to the order overview."""
        self.click(self.CONTINUE)

    def finish(self) -> None:
        """Place the order."""
        self.click(self.FINISH)

    def error_message(self, timeout: float = 3) -> str:
        """Return the checkout validation error, if any.

        Args:
            timeout: Seconds to wait for the banner.

        Returns:
            The error text, or an empty string.
        """
        if not self.is_visible(self.ERROR, timeout=timeout):
            return ""
        return self.text_of(self.ERROR)

    def summary_total(self) -> float:
        """Return the order total including tax.

        Returns:
            The total in dollars.
        """
        return parse_price(self.text_of(self.SUMMARY_TOTAL))

    def summary_subtotal(self) -> float:
        """Return the order subtotal before tax.

        Returns:
            The subtotal in dollars.
        """
        return parse_price(self.text_of(self.SUMMARY_SUBTOTAL))

    def confirmation_text(self, timeout: float | None = None) -> str:
        """Return the order confirmation heading.

        Args:
            timeout: Override for the configured default timeout.

        Returns:
            The confirmation heading, or an empty string if it never appeared. The caller
            decides whether a missing confirmation is a failure; here it is just an answer.
        """
        try:
            return self.text_of(self.CONFIRMATION, timeout=timeout)
        except ElementNotFoundError as exc:
            log_step(_log, "saucedemo.checkout.no_confirmation", level=30, error=str(exc))
            return ""
