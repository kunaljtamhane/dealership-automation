import json
import sys

import pytest
from playwright.sync_api import sync_playwright
from review_batch import issues, local_link, main, render


def row(**changes):
    return dict({"dealer": "Test Dealer", "vin": "WMW43GD00V2Z11675",
                 "mapped": "5", "verified": "5", "outcome": "READY",
                 "availability": "AVAILABLE"}, **changes)


@pytest.mark.parametrize("changes,groups", [
    ({}, set()),
    ({"availability": "IN_TRANSIT"}, set()),
    ({"availability": "UNKNOWN"}, {"Availability"}),
    ({"availability_confidence": "CONFLICT"}, {"Availability"}),
    ({"captcha_detected": "True"}, {"Form"}),
    ({"verified": "3"}, {"Form"}),
    ({"outcome": "HTTP_403", "vin": ""}, {"Access"}),
    ({"outcome": "TIMEOUT", "vin": ""}, {"Run"}),
    ({"outcome": "REVIEW_REQUIRED", "availability": "UNKNOWN"}, {"Form", "Availability"}),
    ({"outcome": "NOT_READY"}, {"Form"}),
])
def test_groups(changes, groups):
    assert set(issues(row(**changes))) == groups


def test_untrusted_text(tmp_path):
    text = render([row(dealer="<script>attack()</script>")], tmp_path)
    assert "<script>attack()" not in text
    assert "&lt;script&gt;" in text


def test_no_outside_link(tmp_path):
    (tmp_path / "file.log").touch()
    folder = tmp_path / "batch"
    folder.mkdir()
    assert not local_link(folder, "../file.log", r".*", "log")


def test_cli_keeps_source(tmp_path, monkeypatch):
    original = json.dumps([row()])
    path = tmp_path / "results.json"
    path.write_text(original)
    monkeypatch.setattr(sys, "argv", ["review_batch.py", str(tmp_path)])
    main()
    assert path.read_text() == original
    assert (tmp_path / "review_queue.html").is_file()


def test_filters(tmp_path):
    path = tmp_path / "queue.html"
    path.write_text(render([row(), row(outcome="REVIEW_REQUIRED", availability="UNKNOWN"),
                            row(outcome="HTTP_403", vin="")], tmp_path))
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.goto(path.as_uri())
        assert page.locator("article:visible").count() == 2
        for group, count in [("Form", 1), ("Availability", 1), ("Access", 1), ("Run", 0), ("All", 3), ("Queue", 2)]:
            page.locator(f'[data-filter="{group}"]').click()
            assert page.locator("article:visible").count() == count
            assert page.locator("#empty").is_visible() == (count == 0)
        browser.close()


def test_static_precheck_reporting():
    assert not issues(row(submission_precheck="PASSED"))
    assert "Form" in issues(row(submission_precheck="No unique inquiry submit button"))
    assert "Access" in issues(row(outcome="FAILED", reason="Homepage displayed an access denial"))
