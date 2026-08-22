"""Page objects for books.toscrape.com.

books.toscrape.com is a sandbox published by Scrapinghub explicitly for practising
scraping: 1000 books over 50 pages, with deliberately awkward details that a real site
would also have.

Two of those details drive most of the code here:

* the **rating** is encoded in a CSS class (``star-rating Three``), not in the text, so it
  has to be read from the class attribute and mapped through a word-to-number table;
* the **availability** is free text (``"In stock (22 available)"``), so the count has to be
  pulled out with a pattern rather than parsed as a number.

Both are the kind of thing that silently produces zeros if you get them wrong, which is why
each has its own parser with its own tests rather than being inlined into the flow.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, ClassVar, Final, Iterator

from selenium.webdriver.common.by import By

from autopilot.core.exceptions import FlowError
from autopilot.core.logging import get_logger, log_step
from autopilot.pages.base import BasePage, Locator

_log = get_logger(__name__)

#: Origin every books.toscrape page hangs off.
BOOKS_URL: Final[str] = "https://books.toscrape.com"

#: The catalogue's rating words, mapped to their numeric value.
RATING_WORDS: Final[dict[str, int]] = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
}

#: Matches the price in ``"£51.77"``. The site serves a stray UTF-8 sequence before the
#: pound sign on some pages, so anchoring on the digits is more reliable than on the symbol.
_PRICE_PATTERN: Final[re.Pattern[str]] = re.compile(r"(\d+(?:\.\d+)?)")

#: Matches the count in ``"In stock (22 available)"``.
_AVAILABILITY_PATTERN: Final[re.Pattern[str]] = re.compile(r"(\d+)\s+available", re.IGNORECASE)

#: Matches the page numbers in ``"Page 3 of 50"``.
_PAGE_OF_PATTERN: Final[re.Pattern[str]] = re.compile(r"page\s+(\d+)\s+of\s+(\d+)", re.IGNORECASE)


def parse_price(text: str) -> float:
    """Parse a catalogue price into a float.

    Args:
        text: The price as shown, for example ``"£51.77"``.

    Returns:
        The numeric value.

    Raises:
        FlowError: If no number is present. Returning ``0.0`` for an unparseable price
            would quietly poison every average and total computed downstream.
    """
    match = _PRICE_PATTERN.search(text.replace(",", ""))
    if match is None:
        raise FlowError(f"Could not parse a price from {text!r}", step="parse_price")
    return float(match.group(1))


def parse_rating(class_attribute: str | None) -> int:
    """Turn a ``star-rating`` class attribute into a number.

    Args:
        class_attribute: The element's class attribute, for example
            ``"star-rating Three"``.

    Returns:
        The rating from 0 to 5, or ``0`` when no rating word is present. Unlike a price,
        a missing rating is a legitimate state on this site rather than a parse failure.
    """
    if not class_attribute:
        return 0
    for token in class_attribute.split():
        rating = RATING_WORDS.get(token.lower())
        if rating is not None:
            return rating
    return 0


def parse_availability(text: str) -> int:
    """Pull the stock count out of the availability blurb.

    Args:
        text: The availability text, for example ``"In stock (22 available)"``.

    Returns:
        The number available, or ``0`` when the text says nothing numeric - which is what
        the site shows for an out-of-stock title.
    """
    match = _AVAILABILITY_PATTERN.search(text)
    return int(match.group(1)) if match else 0


@dataclass(frozen=True, slots=True)
class Book:
    """One catalogue entry.

    Attributes:
        title: The book's full title.
        price: The price in pounds.
        rating: The star rating, 0 to 5.
        availability: The stock count.
        in_stock: Whether the site says it is in stock.
        url: The product page URL, when known.
    """

    title: str
    price: float
    rating: int
    availability: int
    in_stock: bool
    url: str = ""

    #: Column order used everywhere this record is written out. ClassVar, not Final:
    #: dataclasses treat a bare Final annotation as a *field*, which would silently add
    #: COLUMNS to the constructor.
    COLUMNS: ClassVar[tuple[str, ...]] = (
        "title",
        "price",
        "rating",
        "availability",
        "in_stock",
        "url",
    )

    def as_record(self) -> dict[str, Any]:
        """Return a flat mapping suitable for storage and export.

        Returns:
            The book's fields in :attr:`COLUMNS` order.
        """
        return {
            "title": self.title,
            "price": self.price,
            "rating": self.rating,
            "availability": self.availability,
            "in_stock": self.in_stock,
            "url": self.url,
        }

    @property
    def key(self) -> str:
        """A stable identity for diffing snapshots between runs."""
        return self.title


class CatalogPage(BasePage):
    """One page of the book catalogue."""

    BASE_URL = BOOKS_URL
    PATH = "/catalogue/page-1.html"

    CARD: Locator = (By.CSS_SELECTOR, "article.product_pod")
    CARD_TITLE: Locator = (By.CSS_SELECTOR, "h3 > a")
    CARD_PRICE: Locator = (By.CSS_SELECTOR, "p.price_color")
    CARD_RATING: Locator = (By.CSS_SELECTOR, "p.star-rating")
    CARD_AVAILABILITY: Locator = (By.CSS_SELECTOR, "p.instock.availability")

    @staticmethod
    def path_for_page(page_number: int) -> str:
        """Return the catalogue path for a page number.

        Args:
            page_number: 1-based page number.

        Returns:
            The relative path, for example ``"/catalogue/page-3.html"``.
        """
        return f"/catalogue/page-{page_number}.html"

    def open_page(self, page_number: int) -> CatalogPage:
        """Navigate to one page of the catalogue.

        Args:
            page_number: 1-based page number.

        Returns:
            This page.
        """
        self.open(self.path_for_page(page_number))
        return self

    def book_cards(self) -> list[Any]:
        """Return the raw product cards on this page.

        Returns:
            One element per book, in listing order.
        """
        return self.find_all(self.CARD)

    def titles(self) -> list[str]:
        """Return every book title on this page.

        The title lives in the link's ``title`` attribute, because the visible text is
        truncated with an ellipsis for anything long.

        Returns:
            The full titles, in listing order.
        """
        return [self._card_title(card) for card in self.book_cards()]

    def prices(self) -> list[float]:
        """Return every price on this page.

        Returns:
            The prices as floats, in listing order.
        """
        return [parse_price(text) for text in self.texts_of(self.CARD_PRICE)]

    def ratings(self) -> list[int]:
        """Return every star rating on this page.

        Returns:
            The ratings from 0 to 5, in listing order.
        """
        return [
            parse_rating(card.find_element(*self.CARD_RATING).get_attribute("class"))
            for card in self.book_cards()
        ]

    def availability(self) -> list[int]:
        """Return every stock count on this page.

        Returns:
            The counts, in listing order. This listing view does not show a number, so
            every in-stock entry reports ``1``; the product page has the real count.
        """
        counts: list[int] = []
        for card in self.book_cards():
            text = card.find_element(*self.CARD_AVAILABILITY).text
            parsed = parse_availability(text)
            counts.append(parsed if parsed else int("in stock" in text.lower()))
        return counts

    def records(self) -> list[dict[str, Any]]:
        """Return every book on this page as a flat record.

        Returns:
            One record per book, in listing order.
        """
        return [book.as_record() for book in self.books()]

    def books(self) -> list[Book]:
        """Return every book on this page.

        Returns:
            One :class:`Book` per card, in listing order.
        """
        books: list[Book] = []
        for card in self.book_cards():
            availability_text = card.find_element(*self.CARD_AVAILABILITY).text
            parsed_availability = parse_availability(availability_text)
            in_stock = "in stock" in availability_text.lower()
            link = card.find_element(*self.CARD_TITLE)
            books.append(
                Book(
                    title=self._card_title(card),
                    price=parse_price(card.find_element(*self.CARD_PRICE).text),
                    rating=parse_rating(
                        card.find_element(*self.CARD_RATING).get_attribute("class")
                    ),
                    availability=parsed_availability or int(in_stock),
                    in_stock=in_stock,
                    url=link.get_attribute("href") or "",
                )
            )
        log_step(_log, "books.page_parsed", books=len(books), url=self.current_url)
        return books

    def open_book(self, index: int) -> None:
        """Open the product page for one book on this page.

        Args:
            index: Zero-based position in the listing.

        Raises:
            FlowError: If the index is out of range.
        """
        cards = self.book_cards()
        if not 0 <= index < len(cards):
            raise FlowError(
                f"Book index {index} out of range; this page lists {len(cards)} books",
                step="open_book",
            )
        self.click_element(cards[index].find_element(*self.CARD_TITLE), self.CARD_TITLE)

    def _card_title(self, card: Any) -> str:
        """Return the full title from a card.

        Args:
            card: A product card element.

        Returns:
            The ``title`` attribute of the card's link, falling back to its visible text.
        """
        link = card.find_element(*self.CARD_TITLE)
        return (link.get_attribute("title") or link.text or "").strip()


class ProductPage(BasePage):
    """A single book's product page."""

    BASE_URL = BOOKS_URL
    PATH = "/catalogue/"

    TITLE: Locator = (By.CSS_SELECTOR, "div.product_main h1")
    PRICE: Locator = (By.CSS_SELECTOR, "div.product_main p.price_color")
    RATING: Locator = (By.CSS_SELECTOR, "div.product_main p.star-rating")
    AVAILABILITY: Locator = (By.CSS_SELECTOR, "div.product_main p.availability")
    DESCRIPTION: Locator = (By.CSS_SELECTOR, "#product_description ~ p")
    TABLE_ROW: Locator = (By.CSS_SELECTOR, "table.table-striped tr")
    TABLE_HEADER: Locator = (By.TAG_NAME, "th")
    TABLE_CELL: Locator = (By.TAG_NAME, "td")

    def title(self) -> str:
        """Return the book's title.

        Note this shadows nothing: the browser's tab title is
        :attr:`~autopilot.pages.base.BasePage.page_title`, deliberately named differently
        so that a page object can expose its *content* title without the two colliding.

        Returns:
            The title as shown on the product page.
        """
        return self.text_of(self.TITLE)

    def price(self) -> float:
        """Return the book's price.

        Returns:
            The price in pounds.
        """
        return parse_price(self.text_of(self.PRICE))

    def rating(self) -> int:
        """Return the book's star rating.

        Returns:
            The rating from 0 to 5.
        """
        return parse_rating(self.attribute_of(self.RATING, "class"))

    def availability_count(self) -> int:
        """Return how many copies the site says are in stock.

        Returns:
            The stock count, or ``0`` when out of stock.
        """
        return parse_availability(self.text_of(self.AVAILABILITY))

    def product_information(self) -> dict[str, str]:
        """Return the product information table as a mapping.

        Returns:
            Header to value, for example ``{"UPC": "a897fe39b1053632", ...}``.
        """
        information: dict[str, str] = {}
        for row in self.find_all(self.TABLE_ROW):
            headers = row.find_elements(*self.TABLE_HEADER)
            cells = row.find_elements(*self.TABLE_CELL)
            if headers and cells:
                information[headers[0].text.strip()] = cells[0].text.strip()
        return information

    def upc(self) -> str:
        """Return the book's UPC.

        Returns:
            The UPC, or an empty string when the table does not carry one.
        """
        return self.product_information().get("UPC", "")

    def description(self) -> str:
        """Return the book's description.

        Returns:
            The blurb, or an empty string. Not every title on the site has one.
        """
        if not self.is_visible(self.DESCRIPTION, timeout=3):
            return ""
        return self.text_of(self.DESCRIPTION)


class PaginationPage(BasePage):
    """The catalogue's pager.

    Walking the catalogue means answering one question repeatedly: is there another page?
    Asking the *site* through :meth:`has_next` rather than counting to a hard-coded 50
    means the walk still terminates correctly when the catalogue grows or shrinks.
    """

    BASE_URL = BOOKS_URL
    PATH = "/catalogue/page-1.html"

    NEXT: Locator = (By.CSS_SELECTOR, "li.next > a")
    PREVIOUS: Locator = (By.CSS_SELECTOR, "li.previous > a")
    CURRENT: Locator = (By.CSS_SELECTOR, "li.current")

    def has_next(self, timeout: float = 3) -> bool:
        """Return whether a next page exists.

        Args:
            timeout: Seconds to wait for the pager. Short by default: on the last page the
                answer is "no", and the full default wait would be spent 50 times.

        Returns:
            ``True`` when the pager shows a "next" link.
        """
        return self.is_visible(self.NEXT, timeout=timeout)

    def next_page(self) -> None:
        """Follow the "next" link.

        Raises:
            FlowError: If there is no next page. Callers should check :meth:`has_next`
                first; this makes the mistake loud rather than silent.
        """
        if not self.has_next():
            raise FlowError("No next page: already on the last page", step="next_page")
        self.click(self.NEXT)

    def _page_numbers(self) -> tuple[int, int]:
        """Parse the ``"Page N of M"`` indicator.

        Returns:
            ``(current, total)``, or ``(1, 1)`` when the indicator is missing.
        """
        if not self.is_visible(self.CURRENT, timeout=3):
            return (1, 1)
        match = _PAGE_OF_PATTERN.search(self.text_of(self.CURRENT))
        if match is None:
            return (1, 1)
        return int(match.group(1)), int(match.group(2))

    def current_page(self) -> int:
        """Return the 1-based number of the current page.

        Returns:
            The current page number.
        """
        return self._page_numbers()[0]

    def page_count(self) -> int:
        """Return how many pages the catalogue has.

        Returns:
            The total page count.
        """
        return self._page_numbers()[1]

    def iter_pages(self, max_pages: int | None = None) -> Iterator[int]:
        """Yield each page number as the pager walks the catalogue.

        The walk is driven by :meth:`has_next`, not by a page count, so it stops exactly
        when the site says there is nothing more.

        Args:
            max_pages: Stop after this many pages. ``None`` walks the whole catalogue.

        Yields:
            The 1-based number of each page visited, after navigating to it.
        """
        visited = 0
        while True:
            visited += 1
            yield visited
            if max_pages is not None and visited >= max_pages:
                log_step(_log, "books.pagination.capped", pages=visited, max_pages=max_pages)
                return
            if not self.has_next():
                log_step(_log, "books.pagination.finished", pages=visited)
                return
            # Click directly rather than going through next_page(): has_next() was just
            # answered, and next_page() would ask the browser the same question again.
            # Over a 50-page walk that is 50 redundant explicit waits.
            self.click(self.NEXT)
