import logging
import re

from urllib.parse import urlparse

from playwright.sync_api import (
    Page,
    TimeoutError as PlaywrightTimeoutError,
)

from src.config import (
    CONTENT_TIMEOUT,
    POPUP_TIMEOUT,
    POPUP_DISCOVERY_TIMEOUT,
    MAX_POPUP_DISMISSALS,
    MAX_LINKS_TO_DISPLAY,
)


logger = logging.getLogger("dealership_automation")


def wait_for_homepage(page: Page) -> None:
    """Wait for the homepage body and navigation content."""

    logger.info("Waiting for homepage content")

    page.locator("body").wait_for(
        state="visible",
        timeout=CONTENT_TIMEOUT,
    )

    try:
        page.locator("a[href]").first.wait_for(
            state="attached",
            timeout=CONTENT_TIMEOUT,
        )

        logger.info("Homepage links detected")

    except PlaywrightTimeoutError:
        logger.warning(
            "No standard navigation links detected"
        )


def dismiss_popups(page: Page) -> int:
    """Dismiss common nonessential dialogs and cookie banners."""

    logger.info("Checking for common popups")

    dismissed_count = 0

    popup_containers = page.locator(
        '[role="dialog"]:visible, '
        '[aria-modal="true"]:visible, '
        'dialog[open]:visible, '
        '[id*="cookie" i]:visible, '
        '[class*="cookie" i]:visible, '
        '[class*="modal" i]:visible, '
        '[class*="popup" i]:visible'
    )

    dismiss_pattern = re.compile(
        r"^(reject all|reject all cookies|"
        r"decline|decline all|"
        r"necessary only|"
        r"continue without accepting|"
        r"no thanks|no, thanks|"
        r"not now|maybe later|"
        r"close|close dialog|"
        r"close popup|dismiss|×|✕)$",
        re.IGNORECASE,
    )

    try:
        popup_containers.first.wait_for(
            state="visible",
            timeout=POPUP_DISCOVERY_TIMEOUT,
        )

    except PlaywrightTimeoutError:
        logger.info("No common popups detected")
        return 0

    for _ in range(MAX_POPUP_DISMISSALS):

        clicked = False

        buttons = popup_containers.get_by_role(
            "button",
            name=dismiss_pattern,
        )

        for button in buttons.all():

            try:
                if not button.is_visible():
                    continue

                button_text = (
                    button.get_attribute("aria-label")
                    or button.inner_text()
                    or "Close button"
                )

                button.click(timeout=POPUP_TIMEOUT)

                logger.info(
                    "Clicked popup dismissal button: %s",
                    button_text.strip(),
                )

                dismissed_count += 1
                clicked = True
                break

            except PlaywrightTimeoutError:
                logger.debug(
                    "Popup button was not actionable"
                )

        if not clicked:
            break

    logger.info(
        "Total popup dismissal clicks: %d",
        dismissed_count,
    )

    return dismissed_count


def extract_links(page: Page) -> list[dict]:
    """Extract and deduplicate HTTP links from the homepage."""

    logger.info("Extracting homepage links")

    raw_links = page.locator("a[href]").evaluate_all(
        """
        elements => elements.map(element => ({
            text: (element.textContent || "").trim(),
            href: element.href,
            aria_label: element.getAttribute("aria-label") || "",
            title: element.getAttribute("title") || "",
            in_navigation: Boolean(
                element.closest(
                    'nav, header, [role="navigation"]'
                )
            )
        }))
        """
    )

    unique_links = {}

    for link in raw_links:

        href = link.get("href")

        if not isinstance(href, str):
            continue

        href = href.strip()

        if not href:
            continue

        try:
            parsed_url = urlparse(href)

            if parsed_url.scheme not in ("http", "https"):
                continue

            if not parsed_url.hostname:
                continue

        except ValueError:
            continue

        text = " ".join(link["text"].split())

        aria_label = " ".join(
            link["aria_label"].split()
        )

        title = " ".join(link["title"].split())

        label = text or aria_label or title

        candidate = {
            "text": label,
            "href": href,
            "aria_label": aria_label,
            "title": title,
            "in_navigation": link["in_navigation"],
        }

        existing = unique_links.get(href)

        if existing is None:
            unique_links[href] = candidate

        else:
            existing["in_navigation"] = (
                existing["in_navigation"]
                or candidate["in_navigation"]
            )

            if not existing["text"] and label:
                existing["text"] = label

            if not existing["aria_label"]:
                existing["aria_label"] = aria_label

            if not existing["title"]:
                existing["title"] = title

    links = list(unique_links.values())

    logger.info(
        "Total HTML links found: %d",
        len(raw_links),
    )

    logger.info(
        "Unique HTTP links found: %d",
        len(links),
    )

    return links


def display_links(links: list[dict]) -> None:
    """Display a preview of discovered homepage links."""

    logger.info("-" * 60)
    logger.info("DISCOVERED HOMEPAGE LINKS")
    logger.info("-" * 60)

    if not links:
        logger.warning("No links available")
        return

    for index, link in enumerate(
        links[:MAX_LINKS_TO_DISPLAY],
        start=1,
    ):

        label = link["text"] or "[No text]"

        location = (
            "NAV"
            if link["in_navigation"]
            else "PAGE"
        )

        logger.info(
            "%02d | %-4s | %s",
            index,
            location,
            label[:100],
        )

        logger.info("     %s", link["href"])

    remaining = len(links) - MAX_LINKS_TO_DISPLAY

    if remaining > 0:
        logger.info(
            "... and %d additional links",
            remaining,
        )

    logger.info("-" * 60)


def analyze_homepage(page: Page) -> list[dict]:
    """Prepare the homepage and discover navigation links."""

    logger.info("Starting homepage analysis")

    wait_for_homepage(page)

    dismiss_popups(page)

    links = extract_links(page)

    display_links(links)

    logger.info("Homepage analysis completed")

    return links


def access_denied(page: Page) -> bool:
    """Some hosts return a denial document with HTTP 200."""
    # Resolve the body again if a client-side redirect replaces the document.
    text = page.locator("body").inner_text(timeout=CONTENT_TIMEOUT).strip()
    return bool(
        re.match(r"access denied\b", text, re.I)
        and re.search(r"permission|reference #|not authorized", text, re.I)
        and not page.locator("nav a[href]").count()
    )

def parked_domain(page: Page, homepage: str) -> bool:
    """Use the requested host and explicit sale text, never provider-specific URLs."""
    host = (urlparse(homepage).hostname or "").removeprefix("www.")
    if not host:
        return False
    text = page.title() + " " + page.locator("body").inner_text(timeout=CONTENT_TIMEOUT)[:800]
    normalized = " ".join(text.split())
    return bool(re.search(
        rf"(?<![\w.-])(?:www\.)?{re.escape(host)}\s+(?:is (?:listed )?for sale|"
        r"is available for purchase|may be for sale)\b", normalized, re.I
    ))
