"""Unit tests for the catalogue scrape flow.

A ``FakeCatalogue`` stands in for the whole site: it serves a configurable number of pages
with a configurable number of books each, so a 50-page walk can be asserted end to end in
milliseconds without a browser or a network.
"""

from __future__ import annotations

from typing import Any, Iterator
from unittest.mock import MagicMock

import pytest

from autopilot.core.config import Config, RetryConfig
from autopilot.flows.base import STATUS_FAILED
from autopilot.flows.scrape import ScrapeCatalogFlow


class FakeCatalogue:
    """Serves ``pages`` pages of ``per_page`` books, tracking every navigation."""

    def __init__(self, pages: int = 3, per_page: int = 20) -> None:
        self.pages = pages
        self.per_page = per_page
        self.current = 1
        self.opened: list[int] = []
        self.pages_read: list[int] = []

    def open_page(self, page_number: int) -> None:
        self.current = page_number
        self.opened.append(page_number)

    def records(self) -> list[dict[str, Any]]:
        self.pages_read.append(self.current)
        start = (self.current - 1) * self.per_page
        return [
            {
                "title": f"Book {start + index}",
                "price": 10.0 + index,
                "rating": index % 6,
                "availability": 1,
                "in_stock": index % 4 != 0,
                "url": f"https://books.toscrape.com/catalogue/book-{start + index}.html",
            }
            for index in range(self.per_page)
        ]

    def iter_pages(self, max_pages: int | None = None) -> Iterator[int]:
        visited = 0
        while True:
            visited += 1
            self.current = visited
            yield visited
            if max_pages is not None and visited >= max_pages:
                return
            if visited >= self.pages:
                return


@pytest.fixture(autouse=True)
def no_sleep(mocker: Any) -> MagicMock:
    """Keep the retry decorator from sleeping."""
    return mocker.patch("autopilot.core.retry.time.sleep")


@pytest.fixture()
def ctx() -> MagicMock:
    """A stand-in run context."""
    context = MagicMock()
    context.run_id = "scrape001"
    return context


@pytest.fixture()
def config() -> Config:
    """A config with retries disabled so failures surface immediately."""
    return Config(retry=RetryConfig(attempts=1))


def wire(mocker: Any, catalogue: FakeCatalogue) -> FakeCatalogue:
    """Point the flow's page classes at ``catalogue``."""
    catalog_page = mocker.patch("autopilot.flows.scrape.CatalogPage").return_value
    pager = mocker.patch("autopilot.flows.scrape.PaginationPage").return_value
    catalog_page.open_page.side_effect = catalogue.open_page
    catalog_page.records.side_effect = catalogue.records
    pager.iter_pages.side_effect = catalogue.iter_pages
    return catalogue


class TestPagination:
    """The walk is driven by the site, and capped only when asked."""

    def test_walks_every_page_until_the_pager_stops(
        self, ctx: MagicMock, config: Config, mocker: Any
    ) -> None:
        catalogue = wire(mocker, FakeCatalogue(pages=5, per_page=20))

        result = ScrapeCatalogFlow(config).run(ctx)

        assert result.succeeded is True
        assert catalogue.pages_read == [1, 2, 3, 4, 5]
        assert result.metrics["pages_visited"] == 5
        assert result.record_count == 100

    def test_max_pages_caps_the_walk(self, ctx: MagicMock, config: Config, mocker: Any) -> None:
        catalogue = wire(mocker, FakeCatalogue(pages=50, per_page=20))

        result = ScrapeCatalogFlow(config, max_pages=3).run(ctx)

        assert catalogue.pages_read == [1, 2, 3]
        assert result.record_count == 60
        assert result.metrics["max_pages"] == 3

    def test_the_full_catalogue_is_a_thousand_books(
        self, ctx: MagicMock, config: Config, mocker: Any
    ) -> None:
        wire(mocker, FakeCatalogue(pages=50, per_page=20))

        result = ScrapeCatalogFlow(config).run(ctx)

        assert result.metrics["pages_visited"] == 50
        assert result.record_count == 1000
        assert result.metrics["books_per_page"] == 20.0

    def test_a_single_page_catalogue_works(
        self, ctx: MagicMock, config: Config, mocker: Any
    ) -> None:
        wire(mocker, FakeCatalogue(pages=1, per_page=7))

        result = ScrapeCatalogFlow(config).run(ctx)

        assert result.metrics["pages_visited"] == 1
        assert result.record_count == 7

    def test_a_null_max_pages_in_yaml_walks_everything(self, ctx: MagicMock, mocker: Any) -> None:
        wire(mocker, FakeCatalogue(pages=4, per_page=5))
        config = Config(retry=RetryConfig(attempts=1), flows={"scrape": {"max_pages": None}})

        result = ScrapeCatalogFlow(config).run(ctx)

        assert result.metrics["pages_visited"] == 4
        assert result.metrics["max_pages"] is None


class TestAggregation:
    """Every page's records must reach the result, and the metrics must describe them."""

    def test_records_from_every_page_are_aggregated(
        self, ctx: MagicMock, config: Config, mocker: Any
    ) -> None:
        wire(mocker, FakeCatalogue(pages=3, per_page=4))

        result = ScrapeCatalogFlow(config).run(ctx)

        titles = [record["title"] for record in result.records]
        assert titles[0] == "Book 0"
        assert titles[-1] == "Book 11"
        assert len(set(titles)) == 12

    def test_price_metrics_are_computed(self, ctx: MagicMock, config: Config, mocker: Any) -> None:
        wire(mocker, FakeCatalogue(pages=1, per_page=3))

        metrics = ScrapeCatalogFlow(config).run(ctx).metrics

        assert metrics["price_min"] == 10.0
        assert metrics["price_max"] == 12.0
        assert metrics["price_mean"] == 11.0

    def test_in_stock_is_counted(self, ctx: MagicMock, config: Config, mocker: Any) -> None:
        wire(mocker, FakeCatalogue(pages=1, per_page=8))

        metrics = ScrapeCatalogFlow(config).run(ctx).metrics

        assert metrics["in_stock"] == 6

    def test_the_first_page_is_opened_explicitly(
        self, ctx: MagicMock, config: Config, mocker: Any
    ) -> None:
        catalogue = wire(mocker, FakeCatalogue(pages=2, per_page=1))

        ScrapeCatalogFlow(config).run(ctx)

        assert catalogue.opened[0] == 1


class TestFailureHandling:
    """An empty result must never be mistaken for a successful scrape."""

    def test_an_empty_first_page_fails_the_run(
        self, ctx: MagicMock, config: Config, mocker: Any
    ) -> None:
        catalog_page = mocker.patch("autopilot.flows.scrape.CatalogPage").return_value
        pager = mocker.patch("autopilot.flows.scrape.PaginationPage").return_value
        catalog_page.records.return_value = []
        pager.iter_pages.return_value = iter([1, 2, 3])

        result = ScrapeCatalogFlow(config).run(ctx)

        assert result.status == STATUS_FAILED
        assert "selectors no longer match" in (result.error or "")

    def test_a_later_empty_page_is_counted_not_fatal(
        self, ctx: MagicMock, config: Config, mocker: Any
    ) -> None:
        catalog_page = mocker.patch("autopilot.flows.scrape.CatalogPage").return_value
        pager = mocker.patch("autopilot.flows.scrape.PaginationPage").return_value
        catalog_page.records.side_effect = [
            [{"title": "Book 0", "price": 10.0, "in_stock": True}],
            [],
            [{"title": "Book 1", "price": 12.0, "in_stock": True}],
        ]
        pager.iter_pages.return_value = iter([1, 2, 3])

        result = ScrapeCatalogFlow(config).run(ctx)

        assert result.succeeded is True
        assert result.metrics["empty_pages"] == 1
        assert result.record_count == 2


class TestNoSleeps:
    """The scrape flow must contain no synchronisation sleep at all."""

    def test_the_flow_module_never_sleeps(self) -> None:
        from pathlib import Path

        from autopilot.flows import scrape as scrape_module
        from tests.audit import find_sleep_calls

        source = Path(scrape_module.__file__)
        offenders = [v for v in find_sleep_calls(source.parent) if v.path == source]

        assert offenders == [], f"the scrape flow must not sleep: {offenders}"

    def test_no_flow_module_sleeps(self) -> None:
        from tests.audit import SOURCE_ROOT, find_sleep_calls

        offenders = find_sleep_calls(SOURCE_ROOT / "flows")

        assert offenders == [], f"flows must never sleep: {offenders}"
