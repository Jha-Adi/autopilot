"""Turn flow records into a well-typed DataFrame.

Every flow produces a list of plain dicts. This module is the single point where those
become a DataFrame with known columns and known dtypes, so that everything downstream -
SQLite, CSV, Excel, the snapshot diff - agrees on what a record looks like.

Two rules apply here:

* **Vectorised only.** No ``iterrows``, no ``.apply(axis=1)``. On a 1000-row catalogue the
  difference is invisible; the habit is what matters, and the guard in
  ``tests/unit/test_normalise.py`` enforces it.
* **A stable column order.** A CSV whose columns move between runs is a CSV nothing can
  diff.
"""

from __future__ import annotations

from typing import Any, Final, Iterable, Mapping, Sequence

import pandas as pd

#: Columns produced by the catalogue scrape, in the order they are written out.
BOOK_COLUMNS: Final[tuple[str, ...]] = (
    "title",
    "price",
    "rating",
    "availability",
    "in_stock",
    "url",
)

#: Columns whose values must end up as floats.
FLOAT_COLUMNS: Final[frozenset[str]] = frozenset({"price", "total", "subtotal"})

#: Columns whose values must end up as integers.
INT_COLUMNS: Final[frozenset[str]] = frozenset({"rating", "availability", "quantity"})

#: Columns whose values must end up as booleans.
BOOL_COLUMNS: Final[frozenset[str]] = frozenset({"in_stock"})


def to_dataframe(
    records: Iterable[Mapping[str, Any]],
    columns: Sequence[str] | None = None,
) -> pd.DataFrame:
    """Build a typed DataFrame from flow records.

    Args:
        records: The records a flow produced.
        columns: Column order to enforce. Defaults to the union of the keys present,
            ordered by first appearance, so a flow with its own shape still round-trips.

    Returns:
        A DataFrame with a stable column order and coerced dtypes. An empty input yields an
        empty DataFrame that still has the requested columns, so a caller can concatenate
        or export it without a special case.
    """
    rows = [dict(record) for record in records]

    if columns is None:
        ordered: list[str] = []
        for row in rows:
            for key in row:
                if key not in ordered:
                    ordered.append(key)
        columns = ordered

    if not rows:
        return _empty_frame(columns)

    frame = pd.DataFrame(rows)

    for column in columns:
        if column not in frame.columns:
            frame[column] = pd.NA

    frame = frame[list(columns)]
    return coerce_dtypes(frame)


def coerce_dtypes(frame: pd.DataFrame) -> pd.DataFrame:
    """Coerce known columns to their intended dtype.

    Coercion is vectorised and forgiving: a value that cannot be converted becomes
    ``NaN``/``0`` rather than raising, because one malformed row should not discard the
    other 999.

    Args:
        frame: The frame to coerce, which is not modified.

    Returns:
        A new frame with coerced dtypes.
    """
    result = frame.copy()

    for column in result.columns:
        if column in FLOAT_COLUMNS:
            result[column] = pd.to_numeric(result[column], errors="coerce").astype("float64")
        elif column in INT_COLUMNS:
            result[column] = (
                pd.to_numeric(result[column], errors="coerce").fillna(0).astype("int64")
            )
        elif column in BOOL_COLUMNS:
            result[column] = _to_bool(result[column])

    return result


def _to_bool(series: pd.Series) -> pd.Series:
    """Coerce a column to boolean without a row-wise loop.

    Args:
        series: The column to coerce.

    Returns:
        A boolean series; unrecognised values become ``False``.
    """
    if series.dtype == bool:
        return series
    lowered = series.astype("string").str.strip().str.lower()
    return lowered.isin(["true", "1", "yes", "y", "in stock"]).fillna(False).astype(bool)


def _empty_frame(columns: Sequence[str]) -> pd.DataFrame:
    """Build an empty frame that still carries the right columns and dtypes.

    Args:
        columns: The column order to produce.

    Returns:
        An empty, correctly typed DataFrame.
    """
    frame = pd.DataFrame({column: pd.Series(dtype="object") for column in columns})
    return coerce_dtypes(frame)


def summarise(frame: pd.DataFrame) -> dict[str, Any]:
    """Compute headline statistics for a normalised frame.

    Args:
        frame: A frame produced by :func:`to_dataframe`.

    Returns:
        A mapping of statistic name to value, using only vectorised aggregations.
    """
    summary: dict[str, Any] = {"rows": int(len(frame)), "columns": list(frame.columns)}
    if frame.empty:
        return summary

    if "price" in frame.columns:
        prices = frame["price"].dropna()
        if not prices.empty:
            summary["price_min"] = float(prices.min())
            summary["price_max"] = float(prices.max())
            summary["price_mean"] = round(float(prices.mean()), 2)
            summary["price_total"] = round(float(prices.sum()), 2)
    if "rating" in frame.columns:
        summary["rating_mean"] = round(float(frame["rating"].mean()), 2)
        summary["rating_counts"] = {
            int(rating): int(count)
            for rating, count in frame["rating"].value_counts().sort_index().items()
        }
    if "in_stock" in frame.columns:
        summary["in_stock"] = int(frame["in_stock"].sum())
        summary["out_of_stock"] = int((~frame["in_stock"]).sum())

    return summary
