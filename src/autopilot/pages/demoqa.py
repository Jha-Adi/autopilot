"""Page object for the demoqa practice form.

This form exists to be awkward, and it is the most realistic page in the project: a React
app with custom widgets that are *not* native HTML controls.

That is why several methods here look heavier than the saucedemo equivalents:

* the gender radio and hobby checkboxes have their real ``<input>`` covered by a styled
  ``<label>``, so the label is what must be clicked;
* the subjects field is an autocomplete, so text has to be typed and then committed with a
  keypress, waiting for the option to appear rather than assuming it did;
* the date picker is a React widget whose text input ignores ``send_keys`` unless the
  existing value is cleared with a select-all first;
* an advertisement iframe overlays the submit button at some viewport sizes, which is
  exactly the case ``click_element``'s scripted fallback exists for.

None of these are solved by sleeping. Each is a wait for a specific condition.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Final

from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

from autopilot.core.exceptions import ElementNotFoundError
from autopilot.core.logging import get_logger, log_step
from autopilot.pages.base import BasePage, Locator

_log = get_logger(__name__)

#: Origin of the practice form.
DEMOQA_URL: Final[str] = "https://demoqa.com"


class PracticeFormPage(BasePage):
    """The demoqa "Practice Form" - the multi-field form the FormFlow drives."""

    BASE_URL = DEMOQA_URL
    PATH = "/automation-practice-form"

    FIRST_NAME: Locator = (By.ID, "firstName")
    LAST_NAME: Locator = (By.ID, "lastName")
    EMAIL: Locator = (By.ID, "userEmail")
    MOBILE: Locator = (By.ID, "userNumber")
    ADDRESS: Locator = (By.ID, "currentAddress")

    GENDER_LABEL: Locator = (By.CSS_SELECTOR, "#genterWrapper label")
    HOBBY_LABEL: Locator = (By.CSS_SELECTOR, "#hobbiesWrapper label")

    DATE_OF_BIRTH_INPUT: Locator = (By.ID, "dateOfBirthInput")
    DATE_PICKER: Locator = (By.CSS_SELECTOR, ".react-datepicker")

    SUBJECTS_INPUT: Locator = (By.ID, "subjectsInput")
    SUBJECTS_OPTION: Locator = (By.CSS_SELECTOR, ".subjects-auto-complete__option")
    SUBJECT_CHIP: Locator = (By.CSS_SELECTOR, ".subjects-auto-complete__multi-value__label")

    UPLOAD: Locator = (By.ID, "uploadPicture")

    STATE_DROPDOWN: Locator = (By.ID, "state")
    STATE_INPUT: Locator = (By.ID, "react-select-3-input")
    CITY_DROPDOWN: Locator = (By.ID, "city")
    CITY_INPUT: Locator = (By.ID, "react-select-4-input")

    SUBMIT: Locator = (By.ID, "submit")

    MODAL: Locator = (By.CSS_SELECTOR, ".modal-content")
    MODAL_TITLE: Locator = (By.ID, "example-modal-sizes-title-lg")
    MODAL_ROW: Locator = (By.CSS_SELECTOR, ".modal-body tbody tr")
    MODAL_CELL: Locator = (By.TAG_NAME, "td")
    MODAL_CLOSE: Locator = (By.ID, "closeLargeModal")

    def fill_name(self, first_name: str, last_name: str) -> None:
        """Fill the two name fields.

        Args:
            first_name: The first name.
            last_name: The last name.
        """
        self.type_text(self.FIRST_NAME, first_name)
        self.type_text(self.LAST_NAME, last_name)

    def fill_contact(self, email: str, mobile: str, address: str = "") -> None:
        """Fill the contact fields.

        Args:
            email: Email address.
            mobile: Ten-digit mobile number; the form validates the length.
            address: Optional current address.
        """
        self.type_text(self.EMAIL, email)
        self.type_text(self.MOBILE, mobile)
        if address:
            self.type_text(self.ADDRESS, address)

    def select_gender(self, gender: str) -> None:
        """Select a gender radio button.

        The real ``<input>`` is covered by its styled label, so clicking the input itself
        raises "element click intercepted". The label is the clickable surface.

        Args:
            gender: ``"Male"``, ``"Female"`` or ``"Other"``.

        Raises:
            ElementNotFoundError: If no radio carries that label.
        """
        self._click_label(self.GENDER_LABEL, gender, "gender")

    def select_hobbies(self, hobbies: list[str]) -> None:
        """Tick the named hobby checkboxes.

        Args:
            hobbies: Any of ``"Sports"``, ``"Reading"``, ``"Music"``.
        """
        for hobby in hobbies:
            self._click_label(self.HOBBY_LABEL, hobby, "hobby")

    def _click_label(self, locator: Locator, text: str, kind: str) -> None:
        """Click the label whose text matches ``text``.

        Args:
            locator: Locator matching every label in the group.
            text: The label text to match, case-insensitively.
            kind: What the group is, for the error message.

        Raises:
            ElementNotFoundError: If no label matches.
        """
        for label in self.find_all(locator):
            if label.text.strip().lower() == text.strip().lower():
                self.click_element(label, locator)
                log_step(_log, "demoqa.label_clicked", kind=kind, value=text)
                return
        raise ElementNotFoundError(
            locator,
            self.wait.default_timeout,
            condition=f"{kind} option {text!r}",
        )

    def set_date_of_birth(self, date_text: str) -> None:
        """Set the date of birth.

        The React date picker keeps its own state, so the existing value has to be cleared
        with a select-all before the new one is typed; a bare ``send_keys`` appends to it.
        The picker is then dismissed with Enter and we wait for it to actually disappear
        rather than assuming it did.

        Args:
            date_text: A date the widget accepts, for example ``"10 Dec 1815"``.
        """
        field = self.wait.visible(self.DATE_OF_BIRTH_INPUT)
        field.send_keys(Keys.CONTROL, "a")
        field.send_keys(date_text)
        field.send_keys(Keys.ENTER)
        self.wait.invisible(self.DATE_PICKER)
        log_step(_log, "demoqa.date_set", value=date_text)

    def add_subjects(self, subjects: list[str]) -> None:
        """Add subjects through the autocomplete.

        Each subject is typed, then committed once its option has actually rendered.
        Waiting for the option is the difference between this working and it dropping
        every other subject on a slow connection.

        Args:
            subjects: Subject names, for example ``["Maths", "Computer Science"]``.
        """
        for subject in subjects:
            field = self.wait.visible(self.SUBJECTS_INPUT)
            field.send_keys(subject)
            try:
                self.wait.visible(self.SUBJECTS_OPTION, timeout=5)
            except ElementNotFoundError:
                log_step(_log, "demoqa.subject_no_suggestion", level=30, subject=subject)
            field.send_keys(Keys.ENTER)
            log_step(_log, "demoqa.subject_added", subject=subject)

    def selected_subjects(self) -> list[str]:
        """Return the subject chips currently shown.

        Returns:
            The selected subject names.
        """
        return self.texts_of(self.SUBJECT_CHIP)

    def upload_picture(self, path: Path | str) -> None:
        """Attach a picture to the form.

        Args:
            path: Path to an existing file.

        Raises:
            FlowError: If the file does not exist.
        """
        self.upload_file(self.UPLOAD, path)

    def select_state_and_city(self, state: str, city: str) -> None:
        """Choose the state and its dependent city.

        The city list is populated only after a state is chosen, so the order matters and
        each selection waits for its own menu.

        Args:
            state: The state name, for example ``"NCR"``.
            city: A city within that state, for example ``"Delhi"``.
        """
        self._select_react_dropdown(self.STATE_DROPDOWN, self.STATE_INPUT, state, "state")
        self._select_react_dropdown(self.CITY_DROPDOWN, self.CITY_INPUT, city, "city")

    def _select_react_dropdown(
        self, container: Locator, text_input: Locator, value: str, kind: str
    ) -> None:
        """Pick a value from a react-select dropdown.

        These are not ``<select>`` elements, so :meth:`BasePage.select_dropdown` cannot
        drive them: the container must be clicked to mount the menu, then the value typed
        into the hidden input and committed.

        Args:
            container: The dropdown container's locator.
            text_input: The hidden text input's locator.
            value: The option text to choose.
            kind: What the dropdown selects, for logging.
        """
        self.scroll_into_view(container)
        self.click(container)
        field = self.wait.present(text_input)
        field.send_keys(value)
        field.send_keys(Keys.ENTER)
        log_step(_log, "demoqa.dropdown_selected", kind=kind, value=value)

    def submit(self) -> None:
        """Submit the form.

        Uses :meth:`BasePage.click_element` so that an advertisement iframe overlaying the
        button falls back to a scripted click instead of failing the run.
        """
        button = self.scroll_into_view(self.SUBMIT)
        self.click_element(button, self.SUBMIT)
        log_step(_log, "demoqa.form_submitted")

    def is_confirmed(self, timeout: float | None = None) -> bool:
        """Return whether the confirmation modal appeared.

        Args:
            timeout: Override for the configured default timeout.

        Returns:
            ``True`` when the modal is visible.
        """
        return self.is_visible(self.MODAL, timeout=timeout)

    def confirmation_rows(self) -> dict[str, str]:
        """Return the confirmation modal as a label to value mapping.

        Returns:
            The submitted values as the site echoed them back, for example
            ``{"Student Name": "Ada Lovelace", ...}``. Empty when no modal is showing.
        """
        rows: dict[str, str] = {}
        for row in self.find_all(self.MODAL_ROW):
            cells = row.find_elements(*self.MODAL_CELL)
            if len(cells) >= 2:
                rows[cells[0].text.strip()] = cells[1].text.strip()
        return rows

    def close_confirmation(self) -> None:
        """Dismiss the confirmation modal."""
        self.click(self.MODAL_CLOSE)
        self.wait.invisible(self.MODAL)

    def fill(self, values: dict[str, Any]) -> None:
        """Fill the whole form from one mapping.

        Args:
            values: Keys ``first_name``, ``last_name``, ``email``, ``mobile``, ``gender``,
                ``date_of_birth``, ``subjects``, ``hobbies``, ``address``, ``state``,
                ``city`` and ``picture``. Absent keys are skipped, so a caller can fill
                only the required fields.
        """
        self.fill_name(values.get("first_name", ""), values.get("last_name", ""))
        self.fill_contact(
            values.get("email", ""), str(values.get("mobile", "")), values.get("address", "")
        )
        if values.get("gender"):
            self.select_gender(values["gender"])
        if values.get("date_of_birth"):
            self.set_date_of_birth(values["date_of_birth"])
        if values.get("subjects"):
            self.add_subjects(list(values["subjects"]))
        if values.get("hobbies"):
            self.select_hobbies(list(values["hobbies"]))
        if values.get("picture"):
            self.upload_picture(values["picture"])
        if values.get("state") and values.get("city"):
            self.select_state_and_city(values["state"], values["city"])
