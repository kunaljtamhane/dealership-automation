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
]

INQUIRY_SOURCE = (
    r"^\s*(?:"
    + "|".join(INQUIRY_PATTERNS)
    + r")\s*[!?]?\s*$"
)