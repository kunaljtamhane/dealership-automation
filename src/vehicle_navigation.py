import logging
import re

from datetime import datetime
from time import monotonic

from playwright.sync_api import (
    Page,
    Locator,
    Error as PlaywrightError,
    TimeoutError as PlaywrightTimeoutError,
)

from src.config import (
    VEHICLE_LOAD_TIMEOUT,
    VEHICLE_CLICK_TIMEOUT,
    MAX_VEHICLE_ATTEMPTS,
    SCREENSHOTS_DIR,
)


logger = logging.getLogger("dealership_automation")


def dismiss_cookie_notice(page: Page) -> bool:
    """Dismiss visible cookie notices without accepting cookies."""

    logger.info("Checking for cookie notices")

    close_pattern = re.compile(
        r"^(close cookie banner|"
        r"close cookie notice|"
        r"close cookie notification|"
        r"dismiss cookie banner|"
        r"dismiss cookie notice|"
        r"reject all cookies|"
        r"reject all|"
        r"necessary only)$",
        re.IGNORECASE,
    )

    for frame in page.frames:

        try:
            controls = frame.get_by_role(
                "button",
                name=close_pattern,
            )

            for control in controls.all():

                if not control.is_visible():
                    continue

                label = (
                    control.get_attribute("aria-label")
                    or control.inner_text()
                )

                control.click(timeout=2_000)

                logger.info(
                    "Clicked cookie dismissal control: %s",
                    label,
                )

                return True

        except PlaywrightError as exc:
            logger.debug(
                "Cookie dismissal failed: %s",
                exc,
            )

    logger.info("No actionable cookie notice found")

    return False


def locate_vehicle_card(
    page: Page,
    vin: str,
) -> Locator | None:
    """Locate a vehicle container using its discovered VIN."""

    logger.info(
        "Locating vehicle card for VIN: %s",
        vin,
    )

    # Only use valid VIN-shaped values in selectors.
    if not re.fullmatch(
        r"[A-HJ-NPR-Z0-9]{17}",
        vin,
    ):
        return None

    # Strategy 1: VIN stored as an HTML identifier.
    selectors = [
        f'[id="{vin}"]',
        f'[data-vin="{vin}" i]',
    ]

    for selector in selectors:

        matches = page.locator(selector)

        for match in matches.all():

            if match.is_visible():

                logger.info(
                    "Vehicle container located using VIN attribute"
                )

                return match

    # Strategy 2: Common card containers containing VIN text.
    card_selectors = [
        '[class*="vehicle-card" i]',
        '[class*="vehicleCard" i]',
        '[class*="inventory-item" i]',
        '[class*="inventory-card" i]',
        '[class*="vehicle-listing" i]',
        '[class*="vehicle-tile" i]',
        'article',
    ]

    for selector in card_selectors:

        matches = page.locator(selector).filter(
            has_text=vin
        )

        for match in matches.all():

            if not match.is_visible():
                continue

            text = match.inner_text(timeout=2_000)

            vins = set(
                re.findall(
                    r"\b[A-HJ-NPR-Z0-9]{17}\b",
                    text,
                )
            )

            if len(vins) == 1:

                logger.info(
                    "Vehicle card located using VIN text"
                )

                return match

    logger.warning(
        "Unable to locate vehicle container"
    )

    return None


def find_vehicle_controls(
    card: Locator,
) -> list[tuple[str, Locator]]:
    """Identify controls that may open vehicle details."""

    controls = []

    # Strategy 1: Explicit vehicle details links.
    explicit_links = card.locator(
        'a[aria-label*="vehicle details" i], '
        'a[aria-label*="view details" i], '
        'a[title*="vehicle details" i]'
    )

    controls.append(
        ("Explicit vehicle details link", explicit_links)
    )

    # Strategy 2: Conventional details buttons or links.
    details_pattern = re.compile(
        r"^(view details|"
        r"vehicle details|"
        r"view vehicle|"
        r"see details|"
        r"view this vehicle|"
        r"view vehicle details|"
        r"more details)$",
        re.IGNORECASE,
    )

    controls.append(
        (
            "Vehicle details button",
            card.get_by_role(
                "button",
                name=details_pattern,
            ),
        )
    )

    controls.append(
        (
            "Vehicle details text link",
            card.get_by_role(
                "link",
                name=details_pattern,
            ),
        )
    )

    # Strategy 3: Clickable vehicle card.
    clickable_cards = card.locator(
        '[role="link"][class*="vehicle" i], '
        '[role="link"][aria-label*="vehicle" i], '
        '[role="link"][aria-label*="details" i]'
    )

    controls.append(
        ("Clickable vehicle card", clickable_cards)
    )

    # Strategy 4: Conventional vehicle detail URLs.
    conventional_links = card.locator(
        'a[href*="/vehicle-details/" i], '
        'a[href*="/vehicledetails/" i], '
        'a[href*="/vdp/" i], '
        'a[href*="/inventory/new-" i], '
        'a[href*="/new/" i]'
    )

    controls.append(
        ("Conventional vehicle URL", conventional_links)
    )

    # Include the container itself if it is a link.
    if card.evaluate(
        """element =>
            element.matches('a[href], [role="link"]')
        """
    ):
        controls.append(
            ("Vehicle container link", card)
        )

    return controls


def inspect_vehicle_details(
    page: Page,
    vin: str,
) -> dict:
    """Collect evidence that the selected vehicle was opened."""

    return page.evaluate(
        r"""
        selectedVin => {

            const visible = element => {
                const rect = element.getBoundingClientRect();
                const style = window.getComputedStyle(element);

                return (
                    rect.width > 0 &&
                    rect.height > 0 &&
                    style.display !== "none" &&
                    style.visibility !== "hidden"
                );
            };

            const dialogs = Array.from(
                document.querySelectorAll(
                    '[role="dialog"], dialog[open]'
                )
            ).filter(visible);

            const vehicleDialog = dialogs.find(dialog =>
                (dialog.innerText || "")
                    .toUpperCase()
                    .includes(selectedVin)
            );

            const root =
                vehicleDialog ||
                document.querySelector("main") ||
                document.body;

            const text = root.innerText || "";

            const vinMatches = text.match(
                /\b[A-HJ-NPR-Z0-9]{17}\b/g
            ) || [];

            const validVins = vinMatches.filter(
                vin => /[A-Z]/.test(vin) && /\d/.test(vin)
            );

            const uniqueVins = new Set(validVins);

            const selectedVinFound =
                text.toUpperCase().includes(selectedVin) ||
                window.location.href
                    .toUpperCase()
                    .includes(selectedVin) ||
                Array.from(
                    root.querySelectorAll("[data-vin]")
                ).some(element =>
                    visible(element) &&
                    (element.getAttribute("data-vin") || "")
                        .toUpperCase() === selectedVin
                );

            const headings = Array.from(
                root.querySelectorAll(
                    "h1, h2, [role='heading']"
                )
            )
                .filter(visible)
                .map(element => element.innerText.trim())
                .join(" ");

            const detailSignals = [
                /vehicle details/i,
                /vehicle specifications/i,
                /vehicle overview/i,
                /vehicle features/i,
                /standard equipment/i,
                /installed packages/i,
                /engine specifications/i,
                /exterior color/i,
                /interior color/i,
                /drivetrain/i,
                /fuel economy/i,
                /transmission/i
            ];

            const matchedSignals = detailSignals
                .filter(pattern => pattern.test(text))
                .length;

            const inquiryPattern =
                /check availability|request information|contact dealer|get more information|ask a question|request more info|confirm availability|contact us|inquire now/i;

            const inquiryControls = Array.from(
                root.querySelectorAll(
                    'a, button, [role="button"], [role="link"]'
                )
            )
                .filter(visible)
                .filter(element =>
                    inquiryPattern.test(
                        (element.innerText || "") + " " +
                        (element.getAttribute("aria-label") || "")
                    )
                )
                .map(element =>
                    (
                        element.innerText ||
                        element.getAttribute("aria-label") ||
                        ""
                    ).trim()
                );

            return {
                selected_vin_found: selectedVinFound,
                distinct_vins: uniqueVins.size,
                detail_signals: matchedSignals,
                vehicle_dialog: Boolean(vehicleDialog),
                headings: headings.slice(0, 300),
                inquiry_controls: inquiryControls.slice(0, 10),
                form_count: root.querySelectorAll("form").length
            };
        }
        """,
        vin,
    )


def wait_for_vehicle_details(
    page: Page,
    vin: str,
    inventory_url: str,
) -> tuple[bool, dict]:
    """Wait until the selected vehicle details are visible."""

    deadline = monotonic() + (
        VEHICLE_LOAD_TIMEOUT / 1000
    )

    evidence = {}

    while monotonic() < deadline:

        try:
            evidence = inspect_vehicle_details(
                page,
                vin,
            )

            url_changed = page.url != inventory_url

            selected_vin = evidence["selected_vin_found"]

            single_vehicle = (
                evidence["distinct_vins"] <= 1
            )

            detail_content = (
                evidence["detail_signals"] >= 2
                or len(evidence["inquiry_controls"]) >= 1
            )

            detail_destination = (
                url_changed
                or evidence["vehicle_dialog"]
                or evidence["detail_signals"] >= 3
            )

            if (
                selected_vin
                and single_vehicle
                and detail_content
                and detail_destination
            ):
                return True, evidence

        except PlaywrightError:

            if page.is_closed():
                break

        page.wait_for_timeout(500)

    return False, evidence


def save_vehicle_screenshot(
    page: Page,
    prefix: str,
) -> None:
    """Save a vehicle navigation screenshot."""

    SCREENSHOTS_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    timestamp = datetime.now().strftime(
        "%Y%m%d_%H%M%S_%f"
    )

    screenshot_path = (
        SCREENSHOTS_DIR / f"{prefix}_{timestamp}.png"
    )

    try:
        page.screenshot(
            path=str(screenshot_path),
            full_page=False,
            timeout=5_000,
        )

        logger.info(
            "Vehicle screenshot saved: %s",
            screenshot_path,
        )

    except PlaywrightError as exc:
        logger.warning(
            "Vehicle screenshot failed: %s",
            exc,
        )


def navigate_to_vehicle(
    page: Page,
    vehicles: list[dict],
) -> tuple[Page, dict] | None:
    """Select an eligible vehicle and open its details."""

    logger.info("=" * 65)
    logger.info("STARTING VEHICLE NAVIGATION")
    logger.info("=" * 65)

    if not vehicles:
        logger.error("No vehicles available")
        return None

    inventory_url = page.url

    dismiss_cookie_notice(page)

    save_vehicle_screenshot(
        page,
        "inventory_after_cookie_check",
    )

    eligible_vehicles = [
        vehicle
        for vehicle in vehicles
        if not re.search(
            r"\b(used|pre[- ]?owned|certified pre[- ]?owned|cpo)\b",
            vehicle.get("text", ""),
            re.IGNORECASE,
        )
    ]

    if not eligible_vehicles:
        logger.error("No eligible vehicle candidates")
        return None

    for index, vehicle in enumerate(
        eligible_vehicles[:MAX_VEHICLE_ATTEMPTS],
        start=1,
    ):

        vin = vehicle["vin"]

        logger.info("-" * 65)
        logger.info("Vehicle attempt: %d", index)
        logger.info("Selected VIN: %s", vin)
        logger.info(
            "Stock number: %s",
            vehicle.get("stock_number"),
        )
        logger.info(
            "Vehicle price: %s",
            vehicle.get("price"),
        )

        try:
            # Restore inventory after a previous failed attempt.
            if index > 1:

                page.goto(
                    inventory_url,
                    wait_until="domcontentloaded",
                )

                try:
                    page.get_by_text(
                        vin,
                        exact=False,
                    ).first.wait_for(
                        state="visible",
                        timeout=10_000,
                    )

                except PlaywrightTimeoutError:
                    logger.warning(
                        "VIN text did not become visible"
                    )

                dismiss_cookie_notice(page)

            card = locate_vehicle_card(
                page,
                vin,
            )

            if card is None:
                continue

            card.scroll_into_view_if_needed(
                timeout=VEHICLE_CLICK_TIMEOUT
            )

            controls = find_vehicle_controls(card)

            for strategy, matches in controls:

                if matches.count() == 0:
                    continue

                control = matches.first

                if not control.is_visible():
                    continue

                logger.info(
                    "Navigation strategy: %s",
                    strategy,
                )

                existing_pages = set(
                    page.context.pages
                )

                try:
                    control.click(
                        timeout=VEHICLE_CLICK_TIMEOUT
                    )

                except PlaywrightError as exc:
                    logger.warning(
                        "Vehicle click failed: %s",
                        exc,
                    )
                    continue

                logger.info(
                    "Vehicle control clicked"
                )

                # Allow a newly opened browser tab to appear.
                page.wait_for_timeout(750)

                new_pages = [
                    tab
                    for tab in page.context.pages
                    if tab not in existing_pages
                ]

                target_page = (
                    new_pages[-1]
                    if new_pages
                    else page
                )

                logger.info(
                    "New tab detected: %s",
                    bool(new_pages),
                )

                valid, evidence = wait_for_vehicle_details(
                    target_page,
                    vin,
                    inventory_url,
                )

                logger.info("-" * 65)
                logger.info("VEHICLE DETAILS ANALYSIS")
                logger.info("-" * 65)

                logger.info(
                    "Final URL: %s",
                    target_page.url,
                )

                logger.info(
                    "Page title: %s",
                    target_page.title(),
                )

                logger.info(
                    "Selected VIN found: %s",
                    evidence.get("selected_vin_found"),
                )

                logger.info(
                    "Distinct VINs: %s",
                    evidence.get("distinct_vins"),
                )

                logger.info(
                    "Vehicle detail signals: %s",
                    evidence.get("detail_signals"),
                )

                logger.info(
                    "Vehicle dialog detected: %s",
                    evidence.get("vehicle_dialog"),
                )

                logger.info(
                    "Page headings: %s",
                    evidence.get("headings"),
                )

                logger.info(
                    "Inquiry controls: %s",
                    evidence.get("inquiry_controls"),
                )

                logger.info(
                    "Forms detected: %s",
                    evidence.get("form_count"),
                )

                save_vehicle_screenshot(
                    target_page,
                    f"vehicle_attempt_{index}",
                )

                if valid:

                    logger.info("=" * 65)
                    logger.info(
                        "VEHICLE DETAILS SUCCESSFULLY OPENED"
                    )
                    logger.info(
                        "Verified VIN: %s",
                        vin,
                    )
                    logger.info(
                        "Vehicle URL: %s",
                        target_page.url,
                    )
                    logger.info("=" * 65)

                    return target_page, vehicle

                logger.warning(
                    "Vehicle details verification failed"
                )

                if target_page != page:
                    target_page.close()

                # A navigation or dialog may have changed
                # the current page structure.
                if (
                    page.url != inventory_url
                    or evidence.get("vehicle_dialog")
                ):
                    break

        except PlaywrightError as exc:

            logger.warning(
                "Vehicle navigation error: %s",
                exc,
            )

    logger.error(
        "Unable to verify vehicle details"
    )

    return None