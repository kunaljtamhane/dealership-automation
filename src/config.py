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