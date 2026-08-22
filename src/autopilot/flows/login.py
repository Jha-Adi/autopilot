"""Login flow.

saucedemo publishes several accounts that behave differently on purpose, and this flow
treats all three documented outcomes as *results* rather than as errors:

* ``standard_user`` logs in and lands on the inventory page,
* a wrong password is rejected with a banner,
* ``locked_out_user`` is rejected with a different banner.

Only the first is a success, but the other two are things the site did, not things that
broke - so they are recorded, not raised. A flow that crashed on "wrong password" could
never be used to *test* that wrong passwords are rejected.
"""

from __future__ import annotations

from typing import Any, Final

from autopilot.core.context import RunContext
from autopilot.core.exceptions import FlowError
from autopilot.flows.base import BaseFlow, register_flow
from autopilot.pages.saucedemo import InventoryPage, LoginPage

#: The outcome when the credentials were accepted.
OUTCOME_SUCCESS: Final[str] = "success"

#: The outcome when the credentials were rejected.
OUTCOME_INVALID: Final[str] = "invalid_credentials"

#: The outcome when the account exists but is locked.
OUTCOME_LOCKED_OUT: Final[str] = "locked_out"

#: Substring saucedemo puts in the banner for a locked account.
_LOCKED_OUT_MARKER: Final[str] = "locked out"


@register_flow
class LoginFlow(BaseFlow):
    """Log in to saucedemo and report which of the three outcomes occurred."""

    name = "login"
    description = "Log in to saucedemo and classify the outcome (success, invalid, locked out)"

    def execute(self, ctx: RunContext) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Submit the login form and classify what happened.

        Args:
            ctx: The active run context.

        Returns:
            A single record describing the outcome, plus metrics naming it.

        Raises:
            FlowError: If the site neither showed an error nor reached the inventory page,
                which means the page changed shape and the classification below can no
                longer be trusted.
        """
        username = self.settings.get("username") or self.config.credential("SAUCEDEMO_USERNAME")
        password = self.settings.get("password") or self.config.credential("SAUCEDEMO_PASSWORD")

        login_page = LoginPage(ctx.driver, self.config)
        login_page.BASE_URL = self.setting("base_url", LoginPage.BASE_URL)
        login_page.open()
        ctx.step("login.page_opened", url=login_page.current_url)

        login_page.login(username, password)

        error = login_page.error_message()
        if error:
            outcome = OUTCOME_LOCKED_OUT if _LOCKED_OUT_MARKER in error.lower() else OUTCOME_INVALID
            ctx.step("login.rejected", outcome=outcome, error=error)
            return (
                [{"username": username, "outcome": outcome, "error": error}],
                {"outcome": outcome, "logged_in": False},
            )

        inventory = InventoryPage(ctx.driver, self.config)
        if not inventory.is_loaded():
            raise FlowError(
                "Login neither showed an error banner nor reached the inventory page; "
                f"the browser is at {login_page.current_url}",
                flow=self.name,
                step="classify",
            )

        product_count = len(inventory.product_names())
        ctx.step("login.succeeded", username=username, products=product_count)
        return (
            [{"username": username, "outcome": OUTCOME_SUCCESS, "error": ""}],
            {"outcome": OUTCOME_SUCCESS, "logged_in": True, "products_visible": product_count},
        )
