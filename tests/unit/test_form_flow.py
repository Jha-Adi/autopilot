"""Unit tests for the demoqa practice form page and the FormFlow."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from autopilot.core.config import Config, PolitenessConfig, RetryConfig
from autopilot.core.exceptions import ElementNotFoundError, FlowError
from autopilot.core.politeness import Politeness
from autopilot.flows.base import STATUS_FAILED
from autopilot.flows.form import FormFlow
from autopilot.pages.base import Locator
from autopilot.pages.demoqa import DEMOQA_URL, PracticeFormPage


class FakeElement:
    """An element that records what was typed and clicked."""

    def __init__(self, text: str = "", children: dict[Locator, Any] | None = None) -> None:
        self.text = text
        self.children = children or {}
        self.clicked = 0
        self.sent: list[Any] = []

    def click(self) -> None:
        self.clicked += 1

    def clear(self) -> None:
        self.sent.clear()

    def send_keys(self, *value: Any) -> None:
        self.sent.append(value if len(value) > 1 else value[0])

    def is_selected(self) -> bool:
        return False

    def find_elements(self, by: str, selector: str) -> list[Any]:
        found = self.children.get((by, selector), [])
        return found if isinstance(found, list) else [found]


class StubWait:
    """Resolves locators from a dict; a miss raises ElementNotFoundError."""

    def __init__(self, elements: dict[Locator, Any]) -> None:
        self.elements = elements
        self.default_timeout = 10.0
        self.invisible_calls: list[Locator] = []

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

    def invisible(self, locator: Locator, timeout: float | None = None) -> bool:
        self.invisible_calls.append(locator)
        return True


@pytest.fixture()
def quiet() -> Politeness:
    """Politeness that neither sleeps nor fetches robots.txt."""
    return Politeness(Config(politeness=PolitenessConfig(request_delay=0, respect_robots=False)))


def build(elements: dict[Locator, Any], quiet: Politeness) -> PracticeFormPage:
    """Build a practice form page over a mocked driver."""
    page = PracticeFormPage(MagicMock(name="driver"), Config(), politeness=quiet)
    page.wait = StubWait(elements)  # type: ignore[assignment]
    return page


class TestTextFields:
    """The plain inputs, which the base class already handles."""

    def test_fill_name_and_contact(self, quiet: Politeness) -> None:
        fields = {
            key: FakeElement()
            for key in (
                PracticeFormPage.FIRST_NAME,
                PracticeFormPage.LAST_NAME,
                PracticeFormPage.EMAIL,
                PracticeFormPage.MOBILE,
                PracticeFormPage.ADDRESS,
            )
        }
        page = build(fields, quiet)

        page.fill_name("Ada", "Lovelace")
        page.fill_contact("ada@example.com", "9876543210", "12 Analytical Engine Way")

        assert fields[PracticeFormPage.FIRST_NAME].sent == ["Ada"]
        assert fields[PracticeFormPage.LAST_NAME].sent == ["Lovelace"]
        assert fields[PracticeFormPage.EMAIL].sent == ["ada@example.com"]
        assert fields[PracticeFormPage.MOBILE].sent == ["9876543210"]
        assert fields[PracticeFormPage.ADDRESS].sent == ["12 Analytical Engine Way"]

    def test_address_is_optional(self, quiet: Politeness) -> None:
        page = build(
            {
                PracticeFormPage.EMAIL: FakeElement(),
                PracticeFormPage.MOBILE: FakeElement(),
            },
            quiet,
        )

        page.fill_contact("ada@example.com", "9876543210")


class TestRadiosAndCheckboxes:
    """The input is covered by its label, so the label is what gets clicked."""

    def test_select_gender_clicks_the_matching_label(self, quiet: Politeness) -> None:
        labels = [FakeElement("Male"), FakeElement("Female"), FakeElement("Other")]
        page = build({PracticeFormPage.GENDER_LABEL: labels}, quiet)

        page.select_gender("Female")

        assert labels[1].clicked == 1
        assert labels[0].clicked == 0

    def test_gender_match_is_case_insensitive(self, quiet: Politeness) -> None:
        labels = [FakeElement("Male"), FakeElement("Female")]
        page = build({PracticeFormPage.GENDER_LABEL: labels}, quiet)

        page.select_gender("female")

        assert labels[1].clicked == 1

    def test_an_unknown_gender_raises(self, quiet: Politeness) -> None:
        page = build({PracticeFormPage.GENDER_LABEL: [FakeElement("Male")]}, quiet)

        with pytest.raises(ElementNotFoundError, match="gender option"):
            page.select_gender("Nonexistent")

    def test_select_hobbies_ticks_each_one(self, quiet: Politeness) -> None:
        labels = [FakeElement("Sports"), FakeElement("Reading"), FakeElement("Music")]
        page = build({PracticeFormPage.HOBBY_LABEL: labels}, quiet)

        page.select_hobbies(["Reading", "Music"])

        assert [label.clicked for label in labels] == [0, 1, 1]

    def test_an_unknown_hobby_raises(self, quiet: Politeness) -> None:
        page = build({PracticeFormPage.HOBBY_LABEL: [FakeElement("Sports")]}, quiet)

        with pytest.raises(ElementNotFoundError, match="hobby option"):
            page.select_hobbies(["Knitting"])


class TestDatePicker:
    """The React picker needs its value cleared before a new one is typed."""

    def test_clears_before_typing_and_waits_for_dismissal(self, quiet: Politeness) -> None:
        field = FakeElement()
        page = build({PracticeFormPage.DATE_OF_BIRTH_INPUT: field}, quiet)

        page.set_date_of_birth("10 Dec 1815")

        assert field.sent[0] == ("", "a")  # Ctrl+A, not a bare send_keys
        assert field.sent[1] == "10 Dec 1815"
        dismissed = page.wait.invisible_calls  # type: ignore[attr-defined]
        assert PracticeFormPage.DATE_PICKER in dismissed


class TestSubjectsAutocomplete:
    """Each subject is committed only once its option has rendered."""

    def test_adds_each_subject(self, quiet: Politeness) -> None:
        field = FakeElement()
        page = build(
            {
                PracticeFormPage.SUBJECTS_INPUT: field,
                PracticeFormPage.SUBJECTS_OPTION: FakeElement("Maths"),
            },
            quiet,
        )

        page.add_subjects(["Maths", "Computer Science"])

        assert "Maths" in field.sent
        assert "Computer Science" in field.sent

    def test_a_missing_suggestion_is_logged_not_fatal(self, quiet: Politeness) -> None:
        field = FakeElement()
        page = build({PracticeFormPage.SUBJECTS_INPUT: field}, quiet)

        page.add_subjects(["Nonexistent Subject"])

        assert "Nonexistent Subject" in field.sent

    def test_selected_subjects_reads_the_chips(self, quiet: Politeness) -> None:
        page = build(
            {PracticeFormPage.SUBJECT_CHIP: [FakeElement("Maths"), FakeElement("CS")]}, quiet
        )

        assert page.selected_subjects() == ["Maths", "CS"]


class TestReactDropdowns:
    """react-select is not a <select>, so Select() cannot drive it."""

    def test_state_and_city_are_selected_in_order(self, quiet: Politeness) -> None:
        state_input, city_input = FakeElement(), FakeElement()
        page = build(
            {
                PracticeFormPage.STATE_DROPDOWN: FakeElement(),
                PracticeFormPage.STATE_INPUT: state_input,
                PracticeFormPage.CITY_DROPDOWN: FakeElement(),
                PracticeFormPage.CITY_INPUT: city_input,
            },
            quiet,
        )

        page.select_state_and_city("NCR", "Delhi")

        assert "NCR" in state_input.sent
        assert "Delhi" in city_input.sent


class TestUploadAndSubmit:
    """Uploads and the ad-overlaid submit button."""

    def test_upload_sends_the_resolved_path(self, quiet: Politeness, tmp_path: Path) -> None:
        target = tmp_path / "picture.png"
        target.write_bytes(b"not really a png")
        field = FakeElement()
        page = build({PracticeFormPage.UPLOAD: field}, quiet)

        page.upload_picture(target)

        assert field.sent == [str(target.resolve())]

    def test_uploading_a_missing_file_raises(self, quiet: Politeness, tmp_path: Path) -> None:
        page = build({PracticeFormPage.UPLOAD: FakeElement()}, quiet)

        with pytest.raises(FlowError, match="Cannot upload missing file"):
            page.upload_picture(tmp_path / "absent.png")

    def test_submit_scrolls_then_clicks(self, quiet: Politeness) -> None:
        button = FakeElement()
        page = build({PracticeFormPage.SUBMIT: button}, quiet)

        page.submit()

        assert button.clicked == 1


class TestConfirmationModal:
    """The modal is the only evidence the form was accepted."""

    def test_rows_become_a_mapping(self, quiet: Politeness) -> None:
        rows = [
            FakeElement(
                children={
                    PracticeFormPage.MODAL_CELL: [
                        FakeElement("Student Name"),
                        FakeElement("Ada Lovelace"),
                    ]
                }
            ),
            FakeElement(
                children={
                    PracticeFormPage.MODAL_CELL: [
                        FakeElement("Student Email"),
                        FakeElement("ada@example.com"),
                    ]
                }
            ),
            FakeElement(children={PracticeFormPage.MODAL_CELL: [FakeElement("Lonely")]}),
        ]
        page = build({PracticeFormPage.MODAL_ROW: rows}, quiet)

        confirmed = page.confirmation_rows()

        assert confirmed == {
            "Student Name": "Ada Lovelace",
            "Student Email": "ada@example.com",
        }

    def test_no_modal_means_no_rows(self, quiet: Politeness) -> None:
        assert build({}, quiet).confirmation_rows() == {}

    def test_is_confirmed_reflects_the_modal(self, quiet: Politeness) -> None:
        assert build({PracticeFormPage.MODAL: FakeElement()}, quiet).is_confirmed() is True
        assert build({}, quiet).is_confirmed() is False

    def test_close_dismisses_and_waits(self, quiet: Politeness) -> None:
        close = FakeElement()
        page = build({PracticeFormPage.MODAL_CLOSE: close}, quiet)

        page.close_confirmation()

        assert close.clicked == 1
        assert PracticeFormPage.MODAL in page.wait.invisible_calls  # type: ignore[attr-defined]


class TestFormFlow:
    """The flow verifies the echoed values, not just that a modal appeared."""

    @pytest.fixture(autouse=True)
    def no_sleep(self, mocker: Any) -> MagicMock:
        return mocker.patch("autopilot.core.retry.time.sleep")

    @pytest.fixture()
    def ctx(self) -> MagicMock:
        context = MagicMock()
        context.run_id = "form001"
        return context

    @pytest.fixture()
    def config(self) -> Config:
        return Config(retry=RetryConfig(attempts=1))

    @pytest.fixture()
    def page(self, mocker: Any) -> MagicMock:
        """Patch the page class the flow imports, wired for the happy path."""
        page = mocker.patch("autopilot.flows.form.PracticeFormPage").return_value
        page.is_confirmed.return_value = True
        page.confirmation_rows.return_value = {
            "Student Name": "Ada Lovelace",
            "Student Email": "ada@example.com",
            "Gender": "Female",
            "Mobile": "9876543210",
            "Address": "12 Analytical Engine Way",
            "State and City": "NCR Delhi",
        }
        return page

    def test_happy_path_verifies_every_field(
        self, ctx: MagicMock, config: Config, page: MagicMock
    ) -> None:
        result = FormFlow(config).run(ctx)

        assert result.succeeded is True
        assert result.metrics["confirmed"] is True
        assert result.metrics["verified"] is True
        assert result.metrics["mismatch_count"] == 0
        assert result.records[0]["student_name"] == "Ada Lovelace"

    def test_the_form_is_filled_before_submitting(
        self, ctx: MagicMock, config: Config, page: MagicMock
    ) -> None:
        FormFlow(config).run(ctx)

        page.fill.assert_called_once()
        page.submit.assert_called_once()
        filled = page.fill.call_args.args[0]
        assert filled["first_name"] == "Ada"
        assert filled["subjects"] == ["Maths"]

    def test_settings_override_the_defaults(
        self, ctx: MagicMock, config: Config, page: MagicMock
    ) -> None:
        FormFlow(config, first_name="Grace", last_name="Hopper", state="NCR", city="Noida").run(ctx)

        filled = page.fill.call_args.args[0]
        assert filled["first_name"] == "Grace"
        assert filled["city"] == "Noida"

    def test_a_missing_confirmation_fails_the_run(
        self, ctx: MagicMock, config: Config, page: MagicMock
    ) -> None:
        page.is_confirmed.return_value = False

        result = FormFlow(config).run(ctx)

        assert result.status == STATUS_FAILED
        assert "no confirmation modal appeared" in (result.error or "")

    def test_a_mismatched_echo_is_reported_not_fatal(
        self, ctx: MagicMock, config: Config, page: MagicMock
    ) -> None:
        page.confirmation_rows.return_value = {
            "Student Name": "Ada Lovelace",
            "Student Email": "wrong@example.com",
            "Gender": "Female",
            "Mobile": "9876543210",
            "Address": "12 Analytical Engine Way",
            "State and City": "NCR Delhi",
        }

        result = FormFlow(config).run(ctx)

        assert result.succeeded is True
        assert result.metrics["verified"] is False
        assert result.metrics["mismatch_count"] == 1
        assert "Student Email" in result.records[0]["mismatches"][0]

    def test_a_silently_empty_dropdown_is_caught(
        self, ctx: MagicMock, config: Config, page: MagicMock
    ) -> None:
        rows = dict(page.confirmation_rows.return_value)
        rows["State and City"] = ""
        page.confirmation_rows.return_value = rows

        result = FormFlow(config).run(ctx)

        assert result.metrics["verified"] is False
        assert any("State and City" in m for m in result.records[0]["mismatches"])

    def test_a_missing_upload_file_fails_before_opening_the_page(
        self, ctx: MagicMock, config: Config, page: MagicMock, tmp_path: Path
    ) -> None:
        result = FormFlow(config, picture=str(tmp_path / "absent.png")).run(ctx)

        assert result.status == STATUS_FAILED
        assert "does not exist" in (result.error or "")
        page.open.assert_not_called()

    def test_an_existing_upload_file_is_accepted(
        self, ctx: MagicMock, config: Config, page: MagicMock, tmp_path: Path
    ) -> None:
        picture = tmp_path / "picture.png"
        picture.write_bytes(b"x")

        result = FormFlow(config, picture=str(picture)).run(ctx)

        assert result.succeeded is True

    def test_the_base_url_is_the_practice_form(self) -> None:
        assert PracticeFormPage.BASE_URL == DEMOQA_URL
        assert PracticeFormPage.PATH == "/automation-practice-form"
