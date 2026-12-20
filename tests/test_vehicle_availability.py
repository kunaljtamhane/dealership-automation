import pytest

from src.vehicle_availability import (
    AVAILABLE,
    IN_TRANSIT,
    UNKNOWN,
    UNAVAILABLE,
    classify_vehicle_availability,
    get_vehicle_availability,
    rank_available_vehicles,
)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("In Stock", AVAILABLE),
        ("IN STOCK", AVAILABLE),
        ("In-Stock", AVAILABLE),
        ("Available Today", AVAILABLE),
        ("Available Now", AVAILABLE),
        ("On Lot", AVAILABLE),
        ("On the Lot", AVAILABLE),
        ("On Site", AVAILABLE),
        ("Ready for Delivery", AVAILABLE),
        ("Immediate Delivery", AVAILABLE),
        ("Available", AVAILABLE),

        ("In Transit", IN_TRANSIT),
        ("IN-TRANSIT", IN_TRANSIT),
        ("Coming Soon", IN_TRANSIT),
        ("Arriving Soon", IN_TRANSIT),
        ("In Production", IN_TRANSIT),
        ("Being Built", IN_TRANSIT),
        ("On the Way", IN_TRANSIT),
        ("Expected Arrival", IN_TRANSIT),
        ("Factory Ordered", IN_TRANSIT),

        ("Sale Pending", UNAVAILABLE),
        ("SALE PENDING", UNAVAILABLE),
        ("Pending Sale", UNAVAILABLE),
        ("Sold", UNAVAILABLE),
        ("Sold Out", UNAVAILABLE),
        ("Already Sold", UNAVAILABLE),
        ("Vehicle Sold", UNAVAILABLE),
        ("Vehicle has been sold", UNAVAILABLE),
        ("Reserved", UNAVAILABLE),
        ("Unavailable", UNAVAILABLE),
        ("Currently Unavailable", UNAVAILABLE),
        ("No Longer Available", UNAVAILABLE),
        ("Out of Stock", UNAVAILABLE),
        ("Deposit Taken", UNAVAILABLE),
        ("Deposit Received", UNAVAILABLE),

        ("New 2026 Toyota Corolla", UNKNOWN),
        ("Check Availability", UNKNOWN),
        ("Confirm Availability", UNKNOWN),
        ("Contact Dealer", UNKNOWN),
        ("Reserve Now", UNKNOWN),
        ("", UNKNOWN),
        (None, UNKNOWN),
    ],
)
def test_availability_classification(text, expected):

    assert (
        classify_vehicle_availability(text)
        == expected
    )


def test_toyota_sale_pending():

    text = """
    Total SRP $26,645
    2027 Corolla LE
    VIN 5YFB4MDE0VP545235
    Stock Number C39049
    Sale Pending
    Contact Dealer to find similar vehicles
    """

    assert (
        classify_vehicle_availability(text)
        == UNAVAILABLE
    )


def test_toyota_similar_vehicle_message():

    text = """
    This vehicle may already be sold,
    submit your details and we'll help
    you find a similar one.
    """

    assert (
        classify_vehicle_availability(text)
        == UNAVAILABLE
    )


def test_bmw_available_today():

    text = """
    AVAILABLE TODAY
    New 2026 BMW 2 Series
    Stock B49659
    """

    assert (
        classify_vehicle_availability(text)
        == AVAILABLE
    )


def test_bmw_in_transit():

    text = """
    IN TRANSIT
    New 2027 BMW 228 xDrive Gran Coupe
    """

    assert (
        classify_vehicle_availability(text)
        == IN_TRANSIT
    )


def test_honda_in_stock():

    text = """
    IN STOCK
    New 2027 Honda Civic Sedan Sport
    """

    assert (
        classify_vehicle_availability(text)
        == AVAILABLE
    )


def test_ford_in_stock():

    text = """
    New 2025 Ford Escape Active
    In Stock
    Internet Price $28,553
    """

    assert (
        classify_vehicle_availability(text)
        == AVAILABLE
    )


def test_negative_evidence_priority():

    text = """
    In Stock
    Sale Pending
    """

    assert (
        classify_vehicle_availability(text)
        == UNAVAILABLE
    )


def test_transit_evidence_priority():

    text = """
    In Stock
    In Transit
    """

    assert (
        classify_vehicle_availability(text)
        == IN_TRANSIT
    )


def test_reserve_button_is_not_reserved_status():

    text = """
    New 2026 BMW
    Reserve Now
    """

    assert (
        classify_vehicle_availability(text)
        == UNKNOWN
    )


def test_sold_disclaimer_is_not_vehicle_status():

    text = """
    All vehicles are subject to prior sale.
    Vehicles sold separately.
    """

    assert (
        classify_vehicle_availability(text)
        == UNKNOWN
    )


def test_vehicle_dictionary():

    vehicle = {
        "vin": "TESTVIN001",
        "text": "New Honda Civic In Stock",
    }

    assert (
        get_vehicle_availability(vehicle)
        == AVAILABLE
    )


def test_missing_vehicle_text():

    vehicle = {
        "vin": "TESTVIN002",
    }

    assert (
        get_vehicle_availability(vehicle)
        == UNKNOWN
    )


def test_vehicle_ranking():

    vehicles = [
        {
            "vin": "VIN001",
            "text": "Sale Pending",
        },
        {
            "vin": "VIN002",
            "text": "New 2027 Corolla",
        },
        {
            "vin": "VIN003",
            "text": "In Transit",
        },
        {
            "vin": "VIN004",
            "text": "In Stock",
        },
    ]

    ranked = rank_available_vehicles(vehicles)

    assert len(ranked) == 3

    assert ranked[0]["vin"] == "VIN004"
    assert ranked[1]["vin"] == "VIN003"
    assert ranked[2]["vin"] == "VIN002"


def test_all_vehicles_unavailable():

    vehicles = [
        {
            "vin": "VIN001",
            "text": "Sold",
        },
        {
            "vin": "VIN002",
            "text": "Reserved",
        },
        {
            "vin": "VIN003",
            "text": "Sale Pending",
        },
    ]

    assert rank_available_vehicles(vehicles) == []


def test_empty_vehicle_list():

    assert rank_available_vehicles([]) == []


def test_preserve_original_vehicles():

    vehicles = [
        {
            "vin": "VIN001",
            "text": "In Stock",
        }
    ]

    ranked = rank_available_vehicles(vehicles)

    assert "availability" not in vehicles[0]
    assert ranked[0]["availability"] == AVAILABLE


def test_preserve_equal_priority_order():

    vehicles = [
        {
            "vin": "VIN001",
            "text": "In Stock",
        },
        {
            "vin": "VIN002",
            "text": "Available Today",
        },
    ]

    ranked = rank_available_vehicles(vehicles)

    assert ranked[0]["vin"] == "VIN001"
    assert ranked[1]["vin"] == "VIN002"