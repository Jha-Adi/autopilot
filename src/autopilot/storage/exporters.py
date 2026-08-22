"""CSV and Excel export.

The CSV is for machines; the Excel workbook is for people. The formatting applied to the
workbook - a frozen header row, an autofilter, bold headers and a currency format on price
columns - is not decoration. It is the difference between a file someone can read at a
glance and one they have to reformat before they can use it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from autopilot.core.exceptions import StorageError
from autopilot.core.logging import get_logger, log_step

_log = get_logger(__name__)

#: Columns rendered with a currency number format.
CURRENCY_COLUMNS: Final[frozenset[str]] = frozenset({"price", "total", "subtotal"})

#: Number format applied to currency columns.
CURRENCY_FORMAT: Final[str] = "#,##0.00"

#: Header fill colour, dark enough for white bold text to stay readable.
HEADER_FILL: Final[str] = "FF1F3864"

#: Widest a column is allowed to auto-size to, so one long URL cannot make a column
#: unusable.
MAX_COLUMN_WIDTH: Final[int] = 60


def to_csv(frame: pd.DataFrame, path: Path | str, index: bool = False) -> Path:
    """Write a DataFrame to CSV.

    Args:
        frame: The data to write.
        path: Destination file. Parent directories are created.
        index: Whether to write the DataFrame index as a column.

    Returns:
        The path written.

    Raises:
        StorageError: If the file could not be written.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        frame.to_csv(target, index=index, encoding="utf-8")
    except OSError as exc:
        raise StorageError(f"Could not write CSV to {target}: {exc}") from exc

    log_step(_log, "export.csv", path=str(target), rows=len(frame))
    return target


def to_excel(
    frame: pd.DataFrame,
    path: Path | str,
    sheet_name: str = "records",
    index: bool = False,
) -> Path:
    """Write a DataFrame to a formatted Excel workbook.

    Args:
        frame: The data to write.
        path: Destination file. Parent directories are created.
        sheet_name: Name of the worksheet.
        index: Whether to write the DataFrame index as a column.

    Returns:
        The path written.

    Raises:
        StorageError: If the file could not be written.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    try:
        with pd.ExcelWriter(target, engine="openpyxl") as writer:
            frame.to_excel(writer, sheet_name=sheet_name, index=index)
            _format_sheet(writer.sheets[sheet_name], frame, index=index)
    except (OSError, ValueError) as exc:
        raise StorageError(f"Could not write Excel workbook to {target}: {exc}") from exc

    log_step(_log, "export.excel", path=str(target), rows=len(frame), sheet=sheet_name)
    return target


def _format_sheet(worksheet: Worksheet, frame: pd.DataFrame, index: bool) -> None:
    """Apply the house formatting to a worksheet.

    Args:
        worksheet: The ``openpyxl`` worksheet to format.
        frame: The frame that was written, used to size and type the columns.
        index: Whether the index occupies the first column.
    """
    offset = 1 if index else 0
    header_font = Font(bold=True, color="FFFFFFFF")
    header_fill = PatternFill("solid", fgColor=HEADER_FILL)

    for position, column_name in enumerate(frame.columns, start=1 + offset):
        letter = get_column_letter(position)

        cell = worksheet[f"{letter}1"]
        cell.value = str(column_name)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")

        widest = max(
            [len(str(column_name))]
            + [len(str(value)) for value in frame[column_name].head(200).tolist()]
        )
        worksheet.column_dimensions[letter].width = min(widest + 2, MAX_COLUMN_WIDTH)

        if str(column_name).lower() in CURRENCY_COLUMNS:
            for row in range(2, len(frame) + 2):
                worksheet[f"{letter}{row}"].number_format = CURRENCY_FORMAT

    # A frozen header row and an autofilter are what make a 1000-row export navigable.
    worksheet.freeze_panes = "A2"
    if len(frame.columns):
        last_column = get_column_letter(len(frame.columns) + offset)
        worksheet.auto_filter.ref = f"A1:{last_column}{len(frame) + 1}"


def export_all(
    frame: pd.DataFrame,
    directory: Path | str,
    stem: str,
    formats: tuple[str, ...] = ("csv", "xlsx"),
) -> dict[str, Path]:
    """Write a frame in several formats at once.

    Args:
        frame: The data to write.
        directory: Destination directory.
        stem: File name without an extension, usually ``"<flow>-<run_id>"``.
        formats: Which formats to write.

    Returns:
        A mapping of format to the path written.

    Raises:
        StorageError: If an unknown format was requested.
    """
    root = Path(directory)
    written: dict[str, Path] = {}
    for fmt in formats:
        if fmt == "csv":
            written["csv"] = to_csv(frame, root / f"{stem}.csv")
        elif fmt in ("xlsx", "excel"):
            written["xlsx"] = to_excel(frame, root / f"{stem}.xlsx")
        else:
            raise StorageError(f"Unknown export format {fmt!r}; expected 'csv' or 'xlsx'")
    return written
