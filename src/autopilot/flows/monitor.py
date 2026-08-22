"""Change-monitoring flow.

Re-scrapes the catalogue, diffs the result against the last stored snapshot, and alerts
when something moved.

The diff is the reason this flow exists. Scraping the same 1000 books every six hours is
worth nothing on its own; knowing that three of them changed price since this morning is
the whole product. Everything here is therefore about being *precise* about what changed:
added, removed, and per-field changes with the old and new values, rather than a bare
"something is different".
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from typing import Any, Final, Iterable, Mapping, Sequence

from autopilot.core.context import RunContext
from autopilot.flows.base import BaseFlow, register_flow
from autopilot.flows.scrape import ScrapeCatalogFlow
from autopilot.notify import Attachment, Notifier, notifier_from_config
from autopilot.storage.repository import Repository, derive_key

#: Fields compared between snapshots. Deliberately excludes ``url``, which can change
#: without the book itself changing.
WATCHED_FIELDS: Final[tuple[str, ...]] = ("price", "rating", "availability", "in_stock")

#: The flow whose snapshots are diffed.
SNAPSHOT_FLOW: Final[str] = "monitor"


@dataclass
class Diff:
    """What changed between two snapshots.

    Attributes:
        added: Records present now but not before.
        removed: Records present before but not now.
        changed: One entry per record whose watched fields moved, holding the key and a
            per-field ``{"from": old, "to": new}`` mapping.
    """

    added: list[dict[str, Any]] = field(default_factory=list)
    removed: list[dict[str, Any]] = field(default_factory=list)
    changed: list[dict[str, Any]] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        """Whether nothing changed at all."""
        return not (self.added or self.removed or self.changed)

    @property
    def total(self) -> int:
        """How many records are involved in the diff."""
        return len(self.added) + len(self.removed) + len(self.changed)

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly view of the diff.

        Returns:
            Counts plus the full lists.
        """
        return {
            "added": self.added,
            "removed": self.removed,
            "changed": self.changed,
            "added_count": len(self.added),
            "removed_count": len(self.removed),
            "changed_count": len(self.changed),
        }

    def to_csv(self) -> str:
        """Render the diff as a CSV table.

        Returns:
            CSV text with one row per change, suitable for attaching to an alert.
        """
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(["change", "key", "field", "from", "to"])

        for record in self.added:
            writer.writerow(["added", record.get("key", ""), "", "", record.get("summary", "")])
        for record in self.removed:
            writer.writerow(["removed", record.get("key", ""), "", record.get("summary", ""), ""])
        for record in self.changed:
            for field_name, movement in record["fields"].items():
                writer.writerow(
                    ["changed", record["key"], field_name, movement["from"], movement["to"]]
                )
        return buffer.getvalue()

    def to_html(self) -> str:
        """Render the diff as an HTML table for an email body.

        Returns:
            An HTML fragment.
        """
        if self.is_empty:
            return "<p>No changes since the previous run.</p>"

        rows = [
            "<table border='1' cellpadding='6' cellspacing='0' "
            "style='border-collapse:collapse;font-family:sans-serif;font-size:14px'>",
            "<tr style='background:#1f3864;color:#fff'>"
            "<th>Change</th><th>Item</th><th>Field</th><th>From</th><th>To</th></tr>",
        ]
        for record in self.added:
            rows.append(
                f"<tr><td>Added</td><td>{_escape(record.get('key', ''))}</td>"
                f"<td></td><td></td><td>{_escape(record.get('summary', ''))}</td></tr>"
            )
        for record in self.removed:
            rows.append(
                f"<tr><td>Removed</td><td>{_escape(record.get('key', ''))}</td>"
                f"<td></td><td>{_escape(record.get('summary', ''))}</td><td></td></tr>"
            )
        for record in self.changed:
            for field_name, movement in record["fields"].items():
                rows.append(
                    f"<tr><td>Changed</td><td>{_escape(record['key'])}</td>"
                    f"<td>{_escape(field_name)}</td>"
                    f"<td>{_escape(movement['from'])}</td>"
                    f"<td>{_escape(movement['to'])}</td></tr>"
                )
        rows.append("</table>")
        return "\n".join(rows)


def _escape(value: Any) -> str:
    """Escape a value for inclusion in HTML.

    Args:
        value: Any value.

    Returns:
        The value as HTML-safe text.
    """
    import html

    return html.escape(str(value))


def _summarise(record: Mapping[str, Any]) -> str:
    """Render a record's watched fields as a short string.

    Args:
        record: The record.

    Returns:
        Something like ``"price=51.77 rating=3"``.
    """
    return " ".join(f"{name}={record[name]}" for name in WATCHED_FIELDS if name in record)


def diff_snapshots(
    old: Iterable[Mapping[str, Any]],
    new: Iterable[Mapping[str, Any]],
    fields: Sequence[str] = WATCHED_FIELDS,
) -> Diff:
    """Compare two snapshots.

    Args:
        old: The previous snapshot's records.
        new: The current snapshot's records.
        fields: Which fields to compare. Anything outside this list is ignored, so a
            cosmetic change to an unwatched field does not raise a false alarm.

    Returns:
        The :class:`Diff` between them.
    """
    old_by_key = {derive_key(dict(record)): dict(record) for record in old}
    new_by_key = {derive_key(dict(record)): dict(record) for record in new}

    diff = Diff()

    for key in new_by_key.keys() - old_by_key.keys():
        diff.added.append({"key": key, "summary": _summarise(new_by_key[key]), **new_by_key[key]})

    for key in old_by_key.keys() - new_by_key.keys():
        diff.removed.append({"key": key, "summary": _summarise(old_by_key[key]), **old_by_key[key]})

    for key in old_by_key.keys() & new_by_key.keys():
        before, after = old_by_key[key], new_by_key[key]
        moved = {
            name: {"from": before.get(name), "to": after.get(name)}
            for name in fields
            if before.get(name) != after.get(name)
        }
        if moved:
            diff.changed.append({"key": key, "fields": moved})

    diff.added.sort(key=lambda record: str(record["key"]))
    diff.removed.sort(key=lambda record: str(record["key"]))
    diff.changed.sort(key=lambda record: str(record["key"]))
    return diff


@register_flow
class MonitorFlow(BaseFlow):
    """Re-scrape, diff against the last snapshot, and alert on change.

    Args:
        config: The run configuration.
        repository: Storage to read the previous snapshot from. Injectable for tests.
        notifier: Notifier to alert through. Defaults to the configured backend.
        **settings: Per-run overrides.
    """

    name = "monitor"
    description = "Re-scrape the catalogue, diff it against the last snapshot and alert on changes"

    def __init__(
        self,
        config: Any,
        repository: Repository | None = None,
        notifier: Notifier | None = None,
        **settings: Any,
    ) -> None:
        """Store the injected collaborators alongside the settings."""
        super().__init__(config, **settings)
        self._repository = repository
        self._notifier = notifier

    @property
    def repository(self) -> Repository:
        """The repository this flow reads snapshots from."""
        if self._repository is None:
            self._repository = Repository(self.config.paths.database_url)
            self._repository.init_db()
        return self._repository

    @property
    def notifier(self) -> Notifier:
        """The notifier this flow alerts through."""
        if self._notifier is None:
            self._notifier = notifier_from_config(self.config)
        return self._notifier

    def execute(self, ctx: RunContext) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Scrape, diff and alert.

        Args:
            ctx: The active run context.

        Returns:
            The current snapshot's records, plus metrics describing the diff.
        """
        previous = self.repository.latest_snapshot(SNAPSHOT_FLOW)
        first_run = not previous
        ctx.step("monitor.previous_snapshot", records=len(previous), first_run=first_run)

        scrape = ScrapeCatalogFlow(self.config, max_pages=self.setting("max_pages", 3))
        current, scrape_metrics = scrape.execute(ctx)

        diff = diff_snapshots(previous, current)
        ctx.step(
            "monitor.diff",
            added=len(diff.added),
            removed=len(diff.removed),
            changed=len(diff.changed),
        )

        alerted = self._maybe_alert(ctx, diff, first_run, len(current))

        metrics = {
            "first_run": first_run,
            "previous_records": len(previous),
            "current_records": len(current),
            "added": len(diff.added),
            "removed": len(diff.removed),
            "changed": len(diff.changed),
            "diff_total": diff.total,
            "alerted": alerted,
            "pages_visited": scrape_metrics.get("pages_visited", 0),
        }
        return current, metrics

    def _maybe_alert(
        self, ctx: RunContext, diff: Diff, first_run: bool, current_count: int
    ) -> bool:
        """Send an alert when the diff warrants one.

        The first run is never alerted on: with no previous snapshot every record is
        "added", and a 1000-line alert on day one is how people learn to ignore alerts.

        Args:
            ctx: The active run context.
            diff: The computed diff.
            first_run: Whether this is the first run with no prior snapshot.
            current_count: How many records the current snapshot holds.

        Returns:
            ``True`` when an alert was sent.
        """
        if first_run:
            ctx.step("monitor.no_alert", reason="first run, nothing to compare against")
            return False

        if diff.is_empty and not self.setting("alert_on_no_change", False):
            ctx.step("monitor.no_alert", reason="no changes")
            return False

        subject = (
            f"{diff.total} catalogue change(s): "
            f"{len(diff.added)} added, {len(diff.removed)} removed, {len(diff.changed)} changed"
            if not diff.is_empty
            else "Catalogue unchanged"
        )
        body = (
            f"<p>Run <code>{ctx.run_id}</code> compared {current_count} records "
            f"against the previous snapshot.</p>\n{diff.to_html()}"
        )
        attachments = (
            [Attachment.from_text(f"diff-{ctx.run_id}.csv", diff.to_csv())]
            if not diff.is_empty
            else []
        )

        self.notifier.notify(
            subject,
            body,
            attachments=attachments,
            run_id=ctx.run_id,
            added=len(diff.added),
            removed=len(diff.removed),
            changed=len(diff.changed),
        )
        ctx.step("monitor.alerted", changes=diff.total)
        return True
