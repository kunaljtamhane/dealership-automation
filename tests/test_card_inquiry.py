import pytest
from playwright.sync_api import sync_playwright
from src import forms

VIN = "WMW43GD00V2Z11675"
OTHER = "WMW43GD03V2Z15686"
URL = "https://dealer.test/new-inventory/"
CARD = """<article data-vehicle='{"vin":"WMW43GD00V2Z11675"}'>New 2027 MINI
<div role="button" aria-label="I'm Interested - New 2027 MINI"
 onclick="window.chosen=this.parentElement.dataset.vehicle;document.querySelector('#contact').hidden=false">I'M INTERESTED</div>
</article>"""
FORM = """<form id="contact" hidden onsubmit="window.sent=true;return false">
<input name="firstName"><input type="email"><button>Submit</button></form>"""


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        instance = pw.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def page(browser, monkeypatch):
    tab = browser.new_page()
    monkeypatch.setattr(forms, "dismiss_cookie_notice", lambda page: None)
    monkeypatch.setattr(forms, "save_form_screenshot", lambda *args: None)
    tab.route("**/*", lambda route: route.fulfill(content_type="text/html", body="<main></main>"))
    tab.goto(URL + "vehicle")
    yield tab
    tab.close()


def test_correct_card_only(page):
    page.route(URL, lambda route: route.fulfill(content_type="text/html",
               body=CARD.replace(VIN, OTHER) + CARD + FORM))
    tab, form = forms._inventory_interest(page, URL, VIN)
    assert VIN in tab.evaluate("window.chosen")
    assert form["score"] >= 55
    assert not tab.evaluate("window.sent")


@pytest.mark.parametrize("html", [
    CARD + CARD,
    CARD.replace('New 2027 MINI\n', OTHER + '\n'),
    CARD.replace("New 2027 MINI", "Sale pending"),
    CARD.replace("I'm Interested - New 2027 MINI", "Reserve Now"),
    CARD.replace('role="button"', 'role="button" aria-disabled="true"'),
    '<form>' + CARD + '</form>',
    CARD + FORM.replace(" hidden", ""),
    CARD.replace('{"vin":"'+VIN+'"}', '{"other":"'+VIN+'"}'),
])
def test_reject_unsafe_card(page, html):
    page.route(URL, lambda route: route.fulfill(content_type="text/html", body=html))
    assert forms._inventory_interest(page, URL, VIN) is None
    assert not page.evaluate("window.chosen")
