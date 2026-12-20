import re

from urllib.parse import (
    parse_qs,
    unquote,
    urlparse,
)


CONDITION_KEYS = {
    "type",
    "condition",
    "vehiclecondition",
    "vehicletype",
    "inventorytype",
    "status",
    "conditiontype",
    "vehicle_condition",
    "inventory_type",
}


NEW_URL_PATTERNS = [
    r"\bnew\b",
    r"\bsearchnew\b",
    r"\bnewinventory\b",
    r"\bnewvehicles?\b",
    r"\bnewcars?\b",
    r"\bnewtrucks?\b",
    r"\bnewsuvs?\b",
    r"\bshopnew\b",
    r"\bviewnew\b",
]


USED_URL_PATTERNS = [
    r"\bused\b",
    r"\bpreowned\b",
    r"\bpre owned\b",
    r"\bcertified\b",
    r"\bcpo\b",
    r"\bsearchused\b",
    r"\busedinventory\b",
    r"\busedvehicles?\b",
    r"\busedcars?\b",
    r"\bsearchpreowned\b",
]


def normalize_condition_text(value: str) -> str:
    """Normalize URL and condition text."""

    value = unquote(value or "")

    value = re.sub(
        r"([a-z])([A-Z])",
        r"\1 \2",
        value,
    )

    value = value.lower()

    value = re.sub(
        r"[^a-z0-9]+",
        " ",
        value,
    )

    return " ".join(value.split())


def extract_condition_values(url: str) -> set[str]:
    """Extract explicit inventory condition parameters."""

    parsed = urlparse(url)

    query = parse_qs(parsed.query)

    values = set()

    for key, parameters in query.items():

        if key.lower() not in CONDITION_KEYS:
            continue

        for parameter in parameters:

            for part in re.split(r"[,|]", parameter):

                normalized = normalize_condition_text(
                    part
                )

                if normalized:
                    values.add(normalized)

    return values


def classify_inventory_condition(
    url: str,
    link_text: str = "",
    headings: str = "",
    new_vehicle_signal: bool = False,
) -> tuple[str, list[str]]:
    """Classify inventory as new, used, mixed or unknown."""

    parsed = urlparse(url)

    path = normalize_condition_text(parsed.path)

    label = normalize_condition_text(link_text)

    heading = normalize_condition_text(headings)

    conditions = extract_condition_values(url)

    reasons = []

    new_score = 0
    used_score = 0

    # Explicit URL query conditions.
    if conditions.intersection(
        {"new", "new vehicles", "new cars"}
    ):
        new_score += 100
        reasons.append("Explicit new condition")

    if conditions.intersection(
        {
            "used",
            "preowned",
            "pre owned",
            "certified",
            "cpo",
        }
    ):
        used_score += 100
        reasons.append("Explicit used condition")

    # Recognize URL path patterns.
    if any(
        re.search(pattern, path)
        for pattern in NEW_URL_PATTERNS
    ):
        new_score += 60
        reasons.append("New inventory URL pattern")

    if any(
        re.search(pattern, path)
        for pattern in USED_URL_PATTERNS
    ):
        used_score += 60
        reasons.append("Used inventory URL pattern")

    # Original navigation link context.
    if re.search(r"\bnew\b", label):
        new_score += 25
        reasons.append("New navigation label")

    if re.search(
        r"\b(used|pre owned|preowned|cpo|certified)\b",
        label,
    ):
        used_score += 25
        reasons.append("Used navigation label")

    # Page heading context.
    if re.search(
        r"\bnew\s+(?:matching\s+)?"
        r"(vehicles?|cars?|inventory|trucks?|suvs?)\b",
        heading,
    ):
        new_score += 40
        reasons.append("New inventory heading")

    if re.search(
        r"\b(used|pre owned|preowned|certified)"
        r"\s+(?:matching\s+)?"
        r"(vehicles?|cars?|inventory|trucks?|suvs?)\b",
        heading,
    ):
        used_score += 40
        reasons.append("Used inventory heading")

    # Additional evidence from the inventory inspector.
    if new_vehicle_signal:
        new_score += 20
        reasons.append("New vehicle content")

    # Reject contradictory inventory evidence.
    if new_score >= 40 and used_score >= 40:
        return "mixed", reasons

    if used_score >= 40:
        return "used", reasons

    if new_score >= 40:
        return "new", reasons

    return "unknown", reasons