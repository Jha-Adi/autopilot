"""Form-filling flow.

Fills and submits the demoqa practice form, then verifies that the confirmation modal
echoes back what was actually submitted.

The verification is the point. A form flow that only checks "a modal appeared" passes
happily when the state dropdown silently selected nothing, so this compares the echoed
values field by field and reports the mismatches rather than asserting a bare truthy modal.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Final

from autopilot.core.context import RunContext
from autopilot.core.exceptions import FlowError
from autopilot.flows.base import BaseFlow, register_flow
from autopilot.pages.demoqa import DEMOQA_URL, PracticeFormPage

#: Confirmation labels mapped to the settings key whose value should appear in them.
VERIFIED_FIELDS: Final[dict[str, str]] = {
    "Student Email": "email",
    "Mobile": "mobile",
    "Address": "address",
}


@register_flow
class FormFlow(BaseFlow):
    """Fill the demoqa practice form and verify the confirmation."""

    name = "form"
    description = (
        "Fill the demoqa practice form (dropdowns, checkboxes, date, upload) and verify it"
    )

    def execute(self, ctx: RunContext) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Fill the form, submit it and check the confirmation.

        Args:
            ctx: The active run context.

        Returns:
            A single record holding the submitted and echoed values, plus verification
            metrics.

        Raises:
            FlowError: If the upload file is missing or the confirmation never appears.
        """
        values = self._values()
        picture = values.get("picture")
        if picture and not Path(picture).is_file():
            raise FlowError(
                f"Cannot submit the form: upload file {picture} does not exist",
                flow=self.name,
                step="upload",
            )

        page = PracticeFormPage(ctx.driver, self.config)
        page.BASE_URL = self.setting("base_url", DEMOQA_URL)
        page.open()
        ctx.step("form.opened", url=page.current_url)

        page.fill(values)
        ctx.step("form.filled", fields=sorted(values))

        page.submit()

        if not page.is_confirmed():
            raise FlowError(
                "The form was submitted but no confirmation modal appeared; "
                "a validation error most likely blocked the submission",
                flow=self.name,
                step="confirm",
            )

        echoed = page.confirmation_rows()
        expected_name = f"{values.get('first_name', '')} {values.get('last_name', '')}".strip()
        mismatches = self._mismatches(values, echoed, expected_name)

        ctx.step("form.confirmed", rows=len(echoed), mismatches=mismatches)

        record = {
            "submitted": values,
            "confirmed": echoed,
            "student_name": echoed.get("Student Name", ""),
            "mismatches": mismatches,
        }
        metrics = {
            "confirmed": True,
            "confirmation_rows": len(echoed),
            "mismatch_count": len(mismatches),
            "verified": not mismatches,
        }
        return [record], metrics

    def _values(self) -> dict[str, Any]:
        """Assemble the values to type into the form.

        Returns:
            The settings block with defaults filled in for anything absent.
        """
        return {
            "first_name": self.setting("first_name", "Ada"),
            "last_name": self.setting("last_name", "Lovelace"),
            "email": self.setting("email", "ada@example.com"),
            "mobile": str(self.setting("mobile", "9876543210")),
            "gender": self.setting("gender", "Female"),
            "date_of_birth": self.setting("date_of_birth", "10 Dec 1815"),
            "subjects": list(self.setting("subjects", ["Maths"])),
            "hobbies": list(self.setting("hobbies", ["Reading"])),
            "address": self.setting("address", "12 Analytical Engine Way"),
            "state": self.setting("state", "NCR"),
            "city": self.setting("city", "Delhi"),
            "picture": self.setting("picture", ""),
        }

    @staticmethod
    def _mismatches(
        values: dict[str, Any], echoed: dict[str, str], expected_name: str
    ) -> list[str]:
        """Compare what was submitted with what the modal echoed back.

        Args:
            values: The values that were typed in.
            echoed: The confirmation modal's label to value mapping.
            expected_name: The full name that should appear as "Student Name".

        Returns:
            One human-readable string per field that did not round-trip. A field the caller
            left blank is skipped rather than reported, so filling only the required fields
            does not produce spurious mismatches.
        """
        expected: dict[str, str] = {
            "Student Name": expected_name,
            "Gender": str(values.get("gender", "")),
            "State and City": f"{values.get('state', '')} {values.get('city', '')}".strip(),
            **{label: str(values.get(key, "")) for label, key in VERIFIED_FIELDS.items()},
        }

        return [
            f"{label}: expected {wanted!r}, got {echoed.get(label, '')!r}"
            for label, wanted in expected.items()
            if wanted and wanted != echoed.get(label, "")
        ]
