import json
import logging

import pytest
from playwright.sync_api import sync_playwright

from run_all_sites import parse_log
from src.structured_availability import read_signals, summarize
from src.vehicle_navigation import accept_vehicle_availability

VIN = "WMW43GD00V2Z11675"
OTHER = "WMW43GD03V2Z15686"


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as pw:
        instance = pw.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture
def page(browser):
    tab = browser.new_page()
    yield tab
    tab.close()


def script(node):
    return '<script type="application/ld+json">' + json.dumps(node) + '</script>'


def car(status, vin=VIN):
    return {"@type": ["Product", "Car"], "vehicleIdentificationNumber": vin,
            "offers": [{"@type": "Offer", "availability": status}]}


@pytest.mark.parametrize("status,expected", [
    ("https://schema.org/InStock", "AVAILABLE"),
    ({"@id": "http://schema.org/OutOfStock"}, "UNAVAILABLE"),
    ("SoldOut", "UNAVAILABLE"), ("Discontinued", "UNAVAILABLE"),
    ("In Transit", "IN_TRANSIT"),
])
def test_graph(page, status, expected):
    page.set_content(script({"@graph": [car("SoldOut", OTHER), car(status, VIN.lower())]}))
    assert read_signals(page, VIN) == {"JSON_LD": {expected}}


@pytest.mark.parametrize("node", [
    car("InStock", OTHER), car("InStock", None), car("PreOrder"),
    car("LimitedAvailability"), car("https://invalid.test/InStock"),
    dict(car("InStock"), vin=OTHER),
    dict(car("InStock"), offers={"availability": "InStock", "itemOffered": {"vin": OTHER}}),
    dict(car("InStock"), offers={"availability": "InStock", "vin": OTHER}),
    {"@type": "Offer", "availability": "InStock", "vin": VIN},
    {"@type": "Product", "sku": VIN, "availability": "InStock"},
])
def test_weak_or_unrelated_evidence(page, node):
    page.set_content(script(node))
    assert read_signals(page, VIN) == {}


def test_malformed_script_and_recommendation(page):
    page.set_content(f'<script type="application/ld+json">{VIN} broken</script>' +
                     script([car("InStock"), car("SoldOut", OTHER)]))
    assert read_signals(page, VIN) == {"JSON_LD": {"AVAILABLE"}}


@pytest.mark.parametrize("markup", [
    f'<div data-vin="{VIN}" data-stock-status="In Stock"></div>',
    f'<div data-vin="{VIN}"><span class="availability-badge">On Lot</span></div>',
    f'<div itemscope itemtype="https://schema.org/Car"><meta itemprop="vehicleIdentificationNumber" content="{VIN}"><link itemprop="availability" href="https://schema.org/InStock"></div>',
])
def test_html(page, markup):
    page.set_content(markup)
    assert read_signals(page, VIN) == {"HTML": {"AVAILABLE"}}


def test_ignore_nested_other_and_hidden_badge(page):
    page.set_content(f"""<div data-vin="{VIN}">
        <div data-vin="{OTHER}" data-availability="Sold"></div>
        <span class="vehicle-status" hidden>In Stock</span></div>
        <div data-stock-status="Available"></div>""")
    assert read_signals(page, VIN) == {}


@pytest.mark.parametrize("card,detail,signals,expected", [
    ("UNKNOWN", "UNKNOWN", {}, ("UNKNOWN", "NONE", "NONE")),
    ("AVAILABLE", "UNKNOWN", {}, ("AVAILABLE", "CARD", "SINGLE")),
    ("AVAILABLE", "AVAILABLE", {}, ("AVAILABLE", "BOTH", "CORROBORATED")),
    ("AVAILABLE", "IN_TRANSIT", {}, ("UNKNOWN", "CONFLICT", "CONFLICT")),
    ("UNKNOWN", "UNKNOWN", {"JSON_LD": {"IN_TRANSIT", "AVAILABLE"}}, ("UNKNOWN", "CONFLICT", "CONFLICT")),
    ("UNKNOWN", "AVAILABLE", {"HTML": {"UNAVAILABLE"}}, ("UNAVAILABLE", "CONFLICT", "CONFLICT")),
])
def test_resolution(card, detail, signals, expected):
    assert summarize(card, detail, signals) == expected


def test_unavailable_is_skipped(page):
    page.set_content(script(car("SoldOut")))
    assert not accept_vehicle_availability({"vin": VIN}, {"availability_text": "In stock"}, page)


def test_report_matches_selected_vin(page, caplog):
    page.set_content(script(car("InStock")) + f'<div data-vin="{VIN}" data-availability="In Stock"></div>')
    with caplog.at_level(logging.INFO, logger="dealership_automation"):
        assert accept_vehicle_availability({"vin": VIN}, {}, page)
        assert accept_vehicle_availability({"vin": OTHER}, {}, page)
    lines = [r.message for r in caplog.records] + ["Selected vehicle VIN: " + VIN]
    result = parse_log("\n".join("2026-12-20 00:00:00 | INFO | " + msg for msg in lines), 1)
    assert result["availability"] == "AVAILABLE"
    assert result["availability_confidence"] == "CORROBORATED"
    assert result["json_ld_status"] == result["html_status"] == "AVAILABLE"
    assert result["outcome"] == "FAILED"
