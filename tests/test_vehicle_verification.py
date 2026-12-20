from src.vehicle_verification import (
    extract_vins,
    url_contains_vin,
    verify_vehicle_details,
)


VIN = "1FMCU9GN1SUA69956"

OTHER_VIN = "3FMCR9BN5TRE78334"

INVENTORY_URL = "https://dealer.example/new-vehicles/"

DETAIL_URL = (
    "https://dealer.example/new-vehicles/"
    "2025-example-suv/"
)


def make_evidence(**overrides):

    evidence = {
        "visible_vins": [VIN],
        "primary_vins": [VIN],
        "distinct_vins": 1,
        "detail_signals": 3,
        "vehicle_heading": True,
        "vehicle_dialog": False,
        "listing_page": False,
        "used_vehicle": False,
        "inquiry_controls": ["Check Availability"],
    }

    evidence.update(overrides)

    return evidence


def test_extract_vin_from_url():

    url = (
        "https://dealer.example/inventory/"
        f"new-2025-example-{VIN.lower()}/"
    )

    assert VIN in extract_vins(url)


def test_case_insensitive_vin_matching():

    url = (
        "https://dealer.example/inventory/"
        f"new-example-{VIN.lower()}/"
    )

    assert url_contains_vin(url, VIN)


def test_toyota_style_details():

    evidence = make_evidence(
        detail_signals=1,
        inquiry_controls=["Confirm Availability"],
    )

    valid, score, reasons = verify_vehicle_details(
        evidence,
        VIN,
        INVENTORY_URL,
        f"https://dealer.example/details?vin={VIN}",
    )

    assert valid is True
    assert score >= 70


def test_ford_recommended_vehicles():

    evidence = make_evidence(
        visible_vins=[
            VIN,
            OTHER_VIN,
            "3FMCR9BN4TRE52176",
            "5YFP4MCE3VP303143",
        ],
        distinct_vins=4,
        detail_signals=5,
        inquiry_controls=["Get ePrice"],
    )

    valid, score, reasons = verify_vehicle_details(
        evidence,
        VIN,
        INVENTORY_URL,
        DETAIL_URL,
    )

    assert valid is True
    assert score >= 70


def test_chevrolet_style_url():

    evidence = make_evidence(
        visible_vins=[VIN, OTHER_VIN],
        distinct_vins=2,
        detail_signals=3,
    )

    valid, score, reasons = verify_vehicle_details(
        evidence,
        VIN,
        INVENTORY_URL,
        f"https://dealer.example/new-example-{VIN}",
    )

    assert valid is True


def test_reject_inventory_listing_page():

    evidence = make_evidence(
        listing_page=True,
        visible_vins=[VIN, OTHER_VIN],
        distinct_vins=2,
    )

    valid, score, reasons = verify_vehicle_details(
        evidence,
        VIN,
        INVENTORY_URL,
        INVENTORY_URL,
    )

    assert valid is False


def test_reject_wrong_vehicle_url():

    evidence = make_evidence()

    valid, score, reasons = verify_vehicle_details(
        evidence,
        VIN,
        INVENTORY_URL,
        f"https://dealer.example/details?vin={OTHER_VIN}",
    )

    assert valid is False


def test_reject_wrong_primary_vehicle():

    evidence = make_evidence(
        visible_vins=[VIN, OTHER_VIN],
        primary_vins=[OTHER_VIN],
    )

    valid, score, reasons = verify_vehicle_details(
        evidence,
        VIN,
        INVENTORY_URL,
        DETAIL_URL,
    )

    assert valid is False


def test_reject_used_vehicle():

    evidence = make_evidence(
        used_vehicle=True,
    )

    valid, score, reasons = verify_vehicle_details(
        evidence,
        VIN,
        INVENTORY_URL,
        DETAIL_URL,
    )

    assert valid is False


def test_reject_loading_page():

    evidence = make_evidence(
        visible_vins=[],
        primary_vins=[],
        vehicle_heading=False,
        detail_signals=0,
        inquiry_controls=[],
    )

    valid, score, reasons = verify_vehicle_details(
        evidence,
        VIN,
        INVENTORY_URL,
        f"https://dealer.example/details?vin={VIN}",
    )

    assert valid is False


def test_reject_expanded_listing_card():

    evidence = make_evidence(
        visible_vins=[VIN, OTHER_VIN],
        distinct_vins=2,
        vehicle_heading=False,
        detail_signals=2,
    )

    valid, score, reasons = verify_vehicle_details(
        evidence,
        VIN,
        INVENTORY_URL,
        INVENTORY_URL,
    )

    assert valid is False


def test_accept_vehicle_dialog():

    evidence = make_evidence(
        vehicle_dialog=True,
    )

    valid, score, reasons = verify_vehicle_details(
        evidence,
        VIN,
        INVENTORY_URL,
        INVENTORY_URL,
    )

    assert valid is True


def test_reject_missing_vehicle_identity():

    evidence = make_evidence(
        visible_vins=[],
        primary_vins=[],
    )

    valid, score, reasons = verify_vehicle_details(
        evidence,
        VIN,
        INVENTORY_URL,
        DETAIL_URL,
    )

    assert valid is False


def test_reject_recommended_vehicle_only():

    evidence = make_evidence(
        visible_vins=[VIN, OTHER_VIN],
        primary_vins=[],
        distinct_vins=2,
    )

    valid, score, reasons = verify_vehicle_details(
        evidence,
        VIN,
        INVENTORY_URL,
        DETAIL_URL,
    )

    assert valid is False