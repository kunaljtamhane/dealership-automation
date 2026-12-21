"""Exercise alternate listing discovery without visiting an external service."""
from contextlib import contextmanager
import json
import re

import pytest
from playwright.sync_api import sync_playwright

import main
from run_all_sites import parse_log
from src import form_preview, submission
from src.forms import inspect_form_fields
from src.homepage import parked_domain

HOME = "https://unseen.example/"
VIN1 = "WMW43GD00V2Z11675"
VIN2 = "WMW43GD03V2Z15686"
FORM = """<form method="post" action="/contact"><h2>Check Availability</h2>
<label>Full Name<input name="full_name" required></label>
<label>Email<input type=email name=email required></label>
<button>Send Message</button></form>"""


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        instance = pw.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def page(browser):
    ctx = browser.new_context(service_workers="block")
    ctx.route("**/*", lambda route: route.abort())
    yield ctx.new_page()
    ctx.close()


@pytest.mark.parametrize("title,expected", [
    ("unseen.example is for sale — Buy now", True),
    ("WWW.UNSEEN.EXAMPLE is available for purchase", True),
    ("AnotherUnseen.example is for sale", False),
    ("Used Cars for Sale | unseen.example", False),
    ("Cars for sale at Unseen", False),
])
def test_parked_domain(page, title, expected):
    page.set_content(f"<title>{title}</title><p>Find out more</p>")
    assert parked_domain(page, HOME) is expected


def test_report_parked():
    result = parse_log("2026-12-20 12:00:00 | ERROR | Homepage domain is for sale", 1)
    assert result["stage"] == "homepage"
    assert result["outcome"] == "FAILED"
    assert "Parked" in result["reason"]


@pytest.mark.parametrize("html", [
    '<div role="dialog">Please verify</div>',
    '<div class="g-recaptcha">Verification</div>',
    '<h1>Access Denied</h1>You do not have permission.',
])
def test_no_retry_when_blocked(page, monkeypatch, html):
    page.set_content(html)
    monkeypatch.setattr(main, "discover_inquiry_form", lambda p: None)
    monkeypatch.setattr(main, "restore_inventory", lambda *a: pytest.fail("Unexpected retry"))
    assert main.find_vehicle_inquiry(page, HOME, [{"vin": VIN2}], (page, {"vin": VIN1}), {}) is None


def test_required_consent_does_not_trigger_fallback(page, monkeypatch):
    page.set_content(FORM.replace("</form>", '<input type="checkbox" required></form>'))
    monkeypatch.setattr(main, "restore_inventory", lambda *a: pytest.fail("Unexpected retry"))
    tab, form = main.find_vehicle_inquiry(page, HOME, [{"vin": VIN2}], (page, {"vin": VIN1}), {})
    assert form["fields"][-1]["required"]
    assert not tab.locator("input[type=checkbox]").is_checked()


def test_inventory_card_matches_vin_without_data_attribute(page):
    form_url = HOME + "contact"
    page.set_content(f"""
    <main>
      <div class="result-wrap">
        <article><a href="/vehicle-one/">2027 Hatchback</a>
        VIN: {VIN1}</article>
        <div role="button">I'm Interested</div>
      </div>
      <div class="result-wrap">
        <article><a href="/vehicle-two/">2027 Hatchback</a>
        VIN: {VIN2}</article>
        <div role="button">I'm Interested</div>
      </div>
    </main>
    """)
    page.context.route(form_url, lambda route: route.fulfill(
        status=200, content_type="text/html", body=FORM
    ))
    page.set_content(f"""
    <main>
      <div class="result-wrap">
        <article><a href="/vehicle-one/">2027 Hatchback VIN: {VIN1}</a></article>
        <div role="button">I'm Interested</div>
      </div>
    </main>
    """)
    control = page.locator('div[role="button"]:visible').filter(
        has_text=re.compile(r"^\s*i['’]m\s+interested\s*$", re.I)
    )
    assert control.count() == 1
    matched = control.evaluate(r"""(el, vin) => {
        let card = el;
        for (let depth = 0; depth < 12 && card && card !== document.body; depth++) {
            card = card.parentElement;
            if (!card) break;
            const ids = new Set((card.innerText.toUpperCase().match(/\b[A-HJ-NPR-Z0-9]{17}\b/g) || []));
            if (ids.size === 1 && ids.has(vin)) return true;
        }
        return false;
    }""", VIN1)
    assert matched


def test_preview_uses_test_lead_only_on_copy(page, monkeypatch, tmp_path):
    page.set_content(FORM)
    monkeypatch.setattr(form_preview, "SCREENSHOTS_DIR", tmp_path)
    original = form_preview.validate_browser_form

    def check_copy(preview):
        assert preview.context != page.context
        assert preview.locator("input").first.input_value() == "Test Lead"
        assert preview.locator("input").last.input_value() == "test.lead@example.com"
        return original(preview)

    monkeypatch.setattr(form_preview, "validate_browser_form", check_copy)
    result = form_preview.preview_form_filling(page, inspect_form_fields(page)[0])
    assert result["validation"]["status"] == "READY"
    assert page.locator("input").first.input_value() == ""


def test_second_verified_vehicle_only(page, monkeypatch, tmp_path, capsys):
    listings = "<h1>New Vehicle Inventory</h1>" + "".join(
        f'<article class="vehicle-card" data-vin="{vin}"><a href="/inventory/new-2027-car-{vin}/">'
        f'New 2027 MINI Cooper</a> VIN: {vin} In Stock MSRP: $32,000</article>'
        for vin in (VIN1, VIN2)
    )
    routes = {HOME: '<nav><a href="/new-inventory/">New Inventory</a></nav>',
              HOME + "new-inventory/": listings,
              HOME + "contact": "Thank you for your inquiry!"}
    for vin in (VIN1, VIN2):
        routes[HOME + f"inventory/new-2027-car-{vin}/"] = (
            f"<main><h1>New 2027 MINI Cooper</h1> VIN: {vin} Exterior Color: Red "
            f"Transmission: Automatic Engine: Gas MSRP: $32,000 {FORM if vin == VIN2 else ''}</main>"
        )
    posts = []

    def respond(route):
        req = route.request
        if req.method == "POST":
            posts.append(req.headers["referer"])
        route.fulfill(status=200 if req.url in routes else 404,
                      content_type="text/html", body=routes.get(req.url, ""))

    page.context.route("**/*", respond)

    @contextmanager
    def launch(**kwargs):
        yield page

    monkeypatch.setattr(main, "create_browser", launch)
    monkeypatch.setattr(submission, "ATTEMPTS", tmp_path)
    code = main.run(HOME, submit=True)
    record = json.loads(capsys.readouterr().out.split("RESULT ")[-1])
    assert code == 0, record
    assert record["vin"] == VIN2
    assert posts == [record["vehicle"]]
