import pytest
from playwright.sync_api import sync_playwright
from src.inventory import inspect_inventory, is_valid_inventory, rank_inventory_links
from src.inventory_routes import expand_models, extra_details
from src.detail_discovery import detail_candidates, verified_identity
from src.vehicle_navigation import inspect_vehicle_details

ROOT = 'https://dealer.test'
BASE = ROOT + '/inventory/new'
PATH = '/new/Mercedes-Benz/2026-Mercedes-Benz-GLA-250-' + 'a'*32 + '.htm'


def test_models_queued_only_with_matching_heading():
    links = [dict(href=url, text='New Inventory', is_navigation=True) for url in
             [BASE, BASE+'/acura/mdx', BASE+'/acura/rdx', 'https://other.test/inventory/new/acura/adx']]
    item = next(x for x in rank_inventory_links(links) if x['href'] == BASE)
    attempts = [item]
    evidence = dict(vins=0, stock_numbers=0, detail_links=0, headings='Available 2027 Acura RDX Available 2026 Acura ADX')
    expand_models(item, evidence, attempts, 3)
    assert [x['href'] for x in attempts] == [BASE, BASE+'/acura/rdx']


@pytest.fixture(scope='module')
def browser():
    with sync_playwright() as pw:
        instance = pw.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def page(browser):
    tab = browser.new_page()
    tab.route("**/*", lambda route: route.fulfill(content_type="text/html", body="<main></main>"))
    tab.goto(BASE)
    yield tab
    tab.close()


def test_multiple_cards(page):
    page.set_content(f'<main><div data-href="{PATH}">2026 Mercedes-Benz GLA $45,000</div>'
                     f'<div data-url="{PATH.replace("a"*32,"b"*32)}">2026 Mercedes-Benz GLA $46,000</div></main>')
    assert is_valid_inventory(inspect_inventory(page))
    assert len(detail_candidates(page)) == 2


@pytest.mark.parametrize("url", ['https://other.test'+PATH, PATH.replace('/new/', '/used/'), '/inventory/new/acura/mdx', PATH+'?condition=used'])
def test_reject_invalid_links(page, url):
    page.set_content(f'<div data-href="{url}">2026 Mercedes-Benz GLA</div>')
    assert not extra_details(page)


@pytest.mark.parametrize("make", ["honda", "example"])
def test_listings_detail_link_with_embedded_vin(page, make):
    vin = "2HGFE2F22VH500519"
    href = f"/listings/new-2027-{make}-civic-sedan-lx-{vin}-h500519/"
    page.set_content(
        f'<main><a class="ghost-link" href="{href}">'
        f'Go to 2027 {make} Civic Sedan FWD LX page</a></main>'
    )
    from src.detail_discovery import detail_candidates
    candidates = detail_candidates(page)
    assert len(candidates) == 1
    assert candidates[0]["year"] == "2027"
    assert candidates[0]["url"].endswith(href)


@pytest.mark.parametrize("model", ['GLA', 'GLC'])
def test_hyphenated_make_requires_model(page, model):
    page.set_content(f'<h1>2026 Mercedes-Benz {model}</h1> VIN: W1N4N4HB7TJ900207 Exterior Color Blue Transmission Automatic')
    evidence = inspect_vehicle_details(page, '__NO_CARD_VIN__')
    item = dict(url=ROOT+PATH, year='2026', stock_number='')
    assert bool(verified_identity(item, evidence, BASE, ROOT+PATH)) == (model == 'GLA')


def test_grouped_inventory_navigation(browser, monkeypatch, tmp_path):
    from src import inventory
    model = BASE + '/acura/rdx'
    pages = {
        BASE: '<h1>New Vehicles</h1><h2>Available 2026 Acura RDX</h2>$45,000',
        model: '<h1>New Vehicles</h1>VIN: W1N4N4HB7TJ900207 VIN: JF2BUPBD6TY605508',
    }
    monkeypatch.setattr(inventory, 'SCREENSHOTS_DIR', tmp_path)
    monkeypatch.setattr(inventory, 'INVENTORY_LOAD_TIMEOUT', 0)
    monkeypatch.setattr(inventory, 'dismiss_popups', lambda page: None)
    tab = browser.new_page()
    tab.route("**/*", lambda route: route.fulfill(content_type="text/html", body=pages[route.request.url]))
    items = rank_inventory_links([dict(href=BASE, text='New Inventory'), dict(href=model, text='RDX')])
    assert inventory.navigate_to_inventory(tab, [next(x for x in items if x['href'] == BASE)])
    assert tab.url == model
    tab.close()


WHOLESALE = '/wholesale-new/Mercedes-Benz/2026-Mercedes-Benz-GLA-250-049866d3ac18361d01ce19082933e992.htm'


def test_wholesale_inventory_to_verified_detail(page, monkeypatch):
    from src import detail_discovery
    monkeypatch.setattr(detail_discovery, 'save_vehicle_screenshot', lambda *args: None)
    second = WHOLESALE.replace('049866d3', '70bd5e35')
    page.set_content(f"""<main>
        <article><h2><a href="{WHOLESALE}">2026 Mercedes-Benz GLA 250 $49,538</a></h2>
        <a href="{WHOLESALE}">Photos</a> Stock # M01234</article>
        <article><h2><a href="{second}">2026 Mercedes-Benz GLA 250 $49,803</a></h2></article>
    </main>""")
    evidence = inspect_inventory(page)
    assert evidence['detail_links'] == 2
    assert is_valid_inventory(evidence)
    candidates = detail_candidates(page)
    assert len(candidates) == 2
    assert candidates[0]['stock_number'] == 'M01234'
    page.route(ROOT + WHOLESALE, lambda route: route.fulfill(
        content_type='text/html',
        body='<main><h1>New 2026 Mercedes-Benz GLA 250</h1>VIN: W1N4N4HB7TJ900207 Stock # M01234 Exterior Color Blue Transmission Automatic</main>'
    ))
    tab, vehicle = detail_discovery.discover_from_detail_links(page)
    assert tab.url == ROOT + WHOLESALE
    assert vehicle['vin'] == 'W1N4N4HB7TJ900207'


@pytest.mark.parametrize('href', [
    WHOLESALE.replace('wholesale-new', 'wholesale-used'),
    WHOLESALE.replace('049866d3', ''),
    WHOLESALE + '?condition=used',
    'https://outside.test' + WHOLESALE,
])
def test_wholesale_reject_invalid_routes(page, href):
    page.set_content(f'<a href="{href}">2026 Mercedes-Benz GLA 250 $49,538</a>')
    assert not extra_details(page)
    assert not detail_candidates(page)


def test_wholesale_model_mismatch(page):
    page.set_content('<h1>New 2026 Mercedes-Benz GLC 250</h1>VIN: W1N4N4HB7TJ900207 Exterior Color Blue Transmission Automatic')
    item = dict(url=ROOT+WHOLESALE, year='2026', stock_number='')
    assert verified_identity(item, inspect_vehicle_details(page, '__NO_CARD_VIN__'), BASE, ROOT+WHOLESALE) is None


@pytest.mark.parametrize("count,model,path,accepted", [
    ("23", "Brand Model X", "brand/model-x", True),
    ("0", "Brand Model X", "brand/model-x", False),
    ("12", "Brand Model X", "brand/model-y", False),
    ("12", "Brand Model X", "brand/model-x?condition=used", False),
])
def test_priced_model_with_availability_badge(page, count, model, path, accepted):
    from src.inventory_routes import grouped_links
    page.set_content(f"""<a href="{BASE}/{path}">
        <div>{count}</div><h2>Available</h2><div>{model}</div>
        <div>Starting at$32,260</div>Disclosure</a>""")
    assert [link["href"] for link in grouped_links(page)] == ([BASE + "/" + path] if accepted else [])
