"""Catalogue scrape flow.

Walks books.toscrape from page 1 to the end - 1000 books over 50 pages by default -
extracting title, price, rating and availability from each.

Two properties matter more than the extraction itself:

**No hard-coded sleeps.** Every page transition is an explicit wait for the next page's
cards to appear. The only delay in the whole walk is the configured politeness interval,
which is rate limiting rather than synchronisation.

**The walk is driven by the site.** It stops when the pager says there is no next page, not
after a hard-coded 50 iterations, so a catalogue that grows or shrinks is still scraped
completely.
"""

from __future__ import annotations

from typing import Any

from autopilot.core.context import RunContext
from autopilot.core.exceptions import FlowError
from autopilot.flows.base import BaseFlow, register_flow
from autopilot.pages.books import BOOKS_URL, CatalogPage, PaginationPage


@register_flow
class ScrapeCatalogFlow(BaseFlow):
    """Paginate the whole book catalogue and extract every listing."""

    name = "scrape"
    description = "Walk the books.toscrape catalogue and extract every title, price and rating"

    def execute(self, ctx: RunContext) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Walk the catalogue and collect every book.

        Args:
            ctx: The active run context.

        Returns:
            One record per book, plus metrics describing the walk.

        Raises:
            FlowError: If the first page yields no books at all, which means the selectors
                no longer match and an empty result would otherwise look like success.
        """
        base_url = self.setting("base_url", BOOKS_URL)
        max_pages = self.setting("max_pages")
        max_pages = int(max_pages) if max_pages is not None else None

        catalog = CatalogPage(ctx.driver, self.config)
        catalog.BASE_URL = base_url
        pager = PaginationPage(ctx.driver, self.config)
        pager.BASE_URL = base_url

        catalog.open_page(1)

        records: list[dict[str, Any]] = []
        pages_visited = 0
        empty_pages = 0

        for page_number in pager.iter_pages(max_pages=max_pages):
            pages_visited = page_number
            page_records = catalog.records()

            if not page_records:
                empty_pages += 1
                if page_number == 1:
                    raise FlowError(
                        "The first catalogue page yielded no books; the product card "
                        "selectors no longer match this site",
                        flow=self.name,
                        step="extract",
                    )
                ctx.step("scrape.empty_page", page=page_number, level=30)

            records.extend(page_records)
            ctx.step(
                "scrape.page_done",
                page=page_number,
                books_on_page=len(page_records),
                books_total=len(records),
            )

        metrics = {
            "pages_visited": pages_visited,
            "books": len(records),
            "empty_pages": empty_pages,
            "books_per_page": round(len(records) / pages_visited, 2) if pages_visited else 0,
            "in_stock": sum(1 for record in records if record.get("in_stock")),
            "max_pages": max_pages,
        }
        if records:
            prices = [record["price"] for record in records]
            metrics["price_min"] = min(prices)
            metrics["price_max"] = max(prices)
            metrics["price_mean"] = round(sum(prices) / len(prices), 2)

        return records, metrics
