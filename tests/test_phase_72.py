"""Regression examples use synthetic markup, with no requests to dealer sites."""
import pytest
from playwright.sync_api import sync_playwright

from run_all_sites import parse_log
from src.forms import _blocked_reason
from src.homepage import access_denied
from src.inventory_routes import grouped_links, queue_grouped_links
from src.vehicle_navigation import card_detail_link

BASE = "https://inventory.example/new-cars/"
KEY = "a1" * 16


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        instance = pw.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def page(browser):
    tab = browser.new_page()
    tab.route("**/*", lambda r: r.fulfill(content_type="text/html", body="<main></main>"))
    tab.goto(BASE)
    yield tab
    tab.close()


def test_counted_links_retain_filters_and_bound_queue(page):
    page.set_content("""
    <a href="brand/roadster?inStock=true&amp;paymenttype=lease">12 <b>Available</b> Brand Roadster</a>
    <a href="brand/roadster?inStock=true&amp;paymenttype=lease">12 Available Brand Roadster</a>
    <a href="brand/sedan">4 Available Brand Sedan</a>""")
    links = grouped_links(page)
    assert len(links) == 2
    attempts = [{"href": BASE, "score": 60}]
    queue_grouped_links(page, attempts[0], attempts, 2)
    assert len(attempts) == 2
    assert attempts[1]["href"] == BASE + "brand/roadster?inStock=true&paymenttype=lease"
    queue_grouped_links(page, attempts[1], attempts, 4)
    assert len(attempts) == 2


@pytest.mark.parametrize("href", [
    "https://unrelated.example/new-cars/car", "used/car", "car?condition=used",
    "car?redirect=foo", "../service", "brand/credit", "car#top",
])
def test_reject_model_destinations(page, href):
    page.set_content(f'<a href="{href}">2 Available Cars</a><a href="model">0 Available Cars</a>')
    assert not grouped_links(page)


@pytest.mark.parametrize("attrs,allowed", [
    ('class="modal-btn" href="javascript: void(0);"', True),
    ('role="button" href="javascript:void(0)"', True),
    ('class="btn" href="javascript:submit()"', False),
    ('class="btn" onclick="submit()" href="javascript:void(0)"', False),
    ('href="javascript:void(0)"', False),
    ('role="button" href="tel:123"', False),
])
def test_only_inert_modal_anchors(page, attrs, allowed):
    page.set_content(f'<a {attrs}>Ask A Question</a>')
    assert (not _blocked_reason(page.locator("a"))) == allowed


def test_card_identifier():
    url = f"https://inventory.example/hybrid-new/Brand/2027-Brand-Car-{KEY}.htm?sort=top"
    link = dict(tag="a", text="New 2027 Brand Car", href=url)
    vehicle = dict(card_uuid=KEY, interactive_elements=[link])
    assert card_detail_link(BASE, vehicle) == url
    assert card_detail_link(BASE, dict(vehicle, card_uuid="a"*32)) is None
    for bad in [url.replace("inventory.", "other."), url.replace("2027", "2025"),
                url.replace("hybrid-new", "used"), url + "&print=true"]:
        assert card_detail_link(BASE, dict(vehicle, interactive_elements=[dict(link, href=bad)])) is None
    link["text"] = "Schedule Service"
    assert card_detail_link(BASE, vehicle) is None


def test_soft_access_denial(page):
    page.set_content("<h1>Access Denied</h1><p>You lack permission.</p>")
    assert access_denied(page)
    page.set_content("<nav><a href='/'>Home</a></nav>Access denied for accounts without permission")
    assert not access_denied(page)
    result = parse_log("2026-12-20 12:00:00 | INFO | HTTP status: 200\n"
                       "2026-12-20 12:00:01 | ERROR | Homepage displayed an access denial", 1)
    assert (result["stage"], result["homepage_http"], result["outcome"]) == ("homepage", "200", "FAILED")


def test_preview_list_from_file(monkeypatch, tmp_path, capsys):
    import run_all_sites
    source = tmp_path / "urls.txt"
    source.write_text("store.example\n\nhttps://other.example/dealer/\n")
    monkeypatch.setattr("sys.argv", ["run_all_sites.py", "--file", str(source), "--list"])
    assert run_all_sites.main() == 0
    output = capsys.readouterr().out
    assert "https://store.example" in output
    assert "https://other.example/dealer/" in output
    assert "2 sites" in output
    source.write_text("https://example.com\nfile:///bad")
    with pytest.raises(SystemExit, match="2"):
        run_all_sites.main()
