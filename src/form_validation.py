import logging
import re

from src.customer import Customer
from src.field_mapping import map_form_fields
from playwright.sync_api import Page

logger = logging.getLogger("dealership_automation")


READY = "READY"
REVIEW_REQUIRED = "REVIEW_REQUIRED"
NOT_READY = "NOT_READY"


def validate_email(value: str) -> bool:
    """Check basic email address formatting."""

    value = (value or "").strip()

    return bool(
        re.fullmatch(
            r"[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+",
            value,
        )
    )


def validate_phone(value: str) -> bool:
    """Validate common US phone number formats."""

    value = (value or "").strip()

    if not re.fullmatch(r"\+?[\d\s().-]+", value):
        return False

    digits = re.sub(r"\D", "", value)

    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]

    return len(digits) == 10


def validate_zip_code(value: str) -> bool:
    """Validate US ZIP and ZIP+4 formats."""

    value = (value or "").strip()

    return bool(
        re.fullmatch(
            r"[0-9]{5}(?:-[0-9]{4})?",
            value,
        )
    )


def validate_field_value(
    field_name: str,
    value: str,
) -> bool:
    """Validate a customer value by semantic field name."""

    value = (value or "").strip()

    if not value:
        return False

    validators = {
        "email": validate_email,
        "phone": validate_phone,
        "zip_code": validate_zip_code,
    }

    validator = validators.get(field_name)

    if validator:
        return validator(value)

    return True


def validate_form_readiness(
    form: dict,
    fill_result: dict,
    customer: Customer,
) -> dict:
    """Assess offline form readiness without submitting."""

    mapping = map_form_fields(form)
    values = customer.get_field_values()

    filled = set(fill_result["filled"])
    failed = set(fill_result["failed"])
    skipped = set(fill_result["skipped"])

    errors = []
    warnings = []
    validated = []
    for index, field in enumerate(form["fields"]):
        if not field.get("disabled") and field.get("required_by") and field.get("optional_by"):
            warnings.append(f"Conflicting requirement markers at index {index}")
    if form.get("required_flags_uncertain"):
        warnings.append(
            "Starred labels without required flags. Review selection requirements manually"
        )

    if not mapping["mapped"]:
        errors.append("No mapped fields available")

    for field_name, entry in mapping["mapped"].items():

        field = entry["field"]
        required = bool(field.get("required"))
        value = values.get(field_name, "")

        if field_name in failed:

            errors.append(
                f"Field filling failed: {field_name}"
            )
            continue

        if field_name in skipped:

            if required:
                errors.append(
                    f"Required field skipped: {field_name}"
                )
            else:
                warnings.append(
                    f"Optional field skipped: {field_name}"
                )

            continue

        if not value.strip():

            if required:
                errors.append(
                    f"Missing required value: {field_name}"
                )

            elif field_name in filled:
                errors.append(
                    f"Empty populated field: {field_name}"
                )

            continue

        if field_name not in filled:

            errors.append(
                f"Field not verified: {field_name}"
            )
            continue

        if not validate_field_value(field_name, value):

            errors.append(
                f"Invalid field value: {field_name}"
            )
            continue

        validated.append(field_name)

    for field_name, entries in mapping["ambiguous"].items():

        required = any(
            entry["field"].get("required")
            for entry in entries
        )

        if required:
            errors.append(
                f"Ambiguous required field: {field_name}"
            )
        else:
            warnings.append(
                f"Ambiguous optional field: {field_name}"
            )

    for entry in mapping["unmapped"]:

        field = entry["field"]
        index = entry["index"]

        if field.get("required"):
            errors.append(
                f"Unmapped required field at index {index}"
            )
        else:
            warnings.append(
                f"Unmapped optional field at index {index}"
            )

    for entry in mapping["ignored"]:

        field = entry["field"]
        index = entry["index"]

        if field.get("disabled"):
            continue

        field_type = (
            field.get("type") or ""
        ).lower()

        if field_type in {"checkbox", "radio"}:

            if field.get("required"):
                warnings.append(
                    f"Required selection needs manual "
                    f"review at index {index}"
                )

        elif (
            field.get("required")
            and field_type not in {
                "hidden",
                "submit",
                "button",
                "reset",
                "image",
            }
        ):
            errors.append(
                f"Unsupported required field at index {index}"
            )

    expected = set(mapping["mapped"])

    if (filled | failed | skipped) - expected:
        errors.append(
            "Unexpected fields in filling results"
        )

    if (filled & failed) or (filled & skipped):
        errors.append(
            "Conflicting field filling results"
        )

    if not validated:
        errors.append("No fields successfully validated")

    if errors:
        status = NOT_READY
    elif warnings:
        status = REVIEW_REQUIRED
    else:
        status = READY

    return {
        "status": status,
        "validated": validated,
        "errors": errors,
        "warnings": warnings,
        "submission_enabled": False,
    }


def display_validation_diagnostics(result: dict) -> None:
    """Display readiness diagnostics without customer data."""

    logger.info("=" * 65)
    logger.info("FORM VALIDATION REPORT")
    logger.info("=" * 65)

    for field_name in result["validated"]:
        logger.info("Validated: %s", field_name)

    for warning in result["warnings"]:
        logger.warning("%s", warning)

    for error in result["errors"]:
        logger.error("%s", error)

    logger.info("-" * 65)

    logger.info(
        "Validated fields: %d",
        len(result["validated"]),
    )

    logger.info(
        "Validation errors: %d",
        len(result["errors"]),
    )

    logger.info(
        "Review warnings: %d",
        len(result["warnings"]),
    )

    logger.info(
        "Form readiness: %s",
        result["status"],
    )

    logger.info("Submission disabled")
    logger.info("=" * 65)
def validate_browser_form(page: Page) -> dict:
    """Inspect native HTML validation in an offline preview."""

    if page.url != "about:blank":
        raise ValueError(
            "Browser validation is limited to offline previews"
        )

    form = page.locator("form#preview-form")

    if form.count() != 1:
        raise ValueError(
            "Unable to identify offline preview form"
        )

    fields = form.evaluate(
        """
        form => {
            const controls = Array.from(form.elements);

            const reasons = [
                "valueMissing",
                "typeMismatch",
                "patternMismatch",
                "tooLong",
                "tooShort",
                "rangeUnderflow",
                "rangeOverflow",
                "stepMismatch",
                "badInput",
                "customError"
            ];

            return controls.map((element, index) => {

                const validity = element.validity;

                return {
                    index: index,
                    type: element.type || "",
                    required: Boolean(element.required),
                    disabled: Boolean(element.disabled),
                    will_validate: Boolean(element.willValidate),
                    valid: validity ? validity.valid : true,
                    reasons: validity
                        ? reasons.filter(reason => validity[reason])
                        : []
                };
            });
        }
        """
    )

    errors = []
    warnings = []
    checked = 0

    for field in fields:

        if not field["will_validate"]:
            continue

        checked += 1

        if field["valid"]:
            continue

        index = field["index"]
        field_type = field["type"]
        reasons = ", ".join(field["reasons"])

        if field_type in {"checkbox", "radio"}:

            warnings.append(
                f"Manual selection required at index {index}"
            )

            continue

        errors.append(
            f"Browser validation failed at index "
            f"{index}: {reasons}"
        )

    if checked == 0:
        errors.append("No controls available for validation")

    if errors:
        status = NOT_READY
    elif warnings:
        status = REVIEW_REQUIRED
    else:
        status = READY

    return {
        "status": status,
        "checked": checked,
        "errors": errors,
        "warnings": warnings,
        "submission_enabled": False,
    }

def combine_validation_results(
    field_result: dict,
    browser_result: dict,
) -> dict:
    """Combine semantic and browser validation results."""

    errors = (
        field_result["errors"]
        + browser_result["errors"]
    )

    warnings = (
        field_result["warnings"]
        + browser_result["warnings"]
    )

    statuses = {
        field_result["status"],
        browser_result["status"],
    }

    if errors or NOT_READY in statuses:
        status = NOT_READY

    elif warnings or REVIEW_REQUIRED in statuses:
        status = REVIEW_REQUIRED

    elif statuses == {READY}:
        status = READY

    else:
        status = NOT_READY
        errors.append("Unknown validation status")

    return {
        "status": status,
        "validated": field_result["validated"],
        "browser_checked": browser_result["checked"],
        "field_status": field_result["status"],
        "browser_status": browser_result["status"],
        "errors": errors,
        "warnings": warnings,
        "submission_enabled": False,
    }