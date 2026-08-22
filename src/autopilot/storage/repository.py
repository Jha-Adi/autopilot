"""Persistence for runs and the records they produce.

The repository is the only place that opens a session. Everything above it works in plain
dicts and :class:`~autopilot.flows.base.FlowResult` objects, so a flow never has to know
SQLAlchemy exists and a test never has to stand up a database to exercise a flow.
"""

from __future__ import annotations

from typing import Any, Callable, Iterable

from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from autopilot.core.exceptions import StorageError
from autopilot.core.logging import get_logger, log_step
from autopilot.storage.models import Base, Record, Run

_log = get_logger(__name__)

#: Payload keys tried, in order, when a record does not name its own key.
DEFAULT_KEY_FIELDS: tuple[str, ...] = ("key", "title", "name", "id", "url")


def derive_key(payload: dict[str, Any], key_fields: Iterable[str] = DEFAULT_KEY_FIELDS) -> str:
    """Pick the field that identifies a record across runs.

    Args:
        payload: The record.
        key_fields: Candidate field names, tried in order.

    Returns:
        The first non-empty candidate as a string, or an empty string when none matched.
    """
    for field in key_fields:
        value = payload.get(field)
        if value not in (None, ""):
            return str(value)
    return ""


class Repository:
    """Read and write run history.

    Args:
        database_url: A SQLAlchemy URL, for example ``sqlite:///autopilot.db``.
        echo: Whether SQLAlchemy should log the SQL it emits.
    """

    def __init__(self, database_url: str = "sqlite:///autopilot.db", echo: bool = False) -> None:
        """Create the engine and session factory."""
        self.database_url = database_url
        try:
            self._engine = create_engine(database_url, echo=echo, future=True)
        except SQLAlchemyError as exc:
            raise StorageError(f"Could not open database {database_url!r}: {exc}") from exc
        self._session_factory: Callable[[], Session] = sessionmaker(
            bind=self._engine, expire_on_commit=False, future=True
        )

    @property
    def engine(self) -> Any:
        """The underlying SQLAlchemy engine."""
        return self._engine

    def init_db(self) -> None:
        """Create every table if it does not already exist.

        Raises:
            StorageError: If the schema could not be created.
        """
        try:
            Base.metadata.create_all(self._engine)
        except SQLAlchemyError as exc:
            raise StorageError(f"Could not create schema: {exc}") from exc
        log_step(_log, "storage.schema_ready", database=self.database_url)

    def session(self) -> Session:
        """Open a new session.

        Returns:
            A session the caller is responsible for closing.
        """
        return self._session_factory()

    def save_run(self, result: Any) -> Run:
        """Persist one flow result and every record it produced.

        Args:
            result: A :class:`~autopilot.flows.base.FlowResult`.

        Returns:
            The persisted :class:`~autopilot.storage.models.Run`.

        Raises:
            StorageError: If the write failed.
        """
        run = Run(
            run_id=result.run_id,
            flow=result.flow,
            status=result.status,
            started_at=result.started_at,
            finished_at=result.finished_at,
            duration_seconds=result.duration_seconds,
            record_count=result.record_count,
            error=result.error,
            metrics=dict(result.metrics),
        )
        run.records = [
            Record(run_id=result.run_id, key=derive_key(payload), payload=dict(payload))
            for payload in result.records
        ]

        try:
            with self.session() as session:
                session.add(run)
                session.commit()
        except SQLAlchemyError as exc:
            raise StorageError(f"Could not save run {result.run_id}: {exc}") from exc

        log_step(
            _log,
            "storage.run_saved",
            run_id=run.run_id,
            flow=run.flow,
            status=run.status,
            records=run.record_count,
        )
        return run

    def get_run(self, run_id: str) -> Run | None:
        """Fetch one run by its identifier.

        Args:
            run_id: The run identifier.

        Returns:
            The run, or ``None`` when it does not exist.
        """
        with self.session() as session:
            return session.scalar(select(Run).where(Run.run_id == run_id))

    def runs_for(self, flow: str | None = None, limit: int = 20) -> list[Run]:
        """List recent runs, newest first.

        Args:
            flow: Restrict to one flow. ``None`` lists every flow.
            limit: Maximum number of runs to return.

        Returns:
            The matching runs, most recent first.
        """
        statement = select(Run).order_by(Run.started_at.desc(), Run.id.desc()).limit(limit)
        if flow is not None:
            statement = statement.where(Run.flow == flow)
        with self.session() as session:
            return list(session.scalars(statement))

    def records_for(self, run_id: str) -> list[dict[str, Any]]:
        """Return the payloads a run produced.

        Args:
            run_id: The run identifier.

        Returns:
            One payload dict per record, in insertion order.
        """
        statement = select(Record).where(Record.run_id == run_id).order_by(Record.id)
        with self.session() as session:
            return [dict(record.payload) for record in session.scalars(statement)]

    def latest_run(self, flow: str, status: str | None = "success") -> Run | None:
        """Return the most recent run of a flow.

        Args:
            flow: The flow's registry name.
            status: Restrict to runs with this status. ``None`` accepts any status.

        Returns:
            The newest matching run, or ``None``.
        """
        statement = (
            select(Run).where(Run.flow == flow).order_by(Run.started_at.desc(), Run.id.desc())
        )
        if status is not None:
            statement = statement.where(Run.status == status)
        with self.session() as session:
            return session.scalar(statement.limit(1))

    def latest_snapshot(self, flow: str) -> list[dict[str, Any]]:
        """Return the records from the most recent successful run of a flow.

        This is what the monitor flow diffs against.

        Args:
            flow: The flow's registry name.

        Returns:
            The previous snapshot's records, or an empty list when there is no prior run.
        """
        run = self.latest_run(flow, status="success")
        if run is None:
            log_step(_log, "storage.no_previous_snapshot", flow=flow)
            return []
        return self.records_for(run.run_id)

    def delete_run(self, run_id: str) -> bool:
        """Delete a run and its records.

        Deletes through the ORM rather than with a bulk ``DELETE`` so the
        ``cascade="all, delete-orphan"`` on the relationship removes the records. A bulk
        statement bypasses the cascade and would leave orphaned rows behind.

        Args:
            run_id: The run identifier.

        Returns:
            ``True`` when a run was deleted.
        """
        with self.session() as session:
            run = session.scalar(select(Run).where(Run.run_id == run_id))
            if run is None:
                return False
            session.delete(run)
            session.commit()
        return True

    def run_count(self, flow: str | None = None) -> int:
        """Count stored runs.

        Args:
            flow: Restrict to one flow. ``None`` counts every flow.

        Returns:
            The number of runs.
        """
        statement = select(func.count()).select_from(Run)
        if flow is not None:
            statement = statement.where(Run.flow == flow)
        with self.session() as session:
            return int(session.scalar(statement) or 0)

    def dispose(self) -> None:
        """Release the engine's connection pool."""
        self._engine.dispose()
