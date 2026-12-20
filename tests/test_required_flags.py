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
    tab.set_content("""<form id="contact">
        <label>First Name*<input id="first_name"></label>
        <label>*Email:<input type="email" id="email"></label>
        <label>I understand<input type="checkbox" id="choice"></label>
    </form>""")
    yield tab
    tab.close()


def validate(form):
    return validate_form_readiness(form, dict(filled=["first_name", "email"], failed=[], skipped=[]), TEST_CUSTOMER)


def test_delayed_required_flags(page):
    page.evaluate("() => { setTimeout(() => document.querySelectorAll('input').forEach(el => el.required = true), 350) }")
    result = forms.wait_for_inquiry_form(page)
    assert result["fields"][-1]["required"]
    assert validate(result)["status"] == "REVIEW_REQUIRED"
    assert not page.locator("#choice").is_checked()


def test_unresolved_metadata(page):
    result = forms.wait_for_inquiry_form(page)
    assert result["required_flags_uncertain"]
    status = validate(result)
    assert status["status"] == "REVIEW_REQUIRED"
    assert not status["submission_enabled"]
    assert not page.locator("#choice").is_checked()


def test_optional_selection_preserved(page):
    page.evaluate("document.querySelector('#email').required = true")
    result = forms.wait_for_inquiry_form(page)
    assert validate(result)["status"] == "READY"
    assert not page.locator("#choice").is_checked()


def test_no_choice_no_recheck(page):
    page.locator("#choice").evaluate("el => el.remove()")
    assert not forms._missing_required_flags(forms.inspect_form_fields(page)[0])


def test_different_form_rejected(page):
    initial = forms.inspect_form_fields(page)[0]
    page.locator("form").evaluate("el => el.id='another'")
    assert forms._recheck_required_flags(page, initial) is None


def test_staggered_render(page):
    initial = forms.inspect_form_fields(page)[0]
    page.evaluate("""() => {
        document.querySelector('#email').required = true;
        setTimeout(() => document.querySelector('#choice').required = true, 650);
    }""")
    result = forms._recheck_required_flags(page, initial)
    assert validate(result)["status"] == "REVIEW_REQUIRED"
    assert not page.locator("#choice").is_checked()
