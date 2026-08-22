"""Purchase flow.

Log in, add N items to the cart, check out, and assert the order was confirmed.

The confirmation assertion is the point of the flow. Every step before it can succeed
while the order silently fails to be placed, so a purchase flow that does not verify the
confirmation heading is a purchase flow that always passes.
"""

from __future__ import annotations

from typing import Any, Final

from autopilot.core.context import RunContext
from autopilot.core.exceptions import FlowError
from autopilot.flows.base import BaseFlow, register_flow
from autopilot.pages.saucedemo import CartPage, CheckoutPage, InventoryPage, LoginPage

#: What saucedemo shows once an order is placed.
CONFIRMATION_MARKER: Final[str] = "thank you for your order"


@register_flow
class PurchaseFlow(BaseFlow):
    """Buy a configurable number of items and verify the order confirmation."""

    name = "purchase"
    description = "Log in, add N items to the cart, check out and verify the confirmation"

    def execute(self, ctx: RunContext) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Run the whole purchase and verify the confirmation.

        Args:
            ctx: The active run context.

        Returns:
            One record per purchased item, plus metrics carrying the order totals.

        Raises:
            FlowError: If login fails, the inventory holds fewer items than requested, or
                the order confirmation never appears.
        """
        item_count = int(self.setting("item_count", 3))
        first_name = self.setting("first_name", "Ada")
        last_name = self.setting("last_name", "Lovelace")
        postal_code = str(self.setting("postal_code", "E1 6AN"))

        self._log_in(ctx)

        inventory = InventoryPage(ctx.driver, self.config)
        available = inventory.product_names()
        if len(available) < item_count:
            raise FlowError(
                f"Asked to buy {item_count} items but the inventory lists only "
                f"{len(available)}: {available}",
                flow=self.name,
                step="add_to_cart",
            )

        purchased = [inventory.add_to_cart(name) for name in available[:item_count]]
        ctx.step("purchase.cart_filled", items=[item.name for item in purchased])

        badge = inventory.cart_count()
        if badge != item_count:
            raise FlowError(
                f"Cart badge shows {badge} after adding {item_count} items",
                flow=self.name,
                step="add_to_cart",
            )
        inventory.open_cart()

        cart = CartPage(ctx.driver, self.config)
        cart_names = cart.item_names()
        if sorted(cart_names) != sorted(item.name for item in purchased):
            raise FlowError(
                f"Cart holds {cart_names}, expected {[item.name for item in purchased]}",
                flow=self.name,
                step="verify_cart",
            )
        cart.checkout()

        checkout = CheckoutPage(ctx.driver, self.config)
        checkout.fill_information(first_name, last_name, postal_code)
        checkout.continue_to_overview()

        subtotal = checkout.summary_subtotal()
        total = checkout.summary_total()
        ctx.step("purchase.overview", subtotal=subtotal, total=total)

        checkout.finish()

        confirmation = checkout.confirmation_text()
        if CONFIRMATION_MARKER not in confirmation.lower():
            raise FlowError(
                "Order was not confirmed; expected a heading containing "
                f"{CONFIRMATION_MARKER!r} but the page said {confirmation!r}",
                flow=self.name,
                step="confirm",
            )
        ctx.step("purchase.confirmed", confirmation=confirmation, total=total)

        expected_subtotal = round(sum(item.price for item in purchased), 2)
        records = [item.as_record() for item in purchased]
        metrics = {
            "item_count": len(purchased),
            "subtotal": subtotal,
            "total": total,
            "expected_subtotal": expected_subtotal,
            "subtotal_matches": abs(subtotal - expected_subtotal) < 0.01,
            "confirmation": confirmation,
        }
        return records, metrics

    def _log_in(self, ctx: RunContext) -> None:
        """Log in, failing loudly if the credentials are rejected.

        Args:
            ctx: The active run context.

        Raises:
            FlowError: If the login was rejected.
        """
        login_page = LoginPage(ctx.driver, self.config)
        login_page.BASE_URL = self.setting("base_url", LoginPage.BASE_URL)
        login_page.open()
        login_page.login(
            self.settings.get("username") or self.config.credential("SAUCEDEMO_USERNAME"),
            self.settings.get("password") or self.config.credential("SAUCEDEMO_PASSWORD"),
        )

        error = login_page.error_message()
        if error:
            raise FlowError(
                f"Cannot purchase: login was rejected ({error})", flow=self.name, step="login"
            )
        ctx.step("purchase.logged_in")
