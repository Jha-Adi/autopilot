"""Unit tests for normalisation, SQLite persistence and the exporters.

The database tests run against a real SQLite file in ``tmp_path`` rather than a mock: the
whole value of this layer is that the SQL is correct, and a mocked session would assert
nothing about that.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook

from autopilot.core.exceptions import StorageError
from autopilot.flows.base import STATUS_FAILED, FlowResult
from autopilot.storage.exporters import (
    CURRENCY_FORMAT,
    MAX_COLUMN_WIDTH,
    export_all,
    to_csv,
    to_excel,
)
from autopilot.storage.normalise import BOOK_COLUMNS, summarise, to_dataframe
from autopilot.storage.repository import Repository, derive_key

BOOKS = [
    {
        "title": "A Light in the Attic",
        "price": "51.77",
        "rating": "3",
        "availability": "22",
        "in_stock": True,
        "url": "https://books.toscrape.com/catalogue/a-light_1/index.html",
    },
    {
        "title": "Tipping the Velvet",
        "price": 53.74,
        "rating": 1,
        "availability": 20,
        "in_stock": True,
        "url": "https://books.toscrape.com/catalogue/tipping_2/index.html",
    },
    {
        "title": "Soumission",
        "price": 50.10,
        "rating": 4,
        "availability": 0,
        "in_stock": False,
        "url": "https://books.toscrape.com/catalogue/soumission_3/index.html",
    },
]


@pytest.fixture()
def repo(tmp_path: Path) -> Repository:
    """A repository backed by a real SQLite file."""
    repository = Repository(f"sqlite:///{tmp_path / 'test.db'}")
    repository.init_db()
    return repository


def make_result(
    flow: str = "scrape",
    run_id: str = "run001",
    records: list[dict[str, object]] | None = None,
    status: str = "success",
    started_at: dt.datetime | None = None,
) -> FlowResult:
    """Build a FlowResult for persistence tests."""
    start = started_at or dt.datetime(2026, 8, 22, 10, 0, tzinfo=dt.timezone.utc)
    return FlowResult(
        flow=flow,
        run_id=run_id,
        status=status,
        records=records if records is not None else list(BOOKS),
        metrics={"pages_visited": 50},
        started_at=start,
        finished_at=start + dt.timedelta(seconds=12.5),
    )


class TestToDataFrame:
    """Stable columns and coerced dtypes are the whole contract."""

    def test_column_order_is_stable(self) -> None:
        frame = to_dataframe(BOOKS, columns=BOOK_COLUMNS)

        assert tuple(frame.columns) == BOOK_COLUMNS

    def test_prices_become_floats(self) -> None:
        frame = to_dataframe(BOOKS, columns=BOOK_COLUMNS)

        assert frame["price"].dtype == "float64"
        assert frame["price"].tolist() == [51.77, 53.74, 50.10]

    def test_ratings_become_ints(self) -> None:
        frame = to_dataframe(BOOKS, columns=BOOK_COLUMNS)

        assert frame["rating"].dtype == "int64"
        assert frame["rating"].tolist() == [3, 1, 4]

    def test_booleans_are_coerced(self) -> None:
        frame = to_dataframe(BOOKS, columns=BOOK_COLUMNS)

        assert frame["in_stock"].dtype == bool
        assert frame["in_stock"].tolist() == [True, True, False]

    def test_string_booleans_are_coerced(self) -> None:
        frame = to_dataframe(
            [{"title": "x", "in_stock": "true"}, {"title": "y", "in_stock": "no"}],
            columns=("title", "in_stock"),
        )

        assert frame["in_stock"].tolist() == [True, False]

    def test_an_unparseable_price_becomes_nan_not_an_error(self) -> None:
        frame = to_dataframe(
            [{"title": "x", "price": "free"}, {"title": "y", "price": "10.00"}],
            columns=("title", "price"),
        )

        assert pd.isna(frame["price"].iloc[0])
        assert frame["price"].iloc[1] == 10.0

    def test_an_empty_record_list_yields_the_right_columns(self) -> None:
        frame = to_dataframe([], columns=BOOK_COLUMNS)

        assert frame.empty
        assert tuple(frame.columns) == BOOK_COLUMNS
        assert len(frame) == 0

    def test_columns_default_to_first_appearance_order(self) -> None:
        frame = to_dataframe([{"b": 1, "a": 2}, {"c": 3}])

        assert tuple(frame.columns) == ("b", "a", "c")

    def test_a_missing_column_is_filled_not_dropped(self) -> None:
        frame = to_dataframe([{"title": "x"}], columns=BOOK_COLUMNS)

        assert tuple(frame.columns) == BOOK_COLUMNS
        assert pd.isna(frame["price"].iloc[0])

    def test_source_records_are_not_mutated(self) -> None:
        records = [{"title": "x", "price": "1.00"}]

        to_dataframe(records, columns=("title", "price"))

        assert records[0]["price"] == "1.00"


class TestSummarise:
    """Headline statistics, computed with vectorised aggregations only."""

    def test_summarises_a_catalogue(self) -> None:
        summary = summarise(to_dataframe(BOOKS, columns=BOOK_COLUMNS))

        assert summary["rows"] == 3
        assert summary["price_min"] == 50.10
        assert summary["price_max"] == 53.74
        assert summary["price_mean"] == 51.87
        assert summary["rating_mean"] == pytest.approx(2.67, abs=0.01)
        assert summary["in_stock"] == 2
        assert summary["out_of_stock"] == 1
        assert summary["rating_counts"] == {1: 1, 3: 1, 4: 1}

    def test_an_empty_frame_summarises_to_zero_rows(self) -> None:
        summary = summarise(to_dataframe([], columns=BOOK_COLUMNS))

        assert summary["rows"] == 0
        assert "price_min" not in summary


class TestNoRowWiseLoops:
    """CLAUDE.md-adjacent rule: normalisation must stay vectorised."""

    def test_the_storage_package_has_no_row_wise_loops(self) -> None:
        import ast

        from tests.audit import SOURCE_ROOT, python_files

        offenders: list[str] = []
        for path in python_files(SOURCE_ROOT / "storage"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                if isinstance(func, ast.Attribute) and func.attr == "iterrows":
                    offenders.append(f"{path}:{node.lineno}: iterrows()")
                if isinstance(func, ast.Attribute) and func.attr == "apply":
                    for keyword in node.keywords:
                        if keyword.arg == "axis" and getattr(keyword.value, "value", None) == 1:
                            offenders.append(f"{path}:{node.lineno}: .apply(axis=1)")

        assert offenders == [], "row-wise loop found:\n" + "\n".join(offenders)


class TestDeriveKey:
    """The key is what makes snapshot diffing possible."""

    @pytest.mark.parametrize(
        ("payload", "expected"),
        [
            ({"key": "K", "title": "T"}, "K"),
            ({"title": "A Light in the Attic"}, "A Light in the Attic"),
            ({"name": "Sauce Labs Backpack"}, "Sauce Labs Backpack"),
            ({"id": 42}, "42"),
            ({"url": "https://x/1"}, "https://x/1"),
            ({"price": 1.0}, ""),
            ({"title": "", "name": "fallback"}, "fallback"),
            ({}, ""),
        ],
    )
    def test_picks_the_first_available_field(
        self, payload: dict[str, object], expected: str
    ) -> None:
        assert derive_key(payload) == expected


class TestRepository:
    """Persistence, against a real SQLite file."""

    def test_save_run_writes_one_run_and_n_records(self, repo: Repository) -> None:
        run = repo.save_run(make_result())

        assert run.run_id == "run001"
        assert run.record_count == 3
        assert repo.run_count() == 1
        assert len(repo.records_for("run001")) == 3

    def test_records_round_trip_their_payload(self, repo: Repository) -> None:
        repo.save_run(make_result())

        records = repo.records_for("run001")

        assert records[0]["title"] == "A Light in the Attic"
        assert records[2]["in_stock"] is False

    def test_metrics_are_stored_as_json(self, repo: Repository) -> None:
        repo.save_run(make_result())

        assert repo.get_run("run001").metrics == {"pages_visited": 50}  # type: ignore[union-attr]

    def test_a_failed_run_is_still_stored(self, repo: Repository) -> None:
        result = make_result(run_id="failed01", status=STATUS_FAILED, records=[])
        result.error = "no confirmation"

        run = repo.save_run(result)

        assert run.status == STATUS_FAILED
        assert run.error == "no confirmation"
        assert repo.run_count() == 1

    def test_get_run_returns_none_for_an_unknown_id(self, repo: Repository) -> None:
        assert repo.get_run("nope") is None

    def test_runs_for_orders_newest_first(self, repo: Repository) -> None:
        base = dt.datetime(2026, 8, 20, 9, 0, tzinfo=dt.timezone.utc)
        for index in range(3):
            repo.save_run(
                make_result(run_id=f"run{index}", started_at=base + dt.timedelta(days=index))
            )

        runs = repo.runs_for("scrape")

        assert [run.run_id for run in runs] == ["run2", "run1", "run0"]

    def test_runs_for_filters_by_flow(self, repo: Repository) -> None:
        repo.save_run(make_result(flow="scrape", run_id="s1"))
        repo.save_run(make_result(flow="purchase", run_id="p1"))

        assert [run.run_id for run in repo.runs_for("purchase")] == ["p1"]
        assert len(repo.runs_for()) == 2

    def test_runs_for_honours_the_limit(self, repo: Repository) -> None:
        for index in range(5):
            repo.save_run(make_result(run_id=f"r{index}"))

        assert len(repo.runs_for("scrape", limit=2)) == 2

    def test_latest_snapshot_returns_the_newest_successful_records(self, repo: Repository) -> None:
        base = dt.datetime(2026, 8, 20, 9, 0, tzinfo=dt.timezone.utc)
        repo.save_run(make_result(run_id="old", started_at=base))
        repo.save_run(
            make_result(
                run_id="new",
                started_at=base + dt.timedelta(days=1),
                records=[{"title": "Only the new one", "price": 1.0}],
            )
        )

        snapshot = repo.latest_snapshot("scrape")

        assert [record["title"] for record in snapshot] == ["Only the new one"]

    def test_latest_snapshot_ignores_failed_runs(self, repo: Repository) -> None:
        base = dt.datetime(2026, 8, 20, 9, 0, tzinfo=dt.timezone.utc)
        repo.save_run(make_result(run_id="good", started_at=base))
        repo.save_run(
            make_result(
                run_id="bad",
                status=STATUS_FAILED,
                records=[],
                started_at=base + dt.timedelta(days=1),
            )
        )

        assert len(repo.latest_snapshot("scrape")) == 3

    def test_latest_snapshot_is_empty_on_a_first_run(self, repo: Repository) -> None:
        assert repo.latest_snapshot("scrape") == []

    def test_delete_run_removes_its_records(self, repo: Repository) -> None:
        repo.save_run(make_result())

        assert repo.delete_run("run001") is True
        assert repo.get_run("run001") is None
        assert repo.records_for("run001") == []

    def test_delete_run_reports_a_miss(self, repo: Repository) -> None:
        assert repo.delete_run("nope") is False

    def test_a_duplicate_run_id_is_rejected(self, repo: Repository) -> None:
        repo.save_run(make_result())

        with pytest.raises(StorageError, match="Could not save run"):
            repo.save_run(make_result())

    def test_an_unusable_database_url_raises(self) -> None:
        with pytest.raises(StorageError, match="Could not open database"):
            Repository("not-a-database-url")

    def test_records_carry_a_derived_key(self, repo: Repository) -> None:
        from sqlalchemy import select

        from autopilot.storage.models import Record

        repo.save_run(make_result())

        with repo.session() as session:
            keys = [record.key for record in session.scalars(select(Record).order_by(Record.id))]

        assert keys == ["A Light in the Attic", "Tipping the Velvet", "Soumission"]

    def test_dispose_releases_the_pool(self, repo: Repository) -> None:
        repo.dispose()


class TestExporters:
    """CSV for machines, a formatted workbook for people."""

    @pytest.fixture()
    def frame(self) -> pd.DataFrame:
        return to_dataframe(BOOKS, columns=BOOK_COLUMNS)

    def test_csv_round_trips_through_pandas(self, frame: pd.DataFrame, tmp_path: Path) -> None:
        path = to_csv(frame, tmp_path / "out" / "books.csv")

        reloaded = pd.read_csv(path)

        assert path.is_file()
        assert list(reloaded.columns) == list(BOOK_COLUMNS)
        assert len(reloaded) == 3
        assert reloaded["price"].tolist() == [51.77, 53.74, 50.10]

    def test_csv_omits_the_index_by_default(self, frame: pd.DataFrame, tmp_path: Path) -> None:
        path = to_csv(frame, tmp_path / "books.csv")

        assert path.read_text(encoding="utf-8").splitlines()[0] == ",".join(BOOK_COLUMNS)

    def test_excel_has_a_frozen_header_row(self, frame: pd.DataFrame, tmp_path: Path) -> None:
        path = to_excel(frame, tmp_path / "books.xlsx")

        sheet = load_workbook(path)["records"]

        assert sheet.freeze_panes == "A2"

    def test_excel_header_is_bold(self, frame: pd.DataFrame, tmp_path: Path) -> None:
        path = to_excel(frame, tmp_path / "books.xlsx")

        sheet = load_workbook(path)["records"]

        assert sheet["A1"].value == "title"
        assert sheet["A1"].font.bold is True

    def test_excel_prices_use_the_currency_format(
        self, frame: pd.DataFrame, tmp_path: Path
    ) -> None:
        path = to_excel(frame, tmp_path / "books.xlsx")

        sheet = load_workbook(path)["records"]

        assert sheet["B2"].number_format == CURRENCY_FORMAT

    def test_excel_has_an_autofilter(self, frame: pd.DataFrame, tmp_path: Path) -> None:
        path = to_excel(frame, tmp_path / "books.xlsx")

        sheet = load_workbook(path)["records"]

        assert sheet.auto_filter.ref == "A1:F4"

    def test_excel_column_width_is_capped(self, tmp_path: Path) -> None:
        frame = to_dataframe([{"url": "x" * 500}], columns=("url",))

        path = to_excel(frame, tmp_path / "wide.xlsx")

        sheet = load_workbook(path)["records"]
        assert sheet.column_dimensions["A"].width == MAX_COLUMN_WIDTH

    def test_excel_holds_every_row(self, frame: pd.DataFrame, tmp_path: Path) -> None:
        path = to_excel(frame, tmp_path / "books.xlsx")

        sheet = load_workbook(path)["records"]

        assert sheet.max_row == 4  # header + 3 records

    def test_export_all_writes_both_formats(self, frame: pd.DataFrame, tmp_path: Path) -> None:
        written = export_all(frame, tmp_path / "reports", "scrape-run001")

        assert written["csv"].name == "scrape-run001.csv"
        assert written["xlsx"].name == "scrape-run001.xlsx"
        assert all(path.is_file() for path in written.values())

    def test_export_all_rejects_an_unknown_format(
        self, frame: pd.DataFrame, tmp_path: Path
    ) -> None:
        with pytest.raises(StorageError, match="Unknown export format"):
            export_all(frame, tmp_path, "x", formats=("parquet",))

    def test_an_empty_frame_still_exports(self, tmp_path: Path) -> None:
        written = export_all(to_dataframe([], columns=BOOK_COLUMNS), tmp_path, "empty")

        assert pd.read_csv(written["csv"]).empty
        assert load_workbook(written["xlsx"])["records"].max_row == 1
