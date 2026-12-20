import pytest
from playwright.sync_api import sync_playwright

from src import detail_discovery as discovery
from src.vehicle_navigation import inspect_vehicle_details

ROOT = "https://dealer.test"
INVENTORY = ROOT + "/new-inventory/index.htm"
PATH = "/new/Volvo/2026-Volvo-XC90-abc123.htm"
VIN = "YV4L12UK0T2700852"
OTHER = "5YFB4MDE0VP545235"
DETAIL = f"""<main><h1>New 2026 Volvo XC90</h1>
VIN: {VIN} Stock # V26324 Exterior Color: Blue Transmission: Automatic</main>"""


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        instance = pw.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def page(browser):
    tab = browser.new_page()
    tab.route("**/*", lambda route: route.fulfill(
        content_type="text/html", body=DETAIL if route.request.url == ROOT + PATH else "<main></main>"
    ))
    tab.goto(INVENTORY)
    yield tab
    tab.close()


def test_resolve_detail(page, monkeypatch):
    monkeypatch.setattr(discovery, "save_vehicle_screenshot", lambda *args: None)
    page.set_content(f'<article>Stock # V26324 <a href="{PATH}">2026 Volvo XC90</a></article>')
    tab, vehicle = discovery.discover_from_detail_links(page)
    assert tab.url == ROOT + PATH
    assert vehicle["vin"] == VIN
    assert vehicle["stock_number"] == "V26324"


def test_filter_inventory(page):
    page.set_content(f"""
        <a href="{PATH}">2026 Volvo XC90</a><a href="{PATH}#photos">Photos</a>
        <a href="https://outside.test{PATH}">Other site</a>
        <a href="/used/Subaru/2026-Subaru-Outback-abc.htm">Used car</a>
        <a href="/new/Subaru/2026-Subaru-Outback-s.htm">Sale pending</a>
        <a href="/new/Subaru/2026-Subaru-Outback-a.htm">Compare</a>
        <a href="/new/Subaru/2026-Subaru-Outback-b.htm">2026 Subaru Outback</a>
        <a href="/new/Subaru/index.htm">Search inventory</a>
    """)
    assert [item["url"] for item in discovery.detail_candidates(page)] == [
        ROOT + PATH, ROOT + "/new/Subaru/2026-Subaru-Outback-b.htm"
    ]


@pytest.mark.parametrize("old,new", [
    ("VIN:", "Reference:"), ("XC90", "XC900"),
    (VIN, ""), (VIN, VIN + " " + OTHER), ("V26324", "V99999"),
    ("New", "Used"), ("XC90", "XC60"), ("2026", "2025"),
    ("Exterior Color", "Paint"), ("New", "3 vehicles found"),
])
def test_invalid_detail(page, old, new):
    page.set_content(DETAIL.replace(old, new))
    evidence = inspect_vehicle_details(page, "__NO_CARD_VIN__")
    candidate = dict(url=ROOT + PATH, year="2026", stock_number="V26324")
    assert discovery.verified_identity(candidate, evidence, INVENTORY, ROOT + PATH) is None


@pytest.mark.parametrize("url", [ROOT + PATH + "?vin=" + OTHER, ROOT + PATH + "2", "https://other.test" + PATH])
def test_changed_destination(page, url):
    page.set_content(DETAIL)
    evidence = inspect_vehicle_details(page, "__NO_CARD_VIN__")
    candidate = dict(url=ROOT + PATH, year="2026", stock_number="")
    assert discovery.verified_identity(candidate, evidence, INVENTORY, url) is None
