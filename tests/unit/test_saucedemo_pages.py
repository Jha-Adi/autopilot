"""Unit tests for the saucedemo page objects.

A ``FakeCard`` stands in for a product card so that ``find_element`` calls inside a page
class resolve against a dict instead of a DOM.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from autopilot.core.config import Config, PolitenessConfig
from autopilot.core.exceptions import ElementNotFoundError, FlowError
from autopilot.core.politeness import Politeness
from autopilot.pages.base import Locator
from autopilot.pages.saucedemo import (
    SAUCEDEMO_URL,
    CartPage,
    CheckoutPage,
    InventoryPage,
    LoginPage,
    Product,
    parse_price,
)


class FakeElement:
    """An element whose text is fixed and whose clicks are recorded."""

    def __init__(self, text: str = "") -> None:
        self.text = text
        self.clicked = 0
        self.sent: list[str] = []

    def click(self) -> None:
        self.clicked += 1

    def clear(self) -> None:
        self.sent.clear()

    def send_keys(self, value: str) -> None:
        self.sent.append(value)

    def is_selected(self) -> bool:
        return False


class FakeCard:
    """A product card: ``find_element`` resolves from a locator dict."""

    def __init__(self, children: dict[Locator, FakeElement]) -> None:
        self.children = children

    def find_element(self, by: str, selector: str) -> FakeElement:
        try:
            return self.children[(by, selector)]
        except KeyError as exc:
            raise AssertionError(f"card has no child for locator {(by, selector)}") from exc


class StubWait:
    """Resolves locators from a dict; a miss raises ElementNotFoundError."""

    def __init__(self, elements: dict[Locator, Any]) -> None:
        self.elements = elements

    def _get(self, kind: str, locator: Locator) -> Any:
        if locator not in self.elements:
            raise ElementNotFoundError(locator, 10, condition=kind)
        return self.elements[locator]

    def present(self, locator: Locator, timeout: float | None = None) -> Any:
        return self._get("presence", locator)

    def visible(self, locator: Locator, timeout: float | None = None) -> Any:
        return self._get("visibility", locator)

    def clickable(self, locator: Locator, timeout: float | None = None) -> Any:
        return self._get("clickability", locator)

    def all_present(self, locator: Locator, timeout: float | None = None) -> list[Any]:
        found = self._get("presence of all", locator)
        return found if isinstance(found, list) else [found]


@pytest.fixture()
def quiet() -> Politeness:
    """Politeness that neither sleeps nor fetches robots.txt."""
    return Politeness(Config(politeness=PolitenessConfig(request_delay=0, respect_robots=False)))


def build(page_cls: type, elements: dict[Locator, Any], quiet: Politeness) -> Any:
    """Instantiate a page over a mocked driver with a stubbed wait helper."""
    page = page_cls(MagicMock(name="driver"), Config(), politeness=quiet)
    page.wait = StubWait(elements)
    return page


def card(name: str, price: str, description: str = "") -> FakeCard:
    """Build a fake inventory card."""
    return FakeCard(
        {
            InventoryPage.ITEM_NAME: FakeElement(name),
            InventoryPage.ITEM_PRICE: FakeElement(price),
            InventoryPage.ITEM_DESCRIPTION: FakeElement(description),
            InventoryPage.ITEM_BUTTON: FakeElement("Add to cart"),
        }
    )


class TestParsePrice:
    """Prices arrive as display strings and must become numbers, or fail loudly."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("$29.99", 29.99),
            ("Total: $58.29", 58.29),
            ("$7.99", 7.99),
            ("Item total: $1,234.56", 1234.56),
            ("15", 15.0),
            ("Price: -$3.00", -3.0),
        ],
    )
    def test_parses_displayed_prices(self, text: str, expected: float) -> None:
        assert parse_price(text) == pytest.approx(expected)

    @pytest.mark.parametrize("text", ["", "free", "$", "Price unavailable"])
    def test_unparseable_price_raises(self, text: str) -> None:
        with pytest.raises(FlowError, match="Could not parse a price"):
            parse_price(text)


class TestProduct:
    """The record shape is what reaches storage and the CSV."""

    def test_as_record_is_flat_and_json_friendly(self) -> None:
        record = Product("Sauce Labs Backpack", 29.99, "carry.allthethings()").as_record()

        assert record == {
            "name": "Sauce Labs Backpack",
            "price": 29.99,
            "description": "carry.allthethings()",
            "quantity": 1,
        }


class TestLoginPage:
    """Submitting the form, and reading back what the site said about it."""

    def test_url_is_the_site_root(self, quiet: Politeness) -> None:
        page = build(LoginPage, {}, quiet)

        assert page.url_for() == f"{SAUCEDEMO_URL}/"

    def test_login_fills_and_submits(self, quiet: Politeness) -> None:
        username, password, submit = FakeElement(), FakeElement(), FakeElement()
        page = build(
            LoginPage,
            {
                LoginPage.USERNAME: username,
                LoginPage.PASSWORD: password,
                LoginPage.SUBMIT: submit,
            },
            quiet,
        )

        page.login("standard_user", "secret_sauce")

        assert username.sent == ["standard_user"]
        assert password.sent == ["secret_sauce"]
        assert submit.clicked == 1

    def test_error_message_is_read(self, quiet: Politeness) -> None:
        page = build(
            LoginPage,
            {LoginPage.ERROR: FakeElement("Epic sadface: Sorry, this user has been locked out.")},
            quiet,
        )

        assert page.is_error_visible() is True
        assert "locked out" in page.error_message()

    def test_no_error_means_empty_string(self, quiet: Politeness) -> None:
        page = build(LoginPage, {}, quiet)

        assert page.is_error_visible() is False
        assert page.error_message() == ""


class TestInventoryPage:
    """Listing, adding to cart and reading the badge."""

    @pytest.fixture()
    def page(self, quiet: Politeness) -> Any:
        cards = [
            card("Sauce Labs Backpack", "$29.99", "carry.allthethings()"),
            card("Sauce Labs Bike Light", "$9.99", "A red light"),
            card("Sauce Labs Bolt T-Shirt", "$15.99", "Get your testing done"),
        ]
        return build(
            InventoryPage,
            {
                InventoryPage.ITEM: cards,
                InventoryPage.ITEM_NAME: [
                    FakeElement("Sauce Labs Backpack"),
                    FakeElement("Sauce Labs Bike Light"),
                    FakeElement("Sauce Labs Bolt T-Shirt"),
                ],
                InventoryPage.ITEM_PRICE: [
                    FakeElement("$29.99"),
                    FakeElement("$9.99"),
                    FakeElement("$15.99"),
                ],
            },
            quiet,
        )

    def test_product_names(self, page: Any) -> None:
        assert page.product_names() == [
            "Sauce Labs Backpack",
            "Sauce Labs Bike Light",
            "Sauce Labs Bolt T-Shirt",
        ]

    def test_product_prices_are_floats(self, page: Any) -> None:
        assert page.product_prices() == [29.99, 9.99, 15.99]

    def test_products_returns_full_records(self, page: Any) -> None:
        products = page.products()

        assert len(products) == 3
        assert products[0] == Product("Sauce Labs Backpack", 29.99, "carry.allthethings()")

    def test_add_to_cart_clicks_the_matching_card(self, page: Any) -> None:
        added = page.add_to_cart("Sauce Labs Bike Light")

        assert added.name == "Sauce Labs Bike Light"
        assert added.price == 9.99
        cards = page.wait.elements[InventoryPage.ITEM]
        assert cards[1].children[InventoryPage.ITEM_BUTTON].clicked == 1
        assert cards[0].children[InventoryPage.ITEM_BUTTON].clicked == 0

    def test_add_to_cart_with_an_unknown_name_raises(self, page: Any) -> None:
        with pytest.raises(FlowError, match="No product named 'Nonexistent'"):
            page.add_to_cart("Nonexistent")

    def test_is_loaded(self, page: Any) -> None:
        assert page.is_loaded() is True

    def test_cart_count_reads_the_badge(self, quiet: Politeness) -> None:
        page = build(InventoryPage, {InventoryPage.CART_BADGE: FakeElement("3")}, quiet)

        assert page.cart_count() == 3

    def test_cart_count_is_zero_when_the_badge_is_absent(self, quiet: Politeness) -> None:
        page = build(InventoryPage, {}, quiet)

        assert page.cart_count() == 0

    def test_open_cart_clicks_the_link(self, quiet: Politeness) -> None:
        link = FakeElement()
        page = build(InventoryPage, {InventoryPage.CART_LINK: link}, quiet)

        page.open_cart()

        assert link.clicked == 1

    def test_sort_by_uses_the_dropdown(self, quiet: Politeness, mocker: Any) -> None:
        select_cls = mocker.patch("autopilot.pages.base.Select")
        page = build(InventoryPage, {InventoryPage.SORT_DROPDOWN: FakeElement()}, quiet)

        page.sort_by("Price (low to high)")

        select_cls.return_value.select_by_visible_text.assert_called_once_with(
            "Price (low to high)"
        )


class TestCartPage:
    """Reading and mutating the cart."""

    @staticmethod
    def cart_row(name: str, price: str, quantity: str = "1") -> FakeCard:
        """Build a fake cart line."""
        return FakeCard(
            {
                CartPage.ITEM_NAME: FakeElement(name),
                CartPage.ITEM_PRICE: FakeElement(price),
                CartPage.ITEM_QUANTITY: FakeElement(quantity),
                CartPage.ITEM_REMOVE: FakeElement("Remove"),
            }
        )

    @pytest.fixture()
    def page(self, quiet: Politeness) -> Any:
        rows = [
            self.cart_row("Sauce Labs Backpack", "$29.99"),
            self.cart_row("Sauce Labs Bike Light", "$9.99", "2"),
        ]
        return build(
            CartPage,
            {
                CartPage.ITEM: rows,
                CartPage.ITEM_NAME: [
                    FakeElement("Sauce Labs Backpack"),
                    FakeElement("Sauce Labs Bike Light"),
                ],
                CartPage.CHECKOUT: FakeElement("Checkout"),
            },
            quiet,
        )

    def test_items_include_quantity(self, page: Any) -> None:
        items = page.items()

        assert items[0] == Product("Sauce Labs Backpack", 29.99, quantity=1)
        assert items[1].quantity == 2

    def test_item_names(self, page: Any) -> None:
        assert page.item_names() == ["Sauce Labs Backpack", "Sauce Labs Bike Light"]

    def test_is_empty_is_false_with_items(self, page: Any) -> None:
        assert page.is_empty() is False

    def test_is_empty_is_true_without_items(self, quiet: Politeness) -> None:
        assert build(CartPage, {}, quiet).is_empty() is True

    def test_remove_clicks_the_matching_row(self, page: Any) -> None:
        page.remove("Sauce Labs Bike Light")

        rows = page.wait.elements[CartPage.ITEM]
        assert rows[1].children[CartPage.ITEM_REMOVE].clicked == 1
        assert rows[0].children[CartPage.ITEM_REMOVE].clicked == 0

    def test_remove_with_an_unknown_name_raises(self, page: Any) -> None:
        with pytest.raises(FlowError, match="No cart line named 'Ghost'"):
            page.remove("Ghost")

    def test_checkout_clicks_through(self, page: Any) -> None:
        page.checkout()

        assert page.wait.elements[CartPage.CHECKOUT].clicked == 1


class TestCheckoutPage:
    """Filling the form, reading the totals and confirming the order."""

    def test_fill_information(self, quiet: Politeness) -> None:
        first, last, postal = FakeElement(), FakeElement(), FakeElement()
        page = build(
            CheckoutPage,
            {
                CheckoutPage.FIRST_NAME: first,
                CheckoutPage.LAST_NAME: last,
                CheckoutPage.POSTAL_CODE: postal,
            },
            quiet,
        )

        page.fill_information("Ada", "Lovelace", "E1 6AN")

        assert first.sent == ["Ada"]
        assert last.sent == ["Lovelace"]
        assert postal.sent == ["E1 6AN"]

    def test_continue_and_finish_click_their_buttons(self, quiet: Politeness) -> None:
        cont, finish = FakeElement(), FakeElement()
        page = build(
            CheckoutPage, {CheckoutPage.CONTINUE: cont, CheckoutPage.FINISH: finish}, quiet
        )

        page.continue_to_overview()
        page.finish()

        assert cont.clicked == 1
        assert finish.clicked == 1

    def test_totals_are_parsed(self, quiet: Politeness) -> None:
        page = build(
            CheckoutPage,
            {
                CheckoutPage.SUMMARY_TOTAL: FakeElement("Total: $43.18"),
                CheckoutPage.SUMMARY_SUBTOTAL: FakeElement("Item total: $39.98"),
            },
            quiet,
        )

        assert page.summary_total() == 43.18
        assert page.summary_subtotal() == 39.98

    def test_confirmation_text_is_read(self, quiet: Politeness) -> None:
        page = build(
            CheckoutPage,
            {CheckoutPage.CONFIRMATION: FakeElement("Thank you for your order!")},
            quiet,
        )

        assert page.confirmation_text() == "Thank you for your order!"

    def test_missing_confirmation_returns_empty_string(self, quiet: Politeness) -> None:
        page = build(CheckoutPage, {}, quiet)

        assert page.confirmation_text() == ""

    def test_validation_error_is_read(self, quiet: Politeness) -> None:
        page = build(
            CheckoutPage,
            {CheckoutPage.ERROR: FakeElement("Error: First Name is required")},
            quiet,
        )

        assert "First Name is required" in page.error_message()

    def test_no_validation_error_is_empty(self, quiet: Politeness) -> None:
        assert build(CheckoutPage, {}, quiet).error_message() == ""


class TestLocatorHygiene:
    """CLAUDE.md section 3: a locator lives in exactly one page class."""

    def test_no_locator_is_duplicated_across_unrelated_pages(self) -> None:
        pages = {
            "LoginPage": LoginPage,
            "InventoryPage": InventoryPage,
            "CartPage": CartPage,
            "CheckoutPage": CheckoutPage,
        }
        # Product name and price selectors are genuinely the same component reused by the
        # inventory and cart pages; every other locator must be unique to its page.
        shared_by_design = {
            ("class name", "inventory_item_name"),
            ("class name", "inventory_item_price"),
            ("css selector", '[data-test="error"]'),
        }

        seen: dict[tuple[str, str], str] = {}
        duplicates: list[str] = []
        for page_name, page_cls in pages.items():
            for attribute, value in vars(page_cls).items():
                if not attribute.isupper() or not isinstance(value, tuple):
                    continue
                if value in shared_by_design:
                    continue
                if value in seen:
                    duplicates.append(f"{value} in both {seen[value]} and {page_name}")
                seen[value] = page_name

        assert duplicates == [], "duplicated locators:\n" + "\n".join(duplicates)

    def test_every_page_declares_its_origin(self) -> None:
        for page_cls in (LoginPage, InventoryPage, CartPage, CheckoutPage):
            assert page_cls.BASE_URL == SAUCEDEMO_URL
            assert page_cls.PATH.startswith("/")
