"""Unit tests for the books.toscrape page objects.

The parsers get the most attention here because they are the failure mode that does not
announce itself: a rating parser that always returns 0 produces a perfectly valid-looking
1000-row dataset that is entirely wrong.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from autopilot.core.config import Config, PolitenessConfig
from autopilot.core.exceptions import ElementNotFoundError, FlowError
from autopilot.core.politeness import Politeness
from autopilot.pages.base import Locator
from autopilot.pages.books import (
    BOOKS_URL,
    RATING_WORDS,
    Book,
    CatalogPage,
    PaginationPage,
    ProductPage,
    parse_availability,
    parse_price,
    parse_rating,
)


class FakeElement:
    """An element with fixed text and attributes."""

    def __init__(self, text: str = "", attributes: dict[str, str] | None = None) -> None:
        self.text = text
        self.attributes = attributes or {}
        self.clicked = 0

    def get_attribute(self, name: str) -> str | None:
        return self.attributes.get(name)

    def click(self) -> None:
        self.clicked += 1


class FakeCard:
    """A product card resolving ``find_element``/``find_elements`` from a dict."""

    def __init__(self, children: dict[Locator, Any]) -> None:
        self.children = children

    def find_element(self, by: str, selector: str) -> Any:
        found = self.children[(by, selector)]
        return found[0] if isinstance(found, list) else found

    def find_elements(self, by: str, selector: str) -> list[Any]:
        found = self.children.get((by, selector), [])
        return found if isinstance(found, list) else [found]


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


def book_card(
    title: str,
    price: str,
    rating_class: str,
    availability: str = "In stock",
    href: str = "",
) -> FakeCard:
    """Build a fake catalogue card."""
    return FakeCard(
        {
            CatalogPage.CARD_TITLE: FakeElement(title[:20], {"title": title, "href": href}),
            CatalogPage.CARD_PRICE: FakeElement(price),
            CatalogPage.CARD_RATING: FakeElement("", {"class": rating_class}),
            CatalogPage.CARD_AVAILABILITY: FakeElement(availability),
        }
    )


class TestParsePrice:
    """A mangled price must fail, never silently become zero."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("£51.77", 51.77),
            ("Â£53.74", 53.74),
            ("£13.99", 13.99),
            ("22.60", 22.60),
            ("£1,004.50", 1004.50),
        ],
    )
    def test_parses_catalogue_prices(self, text: str, expected: float) -> None:
        assert parse_price(text) == pytest.approx(expected)

    @pytest.mark.parametrize("text", ["", "£", "Price on request", "N/A"])
    def test_a_mangled_price_raises(self, text: str) -> None:
        with pytest.raises(FlowError, match="Could not parse a price"):
            parse_price(text)


class TestParseRating:
    """The rating lives in a CSS class, not the text."""

    @pytest.mark.parametrize(("word", "expected"), sorted(RATING_WORDS.items()))
    def test_every_rating_word_maps(self, word: str, expected: int) -> None:
        assert parse_rating(f"star-rating {word.capitalize()}") == expected

    def test_the_map_covers_zero_through_five(self) -> None:
        assert sorted(RATING_WORDS.values()) == [0, 1, 2, 3, 4, 5]

    def test_is_case_insensitive(self) -> None:
        assert parse_rating("star-rating THREE") == 3
        assert parse_rating("star-rating three") == 3

    @pytest.mark.parametrize("value", [None, "", "star-rating", "product_pod"])
    def test_a_missing_rating_is_zero(self, value: str | None) -> None:
        assert parse_rating(value) == 0

    def test_order_of_classes_does_not_matter(self) -> None:
        assert parse_rating("Four star-rating") == 4


class TestParseAvailability:
    """The stock count is buried in free text."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("In stock (22 available)", 22),
            ("In stock (1 available)", 1),
            ("  In stock (999 available)  ", 999),
            ("In stock", 0),
            ("Out of stock", 0),
            ("", 0),
        ],
    )
    def test_parses_stock_counts(self, text: str, expected: int) -> None:
        assert parse_availability(text) == expected


class TestBook:
    """The record shape is the contract with storage and the exporters."""

    def test_columns_is_not_a_constructor_argument(self) -> None:
        import dataclasses

        assert "COLUMNS" not in {f.name for f in dataclasses.fields(Book)}

    def test_as_record_matches_the_declared_column_order(self) -> None:
        record = Book("A Light in the Attic", 51.77, 3, 22, True, "http://x/1").as_record()

        assert tuple(record) == Book.COLUMNS
        assert record["title"] == "A Light in the Attic"
        assert record["rating"] == 3
        assert record["in_stock"] is True

    def test_key_is_the_title(self) -> None:
        assert Book("Tipping the Velvet", 53.74, 1, 20, True).key == "Tipping the Velvet"


class TestCatalogPage:
    """Extracting a page of books."""

    @pytest.fixture()
    def page(self, quiet: Politeness) -> Any:
        cards = [
            book_card(
                "A Light in the Attic",
                "£51.77",
                "star-rating Three",
                "In stock",
                "http://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html",
            ),
            book_card("Tipping the Velvet", "£53.74", "star-rating One", "In stock"),
            book_card("Soumission", "£50.10", "star-rating Four", "Out of stock"),
        ]
        return build(
            CatalogPage,
            {
                CatalogPage.CARD: cards,
                CatalogPage.CARD_PRICE: [
                    FakeElement("£51.77"),
                    FakeElement("£53.74"),
                    FakeElement("£50.10"),
                ],
            },
            quiet,
        )

    def test_path_for_page(self) -> None:
        assert CatalogPage.path_for_page(1) == "/catalogue/page-1.html"
        assert CatalogPage.path_for_page(50) == "/catalogue/page-50.html"

    def test_open_page_navigates_to_the_right_url(self, page: Any) -> None:
        page.open_page(7)

        page.driver.get.assert_called_once_with(f"{BOOKS_URL}/catalogue/page-7.html")

    def test_titles_use_the_full_title_attribute(self, page: Any) -> None:
        assert page.titles() == ["A Light in the Attic", "Tipping the Velvet", "Soumission"]

    def test_prices_are_floats(self, page: Any) -> None:
        assert page.prices() == [51.77, 53.74, 50.10]

    def test_ratings_come_from_the_class_attribute(self, page: Any) -> None:
        assert page.ratings() == [3, 1, 4]

    def test_availability_reflects_stock(self, page: Any) -> None:
        assert page.availability() == [1, 1, 0]

    def test_books_extracts_full_records(self, page: Any) -> None:
        books = page.books()

        assert len(books) == 3
        assert books[0] == Book(
            title="A Light in the Attic",
            price=51.77,
            rating=3,
            availability=1,
            in_stock=True,
            url="http://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html",
        )
        assert books[2].in_stock is False

    def test_records_are_flat_dicts(self, page: Any) -> None:
        records = page.records()

        assert len(records) == 3
        assert tuple(records[0]) == Book.COLUMNS

    def test_an_empty_page_yields_no_books(self, quiet: Politeness) -> None:
        page = build(CatalogPage, {}, quiet)

        assert page.books() == []
        assert page.titles() == []

    def test_a_numeric_availability_is_preferred(self, quiet: Politeness) -> None:
        page = build(
            CatalogPage,
            {
                CatalogPage.CARD: [
                    book_card("X", "£1.00", "star-rating Two", "In stock (22 available)")
                ]
            },
            quiet,
        )

        assert page.books()[0].availability == 22

    def test_open_book_clicks_the_link(self, page: Any) -> None:
        page.open_book(1)

        cards = page.wait.elements[CatalogPage.CARD]
        assert cards[1].children[CatalogPage.CARD_TITLE].clicked == 1

    @pytest.mark.parametrize("index", [-1, 3, 99])
    def test_open_book_with_a_bad_index_raises(self, page: Any, index: int) -> None:
        with pytest.raises(FlowError, match="out of range"):
            page.open_book(index)


class TestProductPage:
    """The detail page carries the real stock count and the UPC."""

    def test_reads_the_detail_fields(self, quiet: Politeness) -> None:
        page = build(
            ProductPage,
            {
                ProductPage.TITLE: FakeElement("A Light in the Attic"),
                ProductPage.PRICE: FakeElement("£51.77"),
                ProductPage.RATING: FakeElement("", {"class": "star-rating Three"}),
                ProductPage.AVAILABILITY: FakeElement("In stock (22 available)"),
            },
            quiet,
        )

        assert page.title() == "A Light in the Attic"
        assert page.price() == 51.77
        assert page.rating() == 3
        assert page.availability_count() == 22

    def test_title_does_not_shadow_the_browser_tab_title(self, quiet: Politeness) -> None:
        page = build(ProductPage, {ProductPage.TITLE: FakeElement("Soumission")}, quiet)
        page.driver.title = "Soumission | Books to Scrape"

        assert page.title() == "Soumission"
        assert page.page_title == "Soumission | Books to Scrape"

    def test_product_information_becomes_a_mapping(self, quiet: Politeness) -> None:
        rows = [
            FakeCard(
                {
                    ProductPage.TABLE_HEADER: [FakeElement("UPC")],
                    ProductPage.TABLE_CELL: [FakeElement("a897fe39b1053632")],
                }
            ),
            FakeCard(
                {
                    ProductPage.TABLE_HEADER: [FakeElement("Availability")],
                    ProductPage.TABLE_CELL: [FakeElement("In stock (22 available)")],
                }
            ),
            FakeCard({ProductPage.TABLE_HEADER: [], ProductPage.TABLE_CELL: []}),
        ]
        page = build(ProductPage, {ProductPage.TABLE_ROW: rows}, quiet)

        information = page.product_information()

        assert information["UPC"] == "a897fe39b1053632"
        assert information["Availability"] == "In stock (22 available)"
        assert page.upc() == "a897fe39b1053632"

    def test_missing_upc_is_an_empty_string(self, quiet: Politeness) -> None:
        assert build(ProductPage, {ProductPage.TABLE_ROW: []}, quiet).upc() == ""

    def test_description_is_read_when_present(self, quiet: Politeness) -> None:
        page = build(
            ProductPage, {ProductPage.DESCRIPTION: FakeElement("It's hard to imagine...")}, quiet
        )

        assert page.description().startswith("It's hard to imagine")

    def test_missing_description_is_an_empty_string(self, quiet: Politeness) -> None:
        assert build(ProductPage, {}, quiet).description() == ""


class TestPaginationPage:
    """Walking to the end of the catalogue, and knowing when to stop."""

    def test_has_next_is_true_when_the_link_exists(self, quiet: Politeness) -> None:
        page = build(PaginationPage, {PaginationPage.NEXT: FakeElement("next")}, quiet)

        assert page.has_next() is True

    def test_has_next_is_false_on_the_last_page(self, quiet: Politeness) -> None:
        assert build(PaginationPage, {}, quiet).has_next() is False

    def test_next_page_clicks_through(self, quiet: Politeness) -> None:
        link = FakeElement("next")
        page = build(PaginationPage, {PaginationPage.NEXT: link}, quiet)

        page.next_page()

        assert link.clicked == 1

    def test_next_page_on_the_last_page_raises(self, quiet: Politeness) -> None:
        page = build(PaginationPage, {}, quiet)

        with pytest.raises(FlowError, match="already on the last page"):
            page.next_page()

    def test_current_page_and_page_count(self, quiet: Politeness) -> None:
        page = build(PaginationPage, {PaginationPage.CURRENT: FakeElement("Page 3 of 50")}, quiet)

        assert page.current_page() == 3
        assert page.page_count() == 50

    def test_a_missing_indicator_reports_a_single_page(self, quiet: Politeness) -> None:
        page = build(PaginationPage, {}, quiet)

        assert page.current_page() == 1
        assert page.page_count() == 1

    def test_an_unparseable_indicator_reports_a_single_page(self, quiet: Politeness) -> None:
        page = build(PaginationPage, {PaginationPage.CURRENT: FakeElement("???")}, quiet)

        assert page.page_count() == 1

    def test_iter_pages_walks_until_has_next_is_false(self, quiet: Politeness) -> None:
        page = build(PaginationPage, {PaginationPage.NEXT: FakeElement("next")}, quiet)
        remaining = [True, True, True, False]
        page.has_next = lambda timeout=3: remaining.pop(0)  # type: ignore[method-assign]

        assert list(page.iter_pages()) == [1, 2, 3, 4]

    def test_iter_pages_respects_max_pages(self, quiet: Politeness) -> None:
        page = build(PaginationPage, {PaginationPage.NEXT: FakeElement("next")}, quiet)
        page.has_next = lambda timeout=3: True  # type: ignore[method-assign]

        assert list(page.iter_pages(max_pages=3)) == [1, 2, 3]

    def test_a_single_page_catalogue_yields_one_page(self, quiet: Politeness) -> None:
        page = build(PaginationPage, {}, quiet)

        assert list(page.iter_pages()) == [1]

    def test_iter_pages_navigates_between_pages(self, quiet: Politeness) -> None:
        link = FakeElement("next")
        page = build(PaginationPage, {PaginationPage.NEXT: link}, quiet)
        remaining = [True, True, False]
        page.has_next = lambda timeout=3: remaining.pop(0)  # type: ignore[method-assign]

        list(page.iter_pages())

        assert link.clicked == 2
