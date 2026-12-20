import re

from urllib.parse import (
    unquote,
    urlparse,
    parse_qs,
)


MIN_VEHICLE_SCORE = 70


VIN_PATTERN = re.compile(
    r"(?<![A-Z0-9])[A-HJ-NPR-Z0-9]{17}(?![A-Z0-9])",
    re.IGNORECASE,
)


def extract_vins(value: str) -> set[str]:
    """Extract VIN-shaped identifiers from text or URLs."""

    matches = VIN_PATTERN.findall(
        unquote(value or "").upper()
    )

    return {
        vin
        for vin in matches
        if any(char.isdigit() for char in vin)
        and any(char.isalpha() for char in vin)
    }


def url_contains_vin(url: str, vin: str) -> bool:
    """Check whether a URL contains the selected VIN."""

    return vin.upper() in extract_vins(url)


def extract_destination_vins(url: str) -> set[str]:
    """Extract vehicle identifiers from destination URLs."""

    parsed = urlparse(url)

    vins = extract_vins(parsed.path)

    query = parse_qs(parsed.query)

    for key, values in query.items():

        if key.lower() in {
            "vin",
            "vehiclevin",
            "vehicle_vin",
        }:

            for value in values:
                vins.update(extract_vins(value))

    return vins


def verify_vehicle_details(
    evidence: dict,
    selected_vin: str,
    inventory_url: str,
    current_url: str,
) -> tuple[bool, int, list[str]]:
    """Verify a vehicle details page using multiple signals."""

    selected_vin = selected_vin.upper().strip()

    score = 0
    reasons = []

    if not VIN_PATTERN.fullmatch(selected_vin):
        return False, 0, ["Invalid selected VIN"]

    destination_vins = extract_destination_vins(
        current_url
    )

    primary_vins = {
        vin.upper()
        for vin in evidence.get("primary_vins", [])
    }

    visible_vins = {
        vin.upper()
        for vin in evidence.get("visible_vins", [])
    }

    url_changed = (
        current_url.rstrip("/")
        != inventory_url.rstrip("/")
    )

    vehicle_dialog = evidence.get(
        "vehicle_dialog",
        False,
    )

    detail_signals = evidence.get(
        "detail_signals",
        0,
    )

    inquiry_controls = evidence.get(
        "inquiry_controls",
        [],
    )

    vehicle_heading = evidence.get(
        "vehicle_heading",
        False,
    )

    # Reject an explicit destination VIN mismatch.
    if (
        destination_vins
        and selected_vin not in destination_vins
    ):
        return False, 0, [
            "Destination URL contains a different VIN"
        ]

    # Reject a conflicting primary vehicle identity.
    if (
        primary_vins
        and selected_vin not in primary_vins
    ):
        return False, 0, [
            "Primary vehicle VIN does not match"
        ]

    # Reject known inventory listing pages.
    if (
        evidence.get("listing_page", False)
        and not vehicle_dialog
    ):
        return False, 0, [
            "Inventory listing page still displayed"
        ]

    # Reject explicitly used vehicles.
    if evidence.get("used_vehicle", False):
        return False, 0, [
            "Used vehicle detected"
        ]

    # Determine whether the selected vehicle is identifiable.
    vin_in_url = selected_vin in destination_vins

    vin_in_primary = (
        selected_vin in primary_vins
        and len(primary_vins) == 1
    )

    single_visible_match = (
        visible_vins == {selected_vin}
    )

    if not (
        vin_in_url
        or vin_in_primary
        or single_visible_match
    ):
        return False, 0, [
            "Unable to establish primary vehicle identity"
        ]

    # Strong identity signals.
    if vin_in_url:
        score += 50
        reasons.append(
            "Selected VIN in destination URL +50"
        )

    if vin_in_primary:
        score += 40
        reasons.append(
            "Selected VIN in primary content +40"
        )

    elif single_visible_match:
        score += 30
        reasons.append(
            "Single matching visible VIN +30"
        )

    # Navigation evidence.
    if url_changed:
        score += 20
        reasons.append("Destination URL changed +20")

    if vehicle_dialog:
        score += 20
        reasons.append(
            "Vehicle-specific dialog detected +20"
        )

    # Page content evidence.
    if vehicle_heading:
        score += 20
        reasons.append(
            "Vehicle-specific heading +20"
        )

    if detail_signals >= 2:
        score += 20
        reasons.append(
            "Multiple vehicle specifications +20"
        )

    elif detail_signals == 1:
        score += 10
        reasons.append(
            "Vehicle specification detected +10"
        )

    if inquiry_controls:
        score += 15
        reasons.append(
            "Vehicle inquiry controls detected +15"
        )

    if len(visible_vins) > 1:
        reasons.append(
            "Additional vehicle VINs detected"
        )

    # Require supporting content before accepting the page.
    has_detail_content = (
        detail_signals >= 2
        or (
            vehicle_heading
            and bool(inquiry_controls)
        )
    )

    if not has_detail_content:
        reasons.append(
            "Insufficient vehicle-specific content"
        )
        return False, score, reasons

    # Avoid accepting an expanded listing card as a details page.
    has_transition = (
        url_changed
        or vehicle_dialog
        or (
            vin_in_primary
            and len(visible_vins) == 1
            and vehicle_heading
            and detail_signals >= 3
        )
    )

    if not has_transition:
        reasons.append(
            "No verified transition to vehicle details"
        )
        return False, score, reasons

    verified = score >= MIN_VEHICLE_SCORE

    if not verified:
        reasons.append(
            "Verification score below minimum threshold"
        )

    return verified, score, reasons