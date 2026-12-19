import logging
import re

from urllib.parse import (
    urlparse,
    parse_qs,
    unquote,
)

from src.config import (
    MIN_INVENTORY_SCORE,
    MAX_INVENTORY_CANDIDATES,
    INVENTORY_LOAD_TIMEOUT,
    INVENTORY_NAVIGATION_TIMEOUT,
    MAX_INVENTORY_ATTEMPTS,
    SCREENSHOTS_DIR,
)

from datetime import datetime

from playwright.sync_api import (
    Page,
    Error as PlaywrightError,
    TimeoutError as PlaywrightTimeoutError,
)

from src.homepage import dismiss_popups

logger = logging.getLogger("dealership_automation")

def normalize_text(value: str) -> str:
    """Normalize text for consistent keyword matching."""

    value = unquote(value).lower()

    value = re.sub(r"[-_/]+", " ", value)

    return " ".join(value.split())

def score_inventory_link(link: dict) -> tuple[int, list[str]]:
    """Calculate inventory relevance and explain the score."""

    score = 0
    reasons = []

    text = normalize_text(
        " ".join([
            link.get("text", ""),
            link.get("aria_label", ""),
            link.get("title", ""),
        ])
    )

    href = link.get("href", "")

    parsed_url = urlparse(href)

    path = normalize_text(parsed_url.path)

    query = parse_qs(parsed_url.query.lower())

    combined = f"{text} {path}"

    # Detect inventory condition parameters.
    condition_keys = {
        "type",
        "condition",
        "vehiclecondition",
        "vehicletype",
        "inventorytype",
        "status",
    }

    conditions = {
        normalize_text(value)
        for key, values in query.items()
        if key in condition_keys
        for value in values
    }

    # Exclude used and certified pre-owned inventory.
    if re.search(
        r"\b(used|pre owned|preowned|cpo)\b",
        combined,
    ) or conditions.intersection(
        {"used", "pre owned", "preowned", "cpo", "certified"}
    ):
        return 0, ["Excluded used or pre-owned inventory"]

    # Exclude explicitly empty inventory.
    if re.search(r"\(\s*0\s*\)", text):
        return 0, ["Excluded zero vehicle count"]

    # Strong inventory phrases.
    if re.search(
        r"\bnew\s+(vehicle|vehicles|cars|trucks|"
        r"suvs|inventory|models)\b",
        text,
    ):
        score += 50
        reasons.append("New vehicle phrase +50")

    # General new vehicle signal.
    elif re.search(r"\bnew\b", text):
        score += 20
        reasons.append("New keyword +20")

    # Inventory URL pattern.
    if re.search(r"\binventory\b", path):
        score += 30
        reasons.append("Inventory URL +30")

    # New vehicle URL pattern.
    if re.search(
        r"\bnew\s+(vehicles?|cars?|inventory|"
        r"trucks?|suvs?)\b",
        path,
    ):
        score += 40
        reasons.append("New vehicle URL +40")

    # Explicit new inventory condition.
    if "new" in conditions:
        score += 50
        reasons.append("New inventory query parameter +50")

    # Navigation placement.
    if link.get("in_navigation", False):
        score += 10
        reasons.append("Navigation link +10")

    # Shopping intent.
    if re.search(
        r"\b(shop|browse|view|search|explore)\b",
        text,
    ):
        score += 10
        reasons.append("Shopping intent +10")

    # Penalize service-related links.
    if re.search(
        r"\b(service|maintenance|repair|parts)\b",
        combined,
    ):
        score -= 80
        reasons.append("Service related -80")

    # Penalize promotions.
    if re.search(
        r"\b(specials?|offers?|incentives?|"
        r"rebates?|coupons?)\b",
        combined,
    ):
        score -= 50
        reasons.append("Promotional link -50")

    # Penalize financial pages.
    if re.search(
        r"\b(finance|financing|payment|credit|"
        r"calculator|lease)\b",
        combined,
    ):
        score -= 60
        reasons.append("Finance related -60")

    # Penalize research pages.
    if re.search(
        r"\b(research|showroom|reviews?|"
        r"comparison|brochure)\b",
        combined,
    ):
        score -= 40
        reasons.append("Research page -40")

    # Prefer general inventory over filtered listings.
    filter_keys = {
        "model",
        "series",
        "body",
        "bodystyle",
        "trim",
    }

    if filter_keys.intersection(query):
        score -= 20
        reasons.append("Filtered inventory -20")

    # Require some evidence of new vehicles.
    has_new_signal = (
        re.search(r"\bnew\b", combined)
        or "new" in conditions
    )

    if not has_new_signal:
        return 0, ["No new vehicle signal"]

    return score, reasons

def rank_inventory_links(links: list[dict]) -> list[dict]:
    """Score and rank potential new inventory links."""

    logger.info("Starting inventory discovery")

    candidates = []

    for link in links:

        score, reasons = score_inventory_link(link)

        if score < MIN_INVENTORY_SCORE:
            continue

        candidate = {
            **link,
            "score": score,
            "reasons": reasons,
        }

        candidates.append(candidate)

    candidates.sort(
        key=lambda candidate: candidate["score"],
        reverse=True,
    )

    logger.info(
        "Inventory candidates found: %d",
        len(candidates),
    )

    return candidates[:MAX_INVENTORY_CANDIDATES]

def display_inventory_candidates(
    candidates: list[dict],
) -> None:
    """Display ranked inventory candidates and scoring reasons."""

    logger.info("=" * 65)
    logger.info("RANKED NEW INVENTORY CANDIDATES")
    logger.info("=" * 65)

    if not candidates:
        logger.warning(
            "No suitable inventory candidates discovered"
        )
        return

    for index, candidate in enumerate(
        candidates,
        start=1,
    ):

        logger.info(
            "Rank %d | Score: %d | %s",
            index,
            candidate["score"],
            candidate["text"] or "[No text]",
        )

        logger.info(
            "URL: %s",
            candidate["href"],
        )

        for reason in candidate["reasons"]:
            logger.info("   %s", reason)

        logger.info("-" * 65)

    logger.info(
        "Highest-ranked inventory candidate: %s",
        candidates[0]["href"],
    )

    logger.info("=" * 65)

def inspect_inventory(page: Page) -> dict:
    """Collect visible evidence of vehicle inventory."""

    return page.evaluate(
        r"""
        () => {
            const visible = element => {
                const rect = element.getBoundingClientRect();
                const style = window.getComputedStyle(element);

                return (
                    rect.width > 0 &&
                    rect.height > 0 &&
                    style.visibility !== "hidden" &&
                    style.display !== "none"
                );
            };

            const root =
                document.querySelector("main") ||
                document.body;

            const text = root.innerText || "";

            const cardSelectors = [
                '[data-vin]',
                '[data-vehicle-id]',
                '[class*="vehicle-card" i]',
                '[class*="vehicleCard" i]',
                '[class*="inventory-item" i]',
                '[class*="vehicle-listing" i]',
                '[class*="inventory-card" i]',
                '[class*="vehicle-result" i]',
                '[class*="srp-card" i]',
                '[class*="vehicle-tile" i]'
            ];

            const cards = Array.from(
                root.querySelectorAll(cardSelectors.join(","))
            ).filter(visible);

            // Avoid counting nested matching elements twice.
            const outerCards = cards.filter(
                card => !cards.some(
                    other =>
                        other !== card &&
                        other.contains(card)
                )
            );

            const detailLinks = Array.from(
                root.querySelectorAll("a[href]")
            ).filter(link => {
                if (!visible(link)) {
                    return false;
                }

                const href = link.href;
                const label = (
                    link.innerText ||
                    link.getAttribute("aria-label") ||
                    ""
                ).trim();

                return (
                    /\/vehicle-details\/|\/vehicledetails\/|\/vdp\/|\/inventory\/new-|\/new\/[^/]+\/.+\.htm/i.test(href) ||
                    /[A-HJ-NPR-Z0-9]{17}\b/i.test(href) ||
                    /^(view details|vehicle details|view vehicle|see details)$/i.test(label)
                );
            });

            const uniqueDetailLinks = new Set(
                detailLinks.map(link => link.href)
            );

            const vinMatches = text.match(
                /\b[A-HJ-NPR-Z0-9]{17}\b/g
            ) || [];

            const validVins = vinMatches.filter(
                vin => /[A-Z]/.test(vin) && /\d/.test(vin)
            );

            const prices = text.match(
                /\$\s?\d{1,3}(?:,\d{3})+/g
            ) || [];

            const vehicleYears = text.match(
                /\b20[2-3]\d\b/g
            ) || [];

            const emptyInventory =
                /no vehicles found|no matching vehicles|no vehicles available|0 vehicles found|no results found/i.test(
                    text.replace(/\b[1-9]\d+ vehicles found/gi, "")
                );

            const newVehicleSignal =
                /\bnew\s+(cars?|vehicles?|inventory|trucks?|suvs?|20\d{2})\b/i.test(text);

            return {
                vehicle_cards: outerCards.length,
                detail_links: uniqueDetailLinks.size,
                vins: new Set(validVins).size,
                prices: prices.length,
                vehicle_years: vehicleYears.length,
                empty_inventory: emptyInventory,
                new_vehicle_signal: newVehicleSignal
            };
        }
        """
    )

def is_valid_inventory(evidence: dict) -> bool:
    """Determine whether sufficient listing evidence exists."""

    if evidence["empty_inventory"]:
        return False

    cards = evidence["vehicle_cards"]
    links = evidence["detail_links"]
    vins = evidence["vins"]
    prices = evidence["prices"]
    years = evidence["vehicle_years"]

    # Multiple vehicle cards with supporting evidence.
    if cards >= 2 and (
        links >= 1 or prices >= 2 or vins >= 1
    ):
        return True

    # Multiple vehicle detail destinations.
    if links >= 2 and (
        years >= 2 or prices >= 2 or vins >= 1
    ):
        return True

    # Multiple distinct vehicle identification numbers.
    if vins >= 2 and (
        prices >= 2 or links >= 1
    ):
        return True

    # Support inventory containing only one vehicle.
    if (
        cards >= 1
        and links >= 1
        and (prices >= 1 or vins >= 1)
    ):
        return True

    return False
def wait_for_inventory(page: Page) -> dict:
    """Wait for dynamically rendered vehicle listings."""

    from time import monotonic

    deadline = monotonic() + (
        INVENTORY_LOAD_TIMEOUT / 1000
    )

    evidence = inspect_inventory(page)

    while monotonic() < deadline:

        if is_valid_inventory(evidence):
            return evidence

        page.wait_for_timeout(500)

        evidence = inspect_inventory(page)

    return evidence

def navigate_to_inventory(
    page: Page,
    candidates: list[dict],
) -> bool:
    """Open ranked inventory candidates until one is verified."""

    if not candidates:
        logger.error("No inventory candidates available")
        return False

    logger.info("=" * 65)
    logger.info("STARTING INVENTORY NAVIGATION")
    logger.info("=" * 65)

    SCREENSHOTS_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    for index, candidate in enumerate(
        candidates[:MAX_INVENTORY_ATTEMPTS],
        start=1,
    ):

        url = candidate["href"]

        logger.info(
            "Inventory attempt %d | Score: %d",
            index,
            candidate["score"],
        )

        logger.info("Opening inventory URL: %s", url)

        try:
            response = page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=INVENTORY_NAVIGATION_TIMEOUT,
            )

            if response is None or not response.ok:
                logger.warning(
                    "Inventory navigation failed: HTTP %s",
                    response.status if response else "unknown",
                )
                continue

            logger.info(
                "Inventory HTTP status: %d",
                response.status,
            )

            logger.info(
                "Inventory page title: %s",
                page.title(),
            )

            logger.info(
                "Inventory final URL: %s",
                page.url,
            )

            dismiss_popups(page)

            logger.info(
                "Waiting for vehicle listings"
            )

            evidence = wait_for_inventory(page)

            logger.info(
                "Vehicle cards detected: %d",
                evidence["vehicle_cards"],
            )

            logger.info(
                "Vehicle detail links detected: %d",
                evidence["detail_links"],
            )

            logger.info(
                "Distinct VINs detected: %d",
                evidence["vins"],
            )

            logger.info(
                "Price patterns detected: %d",
                evidence["prices"],
            )

            logger.info(
                "Vehicle years detected: %d",
                evidence["vehicle_years"],
            )

            logger.info(
                "New vehicle text detected: %s",
                evidence["new_vehicle_signal"],
            )

            logger.info(
                "Empty inventory detected: %s",
                evidence["empty_inventory"],
            )

            timestamp = datetime.now().strftime(
                "%Y%m%d_%H%M%S"
            )

            screenshot_path = (
                SCREENSHOTS_DIR
                / f"inventory_{index}_{timestamp}.png"
            )

            try:
                page.screenshot(
                    path=str(screenshot_path),
                    full_page=False,
                    timeout=5_000,
                )

                logger.info(
                    "Inventory screenshot saved: %s",
                    screenshot_path,
                )

            except PlaywrightError as exc:
                logger.warning(
                    "Could not capture inventory screenshot: %s",
                    exc,
                )

            parsed = urlparse(page.url)

            final_path = normalize_text(parsed.path)

            query = parse_qs(parsed.query.lower())

            condition_keys = {
                "type",
                "condition",
                "vehiclecondition",
                "inventorytype",
            }

            conditions = {
                value
                for key, values in query.items()
                if key in condition_keys
                for value in values
            }

            used_destination = (
                re.search(
                    r"\b(used|preowned|pre owned|cpo)\b",
                    final_path,
                )
                or conditions.intersection(
                    {"used", "preowned", "cpo", "certified"}
                )
            )

            new_destination = (
                evidence["new_vehicle_signal"]
                or re.search(r"\bnew\b", final_path)
                or "new" in conditions
            )

            if (
                is_valid_inventory(evidence)
                and new_destination
                and not used_destination
            ):
                logger.info("=" * 65)
                logger.info("NEW INVENTORY LISTINGS DETECTED")
                logger.info("Selected URL: %s", page.url)
                logger.info("=" * 65)

                return True

            logger.warning(
                "Insufficient evidence of new inventory. "
                "Trying next candidate."
            )

        except PlaywrightTimeoutError:
            logger.warning(
                "Inventory navigation timed out"
            )

        except PlaywrightError as exc:
            logger.warning(
                "Inventory browser error: %s",
                exc,
            )

    logger.error(
        "All inventory navigation attempts failed"
    )

    return False
