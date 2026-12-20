import pytest
from playwright.sync_api import sync_playwright
from src import forms

ID = "ab12" * 8
DETAIL = f"https://dealer.test/new/Make/2026-Car-{ID}.htm"
LINK = f"/check-availability.htm?itemId={ID}&vehicleId={ID}"


@pytest.mark.parametrize("href", [
    "https://other.test" + LINK, "//dealer.test" + LINK,
    LINK.replace(ID, "b" * 32, 1), LINK.replace("vehicleId", "other"),
    LINK + "&submit=true", LINK + "&vehicleId=" + ID,
    LINK.replace("check-availability", "submit"), LINK + "#send",
])
def test_reject_unrelated_dialog(href):
    assert forms._availability_url(DETAIL, href) is None


@pytest.mark.parametrize("reward", [True, False])
def test_dialog_only_for_blocking_reward_frame(monkeypatch, reward):
    monkeypatch.setattr(forms, "FORM_CLICK_TIMEOUT", 400)
    monkeypatch.setattr(forms, "dismiss_cookie_notice", lambda page: None)
    monkeypatch.setattr(forms, "save_form_screenshot", lambda *args: None)
    requests = []
    html = f"""<button type="button" target="dialog" href="{LINK}"
         onclick="window.clicked=true">Check Availability</button>
         <iframe src="https://offers.test/promo" style="position:fixed;inset:0;width:100%;height:100%"></iframe>"""
    dialog = '<form><input name="firstName"><input type="email"></form>'

    def route_local(route):
        url = route.request.url
        requests.append((route.request.method, url))
        pages = {DETAIL: html, "https://dealer.test" + LINK: dialog,
                 "https://offers.test/promo": dialog.replace("</form>", "<button>Get Your Reward</button></form>") if reward else "Other overlay"}
        route.fulfill(content_type="text/html", body=pages.get(url, ""))

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        context = browser.new_context()
        context.route("**/*", route_local)
        page = context.new_page()
        page.goto(DETAIL)
        result = forms.discover_inquiry_form(page)
        assert not page.evaluate("window.clicked")
        assert all(method == "GET" for method, _ in requests)
        assert requests.count(("GET", "https://dealer.test" + LINK)) == int(reward)
        if reward:
            assert result[0].url == "https://dealer.test" + LINK
            assert result[1]["score"] == 55
        else:
            assert result is None
        browser.close()
