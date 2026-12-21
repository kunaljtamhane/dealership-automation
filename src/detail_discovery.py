"""Resolve new vehicle links on verified inventory pages with no exposed VINs."""
import logging
import re
from time import monotonic
from urllib.parse import unquote, urlsplit

from playwright.sync_api import Error as PlaywrightError, Page

from src.inventory_routes import extra_details
from src.config import MAX_VEHICLE_ATTEMPTS, VEHICLE_LOAD_TIMEOUT
from src.vehicle_availability import rank_available_vehicles
from src.vehicle_navigation import (
    accept_vehicle_availability, inspect_vehicle_details,
    log_vehicle_verification, save_vehicle_screenshot,
)
from src.vehicle_verification import extract_destination_vins, verify_vehicle_details

logger = logging.getLogger("dealership_automation")
DETAIL = re.compile(
    r"^(?:"
    r"/(?:new|new-inventory|wholesale-new)/[^/]+/(20[2-3]\d)[-+_ ].+\.html?$"
    r"|/listings/new-(20[2-3]\d)-[a-z0-9]+-[^/]+-[a-hj-npr-z0-9]{17}-[^/]+/?$"
    r")",
    re.I,
)
EXCLUDED = re.compile(
    r"\b(?:used|pre[- ]?owned|cpo|certified|compare|print|share|credit|finance|"
    r"test[- ]?drive|window[- ]?sticker|carfax|autocheck|trade[- ]?in)\b", re.I
)


def detail_candidates(page: Page) -> list[dict]:
    links = page.locator("a[href]:visible").evaluate_all(r"""
        links => links.filter(a => !a.closest('header,nav,footer')).map(a => {
            const card = a.closest('article,li.vehicle-card,li[data-uuid],.vehicle-card,[data-vehicle-id]');
            const unique = card && new Set(Array.from(card.querySelectorAll('a[href]'))
                .filter(x => /^\/(?:new|new-inventory|wholesale-new)\//i.test(x.pathname)).map(x => x.pathname)).size === 1;
            return {
                url: a.href.split('#')[0],
                label: [a.innerText, a.getAttribute('aria-label'), a.querySelector('img')?.alt].join(' '),
                text: unique ? card.innerText.slice(0, 4000) : ''
            };
        })
    """)
    links.extend(extra_details(page))
    origin = urlsplit(page.url)
    candidates = {}
    for link in links:
        parsed = urlsplit(link["url"])
        if (parsed.scheme not in ("https", "http") or parsed.scheme != origin.scheme
                or parsed.netloc != origin.netloc or parsed.username is not None):
            continue
        path = unquote(parsed.path)
        match = DETAIL.fullmatch(path)
        year = next((group for group in match.groups() if group), None) if match else None
        if path.lower().startswith("/wholesale-new/") and not re.search(
            r"-[a-f0-9]{32}\.html?$", path, re.I
        ):
            continue
        if not match or path in candidates:
            continue
        text = link["text"] or link["label"]
        if EXCLUDED.search((unquote(link["url"]) + " " + link["label"]).replace("_", " ")):
            continue
        if re.search(r"\b(?:used|pre[- ]?owned|cpo)\b", text, re.I):
            continue
        stock = re.search(r"\bstock\s*(?:number|no\.?|#|:)\s*[:#]?\s*([\w-]{4,})", text, re.I)
        candidates[path] = {
            "url": link["url"], "text": text, "year": year,
            "stock_number": stock[1] if stock else "",
            "discovery_source": "detail_page",
        }
    logger.info("New detail links without card VINs: %d", len(candidates))
    return rank_available_vehicles(list(candidates.values()))


def verified_identity(candidate, evidence, inventory_url, current_url):
    target, actual = urlsplit(candidate["url"]), urlsplit(current_url)
    if (target.scheme, target.netloc, target.path) != (actual.scheme, actual.netloc, actual.path):
        return None
    vins = evidence["primary_vins"]
    if len(vins) != 1 or evidence["listing_page"] or evidence["used_vehicle"]:
        return None
    vin = vins[0]
    if not re.search(rf"\bVIN\s*(?:number|no\.?)?\s*[:#-]*\s*{vin}\b",
                     evidence["availability_text"], re.I):
        return None
    for url in (candidate["url"], current_url):
        destination = extract_destination_vins(url)
        if destination and destination != {vin}:
            return None
    heading = evidence["primary_heading"].casefold()
    year = candidate["year"]
    if not evidence["vehicle_heading"] or not re.search(rf"\b{year}\b", heading):
        return None
    if target.path.lower().startswith("/listings/new-"):
        destination_vins = extract_destination_vins(candidate["url"])
        if destination_vins != {vin}:
            return None
        # Compare the make and model before the VIN, excluding stock and trim.
        slug = unquote(target.path).casefold().split("-" + vin.lower() + "-", 1)[0]
        identity = re.findall(r"[a-z0-9]+", slug)[3:5]
        heading_words = re.findall(r"[a-z0-9]+", heading)
        if len(identity) != 2 or not all(word in heading_words for word in identity):
            return None
    else:
        # Require make and model from the detail slug, independent of the VIN.
        slug = unquote(target.path).split("/")[-1]
        words = re.findall(r"[a-z0-9]+", slug.casefold())
        make = re.findall(r"[a-z0-9]+", unquote(target.path).split("/")[-2].casefold())
        identity = words[1:len(make)+2]
        if (not make or len(identity) != len(make)+1 or identity[:-1] != make
                or not all(word in re.findall(r"[a-z0-9]+", heading) for word in identity)):
            return None
    stock = candidate["stock_number"]
    if stock and not re.search(rf"\bstock\s*(?:number|no\.?|#|:)?\s*[:#]?\s*{re.escape(stock)}\b",
                               evidence["availability_text"], re.I):
        return None
    valid, score, reasons = verify_vehicle_details(evidence, vin, inventory_url, current_url)
    evidence.update(verification_score=score, verification_reasons=reasons)
    return vin if valid else None


def discover_from_detail_links(page: Page) -> tuple[Page, dict] | None:
    inventory_url = page.url
    candidates = detail_candidates(page)
    for index, candidate in enumerate(candidates[:MAX_VEHICLE_ATTEMPTS], 1):
        try:
            logger.info("Checking new vehicle detail link %d", index)
            response = page.goto(candidate["url"], wait_until="domcontentloaded",
                                 timeout=VEHICLE_LOAD_TIMEOUT)
            if response is None or not response.ok:
                status = response.status if response else None
                logger.warning("Detail link returned HTTP %s", status)
                if status in (403, 429):
                    break
                continue
            deadline = monotonic() + 6
            while monotonic() < deadline:
                evidence = inspect_vehicle_details(page, "__NO_CARD_VIN__")
                vin = verified_identity(candidate, evidence, inventory_url, page.url)
                if vin:
                    vehicle = dict(candidate, vin=vin)
                    if not accept_vehicle_availability(vehicle, evidence, page):
                        break
                    log_vehicle_verification(page, evidence)
                    save_vehicle_screenshot(page, f"vehicle_detail_link_{index}")
                    logger.info("Verified VIN from detail page: %s", vin)
                    return page, vehicle
                page.wait_for_timeout(400)
            logger.info("Skipped detail link %d | primary VINs=%d | heading=%s | stock expected=%s",
                        index, len(evidence["primary_vins"]), evidence["primary_heading"][:100],
                        bool(candidate["stock_number"]))
        except PlaywrightError as exc:
            logger.warning("Detail link inspection failed: %s", exc)
            if page.is_closed():
                break
    return None
