"""Phase 7.3 regression cases. All browser requests are local fixtures."""
from unittest.mock import MagicMock

import pytest
from playwright.sync_api import TimeoutError as BrowserTimeout, sync_playwright

import main
from src import forms, inventory
from src.browser import open_document
from src.vehicle import discover_vehicle_cards


HOME = "https://cars.example/"
FORM = '<form><label>Full Name<input name="name"></label><input type="email"><textarea></textarea></form>'
VINS = ["WMW43GD00V2Z11675", "WMW43GD03V2Z15686", "WMW43GD03V2Z15687", "WMW43GD03V2Z15688"]


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        instance = pw.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def page(browser):
    tab = browser.new_page()
    tab.route("**/*", lambda route: route.fulfill(content_type="text/html", body="<main>Test</main>"))
    tab.goto(HOME)
    yield tab
    tab.close()


def test_inventory_prefers_unfiltered_and_keeps_different_routes():
    base = HOME + "inventory/new-vehicles/"
    hrefs = [base + "models-Car", base + "vehicle-type-Truck",
             base + "#top", base, base + "#!/sedan", HOME + "searchnew.aspx"]
    ranked = inventory.rank_inventory_links([dict(href=href, text="New") for href in hrefs])
    assert ranked[0]["href"].split("#")[0] == base
    assert len(ranked) == 5
    assert any(x["href"].endswith("searchnew.aspx") for x in ranked)
    assert sum(x["href"] in (base, base + "#top") for x in ranked) == 1


def test_shadow_listings(page):
    page.evaluate("""vins => {
        const outer = document.querySelector('main').attachShadow({mode:'open'});
        outer.innerHTML = '<section></section>';
        const root = outer.querySelector('section').attachShadow({mode:'open'});
        for (const vin of vins)
            root.innerHTML += '<article data-vin="' + vin + '"><a href="/inventory/new-' +
                vin + '">New 2027 Hatchback $31,500</a></article>';
    }""", VINS[:2])
    evidence = inventory.inspect_inventory(page)
    assert evidence["vins"] == 2 and inventory.is_valid_inventory(evidence)
    assert {v["vin"] for v in discover_vehicle_cards(page)} == set(VINS[:2])


def test_event_wait(page, monkeypatch):
    monkeypatch.setattr(inventory, "INVENTORY_LOAD_TIMEOUT", 3000)
    page.evaluate("""vins => { setTimeout(() => {
        document.querySelector('main').innerText = vins.join(' ');
    }, 100); }""", VINS[:2])
    assert inventory.wait_for_inventory(page)["vins"] == 2


@pytest.mark.parametrize("url,style,count", [
    (HOME + "dialog", "", 1),
    (HOME + "dialog", "display:none", 0),
    ("https://unrelated.example/banner", "", 0),
])
def test_frame_controls(page, url, style, count):
    page.route(url, lambda route: route.fulfill(content_type="text/html",
        body="<button type='button'>Request a Quote</button>"))
    page.set_content(f'<iframe style="{style}" src="{url}"></iframe>')
    assert len(forms.discover_inquiry_controls(page)) == count


def test_hidden_frame_form(page):
    page.route(HOME + "hidden", lambda route: route.fulfill(content_type="text/html", body=FORM))
    page.set_content('<iframe hidden src="/hidden"></iframe>')
    assert forms.inspect_form_fields(page) == []


def test_delayed_direct_form(page, monkeypatch):
    monkeypatch.setattr(forms, "dismiss_cookie_notice", lambda p: None)
    monkeypatch.setattr(forms, "save_form_screenshot", lambda *a: None)
    page.evaluate("markup => {setTimeout(()=>document.body.innerHTML=markup, 350)}", FORM)
    tab, form = forms.discover_inquiry_form(page)
    assert tab == page and len(form["fields"]) == 3


def test_slow_script_recovery():
    page = MagicMock()
    page.wait_for_load_state.side_effect = BrowserTimeout("late script")
    assert open_document(page, HOME) == page.goto.return_value
    page.goto.assert_called_once()
    page.locator.assert_called_with("body")
    page.locator.return_value.wait_for.side_effect = BrowserTimeout("no document")
    with pytest.raises(BrowserTimeout):
        open_document(page, HOME)


@pytest.mark.parametrize("status", [403, 429, 503])
def test_no_recovery_for_error_response(status):
    page = MagicMock()
    response = page.goto.return_value
    response.status, response.ok = status, False
    assert open_document(page, HOME) is response
    page.wait_for_load_state.assert_not_called()


@pytest.mark.parametrize("found", [True, False])
def test_distinct_vehicle_limit(page, monkeypatch, found):
    cards = [{"vin": vin} for vin in VINS]
    attempts = []
    def discover(tab):
        attempts.append(1)
        return (tab, {}) if found and len(attempts) == 3 else None
    monkeypatch.setattr(main, "discover_inquiry_form", discover)
    monkeypatch.setattr(main, "restore_inventory", lambda *args: True)
    monkeypatch.setattr(main, "navigate_to_vehicle", lambda tab, available: (tab, available[0]))
    record = {}
    result = main.find_vehicle_inquiry(page, HOME, cards, (page, cards[0]), record)
    assert len(attempts) == 3 and record["vin"] == VINS[2]
    assert bool(result) == found


@pytest.mark.parametrize("suffix,title", [
    ("details/town/2027-brand-model-12345678", "New 2027 Brand Model"),
    ("vehicles-brand-model-2027-town-12345678-1234-1234-1234-123456789abc", "2027 Brand Model\nNew Vehicles"),
])
def test_duplicate_card_detail_links(suffix, title):
    from src.vehicle_navigation import card_detail_link
    link = dict(tag="a", text=title, href=HOME + suffix)
    vehicle = dict(vin=VINS[0], interactive_elements=[link, dict(link, text="")])
    assert card_detail_link(HOME, vehicle) == link["href"]
    assert card_detail_link(HOME, dict(vehicle, vin="")) is None
    for bad in [suffix.replace("2027", "2026"), suffix + "?submit=true", "used-" + suffix]:
        assert card_detail_link(HOME, dict(vehicle, interactive_elements=[dict(link, href=HOME + bad)]*2)) is None
    assert card_detail_link(HOME, dict(vehicle, interactive_elements=[link])) is None
    vehicle["interactive_elements"].append(dict(link, href=link["href"][:-1] + "9"))
    assert card_detail_link(HOME, vehicle) is None


def test_vin_inline_stock_boundary(page):
    from src.vehicle_navigation import inspect_vehicle_details
    for separator, expected in [("Stock#", [VINS[0]]), ("XStock#", [])]:
        page.set_content(f"<main>VIN# {VINS[0]}{separator} 123</main>")
        assert inspect_vehicle_details(page, VINS[0])["primary_vins"] == expected


def test_transfer_disclaimer():
    from src.vehicle_availability import classify_vehicle_availability
    note = "Vehicles at other locations are not currently in our inventory (not in stock) but can be made available."
    assert classify_vehicle_availability(note) == "UNKNOWN"
    assert classify_vehicle_availability("In stock\n" + note) == "AVAILABLE"
    assert classify_vehicle_availability("Vehicle not in stock\n" + note) == "UNAVAILABLE"


def test_tracking_link_requires_vehicle_and_dialog(page):
    page.goto(HOME + "new-model-" + VINS[0])
    for vin, handler, allowed in [(VINS[0], "TrackGeneralCTA(this);", True),
                                  (VINS[1], "TrackGeneralCTA(this);", False),
                                  (VINS[0], "TrackGeneralCTA(this);submit()", False)]:
        page.set_content(f'''<a role="button" href="javascript:void(0);" data-vin="{vin}"
            data-elementtype="FormButton" data-do-slideout="lead-form"
            onclick="{handler}">Confirm Availability</a>''')
        assert (not forms._blocked_reason(page.locator("a"))) == allowed


@pytest.mark.parametrize("path,expected", [
    ("new-inventory/index.htm", True), ("used-inventory", False),
    ("new-inventory/?condition=used", False), ("search", False),
])
def test_shared_navigation_label(path, expected):
    link = dict(href=HOME + path, text="New Inventory", aria_label="Shop New and Pre-Owned")
    assert bool(inventory.rank_inventory_links([link])) == expected


def test_image_button_revalidation(page):
    page.set_content('<button type="button"><img alt="Get More Information"></button>')
    (label, control), = forms.discover_inquiry_controls(page)
    assert forms._control_label(control) == label == "Get More Information"
    page.locator("img").evaluate("img => img.alt = 'Apply for credit'")
    assert not forms.discover_inquiry_controls(page)


@pytest.mark.parametrize("host,url_vin,dialog_vin,price,expected", [
    ("shop.cars.example",0,0,"Total SRP* $25,472",True),
    ("shop.cars.example.invalid",0,0,"Total SRP* $25,472",False),
    ("shop.cars.example",1,0,"Total SRP* $25,472",False),
    ("shop.cars.example",0,1,"Total SRP* $25,472",False),
    ("shop.cars.example",0,0,"",False),
])
def test_dealer_handoff(page,host,url_vin,dialog_vin,price,expected):
    page.goto(f"https://{host}/details?vin={VINS[url_vin]}")
    page.set_content(f"""<main>VIN {VINS[0]} 2027 Brand Car {price}</main>
        <div role="dialog">VIN {VINS[dialog_vin]} {FORM}</div>""")
    assert main.verified_inquiry_redirect(page, HOME + "car", HOME + "new", VINS[0]) == expected


@pytest.mark.parametrize("category,expected", [
    ("Functional", True), ("Marketing", True), ("Opt out of advertising", False),
    ("Unknown", False), ("Essential", False),
])
@pytest.mark.parametrize("save_label", ["Save", "Save Settings"])
def test_minimal_cookie_preferences(page, category, expected, save_label):
    from src.vehicle_navigation import dismiss_cookie_notice
    page.set_content(f"""
        <button onclick="document.querySelector('section').hidden=false">Manage Cookie Settings</button>
        <section hidden>Cookie preferences
          <input type="checkbox" disabled checked aria-label="Essential">
          <label><input type="checkbox" checked>{category}</label>
          <button onclick="document.body.dataset.saved='yes';this.parentElement.hidden=true">{save_label}</button>
        </section>""")
    assert dismiss_cookie_notice(page) == expected
    assert (page.locator("body").get_attribute("data-saved") == "yes") == expected
    if expected:
        assert not page.locator("input:enabled").is_checked()
        assert page.locator("input:disabled").is_checked()


@pytest.mark.parametrize("header,required,search,keep", [
    ("header", "", "search", False),
    ("header", "aria-required=true", "search", True),
    ("main", "", "search", True),
    ("header", "", "group", True),
])
def test_header_search_wrapper(page, header, required, search, keep):
    page.set_content("<form id=page></form>")
    page.evaluate("""([tag, attrs, role]) => {
        const shell = document.createElement(tag);
        shell.innerHTML = '<div role="combobox" aria-label="Inventory Search" ' + attrs +
            '><form role="' + role + '"><input type="search"></form></div>';
        document.querySelector('form').append(shell);
        document.querySelector('form').insertAdjacentHTML('beforeend', '<input type="email">');
    }""", [header, required, search])
    container = next(item for item in forms.inspect_form_fields(page) if item["container_id"] == "page")
    assert any(f["aria_label"] == "Inventory Search" for f in container["fields"]) == keep
    assert any(f["type"] == "email" for f in container["fields"])


@pytest.mark.parametrize("label", ["Unlock Additional Savings", "Get Your Stress Free Price"])
def test_vehicle_bound_price_button(page, label):
    key = "a" * 32
    page.goto(HOME + "new/2027-make-model-" + key + ".htm")
    url = f"/eprice-form.htm?itemId={key}&vehicleId={key}"
    for target, allowed in [(url, True), (url.replace(key, "b"*32), False),
                            ("https://other.example" + url, False), (url + "&redirect=1", False),
                            (url.replace("eprice", "trade"), False)]:
        page.set_content(f'<button type="button" href="{target}" target="dialog">{label}</button>')
        assert bool(forms.discover_inquiry_controls(page)) == allowed


def test_general_contact_is_not_vehicle_inquiry(page):
    page.set_content('<a href="/en/contact-us/">Contact dealer</a><button>Get Today’s Price</button>')
    assert [name for name, _ in forms.discover_inquiry_controls(page)] == ["Get Today’s Price"]


def test_model_grid_positive_count_and_matching_model(page):
    from src.inventory_routes import grouped_links
    page.goto(HOME + "inventory/new")
    page.set_content("""
        <a href="/inventory/new/brand/model-a?instock=true">12 Brand Model A Starting at$28,820</a>
        <a href="/inventory/new/brand/model-b">0 Brand Model B Starting at$28,820</a>
        <a href="/inventory/new/brand/model-c">2 Brand Model D Starting at$29,820</a>
    """)
    assert [item["href"] for item in grouped_links(page)] == [HOME + "inventory/new/brand/model-a?instock=true"]


def test_unfiltered_inventory_before_model_family():
    url = HOME + "en/inventory/new/"
    ranked = inventory.rank_inventory_links([
        dict(href=url + "?type=new&modelFamily=abc", text="View ABC Inventory"),
        dict(href=url, text="Explore Inventory"),
    ])
    assert ranked[0]["href"] == url


def test_slow_document_uses_remaining_budget(monkeypatch):
    times = iter([10, 11, 19])
    monkeypatch.setattr("src.browser.monotonic", lambda: next(times))
    page = MagicMock()
    page.wait_for_load_state.side_effect = BrowserTimeout("late script")
    open_document(page, HOME, timeout=20_000)
    page.wait_for_load_state.assert_called_once_with("domcontentloaded", timeout=8000)
    page.locator.return_value.wait_for.assert_called_once_with(state="visible", timeout=11_000)
