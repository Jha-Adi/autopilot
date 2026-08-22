"""End-to-end tests against real sites in a real headless browser.

Every test here is marked ``e2e`` and is excluded from the default run and the coverage
gate. They exist to answer the one question the unit suite structurally cannot: do the
locators still match the live site?
"""

from __future__ import annotations

from typing import Any

import pytest

from autopilot.core.config import Config
from autopilot.core.context import RunContext
from autopilot.flows.login import OUTCOME_INVALID, OUTCOME_LOCKED_OUT, OUTCOME_SUCCESS, LoginFlow
from autopilot.flows.purchase import PurchaseFlow
from autopilot.flows.scrape import ScrapeCatalogFlow
from autopilot.pages.books import CatalogPage, PaginationPage, ProductPage
from autopilot.pages.saucedemo import InventoryPage, LoginPage

pytestmark = pytest.mark.e2e


class TestLoginFlowE2E:
    """The three documented saucedemo accounts, against the live site."""

    def test_standard_user_logs_in(
        self, e2e_config: Config, run_context: RunContext, credentials: dict[str, Any]
    ) -> None:
        result = LoginFlow(e2e_config, **credentials).run(run_context)

        assert result.succeeded, result.error
        assert result.metrics["outcome"] == OUTCOME_SUCCESS
        assert result.metrics["products_visible"] == 6

    def test_wrong_password_is_rejected(self, e2e_config: Config, run_context: RunContext) -> None:
        result = LoginFlow(
            e2e_config, username="standard_user", password="definitely-not-the-password"
        ).run(run_context)

        assert result.succeeded, result.error
        assert result.metrics["outcome"] == OUTCOME_INVALID
        assert "do not match" in result.records[0]["error"]

    def test_locked_out_user_is_reported_as_such(
        self, e2e_config: Config, run_context: RunContext, credentials: dict[str, Any]
    ) -> None:
        result = LoginFlow(
            e2e_config, username="locked_out_user", password=credentials["password"]
        ).run(run_context)

        assert result.metrics["outcome"] == OUTCOME_LOCKED_OUT


class TestPurchaseFlowE2E:
    """A complete purchase, confirmation included."""

    @pytest.mark.slow
    def test_buys_two_items_and_gets_a_confirmation(
        self, e2e_config: Config, run_context: RunContext, credentials: dict[str, Any]
    ) -> None:
        result = PurchaseFlow(e2e_config, item_count=2, **credentials).run(run_context)

        assert result.succeeded, result.error
        assert result.record_count == 2
        assert "thank you" in result.metrics["confirmation"].lower()
        assert result.metrics["subtotal_matches"] is True
        assert result.metrics["total"] > result.metrics["subtotal"]


class TestSaucedemoPagesE2E:
    """The page objects, exercised directly against the live DOM."""

    def test_inventory_lists_six_products_with_real_prices(
        self, e2e_config: Config, run_context: RunContext, credentials: dict[str, Any]
    ) -> None:
        login = LoginPage(run_context.driver, e2e_config)
        login.open()
        login.login(credentials["username"], credentials["password"])

        inventory = InventoryPage(run_context.driver, e2e_config)

        assert inventory.is_loaded()
        names = inventory.product_names()
        assert len(names) == 6
        assert "Sauce Labs Backpack" in names
        assert all(price > 0 for price in inventory.product_prices())

    def test_adding_to_cart_updates_the_badge(
        self, e2e_config: Config, run_context: RunContext, credentials: dict[str, Any]
    ) -> None:
        login = LoginPage(run_context.driver, e2e_config)
        login.open()
        login.login(credentials["username"], credentials["password"])

        inventory = InventoryPage(run_context.driver, e2e_config)
        assert inventory.cart_count() == 0

        inventory.add_to_cart("Sauce Labs Backpack")

        assert inventory.cart_count() == 1


class TestBooksPagesE2E:
    """The scraper's parsers, against the live catalogue."""

    def test_the_first_page_yields_twenty_books(
        self, e2e_config: Config, run_context: RunContext
    ) -> None:
        catalog = CatalogPage(run_context.driver, e2e_config)
        catalog.open_page(1)

        books = catalog.books()

        assert len(books) == 20
        assert all(book.title for book in books)
        assert all(book.price > 0 for book in books)
        assert all(0 <= book.rating <= 5 for book in books)

    def test_ratings_are_not_all_zero(self, e2e_config: Config, run_context: RunContext) -> None:
        # A rating parser that silently returns 0 for everything is the failure this
        # project's rating map exists to prevent, and only a live page can catch it.
        catalog = CatalogPage(run_context.driver, e2e_config)
        catalog.open_page(1)

        ratings = catalog.ratings()

        assert len(set(ratings)) > 1, f"every rating parsed as the same value: {ratings}"

    def test_the_pager_reports_fifty_pages(
        self, e2e_config: Config, run_context: RunContext
    ) -> None:
        pager = PaginationPage(run_context.driver, e2e_config)
        pager.open(CatalogPage.path_for_page(1))

        assert pager.current_page() == 1
        assert pager.page_count() == 50
        assert pager.has_next() is True

    def test_the_last_page_has_no_next_link(
        self, e2e_config: Config, run_context: RunContext
    ) -> None:
        pager = PaginationPage(run_context.driver, e2e_config)
        pager.open(CatalogPage.path_for_page(50))

        assert pager.has_next() is False

    def test_a_product_page_carries_a_real_stock_count(
        self, e2e_config: Config, run_context: RunContext
    ) -> None:
        product = ProductPage(run_context.driver, e2e_config)
        product.open("/catalogue/a-light-in-the-attic_1000/index.html")

        assert "Light in the Attic" in product.title()
        assert product.price() > 0
        assert product.availability_count() > 0
        assert len(product.upc()) == 16


class TestScrapeFlowE2E:
    """A bounded catalogue walk end to end."""

    @pytest.mark.slow
    def test_two_pages_yield_forty_books(self, e2e_config: Config, run_context: RunContext) -> None:
        result = ScrapeCatalogFlow(e2e_config, max_pages=2).run(run_context)

        assert result.succeeded, result.error
        assert result.record_count == 40
        assert result.metrics["pages_visited"] == 2
        assert result.metrics["price_min"] > 0
        assert len({record["title"] for record in result.records}) == 40


class TestPolitenessE2E:
    """The bot must actually respect robots.txt against the live site."""

    def test_robots_is_consulted_and_the_catalogue_is_allowed(self, e2e_config: Config) -> None:
        from autopilot.core.politeness import RobotsPolicy

        policy = RobotsPolicy(user_agent=e2e_config.politeness.user_agent_contact)

        assert policy.allows("https://books.toscrape.com/catalogue/page-1.html") is True
