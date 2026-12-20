import pytest

from playwright.sync_api import sync_playwright

from src.form_validation import (
    READY,
    NOT_READY,
    REVIEW_REQUIRED,
    validate_browser_form,
)


@pytest.fixture
def page():

    with sync_playwright() as playwright:

        browser = playwright.chromium.launch(
            headless=True
        )

        context = browser.new_context(
            offline=True,
            service_workers="block",
        )

        page = context.new_page()

        yield page

        context.close()
        browser.close()


def test_valid_browser_form(page):

    page.set_content(
        """
        <form id="preview-form">
            <input type="text" required value="Alex">
            <input type="email" required
                   value="alex@example.com">
        </form>
        """
    )

    result = validate_browser_form(page)

    assert result["status"] == READY
    assert result["checked"] == 2
    assert not result["errors"]


def test_missing_required_field(page):

    page.set_content(
        """
        <form id="preview-form">
            <input type="text" required>
        </form>
        """
    )

    result = validate_browser_form(page)

    assert result["status"] == NOT_READY
    assert "valueMissing" in result["errors"][0]


def test_invalid_browser_email(page):

    page.set_content(
        """
        <form id="preview-form">
            <input type="email" value="invalid">
        </form>
        """
    )

    result = validate_browser_form(page)

    assert result["status"] == NOT_READY
    assert "typeMismatch" in result["errors"][0]


def test_phone_pattern_mismatch(page):

    page.set_content(
        """
        <form id="preview-form">
            <input type="tel"
                   pattern="[0-9]{10}"
                   value="1234">
        </form>
        """
    )

    result = validate_browser_form(page)

    assert result["status"] == NOT_READY
    assert "patternMismatch" in result["errors"][0]


def test_valid_zip_pattern(page):

    page.set_content(
        """
        <form id="preview-form">
            <input type="text"
                   pattern="[0-9]{5}"
                   value="60540">
        </form>
        """
    )

    result = validate_browser_form(page)

    assert result["status"] == READY


def test_required_checkbox(page):

    page.set_content(
        """
        <form id="preview-form">
            <input type="checkbox" required>
        </form>
        """
    )

    result = validate_browser_form(page)

    assert result["status"] == REVIEW_REQUIRED
    assert result["warnings"]

    assert not page.locator("input").is_checked()


def test_optional_checkbox(page):

    page.set_content(
        """
        <form id="preview-form">
            <input type="checkbox">
        </form>
        """
    )

    result = validate_browser_form(page)

    assert result["status"] == READY

    assert not page.locator("input").is_checked()


def test_disabled_required_field(page):

    page.set_content(
        """
        <form id="preview-form">
            <input type="text" required disabled>
            <input type="text" value="Alex">
        </form>
        """
    )

    result = validate_browser_form(page)

    assert result["status"] == READY
    assert result["checked"] == 1


def test_number_range_validation(page):

    page.set_content(
        """
        <form id="preview-form">
            <input type="number"
                   min="10"
                   max="100"
                   value="150">
        </form>
        """
    )

    result = validate_browser_form(page)

    assert result["status"] == NOT_READY
    assert "rangeOverflow" in result["errors"][0]


def test_empty_browser_form(page):

    page.set_content(
        """
        <form id="preview-form"></form>
        """
    )

    result = validate_browser_form(page)

    assert result["status"] == NOT_READY


def test_no_submission(page):

    page.set_content(
        """
        <form id="preview-form">
            <input type="text" required value="Alex">
            <button type="submit">Submit</button>
        </form>
        """
    )

    page.evaluate(
        """
        () => {
            window.wasSubmitted = false;

            document.querySelector("form")
                .addEventListener("submit", event => {
                    event.preventDefault();
                    window.wasSubmitted = true;
                });
        }
        """
    )

    result = validate_browser_form(page)

    assert result["submission_enabled"] is False
    assert page.evaluate("window.wasSubmitted") is False


def test_missing_preview_form(page):

    page.set_content(
        """
        <form id="unrelated-form">
            <input type="text">
        </form>
        """
    )

    with pytest.raises(ValueError):
        validate_browser_form(page)