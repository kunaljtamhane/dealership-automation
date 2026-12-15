from contextlib import contextmanager
from typing import Iterator

from playwright.sync_api import Page, sync_playwright

from src.config import (
    HEADLESS,
    VIEWPORT_WIDTH,
    VIEWPORT_HEIGHT,
    DEFAULT_TIMEOUT,
    NAVIGATION_TIMEOUT,
)


@contextmanager
def create_browser(headless: bool = HEADLESS) -> Iterator[Page]:
    """Launch Chromium and provide a configured browser page."""

    with sync_playwright() as playwright:

        browser = playwright.chromium.launch(
            headless=headless,
        )

        try:
            context = browser.new_context(
                viewport={
                    "width": VIEWPORT_WIDTH,
                    "height": VIEWPORT_HEIGHT,
                },
            )

            try:
                page = context.new_page()

                page.set_default_timeout(DEFAULT_TIMEOUT)

                page.set_default_navigation_timeout(
                    NAVIGATION_TIMEOUT
                )

                yield page

            finally:
                context.close()

        finally:
            browser.close()