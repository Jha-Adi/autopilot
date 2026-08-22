"""SQLAlchemy models for run history.

Two tables, and the shape is deliberate:

* ``runs`` - one row per flow execution, successful or not. Failed runs are kept because
  "this flow has failed every night for a week" is only visible if the failures are stored.
* ``records`` - the rows a run produced, with the payload kept as JSON rather than as a
  wide table. Different flows produce genuinely different shapes, and a schema migration
  per flow would be a tax on adding flows.

The ``key`` column is what makes snapshot diffing cheap: it is indexed, and it holds
whatever identifies a record across runs (a book title, a product name).
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> dt.datetime:
    """Return the current UTC time.

    A module-level function rather than ``datetime.utcnow`` so tests can patch it and so
    the value is timezone-aware.

    Returns:
        The current time in UTC.
    """
    return dt.datetime.now(dt.timezone.utc)


class Base(DeclarativeBase):
    """Declarative base for every AutoPilot model."""


class Run(Base):
    """One execution of one flow.

    Attributes:
        id: Surrogate primary key.
        run_id: The run identifier stamped on every log line and artifact path.
        flow: The flow's registry name.
        status: ``success`` or ``failed``.
        started_at: When the flow started.
        finished_at: When the flow finished.
        duration_seconds: How long it took.
        record_count: How many records it produced.
        error: The failure message, when there was one.
        metrics: Flow-specific scalars, stored as JSON.
        records: The rows this run produced.
    """

    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    flow: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    status: Mapped[str] = mapped_column(String(16), index=True, nullable=False)
    started_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    record_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    records: Mapped[list[Record]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (Index("ix_runs_flow_started", "flow", "started_at"),)

    def __repr__(self) -> str:
        """Return a debugging representation."""
        return f"<Run {self.run_id} {self.flow} {self.status} records={self.record_count}>"


class Record(Base):
    """One row produced by a run.

    Attributes:
        id: Surrogate primary key.
        run_id: The owning run's identifier.
        key: Stable identity for diffing this record across runs.
        payload: The record itself, as JSON.
        created_at: When the row was written.
        run: The owning run.
    """

    __tablename__ = "records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("runs.run_id", ondelete="CASCADE"), index=True, nullable=False
    )
    key: Mapped[str] = mapped_column(String(512), index=True, default="", nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    run: Mapped[Run] = relationship(back_populates="records")

    __table_args__ = (Index("ix_records_run_key", "run_id", "key"),)

    def __repr__(self) -> str:
        """Return a debugging representation."""
        return f"<Record {self.key!r} run={self.run_id}>"
