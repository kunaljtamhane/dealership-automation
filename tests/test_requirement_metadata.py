import pytest
from playwright.sync_api import sync_playwright

from src import forms
from src.customer import TEST_CUSTOMER
from src.form_validation import validate_form_readiness


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        instance = pw.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def page(browser):
    tab = browser.new_page()
    yield tab
    tab.close()


def fields(page, html):
    page.set_content("<form>" + html + "</form>")
    return forms.inspect_form_fields(page)[0]["fields"]


@pytest.mark.parametrize("marker", [
    'required', 'aria-required="True"', 'data-required="1"', 'data-required="true"',
    'data-rule-required="true"', 'data-val-required="Select a value"'
])
def test_required_markers(page, marker):
    field, = fields(page, f'<input type="checkbox" {marker}>')
    assert field["required"] and field["required_by"]
    assert not page.locator("input").is_checked()


@pytest.mark.parametrize("marker", ['data-required="0"', 'aria-required="false"', 'data-rule-required="false"'])
def test_optional_markers(page, marker):
    field, = fields(page, f'<input type="checkbox" {marker}>')
    assert not field["required"] and field["optional_by"]


def test_wrapper_with_hidden_helper(page):
    field, = fields(page, '<div class="gfield gfield_contains_required"><input type="hidden"><input type="checkbox"></div>')
    assert field["required"]


def test_group_does_not_require_every_choice(page):
    result = fields(page, '<div data-required="true"><input type="checkbox"><input type="checkbox"></div>')
    assert len(result) == 2 and not any(f["required"] for f in result)


@pytest.mark.parametrize("label,marker,status", [
    ("Contact me (optional)", "", "READY"),
    ("I agree", 'data-required="false"', "READY"),
    ("I agree*", "", "REVIEW_REQUIRED"),
    ("I agree", "", "REVIEW_REQUIRED"),
    ("I agree (optional)", 'data-required="true"', "REVIEW_REQUIRED"),
])
def test_selection_evidence(page, label, marker, status):
    page.set_content(f"""<form><label>First Name*<input name="first_name"></label>
        <label>Email*<input type="email"></label>
        <label>{label}<input type="checkbox" {marker}></label></form>""")
    form = forms.wait_for_inquiry_form(page)
    result = validate_form_readiness(form, dict(filled=["first_name", "email"], skipped=[], failed=[]), TEST_CUSTOMER)
    assert result["status"] == status
    assert not result["submission_enabled"]
    assert not page.locator("input[type=checkbox]").is_checked()
    if marker == 'data-required="true"':
        assert any("Conflicting" in warning for warning in result["warnings"])
