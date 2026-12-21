import pytest
from playwright.sync_api import sync_playwright
from src import forms


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        instance = pw.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def page(browser, monkeypatch):
    tab = browser.new_page()
    monkeypatch.setattr(forms, "save_form_screenshot", lambda *args: None)
    monkeypatch.setattr(forms, "dismiss_cookie_notice", lambda *args: False)
    monkeypatch.setattr(forms, "FORM_CLICK_TIMEOUT", 600)
    yield tab
    tab.close()


CONTACT = '<form><input name="firstName"><input type="email"></form>'
REWARD = '<form><input name="firstName"><input type="email"><select id="trim"></select><button>Get Your Reward</button></form>'


def test_ignore_reward_and_open_availability(page):
    page.set_content(f"""
        <button onclick="document.querySelector('div').hidden=false">Check Availability</button>
        <div hidden>{CONTACT}</div>
        <iframe style="position:fixed;inset:0;width:100%;height:100%"></iframe>
    """)
    page.frames[1].set_content('<button aria-label="Close" onclick="parent.document.querySelector(\'iframe\').remove()">×</button>' + REWARD)
    _, result = forms.discover_inquiry_form(page)
    assert result["frame_index"] == 0
    assert len(result["fields"]) == 2
    assert len(page.frames) == 1


def test_reward_does_not_qualify_after_click(page, monkeypatch):
    monkeypatch.setattr(forms, "FORM_LOAD_TIMEOUT", 100)
    page.set_content(REWARD)
    assert forms.wait_for_inquiry_form(page) is None


def test_never_submit_to_dismiss(page):
    page.set_content('<iframe></iframe>')
    frame = page.frames[1]
    frame.set_content(REWARD.replace('<form>', '<form onsubmit="window.sent=true;return false"><button>Close</button>'))
    forms._dismiss_reward(page, forms.inspect_form_fields(page))
    assert not frame.evaluate("window.sent")


def test_partial_chat_overlay(page):
    page.route("**/*", lambda route: route.fulfill(content_type="text/html", body="<main></main>"))
    page.goto("https://dealer.test/new/car.htm")
    page.set_content(f"""
        <a href="#" style="display:block;width:300px;height:50px"
           onclick="document.querySelector('div').hidden=false;return false">Get Best Price</a>
        <iframe style="position:fixed;top:0;left:110px;width:400px;height:70px"></iframe>
        <div hidden>{CONTACT}</div>
    """)
    _, result = forms.discover_inquiry_form(page)
    assert result["score"] >= 55


def test_fully_blocked_control_is_not_forced(page):
    page.set_content("""
        <button onclick="window.clicked=true">Check Availability</button>
        <iframe style="position:fixed;inset:0;width:100%;height:100%"></iframe>
    """)
    assert forms.discover_inquiry_form(page) is None
    assert not page.evaluate("window.clicked")


def test_keyboard_reward_close(page):
    page.set_content('<iframe></iframe>')
    frame = page.frames[1]
    frame.set_content("""
        <div tabindex="0" role="button" aria-label="Close" style="pointer-events:none"
             onkeydown="if(event.key==='Enter') this.hidden=true">Dismiss</div>
    """ + REWARD)
    forms._dismiss_reward(page, forms.inspect_form_fields(page))
    assert frame.get_by_role("button", name="Close").count() == 0
