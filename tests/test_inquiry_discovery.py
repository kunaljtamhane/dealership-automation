import logging
import pytest
from playwright.sync_api import sync_playwright
from src import forms


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        instance = pw.chromium.launch(headless=True)
        yield instance
        instance.close()


@pytest.fixture
def page(browser):
    tab = browser.new_page()
    yield tab
    tab.close()


def test_anchor_without_href(page):
    page.set_content('<a><span>Get Out-the-Door Price</span></a>')
    assert [name for name, _ in forms.discover_inquiry_controls(page)] == [
        "Get Out-the-Door Price"
    ]


@pytest.mark.parametrize("markup", [
    '<form><button>Check Availability</button></form>',
    '<form id="f"></form><button form="f">Check Availability</button>',
    '<button type="submit">Check Availability</button>',
    '<a href="tel:123">Check Availability</a>',
    '<a href="javascript:void(0)">Check Availability</a>',
    '<footer><a>Check Availability</a></footer>',
    '<a aria-label="Reserve Now">Check Availability</a>',
    '<button disabled>Check Availability</button>',
    '<a hidden>Check Availability</a>',
    '<a>Check Availability and Reserve</a>',
])
def test_reject_unsafe_controls(page, markup):
    page.set_content(markup)
    assert forms.discover_inquiry_controls(page) == []


def test_open_shadow_widget(page):
    page.set_content('<div id="widget"></div><input type="search">')
    page.evaluate("""() => {
        document.querySelector('#widget').attachShadow({mode:'open'}).innerHTML =
            '<label id="first">First Name</label><input aria-labelledby="first"><input type="email">';
    }""")
    form = forms.wait_for_inquiry_form(page)
    assert form["score"] == 55
    assert len(form["fields"]) == 2


def test_chat_alone_is_not_an_inquiry(page, monkeypatch, caplog):
    page.set_content('<textarea>private-value</textarea>')
    monkeypatch.setattr(forms, "FORM_LOAD_TIMEOUT", 100)
    with caplog.at_level(logging.INFO):
        assert forms.wait_for_inquiry_form(page) is None
    assert "fields=1 | score=0" in caplog.text
    assert "private-value" not in caplog.text


def test_availability_precedes_price_in_text_fallback(page):
    page.set_content("""
        <a>Get Out-the-Door Price</a>
        <a><span>Confirm Availability</span></a>
    """)
    assert [label for label, _ in forms.discover_inquiry_controls(page)] == [
        "Confirm Availability", "Get Out-the-Door Price"
    ]


def test_skip_submit_even_when_higher_priority(page):
    page.set_content("""
        <a>Get Out-the-Door Price</a>
        <form><button type="submit">Confirm Availability</button></form>
    """)
    assert [label for label, _ in forms.discover_inquiry_controls(page)] == [
        "Get Out-the-Door Price"
    ]
