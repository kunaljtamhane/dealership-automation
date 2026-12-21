import pytest

from playwright.sync_api import sync_playwright

from src.customer import TEST_CUSTOMER
from src.forms import inspect_form_fields
from src.form_filling import (
    fill_inquiry_form,
    normalize_value,
    populate_field,
)


@pytest.fixture
def page():

    with sync_playwright() as playwright:

        browser = playwright.chromium.launch(
            headless=True
        )

        context = browser.new_context(
            offline=True
        )

        page = context.new_page()

        yield page

        context.close()
        browser.close()


def test_customer_full_name():

    assert TEST_CUSTOMER.full_name == "Alex Test"


def test_phone_normalization():

    assert normalize_value(
        "phone",
        "(312) 555-0142",
    ) == "3125550142"


def test_phone_population_matches_site_pattern(page):
    page.set_content(
        '<form><input id="phone" type="tel" '
        'pattern="\\(\\d{3}\\) \\d{3}-\\d{4}" required></form>'
    )
    field = dict(tag="input", type="tel", id="phone", name="", placeholder="")
    locator = page.locator("input")
    assert populate_field(locator, "phone", "(312) 555-0142")
    assert locator.input_value() == "(312) 555-0142"


def test_email_normalization():

    assert normalize_value(
        "email",
        "ALEX.TEST@EXAMPLE.COM",
    ) == "alex.test@example.com"


def test_automatic_form_filling(page):

    page.set_content(
        """
        <form id="inquiry">

            <input id="firstName"
                   placeholder="First Name">

            <input id="lastName"
                   placeholder="Last Name">

            <input id="email"
                   type="email">

            <input id="phone"
                   type="tel">

            <input id="zipCode"
                   placeholder="ZIP Code">

            <textarea id="message"
                      placeholder="Comments"></textarea>

            <input id="consent"
                   type="checkbox">

            <button type="submit">
                Submit
            </button>

        </form>
        """
    )

    forms = inspect_form_fields(page)

    assert len(forms) == 1

    result = fill_inquiry_form(
        page,
        forms[0],
        TEST_CUSTOMER,
    )

    assert len(result["filled"]) == 6
    assert result["failed"] == []
    assert result["ignored"] == 1

    assert page.locator(
        "#firstName"
    ).input_value() == TEST_CUSTOMER.first_name

    assert page.locator(
        "#email"
    ).input_value() == TEST_CUSTOMER.email

    assert not page.locator("#consent").is_checked()


def test_contact_method_dropdown(page):

    page.set_content(
        """
        <form id="inquiry">

            <label for="contact">
                Preferred Method of Contact
            </label>

            <select id="contact">
                <option value="phone">Phone</option>
                <option value="email">Email</option>
                <option value="text">Text</option>
            </select>

        </form>
        """
    )

    forms = inspect_form_fields(page)

    result = fill_inquiry_form(
        page,
        forms[0],
        TEST_CUSTOMER,
    )

    assert result["filled"] == ["contact_method"]

    assert page.locator(
        "#contact"
    ).input_value() == "email"


def test_message_placeholder(page):

    page.set_content(
        """
        <form id="inquiry">

            <textarea
                placeholder="How can we help?"
            ></textarea>

        </form>
        """
    )

    forms = inspect_form_fields(page)

    result = fill_inquiry_form(
        page,
        forms[0],
        TEST_CUSTOMER,
    )

    assert result["filled"] == ["message"]


def test_duplicate_fields_are_skipped(page):

    page.set_content(
        """
        <form id="inquiry">

            <input id="email1" type="email">
            <input id="email2" type="email">

        </form>
        """
    )

    forms = inspect_form_fields(page)

    result = fill_inquiry_form(
        page,
        forms[0],
        TEST_CUSTOMER,
    )

    assert "email" in result["ambiguous"]
    assert result["filled"] == []

    assert page.locator(
        "#email1"
    ).input_value() == ""

    assert page.locator(
        "#email2"
    ).input_value() == ""


def test_no_form_submission(page):

    page.set_content(
        """
        <form id="inquiry">

            <input id="email" type="email">

            <button type="submit">
                Send
            </button>

        </form>

        <script>
            window.submitted = false;

            document.querySelector("form")
                .addEventListener("submit", event => {
                    event.preventDefault();
                    window.submitted = true;
                });
        </script>
        """
    )

    forms = inspect_form_fields(page)

    fill_inquiry_form(
        page,
        forms[0],
        TEST_CUSTOMER,
    )

    assert page.evaluate(
        "window.submitted"
    ) is False