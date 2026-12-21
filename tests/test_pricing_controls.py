import re
import pytest

from src.inquiry_patterns import INQUIRY_SOURCE, matches_dealer_price


@pytest.mark.parametrize("label, host, expected", [
    ("Get Out-the-Door Price", "volvocarslisle.com", True),
    ("GET OUT THE DOOR PRICE!", "dealer.example", True),
    ("Get Patrick Price", "www.patrickbmw.com", True),
    ("Get Your Bill Jacobs Price", "www.billjacobsvw.com", True),
    ("Get The Patrick Price", "www.patrickhyundai.com", True),
    ("Get Example Price", "www.exampleauto.com", True),
    ("Request Lower Price!", "brandonhonda.com", True),
    ("Get Patrick Price", "unrelated.example", False),
    ("Reserve Now", "dealer.example", False),
    ("Schedule Test Drive", "dealer.example", False),
    ("Value Your Trade", "dealer.example", False),
    ("Get Trade-In Price", "dealer.example", False),
    ("Get Out-the-Door Price and Reserve", "dealer.example", False),
])
def test_price_label(label, host, expected):
    accepted = bool(re.fullmatch(INQUIRY_SOURCE, label, re.I)) or matches_dealer_price(
        label, "https://" + host + "/inventory/"
    )
    assert accepted == expected
