import logging
import re


logger = logging.getLogger("dealership_automation")


FIELD_PATTERNS = {
    "first_name": [
        r"\bfirst name\b",
        r"\bfirstname\b",
        r"\bfname\b",
        r"\bgiven name\b",
    ],
    "last_name": [
        r"\blast name\b",
        r"\blastname\b",
        r"\blname\b",
        r"\bsurname\b",
        r"\bfamily name\b",
    ],
    "full_name": [
        r"\bfull name\b",
        r"\bfullname\b",
        r"^name$",
        r"^your name$",
    ],
    "email": [
        r"\bemail\b",
        r"\be mail\b",
        r"\bemailaddress\b",
    ],
    "phone": [
        r"\bphone\b",
        r"\btelephone\b",
        r"\bmobile\b",
        r"\bcell\b",
        r"\bphonenumber\b",
        r"\btel\b",
    ],
    "zip_code": [
        r"\bzip\b",
        r"\bzipcode\b",
        r"\bpostal code\b",
        r"\bpostalcode\b",
    ],
    "message": [
        r"\bmessage\b",
        r"\bcomments?\b",
        r"\bquestions?\b",
        r"\binquiry\b",
        r"\badditional information\b",
        r"\bhow can we help\b",
        r"\bhow may we help\b",
        r"\bhow can we assist\b",
        r"\bhow may we assist\b",
        r"\bwhat can we help you with\b",
        r"\btell us more\b",
        r"\byour inquiry\b",
        r"\byour request\b",
        r"\badditional details\b",
    ],
}


AUTOCOMPLETE_MAPPING = {
    "given-name": "first_name",
    "family-name": "last_name",
    "name": "full_name",
    "email": "email",
    "tel": "phone",
    "postal-code": "zip_code",
}


IGNORED_TYPES = {
    "hidden",
    "checkbox",
    "radio",
    "submit",
    "button",
    "reset",
    "password",
    "file",
    "image",
}


def normalize_text(value: str) -> str:
    """Normalize field metadata for matching."""

    value = value or ""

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


def classify_field(field: dict) -> str | None:
    """Identify the purpose of an individual field."""

    field_type = (field.get("type") or "").lower()
    tag = (field.get("tag") or "").lower()

    if field.get("disabled"):
        return None

    if field_type in IGNORED_TYPES:
        return None

    # Classify contact preference dropdowns.
    if tag == "select" and field_type == "select-one":

        attributes = [
            "label",
            "aria_label",
            "labelled_by",
            "placeholder",
            "name",
            "id",
        ]

        contact_patterns = [
            r"\bpreferred method of contact\b",
            r"\bpreferred contact method\b",
            r"\bcontact preference\b",
            r"\bcontact method\b",
            r"\bpreferred contact\b",
            r"\bhow should we contact you\b",
            r"\bbest way to contact\b",
        ]

        for attribute in attributes:

            value = normalize_text(
                field.get(attribute, "")
            )

            if any(
                re.search(pattern, value)
                for pattern in contact_patterns
            ):
                return "contact_method"

        return None
    
    if tag not in {"input", "textarea"}:
        return None

    if field_type not in {
        "",
        "text",
        "email",
        "tel",
        "number",
        "textarea",
    }:
        return None

    autocomplete = (
        field.get("autocomplete") or ""
    ).lower().split()

    evidence = set()

    for token in autocomplete:
        if token in AUTOCOMPLETE_MAPPING:
            evidence.add(
                AUTOCOMPLETE_MAPPING[token]
            )

    if field_type == "email":
        evidence.add("email")

    # Some postal-code inputs use tel to request a numeric keypad.
    # Keep independent phone labels and autocomplete tokens as conflicts.
    if field_type == "tel" and "postal-code" not in autocomplete:
        evidence.add("phone")

    attributes = [
        "label",
        "aria_label",
        "labelled_by",
        "placeholder",
        "name",
        "id",
    ]

    for attribute in attributes:

        value = normalize_text(
            field.get(attribute, "")
        )

        if not value:
            continue

        for field_name, patterns in FIELD_PATTERNS.items():

            if any(
                re.search(pattern, value)
                for pattern in patterns
            ):
                evidence.add(field_name)

    # Prefer specific name fields over generic names.
    if evidence & {"first_name", "last_name"}:
        evidence.discard("full_name")

    # Avoid guessing when metadata conflicts.
    if len(evidence) != 1:
        return None

    return next(iter(evidence))


def map_form_fields(form: dict) -> dict:
    """Map discovered fields without modifying the page."""

    mapped = {}
    unmapped = []
    ambiguous = {}
    ignored = []

    options = [f for f in form.get("fields", []) if f.get("contact_choice")]
    use_email = (len(options) == 2 and {f["contact_choice"] for f in options} == {"email", "phone"}
                 and len({f["name"] for f in options}) == 1
                 and all(f["required"] and not f.get("optional_by") for f in options))

    for index, field in enumerate(
        form.get("fields", [])
    ):

        entry = {
            "index": index,
            "field": field,
        }

        field_type = (
            field.get("type") or ""
        ).lower()

        if use_email and field.get("contact_choice"):
            if field["contact_choice"] == "phone":
                continue
            classification = "contact_method"
        elif (
            field.get("disabled")
            or field_type in IGNORED_TYPES
        ):
            ignored.append(entry)
            continue

        else:
            classification = classify_field(field)

        if classification is None:
            unmapped.append(entry)
            continue

        if classification in ambiguous:
            ambiguous[classification].append(entry)
            continue

        if classification in mapped:
            ambiguous[classification] = [
                mapped.pop(classification),
                entry,
            ]
            continue

        mapped[classification] = entry

    return {
        "mapped": mapped,
        "unmapped": unmapped,
        "ambiguous": ambiguous,
        "ignored": ignored,
    }


def display_mapping_diagnostics(mapping: dict) -> None:
    """Display field mapping results."""

    logger.info("=" * 65)
    logger.info("FORM FIELD MAPPING")
    logger.info("=" * 65)

    for name, entry in mapping["mapped"].items():

        field = entry["field"]

        logger.info(
            "Mapped: %s | Index: %d | Required: %s",
            name,
            entry["index"],
            field.get("required", False),
        )

    for entry in mapping["unmapped"]:

        field = entry["field"]

        logger.warning(
            "Unmapped field | Index: %d | "
            "Label: %s | Placeholder: %s | Required: %s",
            entry["index"],
            field.get("label", ""),
            field.get("placeholder", ""),
            field.get("required", False),
        )

    for name, entries in mapping["ambiguous"].items():

        logger.warning(
            "Ambiguous mapping: %s | Candidates: %d",
            name,
            len(entries),
        )

    logger.info("-" * 65)
    logger.info("Mapped fields: %d", len(mapping["mapped"]))
    logger.info("Unmapped fields: %d", len(mapping["unmapped"]))
    logger.info("Ambiguous mappings: %d", len(mapping["ambiguous"]))
    logger.info("Ignored fields: %d", len(mapping["ignored"]))
    logger.info("=" * 65)