import logging

from src.listing_dom import LISTING_ROOTS
import re

from datetime import datetime
from time import monotonic

from urllib.parse import (
    urlparse,
    parse_qs,
    unquote,
)

from playwright.sync_api import (
    Page,
    Error as PlaywrightError,
    TimeoutError as PlaywrightTimeoutError,
)

from src.config import (
    MIN_INVENTORY_SCORE,
    MAX_INVENTORY_CANDIDATES,
    INVENTORY_LOAD_TIMEOUT,
    INVENTORY_NAVIGATION_TIMEOUT,
    MAX_INVENTORY_ATTEMPTS,
    SCREENSHOTS_DIR,
)

from src.browser import open_document
from src.homepage import dismiss_popups
from src.inventory_routes import grouped_links, queue_grouped_links, model_routes, expand_models, extra_details, log_listing_samples
from src.conditions import classify_inventory_condition


logger = logging.getLogger("dealership_automation")


# ============================================================
# 1. TEXT NORMALIZATION
# ============================================================

def normalize_text(value: str) -> str:
    """Normalize text for consistent keyword matching."""

    value = unquote(value).lower()

    value = re.sub(r"[-_/]+", " ", value)

    return " ".join(value.split())


# ============================================================
# 2. INVENTORY LINK SCORING
# ============================================================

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

    # Shared menu labels sometimes describe both categories.
    visible = normalize_text(link.get("text", ""))
    if (re.fullmatch(r"(?:shop |view )?new (?:inventory|vehicles|cars)", visible)
            and re.search(r"\bnew (?:inventory|vehicles|cars)\b", path)):
        text = re.sub(r"\bnew (?:and|&) (?:used|pre owned|preowned)\b", "new", text)
    combined = f"{text} {path}"

    # Scheduling pages can include "new vehicle" in their URL.
    if re.search(r"\btest\s*drive\b", combined):
        return 0, ["Excluded test drive link"]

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

    # Some dealer search menus encode condition as tp=new.
    # Treat an exact query value as evidence, preserving the original URL.
    if parsed_url.path.lower().startswith("/search/"):
        conditions.update(value.strip() for value in query.get("tp", []))
        if any(normalize_text(value) in {"used", "pre owned", "preowned", "cpo", "certified"}
               for value in query.get("tp", [])):
            return 0, ["Excluded used or pre-owned inventory"]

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

    # Match explicit new-inventory endpoints even with a brand in the label.
    new_endpoint = bool(re.search(
        r"/searchnew\.aspx/?$", parsed_url.path, re.IGNORECASE
    ))
    dealer_new_inventory = bool(re.search(
        r"/new-(?:[a-z0-9]+-){0,2}(?:vehicles|cars|inventory)(?:/|$)",
        parsed_url.path,
        re.IGNORECASE,
    ))
    if dealer_new_inventory:
        score += 40
        reasons.append("New dealer inventory endpoint +40")
    if new_endpoint:
        score += 40
        reasons.append("New inventory search endpoint +40")

    # Inventory URL pattern.
    if re.search(r"\binventory\b", path):
        score += 30
        reasons.append("Inventory URL +30")

    # New vehicle URL pattern.
    if re.search(
        r"\binventory\s+new(?:\s|$)|\bnew\s+(vehicles?|cars?|inventory|"
        r"trucks?|suvs?)\b",
        path,
    ):
        score += 40
        reasons.append("New vehicle URL +40")

    # Explicit new inventory condition.
    if "new" in conditions and not re.search(r"\binventory new\b", path):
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

    # Penalize promotional pages.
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
        r"\b(research|reviews?|"
        r"comparison|brochure)\b",
        combined,
    ):
        score -= 40
        reasons.append("Research page -40")
    elif re.search(r"\bshowroom\b", combined) and not re.search(
        r"\b(?:shop|browse|search|view) (?:all )?new (?:vehicles|cars|inventory)\b", text
    ):
        score -= 40
        reasons.append("Showroom without explicit inventory intent -40")

    # Prefer general inventory over filtered listings.
    filter_keys = {
        "model",
        "modelfamily",
        "fuel-type",
        "series",
        "body",
        "bodystyle",
        "ev",
        "trim",
    }

    if filter_keys.intersection(query) or re.search(
        r"/(?:models?|vehicle-type|body-style|trim|make)[=-][^/]+", parsed_url.path, re.I
    ):
        score -= 20
        reasons.append("Filtered inventory -20")

    # Require evidence of new vehicles.
    has_new_signal = (
        re.search(r"\bnew\b", combined)
        or "new" in conditions
        or new_endpoint
    )

    if not has_new_signal:
        return 0, ["No new vehicle signal"]

    return score, reasons


# ============================================================
# 3. INVENTORY CANDIDATE RANKING
# ============================================================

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

    # Keep the strongest label per destination. Preserve hash-router paths.
    unique = {}
    for candidate in candidates:
        parsed = urlparse(candidate["href"])
        fragment = parsed.fragment if parsed.fragment.startswith(("/", "!")) else ""
        key = (parsed.scheme, parsed.netloc.lower(), parsed.path.rstrip("/"), parsed.query, fragment)
        unique.setdefault(key, candidate)
    candidates = list(unique.values())
    model_routes(candidates, links)
    return candidates[:MAX_INVENTORY_CANDIDATES]


# ============================================================
# 4. INVENTORY CANDIDATE DIAGNOSTICS
# ============================================================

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


# ============================================================
# 5. INVENTORY PAGE INSPECTION
# ============================================================

def inspect_inventory(page: Page) -> dict:
    """Collect visible evidence of individual vehicle inventory."""

    evidence = page.evaluate(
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

            """ + LISTING_ROOTS + r"""

            const text = root.innerText || "";

            // Detect vehicle card containers.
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
                listingElements(cardSelectors.join(","))
            ).filter(visible);

            // Avoid counting nested cards twice.
            const outerCards = cards.filter(
                card => !cards.some(
                    other =>
                        other !== card &&
                        other.contains(card)
                )
            );

            // Detect potential vehicle detail links.
            const detailLinks = Array.from(
                listingElements("a[href]")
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

                if (!/^https?:\/\//i.test(href)) {
                    return false;
                }

                if (
                    href.split("#")[0] ===
                    window.location.href.split("#")[0]
                ) {
                    return false;
                }

                return (
                    /\/vehicle-details\/|\/vehicledetails\/|\/vdp\/|\/inventory\/new-|\/new\/[^/]+\/.+\.htm/i.test(href) ||
                    /\b[A-HJ-NPR-Z0-9]{17}\b/i.test(href) ||
                    /^(view details|vehicle details|view vehicle|see details|view this vehicle)$/i.test(label)
                );
            });

            const uniqueDetailLinks = new Set(
                detailLinks.map(link => link.href)
            );

            // Detect VINs in visible text.
            const vinMatches = text.match(
                /\b[A-HJ-NPR-Z0-9]{17}\b/g
            ) || [];

            // Detect VINs stored in HTML attributes.
            const attributeVins = Array.from(
                listingElements("[data-vin]")
            )
                .filter(visible)
                .map(element =>
                    (element.getAttribute("data-vin") || "")
                    .trim()
                    .toUpperCase()
                );

            const validVins = [
                ...vinMatches,
                ...attributeVins
            ].filter(
                vin =>
                    /^[A-HJ-NPR-Z0-9]{17}$/.test(vin) &&
                    /[A-Z]/.test(vin) &&
                    /\d/.test(vin)
            );

            // Detect vehicle prices.
            const prices = text.match(
                /\$\s?\d{1,3}(?:,\d{3})+/g
            ) || [];

            // Detect vehicle model years.
            const vehicleYears = text.match(
                /\b20[2-3]\d\b/g
            ) || [];

            // Detect empty inventory messages.
            const emptyInventory =
                /\b(?:no vehicles found|no matching vehicles|no vehicles available|0 vehicles found|no results found)\b/i.test(
                    text
                );

            // Detect new vehicle inventory text.
            const newVehicleSignal =
                /\bnew\s+(cars?|vehicles?|inventory|trucks?|suvs?|20\d{2})\b/i.test(
                    text
                );

            // Extract visible page headings.
            const headings = Array.from(
                listingElements(
                    "h1, h2, [role='heading']"
                )
            )
                .filter(visible)
                .map(element => element.innerText.trim())
                .join(" ");

            // Detect intermediate model selection pages.
            const modelSelectionPage =
                /available new models|explore our models|select a model|choose a model|browse models|shop by model/i.test(
                    headings
                );

            // Detect individual vehicle stock numbers.
            const stockNumbers = Array.from(
                text.matchAll(
                    /\bstock\s*(?:number|no\.?|#|:)\s*[:#]?\s*([A-Z0-9-]{4,})/gi
                ),
                match => match[1].toUpperCase()
            ).filter(value => /\d/.test(value));

            // Detect mileage information.
            const mileageMatches = text.match(
                /\b\d+(?:,\d{3})*\s*(?:miles|mi)\b/gi
            ) || [];

            return {
                vehicle_cards: outerCards.length,
                detail_links: uniqueDetailLinks.size,
                vins: new Set(validVins).size,
                prices: prices.length,
                vehicle_years: vehicleYears.length,
                empty_inventory: emptyInventory,
                new_vehicle_signal: newVehicleSignal,
                model_selection_page: modelSelectionPage,
                stock_numbers: new Set(stockNumbers).size,
                mileage_matches: mileageMatches.length,
                headings: headings.slice(0, 300)
            };
        }
        """
    )

    if not evidence["detail_links"] and evidence["vehicle_years"] >= 2:
        evidence["detail_links"] = len(extra_details(page))
    return evidence



# ============================================================
# 6. INDIVIDUAL INVENTORY VERIFICATION
# ============================================================

def is_valid_inventory(evidence: dict) -> bool:
    """Verify the presence of individual vehicle listings."""

    # Reject empty inventory pages.
    if evidence["empty_inventory"]:
        return False

    cards = evidence["vehicle_cards"]
    links = evidence["detail_links"]
    vins = evidence["vins"]
    prices = evidence["prices"]
    years = evidence["vehicle_years"]
    stocks = evidence["stock_numbers"]

    # Reject model selection pages without individual
    # vehicle identification evidence.
    if (
        evidence["model_selection_page"]
        and vins == 0
        and stocks == 0
    ):
        return False

    # Multiple distinct VINs.
    if vins >= 2:
        return True

    # Multiple stock numbers with supporting evidence.
    if stocks >= 2 and (
        cards >= 1 or prices >= 1
    ):
        return True

    # Multiple vehicle detail links.
    if links >= 2 and (
        prices >= 2 or years >= 2 or cards >= 2
    ):
        return True

    # Support inventory containing a single
    # identifiable vehicle.
    if (
        cards >= 1
        and (vins >= 1 or stocks >= 1)
        and (prices >= 1 or links >= 1)
    ):
        return True

    # Single vehicle detail link with supporting evidence.
    if (
        links >= 1
        and cards >= 1
        and years >= 1
        and prices >= 1
    ):
        return True

    return False


# ============================================================
# 7. DYNAMIC INVENTORY LOADING
# ============================================================

def wait_for_inventory(page: Page) -> dict:
    """Wait for dynamically rendered vehicle listings."""

    start_time = monotonic()

    deadline = start_time + (
        INVENTORY_LOAD_TIMEOUT / 1000
    )

    evidence = inspect_inventory(page)

    while monotonic() < deadline:

        # Stop waiting once individual listings are detected.
        if is_valid_inventory(evidence):
            return evidence

        elapsed = monotonic() - start_time

        if elapsed >= 3 and not evidence["vins"] and not evidence["detail_links"] and grouped_links(page):
            logger.info("Grouped inventory links detected")
            return evidence

        # Allow dynamic content to render before
        # identifying model selection pages.
        if (
            evidence["model_selection_page"]
            and elapsed >= 5
        ):
            logger.info(
                "Model selection page detected"
            )
            return evidence

        # Avoid unnecessary waiting on empty inventory.
        if (
            evidence["empty_inventory"]
            and elapsed >= 5
        ):
            logger.info(
                "Empty inventory page detected"
            )
            return evidence

        # Wake on rendered listing changes. Keep a timer for shadow roots and CSS changes.
        page.evaluate("""() => new Promise(resolve => {
            const observer = new MutationObserver(done);
            const timer = setTimeout(done, 550);
            function done() {
                observer.disconnect();
                clearTimeout(timer);
                setTimeout(resolve, 100);
            }
            observer.observe(document.querySelector('main') || document.body,
                             {childList: true, subtree: true, attributes: true,
                              attributeFilter: ['href', 'data-vin']});
        })""")
        evidence = inspect_inventory(page)

    return evidence


# ============================================================
# 8. AUTOMATIC INVENTORY NAVIGATION AND VERIFICATION
# ============================================================

def navigate_to_inventory(
    page: Page,
    candidates: list[dict],
) -> bool:
    """Open ranked inventory candidates until one is verified."""

    if not candidates:
        logger.error(
            "No inventory candidates available"
        )
        return False

    logger.info("=" * 65)
    logger.info("STARTING INVENTORY NAVIGATION")
    logger.info("=" * 65)

    SCREENSHOTS_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    attempts = candidates[:MAX_INVENTORY_ATTEMPTS]

    for index, candidate in enumerate(
        attempts,
        start=1,
    ):

        url = candidate["href"]

        logger.info("-" * 65)

        logger.info(
            "Inventory attempt %d of %d | Score: %d",
            index,
            len(attempts),
            candidate["score"],
        )

        logger.info(
            "Candidate name: %s",
            candidate.get("text") or "[No text]",
        )

        logger.info(
            "Opening inventory URL: %s",
            url,
        )

        try:
            response = open_document(page, url, INVENTORY_NAVIGATION_TIMEOUT)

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

            # Handle initial popups.
            dismiss_popups(page)

            logger.info(
                "Waiting for vehicle listings"
            )

            wait_for_inventory(page)

            # Check for delayed cookie notices and popups.
            dismiss_popups(page)

            # Refresh evidence after popup handling.
            evidence = inspect_inventory(page)

            logger.info("-" * 65)
            logger.info("INVENTORY PAGE ANALYSIS")
            logger.info("-" * 65)

            logger.info(
                "Page headings: %s",
                evidence["headings"] or "[No headings]",
            )

            logger.info(
                "Model selection page: %s",
                evidence["model_selection_page"],
            )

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
                "Stock numbers detected: %d",
                evidence["stock_numbers"],
            )

            logger.info(
                "Mileage patterns detected: %d",
                evidence["mileage_matches"],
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

            # Capture a screenshot of every candidate.
            timestamp = datetime.now().strftime(
                "%Y%m%d_%H%M%S_%f"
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

            # ------------------------------------------------
            # IMPROVEMENT 1: MULTI-SIGNAL CONDITION CLASSIFIER
            # ------------------------------------------------

            condition, condition_reasons = (
                classify_inventory_condition(
                    url=page.url,
                    link_text=candidate.get("text", ""),
                    headings=evidence.get("headings", ""),
                    new_vehicle_signal=evidence.get(
                        "new_vehicle_signal",
                        False,
                    ),
                )
            )

            logger.info("-" * 65)
            logger.info("INVENTORY CONDITION ANALYSIS")
            logger.info("-" * 65)

            logger.info(
                "Detected inventory condition: %s",
                condition.upper(),
            )

            for reason in condition_reasons:
                logger.info(
                    "Condition evidence: %s",
                    reason,
                )

            new_destination = condition == "new"

            used_destination = condition in {
                "used",
                "mixed",
            }

            if new_destination and not evidence["empty_inventory"] and not is_valid_inventory(evidence):
                log_listing_samples(page)
                if not any(evidence[k] for k in ("vins", "stock_numbers", "detail_links")):
                    queue_grouped_links(page, candidate, attempts, MAX_INVENTORY_ATTEMPTS)
                expand_models(candidate, evidence, attempts, MAX_INVENTORY_ATTEMPTS)

            # Reject model selection pages without
            # identifiable individual vehicles.
            if (
                evidence["model_selection_page"]
                and evidence["vins"] == 0
                and evidence["stock_numbers"] == 0
            ):
                logger.warning(
                    "Intermediate model selection page detected"
                )

                logger.info(
                    "Trying next inventory candidate"
                )

                continue

            # Reject empty inventory.
            if evidence["empty_inventory"]:
                logger.warning(
                    "No available vehicles found"
                )

                continue

            # Reject used or mixed inventory destinations.
            if used_destination:
                logger.warning(
                    "Rejected inventory condition: %s",
                    condition,
                )

                continue

            # Reject destinations with insufficient
            # evidence of new vehicle inventory.
            if condition == "unknown":
                logger.warning(
                    "Unable to determine inventory condition"
                )

                continue

            # Verify individual new vehicle listings.
            if (
                is_valid_inventory(evidence)
                and new_destination
            ):
                logger.info("=" * 65)
                logger.info(
                    "NEW INVENTORY LISTINGS DETECTED"
                )

                logger.info(
                    "Successful candidate: %d",
                    index,
                )

                logger.info(
                    "Inventory condition: %s",
                    condition.upper(),
                )

                logger.info(
                    "Selected URL: %s",
                    page.url,
                )

                logger.info("=" * 65)

                return True

            logger.warning(
                "Insufficient evidence of individual "
                "new vehicle listings"
            )

            if index < len(attempts):
                logger.info(
                    "Trying next inventory candidate"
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
