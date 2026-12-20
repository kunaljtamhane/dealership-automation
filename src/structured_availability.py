"""VIN-scoped inventory evidence for a verified vehicle detail page."""
import json
import logging
import re

from playwright.sync_api import Error as PlaywrightError

from src.vehicle_availability import AVAILABLE, IN_TRANSIT, UNAVAILABLE, UNKNOWN

logger = logging.getLogger("dealership_automation")
VIN = re.compile(r"[A-HJ-NPR-Z0-9]{17}")
STATUSES = {
    "instock": AVAILABLE, "available": AVAILABLE, "availabletoday": AVAILABLE,
    "onlot": AVAILABLE, "atdealership": AVAILABLE,
    "intransit": IN_TRANSIT, "inbound": IN_TRANSIT, "inproduction": IN_TRANSIT,
    "outofstock": UNAVAILABLE, "soldout": UNAVAILABLE, "discontinued": UNAVAILABLE,
    "sold": UNAVAILABLE, "salepending": UNAVAILABLE, "reserved": UNAVAILABLE,
    "unavailable": UNAVAILABLE,
}


def _term(value):
    if isinstance(value, dict):
        value = value.get("@id", value.get("@value"))
    if not isinstance(value, str):
        return ""
    return re.sub(r"^https?://schema\.org/", "", value.strip().lower()).rstrip("/")


def _status(value):
    return STATUSES.get(re.sub(r"[-_ ]", "", _term(value)), UNKNOWN)


def _list(value):
    return value if isinstance(value, list) else [value]


def _ids(node):
    return {str(v).strip().upper() for k in ("vehicleIdentificationNumber", "vin")
            for v in _list(node.get(k, []))}


def _json_statuses(payload, vin):
    # Follow embedded objects, never remote contexts or unscoped offer references.
    stack = [payload]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
            continue
        if not isinstance(node, dict):
            continue
        stack.extend(node.values())
        if _ids(node) != {vin}:
            continue
        types = {_term(t) for t in _list(node.get("@type"))}
        if not types.intersection({"car", "vehicle", "product", "motorcycle", "individualproduct"}):
            continue
        for offer in [node, *_list(node.get("offers"))]:
            if not isinstance(offer, dict) or _ids(offer) - {vin}:
                continue
            if offer is not node and "itemOffered" in offer:
                item = offer["itemOffered"]
                if not isinstance(item, dict) or _ids(item) != {vin}:
                    continue
            for value in _list(offer.get("availability")):
                result = _status(value)
                if result != UNKNOWN:
                    yield result


def read_signals(page, vin):
    """Read small, explicit status fields. No network calls or page actions."""
    if page is None or not VIN.fullmatch(vin):
        return {}
    try:
        data = page.evaluate(r"""
        vin => {
            const scripts = [];
            let budget = 2000000;
            for (const script of document.querySelectorAll('script[type="application/ld+json" i]')) {
                const text = script.textContent || '';
                if (text.length > 500000 || text.length > budget || !text.toUpperCase().includes(vin)) continue;
                budget -= text.length;
                scripts.push(text);
            }
            const values = [];
            const owner = '[data-vin],[itemscope][itemtype*="schema.org/Car"],[itemscope][itemtype*="schema.org/Vehicle"],[itemscope][itemtype*="schema.org/Product"]';
            const field = '[itemprop="vehicleIdentificationNumber"],[itemprop="availability"],[data-availability],[data-stock-status],[data-vehicle-status],.vehicle-status,.availability-badge';
            for (const scope of document.querySelectorAll(owner)) {
                const ids = new Set();
                const statuses = [];
                if (scope.dataset.vin) ids.add(scope.dataset.vin.trim().toUpperCase());
                for (const el of [scope, ...scope.querySelectorAll(field)]) {
                    if (el.closest(owner) !== scope) continue;
                    const prop = el.getAttribute('itemprop');
                    if (prop === 'vehicleIdentificationNumber') {
                        ids.add((el.getAttribute('content') || el.textContent).trim().toUpperCase());
                        continue;
                    }
                    if (prop === 'availability') {
                        statuses.push(el.getAttribute('content') || el.getAttribute('href') || el.innerText);
                    }
                    for (const key of ['availability', 'stockStatus', 'vehicleStatus']) {
                        if (el.dataset[key]) statuses.push(el.dataset[key]);
                    }
                    if (el.matches('.vehicle-status,.availability-badge') && el.getClientRects().length &&
                        getComputedStyle(el).visibility === 'visible') statuses.push(el.innerText);
                }
                if (ids.size === 1 && ids.has(vin)) values.push(...statuses);
            }
            return {scripts, values: values.filter(s => s && s.length <= 100)};
        }
        """, vin)
    except PlaywrightError:
        logger.warning("Structured availability inspection unavailable")
        return {}
    signals = {}
    for raw in data["scripts"]:
        try:
            for status in _json_statuses(json.loads(raw), vin):
                signals.setdefault("JSON_LD", set()).add(status)
        except (ValueError, RecursionError):
            continue
    for raw in data["values"]:
        status = _status(raw)
        if status != UNKNOWN:
            signals.setdefault("HTML", set()).add(status)
    return signals


def summarize(card, detail, signals):
    """Report agreement, not a probability or guarantee of physical stock."""
    evidence = {key: set(values) for key, values in signals.items() if values}
    for key, status in (("CARD", card), ("DETAIL", detail)):
        if status in (AVAILABLE, IN_TRANSIT, UNAVAILABLE):
            evidence[key] = {status}
    values = set().union(*evidence.values())
    if not values:
        return UNKNOWN, "NONE", "NONE"
    if len(values) > 1:
        return (UNAVAILABLE if UNAVAILABLE in values else UNKNOWN), "CONFLICT", "CONFLICT"
    source = "BOTH" if set(evidence) == {"CARD", "DETAIL"} else "+".join(sorted(evidence))
    return values.pop(), source, "CORROBORATED" if len(evidence) > 1 else "SINGLE"
