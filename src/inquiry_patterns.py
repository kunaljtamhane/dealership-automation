from urllib.parse import urlsplit
import re

# Ordered from highest to lowest priority.
INQUIRY_PATTERNS = [
    r"confirm availability",
    r"check availability",
    r"request more information",
    r"request information",
    r"get more information",
    r"request more info",
    r"get more info",
    r"i(?:['’]m| am)\s+interested(?:\s+in\s+this\s+vehicle)?",
    r"contact dealer",
    r"contact the dealer",
    r"inquire now",
    r"ask a question",
    r"vehicle inquiry",
    r"request a quote",
    r"get\s+e[-\s]?price",
    r"get\s+(?:(?:my|your|the)\s+)?out[-\s‑–]+the[-\s‑–]+door\s+price",
    r"get internet price",
    r"get today['’]s price",
    r"unlock price",
    r"request price",
    r"get best price",
    r"get your price",
    r"get my price",
    r"get\s+the\s+(?:[a-z0-9&'’-]+\s+){1,4}price",
    r"request best price",
    r"get a quote",
    r"make an inquiry",
    r"send an inquiry",
    r"request lower price",
]

INQUIRY_SOURCE = (
    r"^\s*(?:"
    + "|".join(INQUIRY_PATTERNS)
    + r")\s*[!?]?\s*$"
)


# A dealer-branded price is a fallback only when its name matches the site.
BRANDED_PRICE = r"get\s+(?:your\s+)?([a-z0-9&'’-]+(?:\s+[a-z0-9&'’-]+){0,3})\s+price"


def matches_dealer_price(label: str, url: str) -> bool:
    match = re.fullmatch(r"\s*" + BRANDED_PRICE + r"\s*[!?]?\s*", label, re.I)
    if not match:
        return False
    name = re.sub(r"[^a-z0-9]", "", match[1].lower())
    hostname = urlsplit(url).hostname or ""
    domain = hostname.split(".")[-2] if "." in hostname else ""
    return len(name) >= 4 and re.sub(r"[^a-z0-9]", "", domain).startswith(name)
