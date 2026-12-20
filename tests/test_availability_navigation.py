from unittest import TestCase
from unittest.mock import MagicMock, patch

from src import vehicle_navigation as nav
from src.vehicle_availability import rank_available_vehicles


class TestAvailabilityNavigation(TestCase):
    def test_status_after_card_excerpt(self):
        card = {"vin": "A", "text": "In Stock",
                "availability_text": "In Stock\n" + "x" * 620 + "\nSale Pending"}
        self.assertEqual(rank_available_vehicles([card]), [])

    def test_negative_stock_status(self):
        for text in ["Not in stock", "Not currently in stock", "Status: Reserved"]:
            self.assertEqual(rank_available_vehicles([{"text": text}]), [])

    def test_no_detail_status_preserves_fallback(self):
        vehicle = {"vin": "A", "availability": "IN_TRANSIT"}
        self.assertTrue(nav.accept_vehicle_availability(vehicle, {}))
        self.assertEqual(vehicle["availability"], "IN_TRANSIT")
        self.assertEqual(vehicle["detail_availability"], "UNKNOWN")

    def test_direct_navigation_skips_pending_and_tries_next(self):
        page = MagicMock()
        page.url = "https://dealer.example/new/"
        page.goto.return_value.ok = True
        cards = [{"vin": vin, "text": text} for vin, text in [
            ("A", "Sale Pending"), ("B", "New sedan"), ("C", "In Stock")
        ]]
        check = MagicMock(side_effect=[
            (True, {"availability_text": "Sale Pending"}),
            (True, {"availability_text": "Available Today"}),
        ])
        with patch.multiple(
            nav, MAX_VEHICLE_ATTEMPTS=2, dismiss_cookie_notice=MagicMock(),
            save_vehicle_screenshot=MagicMock(), restore_inventory=MagicMock(return_value=True),
            log_vehicle_verification=MagicMock(), wait_for_vehicle_details=check,
            find_direct_vehicle_urls=lambda page, car: [car["vin"]],
        ):
            _, selected = nav.navigate_to_vehicle(page, cards)
        self.assertEqual([c.args[0] for c in page.goto.call_args_list], ["C", "B"])
        self.assertEqual(selected["vin"], "B")
        self.assertEqual(selected["availability"], "AVAILABLE")

    def test_card_popup_rejected_and_closed(self):
        page, popup, matches = MagicMock(), MagicMock(), MagicMock()
        page.url = "https://dealer.example/new/"
        page.context.pages = [page]
        control = MagicMock()
        control.click.side_effect = lambda **kw: page.context.pages.append(popup)
        matches.all.return_value = [control]
        with patch.multiple(
            nav, dismiss_cookie_notice=MagicMock(), save_vehicle_screenshot=MagicMock(),
            log_vehicle_verification=MagicMock(), find_direct_vehicle_urls=lambda *args: [],
            locate_vehicle_card=MagicMock(), find_vehicle_controls=lambda card: [("link", matches)],
            wait_for_vehicle_details=MagicMock(return_value=(True, {"availability_text": "Sold"})),
        ):
            self.assertIsNone(nav.navigate_to_vehicle(page, [{"vin": "A", "text": "In Stock"}]))
        popup.close.assert_called_once()
