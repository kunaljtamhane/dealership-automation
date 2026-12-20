import pytest

from src.conditions import classify_inventory_condition


@pytest.mark.parametrize(
    "url, expected",
    [
        (
            "https://dealer.example/inventory?type=new",
            "new",
        ),
        (
            "https://dealer.example/new-vehicles/",
            "new",
        ),
        (
            "https://dealer.example/new-inventory/",
            "new",
        ),
        (
            "https://dealer.example/searchnew.aspx",
            "new",
        ),
        (
            "https://dealer.example/searchnew.aspx?Make=Example",
            "new",
        ),
        (
            "https://dealer.example/newinventory/",
            "new",
        ),
        (
            "https://dealer.example/newvehicles/",
            "new",
        ),
        (
            "https://dealer.example/inventory?condition=used",
            "used",
        ),
        (
            "https://dealer.example/searchused.aspx",
            "used",
        ),
        (
            "https://dealer.example/pre-owned/",
            "used",
        ),
        (
            "https://dealer.example/certified/",
            "used",
        ),
        (
            "https://dealer.example/inventory/",
            "unknown",
        ),
        (
            "https://dealer.example/news/",
            "unknown",
        ),
        (
            "https://dealer.example/new-vehicles/?type=used",
            "mixed",
        ),
    ],
)
def test_inventory_condition(url, expected):

    condition, reasons = classify_inventory_condition(
        url
    )

    assert condition == expected


def test_navigation_and_content_evidence():

    condition, reasons = classify_inventory_condition(
        url="https://dealer.example/inventory/",
        link_text="Shop New Vehicles",
        new_vehicle_signal=True,
    )

    assert condition == "new"


def test_new_matching_vehicle_heading():

    condition, reasons = classify_inventory_condition(
        url="https://dealer.example/inventory/",
        headings="387 New Matching Vehicles for Sale",
    )

    assert condition == "new"


def test_insufficient_navigation_evidence():

    condition, reasons = classify_inventory_condition(
        url="https://dealer.example/inventory/",
        link_text="New",
    )

    assert condition == "unknown"