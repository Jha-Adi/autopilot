"""Unit tests for the login and purchase flows.

Page objects are patched at the point the flow imports them, so these tests assert the
flow's *decisions* - which outcome it classified, whether it verified the confirmation -
without a browser being involved at any point.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from autopilot.core.config import Config, RetryConfig
from autopilot.flows.base import STATUS_FAILED
from autopilot.flows.login import (
    OUTCOME_INVALID,
    OUTCOME_LOCKED_OUT,
    OUTCOME_SUCCESS,
    LoginFlow,
)
from autopilot.flows.purchase import PurchaseFlow
from autopilot.pages.saucedemo import Product

CREDENTIALS = {"username": "standard_user", "password": "secret_sauce"}


@pytest.fixture()
def ctx() -> MagicMock:
    """A stand-in run context."""
    context = MagicMock()
    context.run_id = "run0001"
    return context


@pytest.fixture()
def config() -> Config:
    """A config with retries disabled so failures surface on the first attempt."""
    return Config(retry=RetryConfig(attempts=1))


@pytest.fixture(autouse=True)
def no_sleep(mocker: Any) -> MagicMock:
    """Keep the retry decorator from sleeping."""
    return mocker.patch("autopilot.core.retry.time.sleep")


class TestLoginFlow:
    """Three documented outcomes, three distinct results."""

    @pytest.fixture()
    def pages(self, mocker: Any) -> dict[str, MagicMock]:
        """Patch the page classes the login flow imports."""
        login_cls = mocker.patch("autopilot.flows.login.LoginPage")
        inventory_cls = mocker.patch("autopilot.flows.login.InventoryPage")
        return {"login": login_cls.return_value, "inventory": inventory_cls.return_value}

    def test_successful_login(
        self, ctx: MagicMock, config: Config, pages: dict[str, MagicMock]
    ) -> None:
        pages["login"].error_message.return_value = ""
        pages["inventory"].is_loaded.return_value = True
        pages["inventory"].product_names.return_value = ["a", "b", "c", "d", "e", "f"]

        result = LoginFlow(config, **CREDENTIALS).run(ctx)

        assert result.succeeded is True
        assert result.metrics["outcome"] == OUTCOME_SUCCESS
        assert result.metrics["logged_in"] is True
        assert result.metrics["products_visible"] == 6
        assert result.records == [
            {"username": "standard_user", "outcome": OUTCOME_SUCCESS, "error": ""}
        ]
        pages["login"].login.assert_called_once_with("standard_user", "secret_sauce")

    def test_invalid_credentials(
        self, ctx: MagicMock, config: Config, pages: dict[str, MagicMock]
    ) -> None:
        pages["login"].error_message.return_value = (
            "Epic sadface: Username and password do not match any user in this service"
        )

        result = LoginFlow(config, username="standard_user", password="wrong").run(ctx)

        assert result.succeeded is True
        assert result.metrics["outcome"] == OUTCOME_INVALID
        assert result.metrics["logged_in"] is False
        assert "do not match" in result.records[0]["error"]
        pages["inventory"].is_loaded.assert_not_called()

    def test_locked_out_user(
        self, ctx: MagicMock, config: Config, pages: dict[str, MagicMock]
    ) -> None:
        pages["login"].error_message.return_value = (
            "Epic sadface: Sorry, this user has been locked out."
        )

        result = LoginFlow(config, username="locked_out_user", password="secret_sauce").run(ctx)

        assert result.metrics["outcome"] == OUTCOME_LOCKED_OUT
        assert result.metrics["logged_in"] is False

    def test_no_banner_and_no_inventory_is_a_failure(
        self, ctx: MagicMock, config: Config, pages: dict[str, MagicMock]
    ) -> None:
        pages["login"].error_message.return_value = ""
        pages["inventory"].is_loaded.return_value = False

        result = LoginFlow(config, **CREDENTIALS).run(ctx)

        assert result.status == STATUS_FAILED
        assert "neither showed an error banner nor reached the inventory" in (result.error or "")

    def test_credentials_come_from_the_environment_when_unset(
        self, ctx: MagicMock, pages: dict[str, MagicMock], mocker: Any
    ) -> None:
        config = Config(retry=RetryConfig(attempts=1))
        mocker.patch.object(Config, "credential", return_value="from-env")
        pages["login"].error_message.return_value = ""
        pages["inventory"].is_loaded.return_value = True
        pages["inventory"].product_names.return_value = []

        LoginFlow(config).run(ctx)

        pages["login"].login.assert_called_once_with("from-env", "from-env")


class TestPurchaseFlow:
    """The confirmation check is the assertion that makes this flow worth running."""

    @pytest.fixture()
    def pages(self, mocker: Any) -> dict[str, MagicMock]:
        """Patch every page class the purchase flow imports, wired for the happy path."""
        login = mocker.patch("autopilot.flows.purchase.LoginPage").return_value
        inventory = mocker.patch("autopilot.flows.purchase.InventoryPage").return_value
        cart = mocker.patch("autopilot.flows.purchase.CartPage").return_value
        checkout = mocker.patch("autopilot.flows.purchase.CheckoutPage").return_value

        login.error_message.return_value = ""
        inventory.product_names.return_value = [
            "Sauce Labs Backpack",
            "Sauce Labs Bike Light",
            "Sauce Labs Bolt T-Shirt",
            "Sauce Labs Fleece Jacket",
        ]
        inventory.add_to_cart.side_effect = lambda name: Product(name, 10.0)
        inventory.cart_count.return_value = 3
        cart.item_names.return_value = [
            "Sauce Labs Backpack",
            "Sauce Labs Bike Light",
            "Sauce Labs Bolt T-Shirt",
        ]
        checkout.summary_subtotal.return_value = 30.0
        checkout.summary_total.return_value = 32.4
        checkout.confirmation_text.return_value = "Thank you for your order!"
        return {"login": login, "inventory": inventory, "cart": cart, "checkout": checkout}

    def test_happy_path(self, ctx: MagicMock, config: Config, pages: dict[str, MagicMock]) -> None:
        result = PurchaseFlow(config, item_count=3, **CREDENTIALS).run(ctx)

        assert result.succeeded is True
        assert result.record_count == 3
        assert result.metrics["item_count"] == 3
        assert result.metrics["total"] == 32.4
        assert result.metrics["subtotal_matches"] is True
        assert [record["name"] for record in result.records] == [
            "Sauce Labs Backpack",
            "Sauce Labs Bike Light",
            "Sauce Labs Bolt T-Shirt",
        ]

    def test_checkout_form_is_filled_from_settings(
        self, ctx: MagicMock, config: Config, pages: dict[str, MagicMock]
    ) -> None:
        PurchaseFlow(
            config,
            item_count=3,
            first_name="Grace",
            last_name="Hopper",
            postal_code="20375",
            **CREDENTIALS,
        ).run(ctx)

        pages["checkout"].fill_information.assert_called_once_with("Grace", "Hopper", "20375")

    def test_missing_confirmation_fails_the_run(
        self, ctx: MagicMock, config: Config, pages: dict[str, MagicMock]
    ) -> None:
        pages["checkout"].confirmation_text.return_value = ""

        result = PurchaseFlow(config, item_count=3, **CREDENTIALS).run(ctx)

        assert result.status == STATUS_FAILED
        assert "Order was not confirmed" in (result.error or "")

    def test_wrong_confirmation_text_fails_the_run(
        self, ctx: MagicMock, config: Config, pages: dict[str, MagicMock]
    ) -> None:
        pages["checkout"].confirmation_text.return_value = "Something went wrong"

        result = PurchaseFlow(config, item_count=3, **CREDENTIALS).run(ctx)

        assert result.status == STATUS_FAILED
        assert "Something went wrong" in (result.error or "")

    def test_requesting_more_items_than_exist_fails(
        self, ctx: MagicMock, config: Config, pages: dict[str, MagicMock]
    ) -> None:
        result = PurchaseFlow(config, item_count=99, **CREDENTIALS).run(ctx)

        assert result.status == STATUS_FAILED
        assert "Asked to buy 99 items" in (result.error or "")
        pages["inventory"].add_to_cart.assert_not_called()

    def test_a_rejected_login_fails_before_shopping(
        self, ctx: MagicMock, config: Config, pages: dict[str, MagicMock]
    ) -> None:
        pages["login"].error_message.return_value = "Epic sadface: locked out"

        result = PurchaseFlow(config, item_count=3, **CREDENTIALS).run(ctx)

        assert result.status == STATUS_FAILED
        assert "login was rejected" in (result.error or "")
        pages["inventory"].product_names.assert_not_called()

    def test_a_mismatched_cart_badge_fails(
        self, ctx: MagicMock, config: Config, pages: dict[str, MagicMock]
    ) -> None:
        pages["inventory"].cart_count.return_value = 2

        result = PurchaseFlow(config, item_count=3, **CREDENTIALS).run(ctx)

        assert result.status == STATUS_FAILED
        assert "Cart badge shows 2" in (result.error or "")

    def test_a_cart_holding_the_wrong_items_fails(
        self, ctx: MagicMock, config: Config, pages: dict[str, MagicMock]
    ) -> None:
        pages["cart"].item_names.return_value = ["Sauce Labs Onesie"]

        result = PurchaseFlow(config, item_count=3, **CREDENTIALS).run(ctx)

        assert result.status == STATUS_FAILED
        assert "Cart holds" in (result.error or "")

    def test_subtotal_mismatch_is_reported_not_fatal(
        self, ctx: MagicMock, config: Config, pages: dict[str, MagicMock]
    ) -> None:
        pages["checkout"].summary_subtotal.return_value = 99.0

        result = PurchaseFlow(config, item_count=3, **CREDENTIALS).run(ctx)

        assert result.succeeded is True
        assert result.metrics["subtotal_matches"] is False
        assert result.metrics["expected_subtotal"] == 30.0
