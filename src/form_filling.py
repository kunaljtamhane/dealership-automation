import json
import logging
import re

from playwright.sync_api import (
    Page,
    Locator,
    Error as PlaywrightError,
)

from src.customer import Customer
from src.field_mapping import map_form_fields


logger = logging.getLogger("dealership_automation")


FIELD_TIMEOUT = 3000


def normalize_value(
    field_name: str,
    value: str,
) -> str:
    """Normalize populated values for verification."""

    value = (value or "").strip()

    if field_name == "phone":
        return re.sub(r"\D", "", value)

    if field_name in {"email", "contact_method"}:
        return value.lower()

    return value


def resolve_field(
    container: Locator,
    field: dict,
) -> Locator | None:
    """Locate one visible field within the selected form."""

    tag = field.get("tag", "").lower()

    if tag not in {"input", "textarea", "select"}:
        return None

    for attribute in ("id", "name"):

        value = field.get(attribute, "")

        if not value:
            continue

        selector = (
            f"{tag}[{attribute}={json.dumps(value)}]:visible"
        )

        locator = container.locator(selector)

        if locator.count() == 1:
            return locator

    placeholder = field.get("placeholder", "")

    if placeholder:

        locator = container.get_by_placeholder(
            placeholder,
            exact=True,
        )

        if locator.count() == 1:
            return locator

    label = field.get("label", "")

    if label:

        locator = container.get_by_label(
            label,
            exact=True,
        )

        if locator.count() == 1:
            return locator

    return None


def populate_field(
    locator: Locator,
    field_name: str,
    expected_value: str,
) -> bool:
    """Populate a field and verify its resulting value."""

    if not locator.is_visible():
        return False

    if not locator.is_enabled():
        return False

    if not locator.is_editable():
        return False

    tag = locator.evaluate(
        "element => element.tagName.toLowerCase()"
    )

    field_type = locator.evaluate(
        "element => (element.type || '').toLowerCase()"
    )

    if field_type == "radio":
        if (field_name != "contact_method" or expected_value.casefold() != "email"
                or locator.input_value().casefold() != "email"):
            return False
        locator.check(timeout=2000)
        return locator.is_checked()

    if tag == "select":

        if field_name != "contact_method":
            return False

        if field_type != "select-one":
            return False

        options = locator.locator("option").all_text_contents()

        matches = [
            index
            for index, option in enumerate(options)
            if option.strip().lower()
            == expected_value.strip().lower()
        ]

        if len(matches) != 1:
            return False

        locator.select_option(
            index=matches[0],
            timeout=FIELD_TIMEOUT,
        )

        actual_value = locator.evaluate(
            """
            element =>
                element.selectedOptions[0]?.textContent || ""
            """
        )

    elif tag in {"input", "textarea"}:

        if field_type not in {
            "text",
            "email",
            "tel",
            "number",
            "textarea",
        }:
            return False

        fill_value = expected_value
        if field_name == "phone":
            pattern = locator.evaluate(
                "element => element.pattern || \"\""
            )
            digits = re.sub(r"\D", "", expected_value)
            if pattern and len(digits) == 10:
                compact = pattern.replace("\\", "")
                if "(d{3})" in compact or "ddd" in compact.lower():
                    fill_value = f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
        locator.fill(fill_value, timeout=FIELD_TIMEOUT)

        actual_value = locator.input_value(
            timeout=FIELD_TIMEOUT,
        )

    else:
        return False

    return (
        normalize_value(field_name, actual_value)
        == normalize_value(field_name, expected_value)
    )


def fill_inquiry_form(
    page: Page,
    form: dict,
    customer: Customer,
) -> dict:
    """Populate and verify a controlled local inquiry form."""

    logger.info("=" * 65)
    logger.info("STARTING AUTOMATIC FORM FILLING")
    logger.info("=" * 65)

    # Initial development is restricted to local test fixtures.
    if (
        page.url != "about:blank"
        or form.get("frame_index") != 0
        or form.get("frame_url") != "about:blank"
    ):
        raise ValueError(
            "Form filling is currently limited to local test fixtures"
        )

    mapping = map_form_fields(form)
    values = customer.get_field_values()

    result = {
        "filled": [],
        "failed": [],
        "skipped": [],
        "ambiguous": list(mapping["ambiguous"]),
        "ignored": len(mapping["ignored"]),
        "unmapped": len(mapping["unmapped"]),
    }

    container_id = form.get("container_id", "")

    if container_id:

        container = page.locator(
            f"form[id={json.dumps(container_id)}]"
        )

    else:
        container = page.locator("form")

    if container.count() != 1:
        raise ValueError(
            "Unable to uniquely identify the inquiry form"
        )

    for field_name, entry in mapping["mapped"].items():

        value = values.get(field_name)

        if not value:

            result["skipped"].append(field_name)

            logger.warning(
                "Missing customer value: %s",
                field_name,
            )

            continue

        try:

            locator = resolve_field(
                container,
                entry["field"],
            )

            if locator is None:

                result["failed"].append(field_name)

                logger.warning(
                    "Unable to locate field: %s",
                    field_name,
                )

                continue

            verified = populate_field(
                locator,
                field_name,
                value,
            )

            if verified:

                result["filled"].append(field_name)

                logger.info(
                    "Filled and verified: %s",
                    field_name,
                )

            else:

                result["failed"].append(field_name)

                logger.warning(
                    "Verification failed: %s",
                    field_name,
                )

        except PlaywrightError:

            result["failed"].append(field_name)

            logger.warning(
                "Browser interaction failed: %s",
                field_name,
            )

    logger.info("-" * 65)

    logger.info(
        "Successfully filled: %d",
        len(result["filled"]),
    )

    logger.info(
        "Failed fields: %d",
        len(result["failed"]),
    )

    logger.info(
        "Skipped fields: %d",
        len(result["skipped"]),
    )

    logger.info(
        "Ignored fields: %d",
        result["ignored"],
    )

    logger.info(
        "Submission disabled"
    )

    logger.info("=" * 65)

    return result