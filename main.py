import argparse
from datetime import datetime
from urllib.parse import urlparse

from playwright.sync_api import (
    Error as PlaywrightError,
    TimeoutError as PlaywrightTimeoutError,
)

from src.browser import create_browser
from src.config import SCREENSHOTS_DIR
from src.homepage import analyze_homepage
from utils.logger import setup_logger

from src.inventory import (
    rank_inventory_links,
    display_inventory_candidates,
    navigate_to_inventory,
)

from src.vehicle import (
    discover_vehicle_cards,
    display_vehicle_diagnostics,
    inspect_cookie_controls,
)

from src.vehicle_navigation import navigate_to_vehicle
from src.detail_discovery import discover_from_detail_links

from src.forms import discover_inquiry_form

from src.field_mapping import (
    map_form_fields,
    display_mapping_diagnostics,
)
from src.form_preview import preview_form_filling
from src.form_validation import (
    READY,
    REVIEW_REQUIRED,
    NOT_READY,
)


logger = setup_logger()


def validate_url(url: str) -> str:
    """Validate and normalize a homepage URL."""

    url = url.strip()

    if not url:
        raise argparse.ArgumentTypeError(
            "Please provide a homepage URL."
        )

    if "://" not in url:
        url = f"https://{url}"

    try:
        parsed_url = urlparse(url)

        if (
            parsed_url.scheme not in ("http", "https")
            or not parsed_url.hostname
            or any(char.isspace() for char in url)
            or parsed_url.username is not None
            or parsed_url.password is not None
        ):
            raise ValueError

        # Validate the port if one was provided.
        _ = parsed_url.port

    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "Please provide a valid HTTP or HTTPS URL."
        ) from exc

    return url


def parse_arguments() -> argparse.Namespace:
    """Read command-line arguments."""

    parser = argparse.ArgumentParser(
        description="Automated dealership inquiry tool"
    )

    parser.add_argument(
        "url",
        type=validate_url,
        help="Dealership homepage URL",
    )

    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run without displaying the browser",
    )
    parser.add_argument(
        "--preview-fill",
        action="store_true",
        help="Populate and validate an offline copy of the inquiry form",
    )

    return parser.parse_args()


def report_preview(mapping: dict, result: dict) -> int:
    """Report offline readiness. Exit 2 when manual review is needed."""

    validation = result.get("validation")
    if not validation:
        logger.error("Validation results unavailable")
        return 1

    expected = set(mapping["mapped"])
    actual = set(result["filled"])
    skipped = set(result["skipped"])
    statuses = {
        validation["status"],
        validation["field_status"],
        validation["browser_status"],
    }

    status = validation["status"]
    if (
        not statuses <= {READY, REVIEW_REQUIRED, NOT_READY}
        or NOT_READY in statuses
        or validation["errors"]
        or validation.get("submission_enabled") is not False
        or result["failed"]
        or not actual
        or actual - expected
        or skipped - expected
        or actual & skipped
        or expected - actual - skipped
    ):
        status = NOT_READY
    elif (
        REVIEW_REQUIRED in statuses
        or validation["warnings"]
        or skipped
        or result["ambiguous"]
        or mapping["ambiguous"]
        or result["unmapped"]
        or mapping["unmapped"]
    ):
        status = REVIEW_REQUIRED

    logger.info("=" * 65)
    logger.info("FINAL READINESS REPORT")
    logger.info("=" * 65)
    logger.info("Mapped fields: %d", len(expected))
    logger.info("Verified fields: %d", len(actual))
    logger.info("Field validation: %s", validation["field_status"])
    logger.info("Browser validation: %s", validation["browser_status"])
    logger.info("Validation errors: %d", len(validation["errors"]))
    logger.info("Review warnings: %d", len(validation["warnings"]))
    logger.info("Final readiness: %s", status)
    logger.info("No information entered on the dealership website")
    logger.info("Submission disabled")
    logger.info("=" * 65)

    if status == NOT_READY:
        logger.error("Offline form validation or field verification failed")
        return 1

    if status == REVIEW_REQUIRED:
        logger.warning("Manual review required")
        return 2

    logger.info("Offline form validation successful")
    return 0


def run(
    url: str,
    headless: bool = False,
    preview_fill: bool = False,
) -> int:
    """Execute the initial browser navigation workflow."""

    logger.info("Starting dealership automation")
    logger.info("Target URL: %s", url)

    try:
        with create_browser(headless=headless) as page:

            logger.info("Browser launched successfully")

            response = page.goto(
                url,
                wait_until="domcontentloaded",
            )

            if response is None:
                logger.error("No HTTP response received")
                return 1

            logger.info("HTTP status: %s", response.status)

            if not response.ok:
                logger.error(
                    "Homepage returned an unsuccessful HTTP status"
                )
                return 1

            logger.info("Homepage loaded successfully")
            logger.info("Page title: %s", page.title())
            logger.info("Final URL: %s", page.url)

            # Phase 2: Homepage analysis
            links = analyze_homepage(page)

            logger.info(
                "Homepage analysis returned %d unique links",
                len(links),
            )

            # Phase 3: Inventory discovery
            candidates = rank_inventory_links(links)

            display_inventory_candidates(candidates)

            SCREENSHOTS_DIR.mkdir(
                parents=True,
                exist_ok=True,
            )

            timestamp = datetime.now().strftime(
                "%Y%m%d_%H%M%S"
            )

            screenshot_path = (
                SCREENSHOTS_DIR / f"homepage_{timestamp}.png"
            )

            page.screenshot(
                path=str(screenshot_path),
                full_page=True,
            )

            logger.info(
                "Screenshot saved: %s",
                screenshot_path,
            )
            logger.info("Homepage navigation completed")

            # Phase 3.2: Inventory navigation
            inventory_found = navigate_to_inventory(
                page,
                candidates,
            )

            if not inventory_found:
                logger.error(
                    "Unable to locate verified new inventory"
                )
                return 1

            logger.info(
                "Inventory navigation completed successfully"
            )

            # Phase 4.1: Individual vehicle discovery
            inventory_url = page.url
            vehicles = discover_vehicle_cards(page)

            inspect_cookie_controls(page)

            if vehicles:
                display_vehicle_diagnostics(vehicles)
                vehicle_result = navigate_to_vehicle(page, vehicles)
            else:
                # Only after inventory has been verified as new.
                vehicle_result = discover_from_detail_links(page)
                if vehicle_result is None:
                    logger.error("Unable to discover individual vehicles")
                    return 1

            if vehicle_result is None:
                logger.error(
                    "Unable to open a verified vehicle details page"
                )
                return 1

            vehicle_page, selected_vehicle = vehicle_result

            logger.info(
                "Selected vehicle VIN: %s",
                selected_vehicle["vin"],
            )

            logger.info(
                "Vehicle details URL: %s",
                vehicle_page.url,
            )

            logger.info(
                "Vehicle navigation completed successfully"
            )

            # Phase 5: Inquiry form discovery
            inquiry_result = discover_inquiry_form(
                vehicle_page, inventory_url=inventory_url, vehicle=selected_vehicle
            )

            if inquiry_result is None:
                logger.error(
                    "Unable to discover inquiry form"
                )
                return 1

            inquiry_page, inquiry_form = inquiry_result

            logger.info(
                "Inquiry form fields discovered: %d",
                len(inquiry_form["fields"]),
            )

            logger.info(
                "Inquiry form discovery completed successfully"
            )

            # Phase 6.1: Intelligent field mapping
            logger.info(
                "Starting inquiry form field mapping"
            )

            mapping = map_form_fields(inquiry_form)

            display_mapping_diagnostics(mapping)

            if not mapping["mapped"]:
                logger.error(
                    "Unable to map any inquiry form fields"
                )
                return 1

            if mapping["ambiguous"]:
                logger.warning(
                    "Ambiguous field mappings detected"
                )

            logger.info(
                "Field mapping completed successfully"
            )

            # Phase 6.3: Offline filling and validation
            if preview_fill:
                result = preview_form_filling(inquiry_page, inquiry_form)
                return report_preview(mapping, result)

            logger.info(
                "Inspection mode: No customer information "
                "entered or submitted"
            )

            return 0


    except PlaywrightTimeoutError:
        logger.error("Navigation or browser action timed out")
        return 1

    except PlaywrightError as exc:
        logger.error("Browser error: %s", exc)
        return 1

    except Exception:
        logger.exception("Unexpected error occurred")
        return 1

    finally:
        logger.info("Automation finished")


def main() -> int:
    args = parse_arguments()

    return run(
        url=args.url,
        headless=args.headless,
        preview_fill=args.preview_fill,
    )


if __name__ == "__main__":
    raise SystemExit(main())
