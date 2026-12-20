import pytest

from run_all_sites import parse_log, resolve_availability
from src.vehicle_availability import classify_vehicle_availability


@pytest.mark.parametrize("text,expected", [
    ("Location:\nAt Dealership\nNEW 2026", "AVAILABLE"),
    ("Location: At the Dealership", "AVAILABLE"),
    ("At Dealership\nIn Transit", "IN_TRANSIT"),
    ("At Dealership\nSale Pending", "UNAVAILABLE"),
    ("Not currently on the lot", "UNAVAILABLE"),
    ("Not on-site", "UNAVAILABLE"),
    ("Not currently available today", "UNAVAILABLE"),
    ("Schedule service at dealership", "UNKNOWN"),
    ("Call to confirm availability", "UNKNOWN"),
    ("Stock # 31245", "UNKNOWN"),
])
def test_badge(text, expected):
    assert classify_vehicle_availability(text) == expected


@pytest.mark.parametrize("card,detail,status,source", [
    ("AVAILABLE", "UNKNOWN", "AVAILABLE", "CARD"),
    ("IN_TRANSIT", "UNKNOWN", "IN_TRANSIT", "CARD"),
    ("UNKNOWN", "AVAILABLE", "AVAILABLE", "DETAIL"),
    ("AVAILABLE", "AVAILABLE", "AVAILABLE", "BOTH"),
    ("IN_TRANSIT", "AVAILABLE", "UNKNOWN", "CONFLICT"),
    ("AVAILABLE", "UNAVAILABLE", "UNAVAILABLE", "CONFLICT"),
    ("UNKNOWN", "UNKNOWN", "UNKNOWN", "NONE"),
    ("", "", "", "NOT_EVALUATED"),
])
def test_sources(card, detail, status, source):
    assert resolve_availability(card, detail) == (status, source)


def test_only_selected_vin_contributes():
    lines = [
        "VIN A | Card: AVAILABLE | Details: UNKNOWN",
        "VIN B | Card: IN_TRANSIT | Details: IN_TRANSIT",
        "Selected vehicle VIN: A",
    ]
    row = parse_log("\n".join("2026-12-20 00:00:00 | INFO | " + x for x in lines), 1)
    assert row["availability"] == row["card_status"] == "AVAILABLE"
    assert row["detail_status"] == "UNKNOWN"
    assert row["availability_source"] == "CARD"
    assert row["outcome"] == "FAILED"
