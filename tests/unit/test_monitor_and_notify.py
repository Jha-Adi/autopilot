"""Unit tests for snapshot diffing, the monitor flow and the notifiers."""

from __future__ import annotations

import csv
import io
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from autopilot.core.config import Config, NotifyConfig, RetryConfig
from autopilot.core.exceptions import NotificationError
from autopilot.flows.monitor import (
    WATCHED_FIELDS,
    Diff,
    MonitorFlow,
    diff_snapshots,
)
from autopilot.notify import NOTIFIERS, get_notifier, notifier_from_config
from autopilot.notify.base import Attachment, Message, Notifier
from autopilot.notify.console import ConsoleNotifier
from autopilot.notify.email import EmailNotifier

BOOK_A = {
    "title": "A Light in the Attic",
    "price": 51.77,
    "rating": 3,
    "availability": 22,
    "in_stock": True,
}
BOOK_B = {
    "title": "Tipping the Velvet",
    "price": 53.74,
    "rating": 1,
    "availability": 20,
    "in_stock": True,
}
BOOK_C = {"title": "Soumission", "price": 50.10, "rating": 4, "availability": 0, "in_stock": False}


class RecordingNotifier(Notifier):
    """Captures the messages it is asked to send."""

    name = "recording"

    def __init__(self, config: Any) -> None:
        super().__init__(config)
        self.messages: list[Message] = []

    def send(self, message: Message) -> bool:
        self.messages.append(message)
        return True


class TestDiffSnapshots:
    """Precision about what changed is the whole product."""

    def test_no_change_is_empty(self) -> None:
        diff = diff_snapshots([BOOK_A, BOOK_B], [BOOK_A, BOOK_B])

        assert diff.is_empty is True
        assert diff.total == 0

    def test_an_added_record_is_detected(self) -> None:
        diff = diff_snapshots([BOOK_A], [BOOK_A, BOOK_B])

        assert [record["key"] for record in diff.added] == ["Tipping the Velvet"]
        assert diff.removed == []
        assert diff.changed == []

    def test_a_removed_record_is_detected(self) -> None:
        diff = diff_snapshots([BOOK_A, BOOK_B], [BOOK_A])

        assert [record["key"] for record in diff.removed] == ["Tipping the Velvet"]
        assert diff.added == []

    def test_a_price_change_is_detected(self) -> None:
        cheaper = {**BOOK_A, "price": 41.77}

        diff = diff_snapshots([BOOK_A], [cheaper])

        assert len(diff.changed) == 1
        assert diff.changed[0]["key"] == "A Light in the Attic"
        assert diff.changed[0]["fields"]["price"] == {"from": 51.77, "to": 41.77}

    def test_several_fields_can_move_at_once(self) -> None:
        moved = {**BOOK_A, "price": 41.77, "availability": 0, "in_stock": False}

        diff = diff_snapshots([BOOK_A], [moved])

        assert set(diff.changed[0]["fields"]) == {"price", "availability", "in_stock"}

    def test_an_unwatched_field_does_not_raise_an_alarm(self) -> None:
        with_new_url = {**BOOK_A, "url": "https://books.toscrape.com/moved.html"}

        assert diff_snapshots([BOOK_A], [with_new_url]).is_empty is True

    def test_a_first_run_makes_everything_added(self) -> None:
        diff = diff_snapshots([], [BOOK_A, BOOK_B, BOOK_C])

        assert len(diff.added) == 3
        assert diff.total == 3

    def test_an_emptied_catalogue_makes_everything_removed(self) -> None:
        diff = diff_snapshots([BOOK_A, BOOK_B], [])

        assert len(diff.removed) == 2

    def test_results_are_sorted_by_key(self) -> None:
        diff = diff_snapshots([], [BOOK_C, BOOK_A, BOOK_B])

        assert [record["key"] for record in diff.added] == [
            "A Light in the Attic",
            "Soumission",
            "Tipping the Velvet",
        ]

    def test_watched_fields_are_the_documented_ones(self) -> None:
        assert WATCHED_FIELDS == ("price", "rating", "availability", "in_stock")


class TestDiffRendering:
    """The diff has to be readable in an email and parseable as a CSV."""

    @pytest.fixture()
    def diff(self) -> Diff:
        return diff_snapshots([BOOK_A, BOOK_B], [{**BOOK_A, "price": 41.77}, BOOK_C])

    def test_as_dict_carries_counts(self, diff: Diff) -> None:
        data = diff.as_dict()

        assert data["added_count"] == 1
        assert data["removed_count"] == 1
        assert data["changed_count"] == 1

    def test_csv_has_a_header_and_one_row_per_change(self, diff: Diff) -> None:
        rows = list(csv.reader(io.StringIO(diff.to_csv())))

        assert rows[0] == ["change", "key", "field", "from", "to"]
        assert len(rows) == 4
        kinds = {row[0] for row in rows[1:]}
        assert kinds == {"added", "removed", "changed"}

    def test_csv_records_the_price_movement(self, diff: Diff) -> None:
        changed = [row for row in csv.reader(io.StringIO(diff.to_csv())) if row[0] == "changed"]

        assert changed[0][2] == "price"
        assert changed[0][3] == "51.77"
        assert changed[0][4] == "41.77"

    def test_html_is_a_table(self, diff: Diff) -> None:
        html = diff.to_html()

        assert "<table" in html
        assert "A Light in the Attic" in html
        assert "51.77" in html

    def test_html_escapes_its_values(self) -> None:
        diff = diff_snapshots([], [{"title": "<script>alert(1)</script>", "price": 1.0}])

        assert "<script>" not in diff.to_html()
        assert "&lt;script&gt;" in diff.to_html()

    def test_an_empty_diff_says_so(self) -> None:
        assert "No changes" in Diff().to_html()


class TestMonitorFlow:
    """First run stays quiet; a real change alerts exactly once."""

    @pytest.fixture(autouse=True)
    def no_sleep(self, mocker: Any) -> MagicMock:
        return mocker.patch("autopilot.core.retry.time.sleep")

    @pytest.fixture()
    def ctx(self) -> MagicMock:
        context = MagicMock()
        context.run_id = "monitor001"
        return context

    @pytest.fixture()
    def config(self) -> Config:
        return Config(retry=RetryConfig(attempts=1))

    @pytest.fixture()
    def scrape(self, mocker: Any) -> MagicMock:
        """Patch the scrape flow the monitor composes."""
        scrape_cls = mocker.patch("autopilot.flows.monitor.ScrapeCatalogFlow")
        scrape_cls.return_value.execute.return_value = ([BOOK_A, BOOK_B], {"pages_visited": 3})
        return scrape_cls.return_value

    def make(
        self, config: Config, previous: list[dict[str, Any]], **settings: Any
    ) -> tuple[MonitorFlow, RecordingNotifier]:
        """Build a monitor flow with a stubbed repository and a recording notifier."""
        repository = MagicMock()
        repository.latest_snapshot.return_value = previous
        notifier = RecordingNotifier(config)
        return (
            MonitorFlow(config, repository=repository, notifier=notifier, **settings),
            notifier,
        )

    def test_first_run_stores_but_does_not_alert(
        self, ctx: MagicMock, config: Config, scrape: MagicMock
    ) -> None:
        flow, notifier = self.make(config, previous=[])

        result = flow.run(ctx)

        assert result.succeeded is True
        assert result.metrics["first_run"] is True
        assert result.metrics["alerted"] is False
        assert result.record_count == 2
        assert notifier.messages == []

    def test_no_change_does_not_alert(
        self, ctx: MagicMock, config: Config, scrape: MagicMock
    ) -> None:
        flow, notifier = self.make(config, previous=[BOOK_A, BOOK_B])

        result = flow.run(ctx)

        assert result.metrics["diff_total"] == 0
        assert result.metrics["alerted"] is False
        assert notifier.messages == []

    def test_a_price_change_alerts_exactly_once(
        self, ctx: MagicMock, config: Config, scrape: MagicMock
    ) -> None:
        flow, notifier = self.make(config, previous=[{**BOOK_A, "price": 99.99}, BOOK_B])

        result = flow.run(ctx)

        assert result.metrics["changed"] == 1
        assert result.metrics["alerted"] is True
        assert len(notifier.messages) == 1
        assert "1 catalogue change" in notifier.messages[0].subject

    def test_an_added_record_alerts(
        self, ctx: MagicMock, config: Config, scrape: MagicMock
    ) -> None:
        flow, notifier = self.make(config, previous=[BOOK_A])

        result = flow.run(ctx)

        assert result.metrics["added"] == 1
        assert len(notifier.messages) == 1

    def test_a_removed_record_alerts(
        self, ctx: MagicMock, config: Config, scrape: MagicMock
    ) -> None:
        flow, notifier = self.make(config, previous=[BOOK_A, BOOK_B, BOOK_C])

        result = flow.run(ctx)

        assert result.metrics["removed"] == 1
        assert len(notifier.messages) == 1

    def test_the_alert_carries_the_diff_as_a_csv_attachment(
        self, ctx: MagicMock, config: Config, scrape: MagicMock
    ) -> None:
        flow, notifier = self.make(config, previous=[BOOK_A])

        flow.run(ctx)

        attachment = notifier.messages[0].attachments[0]
        assert attachment.filename == "diff-monitor001.csv"
        assert attachment.mime_type == "text/csv"
        assert b"change,key,field,from,to" in attachment.content

    def test_the_subject_prefix_is_applied(self, ctx: MagicMock, scrape: MagicMock) -> None:
        config = Config(
            retry=RetryConfig(attempts=1), notify=NotifyConfig(subject_prefix="[AutoPilot]")
        )
        flow, notifier = self.make(config, previous=[BOOK_A])

        flow.run(ctx)

        assert notifier.messages[0].subject.startswith("[AutoPilot] ")

    def test_alert_on_no_change_can_be_enabled(
        self, ctx: MagicMock, config: Config, scrape: MagicMock
    ) -> None:
        flow, notifier = self.make(config, previous=[BOOK_A, BOOK_B], alert_on_no_change=True)

        flow.run(ctx)

        assert len(notifier.messages) == 1
        assert notifier.messages[0].subject.endswith("Catalogue unchanged")

    def test_max_pages_is_passed_to_the_scrape(
        self, ctx: MagicMock, config: Config, mocker: Any
    ) -> None:
        scrape_cls = mocker.patch("autopilot.flows.monitor.ScrapeCatalogFlow")
        scrape_cls.return_value.execute.return_value = ([], {"pages_visited": 0})
        flow, _ = self.make(config, previous=[], max_pages=7)

        flow.run(ctx)

        assert scrape_cls.call_args.kwargs["max_pages"] == 7


class TestNotifierRegistry:
    """Swapping the backend must be a config change, not a code change."""

    def test_console_and_email_are_registered(self) -> None:
        assert set(NOTIFIERS) == {"console", "email"}

    def test_get_notifier_builds_the_named_backend(self) -> None:
        assert isinstance(get_notifier("console", Config()), ConsoleNotifier)
        assert isinstance(get_notifier("email", Config()), EmailNotifier)

    def test_an_unknown_backend_raises(self) -> None:
        with pytest.raises(NotificationError, match="Unknown notifier 'carrier-pigeon'"):
            get_notifier("carrier-pigeon", Config())

    def test_the_config_selects_the_backend(self) -> None:
        config = Config(notify=NotifyConfig(backend="email"))

        assert isinstance(notifier_from_config(config), EmailNotifier)


class TestConsoleNotifier:
    """The default backend logs rather than prints."""

    def test_emits_a_structured_line(self, capsys: pytest.CaptureFixture[str]) -> None:
        import json

        from autopilot.core.logging import configure_logging

        configure_logging(run_id="notify01")

        assert ConsoleNotifier(Config()).notify("Something changed", "<p>3 books</p>") is True

        payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert payload["event"] == "notify.console"
        assert payload["subject"] == "[AutoPilot] Something changed"


class TestAttachment:
    """Attachments are bytes, so a diff never has to touch the disk."""

    def test_from_text(self) -> None:
        attachment = Attachment.from_text("diff.csv", "a,b\n1,2\n")

        assert attachment.content == b"a,b\n1,2\n"
        assert attachment.mime_type == "text/csv"

    def test_from_path(self, tmp_path: Path) -> None:
        source = tmp_path / "report.csv"
        # write_bytes, not write_text: on Windows a text write translates \n to \r\n,
        # which would make this assertion platform-dependent.
        source.write_bytes(b"x,y\n")

        attachment = Attachment.from_path(source)

        assert attachment.filename == "report.csv"
        assert attachment.content == b"x,y\n"


class TestEmailNotifier:
    """SMTP settings come from the environment and are read at send time."""

    @pytest.fixture()
    def smtp(self) -> MagicMock:
        """A stand-in SMTP client factory."""
        client = MagicMock()
        factory = MagicMock(return_value=client)
        factory.return_value.__enter__.return_value = client
        return factory

    @pytest.fixture()
    def env(self) -> dict[str, str]:
        return {
            "SMTP_HOST": "smtp.example.com",
            "SMTP_PORT": "587",
            "SMTP_USERNAME": "bot@example.com",
            "SMTP_PASSWORD": "app-password",
            "SMTP_FROM": "bot@example.com",
            "SMTP_TO": "team@example.com",
            "SMTP_USE_TLS": "true",
        }

    @pytest.fixture()
    def from_env(self, mocker: Any) -> Any:
        """Make ``Config.credential`` read from an injected mapping.

        ``Config`` is a frozen, slotted dataclass, so the method is patched on the class
        rather than on an instance.
        """

        def patcher(env: dict[str, str]) -> Config:
            real = Config.credential
            mocker.patch.object(
                Config,
                "credential",
                lambda self, key, default=None, *, required=True, environ=None: real(
                    self, key, default, required=required, environ=env
                ),
            )
            return Config()

        return patcher

    def configured(self, smtp: MagicMock, env: dict[str, str], from_env: Any) -> EmailNotifier:
        """Build an EmailNotifier whose credentials come from ``env``."""
        return EmailNotifier(from_env(env), smtp_factory=smtp)

    def sent_message(self, smtp: MagicMock) -> Any:
        """Return the message handed to ``send_message``."""
        return smtp.return_value.__enter__.return_value.send_message.call_args.args[0]

    def test_sends_a_multipart_message(
        self, smtp: MagicMock, env: dict[str, str], from_env: Any
    ) -> None:
        notifier = self.configured(smtp, env, from_env)

        assert notifier.notify("Changes", "<p>hello</p>") is True

        message = self.sent_message(smtp)
        assert message.is_multipart()
        assert message["To"] == "team@example.com"
        assert message["From"] == "bot@example.com"

    def test_the_body_is_html_with_a_text_fallback(
        self, smtp: MagicMock, env: dict[str, str], from_env: Any
    ) -> None:
        self.configured(smtp, env, from_env).notify(
            "Changes", "<p>3 books changed</p><br><p>see CSV</p>"
        )

        message = self.sent_message(smtp)
        subtypes = {
            part.get_content_subtype() for part in message.walk() if not part.is_multipart()
        }

        assert "html" in subtypes
        assert "plain" in subtypes
        plain = next(
            part for part in message.walk() if part.get_content_subtype() == "plain"
        ).get_content()
        assert "3 books changed" in plain
        assert "<p>" not in plain

    def test_the_csv_attachment_is_present(
        self, smtp: MagicMock, env: dict[str, str], from_env: Any
    ) -> None:
        self.configured(smtp, env, from_env).notify(
            "Changes", "<p>x</p>", attachments=[Attachment.from_text("diff.csv", "a,b\n")]
        )

        message = self.sent_message(smtp)
        attachments = [part for part in message.walk() if part.get_filename() == "diff.csv"]

        assert len(attachments) == 1
        assert attachments[0].get_content_type() == "text/csv"

    def test_credentials_come_from_the_environment(
        self, smtp: MagicMock, env: dict[str, str], from_env: Any
    ) -> None:
        self.configured(smtp, env, from_env).notify("Changes", "<p>x</p>")

        client = smtp.return_value.__enter__.return_value
        smtp.assert_called_once_with("smtp.example.com", 587, timeout=30)
        client.starttls.assert_called_once()
        client.login.assert_called_once_with("bot@example.com", "app-password")

    def test_tls_can_be_disabled(self, smtp: MagicMock, env: dict[str, str], from_env: Any) -> None:
        self.configured(smtp, {**env, "SMTP_USE_TLS": "false"}, from_env).notify(
            "Changes", "<p>x</p>"
        )

        smtp.return_value.__enter__.return_value.starttls.assert_not_called()

    def test_anonymous_smtp_does_not_log_in(
        self, smtp: MagicMock, env: dict[str, str], from_env: Any
    ) -> None:
        self.configured(smtp, {**env, "SMTP_USERNAME": ""}, from_env).notify("Changes", "<p>x</p>")

        smtp.return_value.__enter__.return_value.login.assert_not_called()

    def test_missing_configuration_raises_a_notification_error(
        self, smtp: MagicMock, from_env: Any
    ) -> None:
        with pytest.raises(NotificationError, match="Email is not configured"):
            self.configured(smtp, {}, from_env).notify("Changes", "<p>x</p>")

    def test_an_smtp_failure_raises_a_notification_error(
        self, smtp: MagicMock, env: dict[str, str], from_env: Any
    ) -> None:
        import smtplib

        smtp.return_value.__enter__.return_value.send_message.side_effect = smtplib.SMTPException(
            "mailbox full"
        )

        with pytest.raises(NotificationError, match="Could not send email"):
            self.configured(smtp, env, from_env).notify("Changes", "<p>x</p>")

    def test_a_network_failure_raises_a_notification_error(
        self, smtp: MagicMock, env: dict[str, str], from_env: Any
    ) -> None:
        smtp.side_effect = OSError("connection refused")

        with pytest.raises(NotificationError, match="Could not send email"):
            self.configured(smtp, env, from_env).notify("Changes", "<p>x</p>")
