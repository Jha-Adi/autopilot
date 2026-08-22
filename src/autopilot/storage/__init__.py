"""Storage: normalisation, persistence and export.

Records leave a flow as plain dicts, become a typed DataFrame in
:mod:`~autopilot.storage.normalise`, are persisted by
:class:`~autopilot.storage.repository.Repository`, and are written out by
:mod:`~autopilot.storage.exporters`.
"""

from __future__ import annotations

from autopilot.storage.exporters import export_all, to_csv, to_excel
from autopilot.storage.models import Base, Record, Run
from autopilot.storage.normalise import BOOK_COLUMNS, summarise, to_dataframe
from autopilot.storage.repository import Repository

__all__ = [
    "BOOK_COLUMNS",
    "Base",
    "Record",
    "Repository",
    "Run",
    "export_all",
    "summarise",
    "to_csv",
    "to_dataframe",
    "to_excel",
]
