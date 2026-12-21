import logging
import re


logger = logging.getLogger("dealership_automation")


AVAILABLE = "AVAILABLE"
IN_TRANSIT = "IN_TRANSIT"
UNKNOWN = "UNKNOWN"
UNAVAILABLE = "UNAVAILABLE"


UNAVAILABLE_PATTERNS = (
    r"\bnot\s+(?:currently\s+)?in[-\s]+stock\b",
    r"\b(?:status|availability)\s*:\s*(?:sold|reserved|unavailable)\b",
    r"\bsale\s+pending\b",
    r"\bpending\s+sale\b",
    r"\bsold\s+out\b",
    r"\bvehicle\s+(?:has\s+been\s+|is\s+)?sold\b",
    r"\balready\s+sold\b",
    r"\bjust\s+sold\b",
    r"\bno\s+longer\s+available\b",
    r"\bcurrently\s+unavailable\b",
    r"\bnot\s+available\b",
    r"\bout\s+of\s+stock\b",
    r"\bvehicle\s+reserved\b",
    r"\breserved\s+for\s+a\s+customer\b",
    r"\bdeposit\s+taken\b",
    r"\bdeposit\s+received\b",
    r"\bcontact\s+dealer\s+to\s+find\s+similar[-\s]+vehicles\b",
    r"\bthis\s+vehicle\s+may\s+already\s+be\s+sold\b",
    r"\bnot (?:currently )?(?:on[- ](?:the )?lot|on[- ]site|available|at (?:the )?dealership)\b",
    r"(?m)^\s*(?:sold|reserved|unavailable)\s*$",
)


IN_TRANSIT_PATTERNS = (
    r"\bin[-\s]+transit\b",
    r"\bcoming\s+soon\b",
    r"\barriving\s+soon\b",
    r"\bin\s+production\b",
    r"\bbeing\s+built\b",
    r"\bon\s+the\s+way\b",
    r"\bvehicle\s+inbound\b",
    r"\bexpected\s+arrival\b",
    r"\bfactory\s+ordered\b",
)


AVAILABLE_PATTERNS = (
    # A standalone location badge, not general dealership copy.
    r"(?m)^[ \t]*(?:location[ \t]*:[ \t]*(?:\r?\n[ \t]*)?)?at (?:the )?dealership[ \t]*\r?$",
    r"\bin[-\s]+stock\b",
    r"\bavailable\s+today\b",
    r"\bavailable\s+now\b",
    r"\bon\s+(?:the\s+)?lot\b",
    r"\bon[-\s]+site\b",
    r"\bready\s+for\s+delivery\b",
    r"\bimmediate\s+delivery\b",
    r"(?m)^\s*available\s*$",
)


AVAILABILITY_PRIORITY = {
    AVAILABLE: 0,
    IN_TRANSIT: 1,
    UNKNOWN: 2,
    UNAVAILABLE: 3,
}


def normalize_availability_text(text: str) -> str:
    """Normalize vehicle text while preserving line boundaries."""

    text = (text or "").lower()

    text = text.replace("\u00a0", " ")

    text = re.sub(
        r"[‐‑–—]",
        "-",
        text,
    )

    text = re.sub(
        r"[^\S\n]+",
        " ",
        text,
    )

    return text.strip()


def classify_vehicle_availability(
    text: str,
) -> str:
    """Determine availability from one vehicle's text."""

    normalized = normalize_availability_text(text)

    if not normalized:
        return UNKNOWN

    # A transfer disclaimer about other locations does not describe this VIN.
    normalized = re.sub(
        r"\blocations?\s+are\s+not\s+(?:currently\s+)?in\s+our\s+inventory\s+\(not in stock\)"
        r"(?=\s+but\s+can\s+be\s+made\s+available\b)",
        "locations", normalized,
    )

    # Negative evidence takes precedence.
    for pattern in UNAVAILABLE_PATTERNS:

        if re.search(pattern, normalized):
            return UNAVAILABLE

    # Future availability takes precedence over stock labels.
    for pattern in IN_TRANSIT_PATTERNS:

        if re.search(pattern, normalized):
            return IN_TRANSIT

    for pattern in AVAILABLE_PATTERNS:

        if re.search(pattern, normalized):
            return AVAILABLE

    return UNKNOWN


def get_vehicle_availability(
    vehicle: dict,
) -> str:
    """Classify an individual discovered vehicle."""

    return classify_vehicle_availability(
        vehicle.get("availability_text") or vehicle.get("text", "")
    )


def rank_available_vehicles(
    vehicles: list[dict],
) -> list[dict]:
    """Exclude unavailable vehicles and rank remaining candidates."""

    ranked = []

    for vehicle in vehicles:

        availability = get_vehicle_availability(
            vehicle
        )

        vin = vehicle.get("vin", "UNKNOWN")

        logger.info(
            "Vehicle VIN: %s | Availability: %s",
            vin,
            availability,
        )

        if availability == UNAVAILABLE:

            logger.info(
                "Skipping unavailable vehicle: %s",
                vin,
            )

            continue

        candidate = {
            **vehicle,
            "availability": availability,
        }

        ranked.append(candidate)

    ranked.sort(
        key=lambda vehicle: AVAILABILITY_PRIORITY[
            vehicle["availability"]
        ]
    )

    logger.info(
        "Total vehicles inspected: %d",
        len(vehicles),
    )

    logger.info(
        "Eligible availability candidates: %d",
        len(ranked),
    )

    logger.info(
        "Unavailable vehicles excluded: %d",
        len(vehicles) - len(ranked),
    )

    return ranked
