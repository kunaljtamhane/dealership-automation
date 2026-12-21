import logging
import re

from datetime import datetime
from time import monotonic
from urllib.parse import urlparse

from playwright.sync_api import (
    Page,
    Locator,
    Error as PlaywrightError,
    TimeoutError as PlaywrightTimeoutError,
)

from src.browser import open_document
from src.config import (
    VEHICLE_LOAD_TIMEOUT,
    VEHICLE_CLICK_TIMEOUT,
    MAX_VEHICLE_ATTEMPTS,
    SCREENSHOTS_DIR,
)

from src.vehicle_verification import (
    verify_vehicle_details,
    url_contains_vin,
)

from src.vehicle_availability import (
    UNKNOWN,
    UNAVAILABLE,
    classify_vehicle_availability,
    rank_available_vehicles,
)
from src.inquiry_patterns import INQUIRY_SOURCE
from src.structured_availability import read_signals, summarize


logger = logging.getLogger("dealership_automation")


# ============================================================
# 1. COOKIE NOTICE HANDLING
# ============================================================

def _necessary_cookies_only(frame) -> bool:
    """Use only an explicit cookie manager with recognizable opt-in controls."""
    manage = frame.get_by_role("button", name=re.compile(r"^manage cookie settings$", re.I))
    if manage.count() != 1 or not manage.is_visible():
        return False
    manage.click(timeout=2000)
    save_label = re.compile(r"^save(?: (?:cookie )?settings)?$", re.I)
    panel = frame.locator('section:visible, [role=dialog]:visible').filter(
        has_text=re.compile(r"cookies?", re.I)
    ).filter(has=frame.get_by_role("button", name=save_label))
    panel.first.wait_for(state="visible", timeout=2000)
    if panel.count() != 1 or panel.locator('form, input:not([type=checkbox]), select, textarea, [role=switch]').count():
        return False
    options = panel.locator('input[type=checkbox]:enabled')
    if not options.count() or panel.locator('input[type=checkbox]:disabled:checked').count() != 1:
        return False
    for option in options.all():
        name = option.evaluate("""el => [el.id, el.name, el.getAttribute('aria-label'),
            ...Array.from(el.labels, l => l.innerText)].join(' ')""")
        if (not re.search(r"functional|marketing|advertising|analytics|performance", name, re.I)
                or re.search(r"opt.out|reject|deny|disable|do not|necessary|required|essential", name, re.I)):
            return False
        if option.is_checked():
            if option.is_visible():
                try:
                    option.uncheck(timeout=800)
                    continue
                except PlaywrightTimeoutError:
                    pass
            key = option.get_attribute("id") or ""
            if not re.fullmatch(r"[\w-]+", key) or not option.is_checked():
                return False
            panel.locator(f'label[for="{key}"]').click(timeout=1200)
    if not options.count() or panel.locator("input:enabled:checked").count():
        return False
    panel.get_by_role("button", name=save_label).click(timeout=2000)
    panel.first.wait_for(state="hidden", timeout=2000)
    return True


def dismiss_cookie_notice(page: Page) -> bool:
    """Dismiss cookie notices without accepting optional cookies."""

    logger.info("Checking for cookie notices")

    close_pattern = re.compile(
        r"^(close cookie banner|"
        r"close cookie notice|"
        r"close cookie notification|"
        r"dismiss cookie banner|"
        r"dismiss cookie notice|"
        r"deny marketing cookies|"
        r"reject optional cookies|"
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

            # Handle generic buttons inside cookie containers.
            containers = frame.locator(
                '[class*="cookie" i]:visible, '
                '[id*="cookie" i]:visible, '
                '[aria-label*="cookie" i]:visible, '
                '[class*="consent" i]:visible'
            )

            generic_controls = containers.get_by_role(
                "button",
                name=re.compile(
                    r"^(decline|close|close button|dismiss|×)$",
                    re.IGNORECASE,
                ),
            )

            for control in generic_controls.all():

                if not control.is_visible():
                    continue

                control.click(timeout=2_000)

                logger.info(
                    "Cookie container dismissed"
                )

                return True

            if _necessary_cookies_only(frame):
                logger.info("Saved cookie preferences with optional cookies disabled")
                return True

        except PlaywrightError as exc:
            logger.debug(
                "Cookie dismissal failed: %s",
                exc,
            )

    logger.info("No actionable cookie notice found")

    return False


# ============================================================
# 2. DIRECT VEHICLE URL DISCOVERY
# ============================================================

def card_detail_link(inventory_url: str, vehicle: dict) -> str | None:
    """Resolve card-local identifiers. The destination must still verify the VIN."""
    key = (vehicle.get("card_uuid") or "").lower()
    base = urlparse(inventory_url)
    matches = set()
    counts = {}
    titles = set()
    for item in vehicle.get("interactive_elements", []):
        if item.get("tag") != "a":
            continue
        href = item.get("href") or ""
        dest = urlparse(href)
        if base.scheme not in ("https", "http") or (dest.scheme, dest.netloc) != (base.scheme, base.netloc):
            continue
        if re.search(r"\b(?:used|certified|pre[- ]?owned|trade|credit|finance|compare|print|share|submit|reserve|buy|apply|delete)\b", href, re.I):
            continue
        label = item.get("text") or ""
        match = re.match(r"new\s+(20[23]\d)\s+", label, re.I)
        if re.fullmatch(r"[a-f0-9]{32}", key):
            if match and re.fullmatch(rf"/[a-z-]*new(?:-inventory)?/[^/]+/{match[1]}[-+_][^/]+-{key}\.html?", dest.path, re.I):
                matches.add(href)
            continue
        if not vehicle.get("vin") or dest.query or dest.fragment:
            continue
        if not re.fullmatch(
            r"(?:/details/(?:[\w-]+/)*20[23]\d-[\w-]+-\d{6,12}"
            r"|/[\w-]+-20[23]\d-[\w-]+-[a-f\d]{8}(?:-[a-f\d]{4}){3}-[a-f\d]{12})/?",
            dest.path, re.I
        ):
            continue
        counts[href] = counts.get(href, 0) + 1
        title = re.match(r"(?:new\s+)?(20[23]\d)\s+(\w+)", label, re.I)
        if title and re.search(r"\bnew\b", label, re.I) and all(
            re.search(rf"[-/]{re.escape(token)}-", dest.path, re.I) for token in title.groups()
        ):
            titles.add(href)
    if len(counts) == 1:
        matches.update(url for url in titles if counts[url] >= 2)
    return next(iter(matches)) if len(matches) == 1 else None


def find_direct_vehicle_urls(
    page: Page,
    vehicle: dict,
) -> list[str]:
    """Find vehicle detail URLs containing the selected VIN."""

    vin = vehicle.get("vin", "").upper().strip()

    if not vin:
        return []

    urls = []

    # Reuse URLs discovered by vehicle.py.
    for element in vehicle.get(
        "interactive_elements",
        [],
    ):

        href = element.get("href", "")

        if href:
            urls.append(href)

    # Search the current inventory page for matching URLs.
    discovered_urls = page.locator(
        "a[href]"
    ).evaluate_all(
        """
        elements => elements.map(
            element => element.href
        )
        """
    )

    urls.extend(discovered_urls)

    inventory_host = urlparse(page.url).hostname

    matched_urls = []
    seen = set()

    for url in urls:

        if not url or url in seen:
            continue

        seen.add(url)

        try:
            parsed = urlparse(url)

            if parsed.scheme not in {"http", "https"}:
                continue

            # Only follow same-host direct vehicle URLs.
            if parsed.hostname != inventory_host:
                continue

            if parsed.username or parsed.password:
                continue

        except ValueError:
            continue

        if not url_contains_vin(url, vin):
            continue

        # Exclude unrelated vehicle actions.
        if re.search(
            r"window[-_]?sticker|"
            r"carfax|autocheck|"
            r"credit|financ|"
            r"trade[-_]?in|"
            r"compare|"
            r"test[-_]?drive|"
            r"brochure|"
            r"print|"
            r"share|"
            r"\.pdf(?:$|\?)",
            url,
            re.IGNORECASE,
        ):
            continue

        matched_urls.append(url)

    # Prefer recognizable vehicle detail URL patterns.
    matched_urls.sort(
        key=lambda url: bool(
            re.search(
                r"/inventory/new-|"
                r"/vehicle-details/|"
                r"/vehicledetails/|"
                r"/vdp/|"
                r"/new-|"
                r"/details",
                url,
                re.IGNORECASE,
            )
        ),
        reverse=True,
    )

    logger.info(
        "Direct VIN-matching URLs discovered: %d",
        len(matched_urls),
    )

    return matched_urls


# ============================================================
# 3. VEHICLE CARD IDENTIFICATION
# ============================================================

def locate_vehicle_card(
    page: Page,
    vin: str,
) -> Locator | None:
    """Locate a complete vehicle card using the selected VIN."""

    logger.info(
        "Locating vehicle card for VIN: %s",
        vin,
    )

    if not re.fullmatch(
        r"[A-HJ-NPR-Z0-9]{17}",
        vin,
    ):
        return None

    card_selectors = (
        '[class*="vehicle-card" i], '
        '[class*="vehicleCard" i], '
        '[class*="inventory-item" i], '
        '[class*="inventory-card" i], '
        '[class*="vehicle-listing" i], '
        '[class*="vehicle-tile" i], '
        '[class*="result-wrap" i], '
        'article'
    )

    # Locate full cards before selecting smaller VIN elements.
    cards = page.locator(card_selectors).filter(
        has_text=vin
    )

    for card in cards.all():

        if not card.is_visible():
            continue

        text = card.inner_text(timeout=2_000)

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

            return card

    # Locate VIN-bearing attributes.
    attribute_matches = page.locator(
        f'[id="{vin}"], '
        f'[data-vin="{vin}" i]'
    )

    for match in attribute_matches.all():

        if not match.is_visible():
            continue

        # Prefer an enclosing card when the VIN attribute
        # belongs to a smaller child element.
        ancestor = match.locator(
            "xpath=ancestor::*["
            "contains(@class, 'vehicle-card') or "
            "contains(@class, 'result-wrap') or "
            "contains(@class, 'inventory-item')"
            "][1]"
        )

        if (
            ancestor.count() > 0
            and ancestor.first.is_visible()
        ):
            logger.info(
                "Enclosing vehicle container located"
            )

            return ancestor.first

        logger.info(
            "Vehicle container located using VIN attribute"
        )

        return match

    logger.warning(
        "Unable to locate vehicle container"
    )

    return None


# ============================================================
# 4. VEHICLE NAVIGATION CONTROLS
# ============================================================

def find_vehicle_controls(
    card: Locator,
) -> list[tuple[str, Locator]]:
    """Identify controls that may open vehicle details."""

    controls = []

    # Prefer conventional vehicle URLs.
    conventional_links = card.locator(
        'a[href*="/vehicle-details/" i], '
        'a[href*="/vehicledetails/" i], '
        'a[href*="/vdp/" i], '
        'a[href*="/inventory/new-" i], '
        'a[href*="/new/" i], '
        'a[href*="/new-" i]'
    )

    controls.append(
        ("Conventional vehicle URL", conventional_links)
    )

    # Include the container itself when it is clickable.
    if card.evaluate(
        """
        element =>
            element.matches('a[href], [role="link"]')
        """
    ):
        controls.append(
            ("Vehicle container link", card)
        )

    # Handle JavaScript-driven vehicle cards.
    clickable_cards = card.locator(
        '[role="link"][class*="vehicle" i], '
        '[role="link"][aria-label*="vehicle" i], '
        '[role="link"][aria-label*="details" i]'
    )

    controls.append(
        ("Clickable vehicle card", clickable_cards)
    )

    # Conventional vehicle details controls.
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
            "Vehicle details text link",
            card.get_by_role(
                "link",
                name=details_pattern,
            ),
        )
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

    # Accessibility-based fallback.
    explicit_links = card.locator(
        'a[aria-label*="vehicle details" i], '
        'a[aria-label*="view details" i], '
        'a[title*="vehicle details" i]'
    )

    controls.append(
        ("Explicit vehicle details link", explicit_links)
    )

    return controls


# ============================================================
# 5. VEHICLE DETAILS INSPECTION
# ============================================================

def inspect_vehicle_details(
    page: Page,
    vin: str,
) -> dict:
    """Collect vehicle identity and destination evidence."""

    return page.evaluate(
        r"""
        ({ selectedVin, inquirySource }) => {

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

            const extractVins = text => {

                const matches = (
                    text || ""
                ).toUpperCase().match(
                    /\b[A-HJ-NPR-Z0-9]{17}\b/g
                ) || [];

                return [...new Set(
                    matches.filter(
                        vin =>
                            /[A-Z]/.test(vin) &&
                            /\d/.test(vin)
                    )
                )];
            };

            // Detect vehicle-specific dialogs.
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

            // Adjacent inline VIN and stock labels can lose their separator.
            const text = (root.innerText || "").replace(
                /(\bVIN\s*[:#-]*\s*[A-HJ-NPR-Z0-9]{17})(?=Stock\s*[:#])/gi, "$1 "
            );

            const visibleVins = extractVins(text);

            // Separate primary vehicle information from
            // common recommendation sections.
            const recommendationPattern =
                /(?:more new .{0,60} in stock|similar vehicles|related vehicles|you may also like|recommended vehicles|other vehicles you may like|recently viewed vehicles|other vehicles in stock)/i;

            // Keep a similar-vehicle call to action intact for availability.
            // Use a separate excerpt so VIN verification stays unchanged.
            const availabilityText = text
                .replace(/contact\s+dealer\s+to\s+find\s+similar\s+vehicles/gi,
                         "Contact Dealer to find similar-vehicles")
                .split(recommendationPattern)[0]
                .slice(0, 3500);

            const primaryText = text.split(
                recommendationPattern
            )[0];

            // Inspect the upper portion of the page where
            // primary vehicle information normally appears.
            const primarySection = primaryText.slice(
                0,
                3500
            );

            const primaryVins = extractVins(
                primarySection
            );

            const headings = Array.from(
                root.querySelectorAll(
                    "h1, h2, [role='heading']"
                )
            )
                .filter(visible)
                .map(element =>
                    element.innerText.trim()
                );

            const primaryHeading = (
                root.querySelector("h1")?.innerText ||
                headings[0] ||
                ""
            ).trim();

            const vehicleHeading =
                /\b20\d{2}\b/.test(primaryHeading) &&
                !/matching vehicles|search results|vehicles found/i.test(
                    primaryHeading
                );

            const usedVehicle =
                /\b(used|pre[- ]?owned|certified pre[- ]?owned|cpo)\b/i.test(
                    primaryHeading
                );

            // Detect inventory listing pages.
            const listingPage =
                !vehicleDialog &&
                (
                    /\b\d+\s+(?:new\s+)?matching vehicles\b/i.test(
                        primarySection
                    ) ||
                    /\bshowing all\s+\d+\s+vehicles\b/i.test(
                        primarySection
                    ) ||
                    /\b\d+\s+vehicles found\b/i.test(
                        primarySection
                    )
                );

            const detailSignals = [
                /vehicle details/i,
                /vehicle specifications/i,
                /detailed specifications/i,
                /vehicle overview/i,
                /vehicle features/i,
                /standard equipment/i,
                /installed packages/i,
                /engine specifications/i,
                /exterior color/i,
                /interior color/i,
                /drivetrain/i,
                /fuel economy/i,
                /transmission/i,
                /key highlights/i,
                /dealer notes/i,
                /window sticker/i
            ];

            const matchedSignals = detailSignals
                .filter(pattern =>
                    pattern.test(primaryText)
                )
                .length;

            const inquiryPattern = new RegExp(inquirySource, "i");

            const inquiryControls = Array.from(
                root.querySelectorAll(
                    'a, button, [role="button"], [role="link"]'
                )
            )
                .filter(visible)
                .filter(element =>
                    !element.closest("footer")
                )
                .map(element =>
                    (
                        element.getAttribute("aria-label") ||
                        element.innerText ||
                        ""
                    ).trim()
                )
                .filter(label =>
                    inquiryPattern.test(label)
                );

            return {
                selected_vin_found:
                    visibleVins.includes(selectedVin),

                visible_vins: visibleVins,

                primary_vins: primaryVins,
                availability_text: availabilityText,

                distinct_vins: visibleVins.length,

                detail_signals: matchedSignals,

                vehicle_dialog: Boolean(vehicleDialog),

                vehicle_heading: vehicleHeading,

                primary_heading: primaryHeading,

                listing_page: listingPage,

                used_vehicle: usedVehicle,

                headings:
                    headings.join(" ").slice(0, 300),

                inquiry_controls:
                    [...new Set(inquiryControls)],

                form_count:
                    root.querySelectorAll("form").length
            };
        }
        """,
        {
            "selectedVin": vin,
            "inquirySource": INQUIRY_SOURCE,
        },
    )


# ============================================================
# 6. VEHICLE DETAILS VERIFICATION
# ============================================================

def wait_for_vehicle_details(
    page: Page,
    vin: str,
    inventory_url: str,
) -> tuple[bool, dict]:
    """Wait for a verified vehicle details destination."""

    deadline = monotonic() + (
        VEHICLE_LOAD_TIMEOUT / 1000
    )

    evidence = {}

    start_time = monotonic()

    while monotonic() < deadline:

        try:
            evidence = inspect_vehicle_details(
                page,
                vin,
            )

            verified, score, reasons = (
                verify_vehicle_details(
                    evidence=evidence,
                    selected_vin=vin,
                    inventory_url=inventory_url,
                    current_url=page.url,
                )
            )

            evidence["verification_score"] = score
            evidence["verification_reasons"] = reasons

            if verified:
                return True, evidence

            elapsed = monotonic() - start_time

            # Avoid waiting the full timeout when an
            # inventory page clearly remains visible.
            if (
                elapsed >= 5
                and page.url == inventory_url
                and evidence.get("listing_page")
                and not evidence.get("vehicle_dialog")
            ):
                logger.info(
                    "Inventory page still visible after interaction"
                )

                return False, evidence

        except PlaywrightError:

            if page.is_closed():
                break

        page.wait_for_timeout(500)

    return False, evidence


# ============================================================
# 7. SCREENSHOT MANAGEMENT
# ============================================================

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


# ============================================================
# 8. VEHICLE VERIFICATION LOGGING
# ============================================================

def log_vehicle_verification(
    page: Page,
    evidence: dict,
) -> None:
    """Log the evidence behind a navigation decision."""

    logger.info("=" * 65)
    logger.info("VEHICLE DETAILS ANALYSIS")
    logger.info("=" * 65)

    logger.info(
        "Final URL: %s",
        page.url,
    )

    logger.info(
        "Page title: %s",
        page.title(),
    )

    logger.info(
        "Primary heading: %s",
        evidence.get("primary_heading"),
    )

    logger.info(
        "Selected VIN found in text: %s",
        evidence.get("selected_vin_found"),
    )

    logger.info(
        "Primary VINs: %s",
        evidence.get("primary_vins"),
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
        "Vehicle heading detected: %s",
        evidence.get("vehicle_heading"),
    )

    logger.info(
        "Inventory listing page: %s",
        evidence.get("listing_page"),
    )

    logger.info(
        "Vehicle dialog detected: %s",
        evidence.get("vehicle_dialog"),
    )

    logger.info(
        "Inquiry controls: %s",
        evidence.get("inquiry_controls"),
    )

    logger.info(
        "Forms detected: %s",
        evidence.get("form_count"),
    )

    logger.info("-" * 65)
    logger.info("VEHICLE VERIFICATION SCORE")
    logger.info("-" * 65)

    logger.info(
        "Verification score: %s",
        evidence.get("verification_score", 0),
    )

    for reason in evidence.get(
        "verification_reasons",
        [],
    ):
        logger.info(
            "Verification evidence: %s",
            reason,
        )


# ============================================================
# 9. INVENTORY PAGE RESTORATION
# ============================================================

def restore_inventory(
    page: Page,
    inventory_url: str,
    vin: str,
) -> bool:
    """Restore the inventory page for another attempt."""

    try:
        response = page.goto(
            inventory_url,
            wait_until="domcontentloaded",
        )

        if response is not None and not response.ok:
            return False

        try:
            page.wait_for_function(
                """
                vin => {
                    const text = (
                        document.body?.innerText || ""
                    ).toUpperCase();

                    const links = Array.from(
                        document.querySelectorAll("a[href]")
                    );

                    return (
                        text.includes(vin) ||
                        links.some(link =>
                            link.href.toUpperCase().includes(vin)
                        ) ||
                        Array.from(
                            document.querySelectorAll("[data-vin]")
                        ).some(element =>
                            (
                                element.getAttribute("data-vin") || ""
                            ).toUpperCase() === vin
                        )
                    );
                }
                """,
                arg=vin,
                timeout=10_000,
            )

        except PlaywrightTimeoutError:
            logger.warning(
                "Selected VIN was not detected after restoration"
            )

        dismiss_cookie_notice(page)

        return True

    except PlaywrightError as exc:
        logger.warning(
            "Inventory restoration failed: %s",
            exc,
        )

        return False


# ============================================================
# 10. AUTOMATIC VEHICLE NAVIGATION
# ============================================================

def accept_vehicle_availability(vehicle: dict, evidence: dict, page: Page | None = None) -> bool:
    """Recheck the verified vehicle before handing it to form discovery."""
    detail = classify_vehicle_availability(evidence.get("availability_text", ""))
    card = vehicle.get("availability", UNKNOWN)
    logger.info("VIN %s | Card: %s | Details: %s", vehicle["vin"], card, detail)
    signals = read_signals(page, vehicle["vin"])
    status, source, confidence = summarize(card, detail, signals)
    logger.info(
        "Availability VIN %s | Result %s | Source %s | Confidence %s | JSON_LD %s | HTML %s",
        vehicle["vin"], status, source, confidence,
        "+".join(sorted(signals.get("JSON_LD", []))) or "NONE",
        "+".join(sorted(signals.get("HTML", []))) or "NONE",
    )
    if status == UNAVAILABLE:
        logger.info("Skipping unavailable vehicle: %s", vehicle["vin"])
        return False

    vehicle.update(detail_availability=detail, availability=status,
                   availability_source=source, availability_confidence=confidence)
    return True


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
        if vehicle.get("vin")
        and not re.search(
            r"\b(used|pre[- ]?owned|"
            r"certified pre[- ]?owned|cpo)\b",
            vehicle.get("text", ""),
            re.IGNORECASE,
        )
    ]

    # Rank before applying the attempt limit.
    eligible_vehicles = rank_available_vehicles(eligible_vehicles)

    if not eligible_vehicles:
        logger.error(
            "No eligible vehicle candidates"
        )
        return None

    for index, vehicle in enumerate(
        eligible_vehicles[:MAX_VEHICLE_ATTEMPTS],
        start=1,
    ):

        vin = vehicle["vin"].upper().strip()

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

            if index > 1:

                restored = restore_inventory(
                    page,
                    inventory_url,
                    vin,
                )

                if not restored:
                    continue

            # --------------------------------------------
            # STRATEGY 1: DIRECT VIN-MATCHING URL
            # --------------------------------------------

            direct_urls = find_direct_vehicle_urls(
                page,
                vehicle,
            )

            if not direct_urls:
                card_url = card_detail_link(inventory_url, vehicle)
                if card_url:
                    logger.info("Matched vehicle detail link from card identifiers")
                    direct_urls = [card_url]

            if direct_urls:

                direct_url = direct_urls[0]

                logger.info(
                    "Navigation strategy: Direct vehicle link"
                )

                logger.info(
                    "Opening vehicle URL: %s",
                    direct_url,
                )

                try:
                    response = open_document(page, direct_url, VEHICLE_LOAD_TIMEOUT)

                    if response is None or not response.ok:
                        logger.warning(
                            "Direct vehicle URL returned "
                            "an unsuccessful response"
                        )

                    else:

                        valid, evidence = (
                            wait_for_vehicle_details(
                                page,
                                vin,
                                inventory_url,
                            )
                        )

                        log_vehicle_verification(
                            page,
                            evidence,
                        )

                        save_vehicle_screenshot(
                            page,
                            f"vehicle_direct_{index}",
                        )

                        if valid:
                            if not accept_vehicle_availability(vehicle, evidence, page):
                                continue

                            logger.info(
                                "VEHICLE DETAILS SUCCESSFULLY OPENED"
                            )

                            logger.info(
                                "Verified VIN: %s",
                                vin,
                            )

                            return page, vehicle

                        logger.warning(
                            "Direct vehicle URL verification failed"
                        )

                except PlaywrightError as exc:

                    logger.warning(
                        "Direct vehicle navigation failed: %s",
                        exc,
                    )

                restored = restore_inventory(
                    page,
                    inventory_url,
                    vin,
                )

                if not restored:
                    continue

            # --------------------------------------------
            # STRATEGY 2: VEHICLE CARD INTERACTION
            # --------------------------------------------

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

            actionable_control_found = False

            for strategy, matches in controls:

                visible_controls = [
                    control
                    for control in matches.all()
                    if control.is_visible()
                ]

                if not visible_controls:
                    continue

                control = visible_controls[0]

                actionable_control_found = True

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

                log_vehicle_verification(
                    target_page,
                    evidence,
                )

                save_vehicle_screenshot(
                    target_page,
                    f"vehicle_attempt_{index}",
                )

                if valid:
                    if not accept_vehicle_availability(vehicle, evidence, target_page):
                        if target_page != page:
                            target_page.close()
                        break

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

                if (
                    page.url != inventory_url
                    or evidence.get("vehicle_dialog")
                ):
                    break

            if not actionable_control_found:
                logger.warning(
                    "No matching visible vehicle navigation "
                    "controls were found"
                )

        except PlaywrightError as exc:

            logger.warning(
                "Vehicle navigation error: %s",
                exc,
            )

    logger.error(
        "Unable to verify vehicle details"
    )

    return None
