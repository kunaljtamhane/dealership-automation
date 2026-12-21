import logging

from datetime import datetime

from playwright.sync_api import Page

from src.config import SCREENSHOTS_DIR
from src.customer import TEST_LEAD
from src.forms import inspect_form_fields
from src.form_filling import fill_inquiry_form

from src.form_validation import (
    validate_form_readiness,
    validate_browser_form,
    combine_validation_results,
    display_validation_diagnostics,
)


logger = logging.getLogger("dealership_automation")


def preview_form_filling(
    page: Page,
    form: dict,
) -> dict:
    """Recreate discovered fields in an offline browser context."""

    logger.info("=" * 65)
    logger.info("STARTING OFFLINE FORM FILLING PREVIEW")
    logger.info("=" * 65)

    browser = page.context.browser

    if browser is None:
        raise RuntimeError("Browser unavailable")

    context = browser.new_context(
        offline=True,
        service_workers="block",
        viewport={"width": 1200, "height": 1000},
    )

    try:
        preview = context.new_page()

        preview.set_content(
            """
            <!DOCTYPE html>
            <html>
            <head>
                <meta http-equiv="Content-Security-Policy"
                      content="default-src 'none';
                               style-src 'unsafe-inline';
                               form-action 'none'">
                <style>
                    body {
                        background: #f1f5f9;
                        font-family: Arial, sans-serif;
                        padding: 32px;
                        color: #172554;
                    }

                    form {
                        max-width: 650px;
                        margin: auto;
                        background: white;
                        padding: 32px;
                        border-radius: 14px;
                    }

                    h2 {
                        margin-top: 0;
                    }

                    p {
                        color: #64748b;
                    }

                    label {
                        display: block;
                        margin-top: 18px;
                        margin-bottom: 6px;
                        font-weight: bold;
                    }

                    input:not([type="checkbox"]):not([type="radio"]),
                    textarea,
                    select {
                        box-sizing: border-box;
                        width: 100%;
                        padding: 12px;
                        border: 1px solid #94a3b8;
                        border-radius: 6px;
                        font-size: 16px;
                    }

                    textarea {
                        min-height: 100px;
                    }
                </style>
            </head>
            <body>
                <form id="preview-form">
                    <h2>Inquiry Form Preview</h2>
                    <p>Offline test — submission disabled</p>
                </form>
            </body>
            </html>
            """
        )

        preview.evaluate(
            """
            fields => {
                const form =
                    document.getElementById("preview-form");

                const preferences = new Map();
                fields.forEach((field, index) => {

                    if (!["input", "textarea", "select"]
                        .includes(field.tag)) {
                        return;
                    }

                    const allowedTypes = [
                        "text", "email", "tel", "number",
                        "checkbox", "radio"
                    ];

                    if (
                        field.tag === "input" &&
                        !allowedTypes.includes(field.type)
                    ) {
                        return;
                    }

                    const element =
                        document.createElement(field.tag);

                    if (field.tag === "input") {
                        element.type = field.type;
                    }

                    element.id = field.id || `preview-${index}`;
                    element.name = field.name || "";

                    if (field.placeholder) {
                        element.placeholder = field.placeholder;
                    }

                    if (field.aria_label) {
                        element.setAttribute(
                            "aria-label",
                            field.aria_label
                        );
                    }

                    if (field.autocomplete) {
                        element.setAttribute(
                            "autocomplete",
                            field.autocomplete
                        );
                    }

                    element.required = Boolean(field.required);
                    element.disabled = Boolean(field.disabled);
                    const allowedConstraints = [
                        "pattern",
                        "minlength",
                        "maxlength",
                        "min",
                        "max",
                        "step"
                    ];

                    for (const name of allowedConstraints) {
                        const value = field.constraints?.[name];

                        if (value !== undefined && value !== null) {
                            element.setAttribute(name, String(value));
                        }
                    }

                    if (field.tag === "select") {
                        for (const text of field.options || []) {
                            const option =
                                document.createElement("option");

                            option.textContent = text;
                            option.value = text;

                            element.appendChild(option);
                        }
                    }

                    const label = document.createElement("label");

                    label.htmlFor = element.id;

                    label.textContent =
                        field.label ||
                        field.labelled_by ||
                        field.placeholder ||
                        field.aria_label ||
                        field.name ||
                        "Unlabelled field";

                    let parent = form;
                    if (field.contact_choice) {
                        if (!preferences.has(field.name)) {
                            const group = document.createElement("fieldset");
                            const title = document.createElement("legend");
                            title.textContent = "Preferred Method of Contact";
                            group.appendChild(title);
                            form.appendChild(group);
                            preferences.set(field.name, group);
                        }
                        element.value = field.contact_choice;
                        parent = preferences.get(field.name);
                    }
                    parent.appendChild(label);
                    parent.appendChild(element);
                });
            }
            """,
            form["fields"],
        )

        discovered = inspect_form_fields(preview)

        if len(discovered) != 1:
            raise RuntimeError(
                "Unable to identify offline preview form"
            )

        result = fill_inquiry_form(
            preview,
            discovered[0],
            TEST_LEAD,
        )
        # Phase 6.3: Validate populated fields.
        logger.info("Starting field validation")

        field_validation = validate_form_readiness(
            form,
            result,
            TEST_LEAD,
        )

        logger.info(
            "Field validation status: %s",
            field_validation["status"],
        )

        # Validate HTML constraints in Chromium.
        logger.info("Starting browser validation")

        browser_validation = validate_browser_form(
            preview
        )

        logger.info(
            "Browser validation status: %s",
            browser_validation["status"],
        )

        logger.info(
            "Browser controls checked: %d",
            browser_validation["checked"],
        )

        # Combine both validation layers.
        validation = combine_validation_results(
            field_validation,
            browser_validation,
        )

        display_validation_diagnostics(validation)

        result["validation"] = validation

        SCREENSHOTS_DIR.mkdir(
            parents=True,
            exist_ok=True,
        )

        timestamp = datetime.now().strftime(
            "%Y%m%d_%H%M%S_%f"
        )

        screenshot_path = (
            SCREENSHOTS_DIR
            / f"filled_preview_{timestamp}.png"
        )

        preview.screenshot(
            path=str(screenshot_path),
            full_page=True,
        )

        logger.info(
            "Filled preview saved: %s",
            screenshot_path,
        )

        logger.info(
            "Offline preview completed"
        )

        return result

    finally:
        context.close()