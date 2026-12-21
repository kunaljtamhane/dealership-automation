import pytest
from src.inventory import rank_inventory_links, score_inventory_link

ROOT = "https://dealer.test"
SEARCH = ROOT + "/search/new-nissan/?"


def test_prefer_new_inventory_menu():
    menu = SEARCH + "s:df=1&tp=new"
    links = [
        dict(text="BOOK A TEST DRIVE", href=ROOT + "/schedule-new-vehicle-test-drive/", in_navigation=True),
        dict(text="New Inventory", href=SEARCH + "tp=new/"),
        dict(text="Search EV Inventory", href=SEARCH + "s:df=1&ev=1053&ev=26414&tp=new", in_navigation=True),
        dict(text="NEW▼", href=menu, in_navigation=True),
    ]
    ranked = rank_inventory_links(links)
    assert ranked[0]["href"] == menu
    assert all("test-drive" not in item["href"] for item in ranked)


@pytest.mark.parametrize("condition", ["used", "certified", "pre-owned", "cpo", "used/", "new&tp=used"])
def test_exclude_other_conditions(condition):
    assert score_inventory_link(dict(text="New Inventory", href=SEARCH + "tp=" + condition))[0] == 0


def test_unrelated_tp_not_inventory():
    assert score_inventory_link(dict(text="Home", href=ROOT + "/service/?tp=new"))[0] == 0


@pytest.mark.parametrize("href", [
    ROOT + "/new-honda-vehicles/",
    ROOT + "/new-honda-vehicles/civic-sedan/",
])
def test_dealer_specific_new_inventory_route(href):
    score, reasons = score_inventory_link(
        dict(text="New", href=href, in_navigation=True)
    )
    assert score >= 40
    assert "New dealer inventory endpoint +40" in reasons
