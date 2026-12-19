from pathlib import Path


# Project directories
BASE_DIR = Path(__file__).resolve().parent.parent

SCREENSHOTS_DIR = BASE_DIR / "screenshots"
LOGS_DIR = BASE_DIR / "logs"


# Browser settings
HEADLESS = False

VIEWPORT_WIDTH = 1440
VIEWPORT_HEIGHT = 900


# Timeouts in milliseconds
DEFAULT_TIMEOUT = 10_000
NAVIGATION_TIMEOUT = 45_000

# Homepage analysis settings
CONTENT_TIMEOUT = 10_000
POPUP_TIMEOUT = 1_500
POPUP_DISCOVERY_TIMEOUT = 2_000

# Maximum number of popup dismissals per page
MAX_POPUP_DISMISSALS = 4

# Maximum navigation links displayed in console
MAX_LINKS_TO_DISPLAY = 30

# Inventory discovery settings
MIN_INVENTORY_SCORE = 40
MAX_INVENTORY_CANDIDATES = 5

# Inventory navigation settings
INVENTORY_LOAD_TIMEOUT = 20_000
INVENTORY_NAVIGATION_TIMEOUT = 30_000

# Maximum inventory destinations to attempt
MAX_INVENTORY_ATTEMPTS = 5

# Vehicle navigation settings
VEHICLE_LOAD_TIMEOUT = 20_000
VEHICLE_CLICK_TIMEOUT = 5_000
MAX_VEHICLE_ATTEMPTS = 3

# Inquiry form discovery settings
FORM_LOAD_TIMEOUT = 15_000
FORM_CLICK_TIMEOUT = 10_000