from contextlib import contextmanager
import json

import pytest
from playwright.sync_api import sync_playwright

import main
from src import submission
from src.forms import inspect_form_fields
from src.field_mapping import map_form_fields

VIN = "WMW43GD00V2Z11675"
HOME = "https://unknown-store.test/"
FORM = """<form id="vehicle" action="/receive" method="post">
<h2>Check Availability</h2>
<label>First Name<input required name="first_name"></label>
<label>Last Name<input required name="last_name"></label>
<label>Email<input type="email" required name="email"></label>
<label>Phone<input type="tel" name="phone"></label>
<label>Comments<textarea name="comments"></textarea></label>
<button>Submit</button></form>"""
DETAIL = f"""<main><h1>New 2027 MINI Cooper</h1> VIN: {VIN}
Stock #: 12345 Exterior Color: Red Transmission: Automatic Engine: Gas MSRP: $32,000
{FORM}</main>"""
LISTINGS = "<h1>New Vehicle Inventory</h1>" + "".join(
    f'<article class="vehicle-card" data-vin="{vin}"><a href="/inventory/new-2027-mini-cooper-{vin}/">'
    f'New 2027 MINI Cooper</a> VIN: {vin} In Stock MSRP: $32,000</article>'
    for vin in (VIN, "WMW43GD03V2Z15686")
)


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        instance = pw.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def store(browser, monkeypatch, tmp_path):
    ctx = browser.new_context(service_workers="block")
    posts = []
    routes = {
        HOME: '<h1>Dealership</h1><nav><a href="/new-inventory/">New Inventory</a></nav>',
        HOME + "new-inventory/": LISTINGS,
        HOME + "receive": "<h1>Thank you for your inquiry!</h1>",
    }

    def respond(route):
        request = route.request
        if request.method == "POST":
            posts.append((request.url, request.post_data))
        body = routes.get(request.url)
        if body is None and request.url.startswith(HOME + "inventory/new-"):
            body = DETAIL
        route.fulfill(status=200 if body else 404, content_type="text/html", body=body or "")

    ctx.route("**/*", respond)
    page = ctx.new_page()
    page.set_default_timeout(3000)
    monkeypatch.setattr(submission, "ATTEMPTS", tmp_path / "attempts")
    monkeypatch.setattr(main, "SCREENSHOTS_DIR", tmp_path)
    yield page, routes, posts
    ctx.close()


def test_unseen_homepage_to_receipt(store, monkeypatch, capsys):
    page, routes, posts = store

    @contextmanager
    def launch(**kwargs):
        yield page

    monkeypatch.setattr(main, "create_browser", launch)
    code = main.run(HOME, headless=True, submit=True)
    result = json.loads(capsys.readouterr().out.split("RESULT ")[-1])
    assert code == 0, result
    assert result["status"] == "CONFIRMED"
    assert result["vin"] == VIN
    assert len(posts) == 1 and posts[0][0] == HOME + "receive"
    assert "first_name=Test&last_name=Lead" in posts[0][1]


def exercise(store, html=FORM):
    page, routes, posts = store
    routes[HOME] = html
    page.goto(HOME)
    form = inspect_form_fields(page)[0]
    result = dict(homepage=HOME, vin=VIN)
    submission.submit_inquiry(page, form, map_form_fields(form), result, seconds=0.65)
    return result["status"]


@pytest.mark.parametrize("receipt,expected", [
    ("We've received your message.", "CONFIRMED"),
    ("Your request has been submitted successfully.", "CONFIRMED"),
    ("Thanks! We will be in touch.", "CONFIRMED"),
    ("Thank you", "UNCONFIRMED"),
    ("Your inquiry was not submitted", "UNCONFIRMED"),
    ("Something went wrong. Thank you for your inquiry", "UNCONFIRMED"),
    ("Home", "UNCONFIRMED"),
])
def test_receipts(store, receipt, expected):
    _, routes, posts = store
    routes[HOME + "receive"] = receipt
    assert exercise(store) == expected
    assert len(posts) == 1
    assert exercise(store) == "BLOCKED"
    assert len(posts) == 1


@pytest.mark.parametrize("extra", [
    '<input type="checkbox" aria-required="true">',
    '<input type="checkbox" checked>',
    '<div class="g-recaptcha"></div>',
    '<input name="vin" type="hidden" value="WMW43GD03V2Z15686">',
    '<button>Send</button>',
    '<input name="other" required>',
    '<input type="password">',
])
def test_guard(store, extra):
    assert exercise(store, FORM.replace("</form>", extra + "</form>")) == "BLOCKED"
    assert not store[2]


def test_stale_receipt(store):
    assert exercise(store, "Thank you for your inquiry!" + FORM) == "UNCONFIRMED"


@pytest.mark.parametrize("html", [
    FORM.replace('id="vehicle"', ''),
    FORM.replace("<button>Submit</button>", '<input type="submit" value="Send Message">'),
    FORM.replace("</form>", '<input type="checkbox" name="consent"></form>'),
    FORM.replace("<button>", '<label>ZIP Code<input name="zip_code"></label><button>'),
    FORM.replace("<button>", '<label>Preferred Method of Contact<select name="contact_method"><option>Phone</option><option>Email</option></select></label><button>'),
    FORM.replace('<form', '''<form onsubmit="event.preventDefault();setTimeout(()=>this.innerHTML='Your message was sent',80)"'''),
    '<iframe src="/widget"></iframe>',
])
def test_form_variants(store, html):
    _, routes, posts = store
    routes[HOME + "widget"] = FORM
    assert exercise(store, html) == "CONFIRMED"
    if "onsubmit" not in html:
        assert len(posts) == 1
        assert "consent" not in posts[0][1]


def test_ten_homepages(monkeypatch, tmp_path):
    import evaluate_sites as batch
    urls = [f"https://shop{i}.test/" for i in range(10)]
    monkeypatch.setattr(batch, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(batch.sys, "argv", ["evaluate_sites.py", "--submit", *urls])
    def simulate(url, timeout, log, *, headless):
        assert not headless
        status = "CONFIRMED" if url in urls[:7] else "UNCONFIRMED"
        return dict(homepage=url, status=status, reason="fixture")
    monkeypatch.setattr(batch, "evaluate", simulate)
    assert batch.main() == 0
    report = json.loads(next(tmp_path.glob("*/results.json")).read_text())
    assert report["confirmed"] == 7 and report["total"] == 10
    assert [r["homepage"] for r in report["results"]] == urls


def test_showroom_shopping_intent():
    from src.inventory import rank_inventory_links
    link = dict(text="Shop New Vehicles", href=HOME + "showroom/", in_navigation=True)
    assert rank_inventory_links([link])
    assert not rank_inventory_links([dict(link, text="New Model Showroom")])
    assert not rank_inventory_links([dict(link, text="Shop New Vehicles Research")])


@pytest.mark.parametrize("html", [
    "<footer>" + FORM + "</footer>",
    FORM.replace("Check Availability", "Schedule a Test Drive"),
    FORM.replace("Submit", "Reserve Now"),
    FORM.replace("<button>", '<button onfocus="this.form.email.value=\'\'">').replace(
        'name="comments"', 'name="comments" oninput="this.form.email.value=\'\'"'),
    FORM.replace('name="comments"', """name="comments" oninput="this.form.querySelector('input[type=checkbox]').required=true" """).replace(
        "<button>", '<input type="checkbox"><button>'),
])
def test_live_form_must_remain_eligible(store, html):
    assert exercise(store, html) == "BLOCKED"
    assert not store[2]


def test_price_request_receipt(store):
    assert exercise(store, FORM.replace(">Submit<", ">Reveal Price<")) == "CONFIRMED"
    assert len(store[2]) == 1


PREFERENCE = """
<fieldset><legend>Preferred Method of Contact*</legend>
<input type="radio" required id="em" name="channel" value="Email"><label for="em">Email</label>
<input type="radio" required id="ph" name="channel" value="Phone"><label for="ph">Phone</label>
</fieldset>"""


@pytest.mark.parametrize("markup", [
    PREFERENCE.replace("Contact*", "Contact for marketing*"),
    PREFERENCE.replace("</fieldset>", "I agree to receive promotional messages</fieldset>"),
    PREFERENCE.replace('value="Email"', 'value="yes"'),
    PREFERENCE.replace('value="Phone"', 'value="Phone" checked'),
    PREFERENCE.replace('value="Email"', 'value="Email" disabled'),
    PREFERENCE.replace("Preferred Method of Contact", "Consent"),
])
def test_ambiguous_radio_group_blocks_submission(store, markup):
    assert exercise(store, FORM.replace("<button>", markup + "<button>")) == "BLOCKED"
    assert not store[2]


@pytest.mark.parametrize("hint", ["", "One of these radio inputs are required, not both."])
def test_contact_preference_radio_receipt(store, hint):
    group = PREFERENCE.replace("</legend>", hint + "</legend>")
    assert exercise(store, FORM.replace("<button>", group + "<button>")) == "CONFIRMED"
    assert "channel=Email" in store[2][0][1]


WIDGET = """<div><h2>Contact dealer</h2><section>
<label>First name<input id="firstName" required></label>
<label>Last name<input id="lastName" required></label>
<label>Email<input id="email" type="email" required></label>
<button type="button" onclick="this.parentElement.innerHTML='Your inquiry was received'">Submit</button>
</section></div>"""


def test_bounded_widget_receipt(store):
    assert exercise(store, WIDGET) == "CONFIRMED"


@pytest.mark.parametrize("html", [
    WIDGET.replace("Contact dealer", "Credit application"),
    WIDGET.replace("<section>", "<div>").replace("</section>", "</div>"),
    WIDGET.replace("<button", '<input type="checkbox" required><button'),
    WIDGET.replace("<button", '<button type="button">Submit</button><button'),
    WIDGET.replace('id="email"', 'id="email" pattern="invalid"'),
])
def test_widget_guards(store, html):
    assert exercise(store, html) == "BLOCKED"


@pytest.mark.parametrize("html", [FORM, WIDGET])
def test_precheck_read_only(store, html):
    page, routes, posts = store
    routes[HOME] = html
    page.goto(HOME)
    form = inspect_form_fields(page)[0]
    result = dict(homepage=HOME, vin=VIN)
    assert submission.submission_precheck(page, form, map_form_fields(form), result) == "PASSED"
    assert page.locator("input").evaluate_all("els => els.every(el => !el.value)")
    assert not posts and not submission.ATTEMPTS.exists()
    assert result == dict(homepage=HOME, vin=VIN)


MODAL = ('<div id="modal__vehicle">' + FORM.replace('<button>Submit</button>',
         '<input hidden type="submit" value="Confirm Availability">') +
         '''<div class="modal-footer"><button type="button"
         onclick="document.querySelector('form').requestSubmit()">Confirm Availability</button></div></div>''')


@pytest.mark.parametrize("label", ["Confirm Availability", "Request More Info"])
def test_external_dialog_button(store, label):
    assert exercise(store, MODAL.replace("Confirm Availability", label)) == "CONFIRMED"
    assert len(store[2]) == 1


@pytest.mark.parametrize("markup", [
    MODAL.replace("modal__vehicle", "modal__other"),
    MODAL.replace(">Confirm Availability<", ">Reserve Now<"),
    MODAL.replace('type="button"', 'type="button" form="other"'),
    MODAL.replace("</form>", "</form><form></form>"),
    MODAL.replace("modal-footer", "page-footer"),
])
def test_dialog_requires_unique_match(store, markup):
    assert exercise(store, markup) == "BLOCKED"
    assert not store[2]
