"""Distinguish fully clipped fields from visible and scrollable controls."""
import pytest
from playwright.sync_api import sync_playwright

from src.forms import inspect_form_fields
from src.homepage import access_denied


@pytest.fixture(scope="module")
def page():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        yield browser.new_page()
        browser.close()


def fields(page, control, style="overflow:hidden;width:1px;height:1px"):
    page.set_content(f"""
        <form>
          <input type=email required>
          <div style="{style}"><div style="padding-top:20px">{control}</div></div>
        </form>""")
    return inspect_form_fields(page)[0]["fields"]


def test_clipped_unlabeled_text(page):
    assert len(fields(page, '<input name="other">')) == 1


@pytest.mark.parametrize("control", [
    '<input required>',
    '<input aria-required="true">',
    '<input data-required="1">',
    '<input type=checkbox aria-required="true">',
    '<input type=radio>',
    '<input placeholder="Question">',
    '<input autocomplete="email">',
    '<input aria-label="Name">',
    '<label>Extra details<input></label>',
])
def test_keep_semantic_controls(page, control):
    assert len(fields(page, control)) == 2


@pytest.mark.parametrize("style", [
    "height:2px;overflow:auto",
    "height:2px;overflow:scroll",
    "height:2px;overflow:visible",
    "height:30px;overflow:hidden",
    "margin-top:2000px",
])
def test_keep_partial_and_scrollable_inputs(page, style):
    assert len(fields(page, "<input>", style)) == 2


def test_denial_after_initial_load(page):
    page.set_content("<body>Loading…</body>")
    assert not access_denied(page)
    page.evaluate("document.body.innerHTML='<h1>Access Denied</h1>You do not have permission.'")
    assert access_denied(page)
