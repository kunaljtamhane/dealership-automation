import logging
from contextlib import contextmanager
from typing import Iterator
from time import monotonic

from playwright.sync_api import Page, TimeoutError as BrowserTimeout, sync_playwright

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


def open_document(page: Page, url: str, timeout: int = NAVIGATION_TIMEOUT):
    """Keep a committed response if slow scripts delay DOMContentLoaded."""

    deadline = monotonic() + timeout / 1000

    def remaining_ms():
        # Playwright interprets zero as an unlimited wait.
        return max(1, int((deadline - monotonic()) * 1000))

    response = page.goto(url, wait_until="commit", timeout=timeout)
    if response is None or not response.ok:
        return response
    try:
        page.wait_for_load_state("domcontentloaded", timeout=min(remaining_ms(), 8000))
    except BrowserTimeout:
        # Require actual rendered content before handing off to stage-specific checks.
        page.locator("body").wait_for(state="visible", timeout=remaining_ms())
        logging.getLogger("dealership_automation").info(
            "Document committed with slow scripts. Checking rendered content"
        )
    return response
