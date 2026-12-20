import logging
import re

from datetime import datetime
from time import monotonic

from playwright.sync_api import (
    Page,
    Locator,
    Error as PlaywrightError,
)

from src.config import (
    FORM_LOAD_TIMEOUT,
    FORM_CLICK_TIMEOUT,
    SCREENSHOTS_DIR,
)

from src.vehicle_navigation import dismiss_cookie_notice
from src.inquiry_patterns import (
    BRANDED_PRICE,
    INQUIRY_PATTERNS,
    INQUIRY_SOURCE,
    matches_dealer_price,
)

logger = logging.getLogger("dealership_automation")



def _blocked_reason(control: Locator) -> str:
    return control.evaluate(
        r"""
        el => {
            const href = (el.getAttribute("href") || "").trim();
            if (href && !/^https?:$/i.test(new URL(href, document.baseURI).protocol))
                return "non-web link";
            if (el.closest("footer, [role=contentinfo]")) return "footer";
            if (el.matches(":disabled") || el.closest('[aria-disabled=true], [inert]'))
                return "disabled";
            const type = (el.getAttribute("type") || "").toLowerCase();
            if (["submit", "image", "reset"].includes(type) ||
                (el.form && ["submit", "image", "reset"].includes(el.type)) ||
                (el.closest("form") && el.tagName === "BUTTON" && type !== "button"))
                return "form action";
            return "";
        }
        """, timeout=1500
    )


def _visible_text_candidates(page: Page) -> list[tuple[str, Locator]]:
    """Handle anchors without href and buttons with decorative icons."""
    expression = re.compile(rf"(?:{INQUIRY_SOURCE}|^\s*{BRANDED_PRICE}\s*[!?]?\s*$)", re.I)
    controls = page.locator('a, button, [role="button"], [role="link"]').filter(
        has_text=expression
    )
    results = []
    for control in controls.all():
        try:
            if not control.is_visible():
                continue
            label = " ".join(control.inner_text(timeout=1500).split())
            if not (re.fullmatch(INQUIRY_SOURCE, label, re.I)
                    or matches_dealer_price(label, page.url)):
                continue
            aria = control.get_attribute("aria-label", timeout=1500) or ""
            reason = _blocked_reason(control)
            if aria and " ".join(aria.split()).casefold() != label.casefold():
                reason = "conflicting aria-label"
            if control.get_attribute("aria-labelledby", timeout=1500):
                reason = "separate accessible label"
            if reason:
                logger.info("Skipped inquiry text %s (%s)", label, reason)
                continue
            logger.info("Matched inquiry by visible text: %s", label)
            results.append((label, control))
        except PlaywrightError:
            continue
    # Match the role-based search priority even when pricing appears first in the DOM.
    def priority(candidate: tuple[str, Locator]) -> int:
        label = candidate[0].rstrip("!?").rstrip()
        for rank, pattern in enumerate(INQUIRY_PATTERNS):
            if re.fullmatch(pattern, label, re.I):
                return rank
        return len(INQUIRY_PATTERNS)

    return sorted(results, key=priority)


def discover_inquiry_controls(
    page: Page,
) -> list[tuple[str, Locator]]:
    """Find visible vehicle inquiry controls."""

    logger.info("Discovering inquiry controls")

    candidates = []

    for pattern in [*INQUIRY_PATTERNS, BRANDED_PRICE]:

        expression = re.compile(
            rf"^\s*(?:{pattern})\s*[!?]?\s*$",
            re.IGNORECASE,
        )

        for role in ("button", "link"):

            matches = page.get_by_role(
                role,
                name=expression,
            )

            for control in matches.all():

                try:
                    if not control.is_visible():
                        continue

                    if _blocked_reason(control):
                        continue

                    label = (
                        control.get_attribute("aria-label")
                        or control.inner_text()
                        or pattern
                    ).strip()

                    if pattern == BRANDED_PRICE:
                        if candidates and any(
                            text.casefold() == label.casefold() for text, _ in candidates
                        ):
                            continue
                        if not matches_dealer_price(label, page.url):
                            continue

                    candidates.append(
                        (label, control)
                    )

                except PlaywrightError:
                    continue

    if not candidates:
        candidates = _visible_text_candidates(page)

    logger.info(
        "Inquiry controls discovered: %d",
        len(candidates),
    )

    for index, (label, _) in enumerate(
        candidates,
        start=1,
    ):
        logger.info(
            "Inquiry candidate %d: %s",
            index,
            label,
        )

    return candidates


def inspect_form_fields(page: Page) -> list[dict]:
    """Discover visible form fields across browser frames."""

    discovered_forms = []

    for frame_index, frame in enumerate(page.frames):

        try:
            forms = frame.evaluate(
                r"""
                () => {

                    const visible = element => {
                        const rect = element.getBoundingClientRect();
                        const style = window.getComputedStyle(element);

                        return (
                            rect.width > 0 &&
                            rect.height > 0 &&
                            style.display !== "none" &&
                            style.visibility !== "hidden"
                        );
                    };

                    const roots = [document];
                    for (const root of roots) {
                        for (const el of root.querySelectorAll("*")) {
                            if (el.shadowRoot) roots.push(el.shadowRoot);
                        }
                    }
                    const fields = roots.flatMap(root => Array.from(
                        root.querySelectorAll(
                            'input, textarea, select, ' +
                            '[role="textbox"], [role="combobox"]'
                        )
                    )).filter(element => {

                        if (!visible(element)) {
                            return false;
                        }

                        const type = (
                            element.getAttribute("type") || ""
                        ).toLowerCase();

                        return ![
                            "hidden",
                            "submit",
                            "button",
                            "reset",
                            "image",
                            "password"
                        ].includes(type);
                    });

                    const groups = new Map();

                    for (const field of fields) {

                        const container =
                            field.closest("form") ||
                            field.closest(
                                '[role="dialog"], dialog, [aria-modal="true"]'
                            ) ||
                            field.getRootNode().host?.shadowRoot || document.body;

                        if (!groups.has(container)) {
                            groups.set(container, []);
                        }

                        const labels = field.labels
                            ? Array.from(field.labels).map(
                                label => label.innerText.trim()
                            )
                            : [];

                        const labelledBy = (
                            field.getAttribute("aria-labelledby") || ""
                        )
                            .split(/\s+/)
                            .filter(Boolean)
                            .map(id =>
                                field.getRootNode().getElementById(id)
                                    ?.innerText || ""
                            )
                            .join(" ");

                        groups.get(container).push({
                            tag: field.tagName.toLowerCase(),
                            type: field.type || "",
                            name: field.getAttribute("name") || "",
                            id: field.id || "",
                            placeholder:
                                field.getAttribute("placeholder") || "",
                            aria_label:
                                field.getAttribute("aria-label") || "",
                            labelled_by: labelledBy,
                            label: labels.join(" "),
                            autocomplete:
                                field.getAttribute("autocomplete") || "",
                            required:
                                field.required ||
                                field.getAttribute("aria-required")
                                    === "true",
                            disabled: Boolean(field.disabled),
                            constraints: Object.fromEntries(
                                [
                                    "pattern",
                                    "minlength",
                                    "maxlength",
                                    "min",
                                    "max",
                                    "step"
                                ]
                                .filter(name => field.hasAttribute(name))
                                .map(name => [
                                    name,
                                    field.getAttribute(name)
                                ])
                            ),
                            options:
                                field.tagName === "SELECT"
                                ? Array.from(field.options)
                                    .map(option => option.text.trim())
                                    .slice(0, 20)
                                : []
                        });
                    }

                    return Array.from(
                        groups.entries(),
                        ([container, fields]) => {

                            const buttons = Array.from(
                                container.querySelectorAll(
                                    'button, input[type="submit"], ' +
                                    '[role="button"]'
                                )
                            )
                                .filter(visible)
                                .map(button => ({
                                    text: (
                                        button.innerText ||
                                        button.value ||
                                        button.getAttribute("aria-label") ||
                                        ""
                                    ).trim().slice(0, 150),
                                    type:
                                        button.getAttribute("type") || ""
                                }))
                                .slice(0, 20);

                            const heading = container.querySelector(
                                'h1, h2, h3, [role="heading"]'
                            );

                            return {
                                container_tag:
                                    container.tagName?.toLowerCase() || "shadow-root",
                                container_id:
                                    container.id || "",
                                heading:
                                    heading?.innerText?.trim() || "",
                                fields: fields,
                                buttons: buttons,
                                captcha_detected: Boolean(
                                    container.querySelector(
                                        'iframe[src*="recaptcha"], ' +
                                        'iframe[src*="hcaptcha"], ' +
                                        '.g-recaptcha, .h-captcha, ' +
                                        '[class*="turnstile" i]'
                                    )
                                )
                            };
                        }
                    );
                }
                """
            )

            for form in forms:

                form["frame_index"] = frame_index

                form["frame_url"] = frame.url

                discovered_forms.append(form)

        except PlaywrightError as exc:

            logger.debug(
                "Unable to inspect frame: %s",
                exc,
            )

    return discovered_forms


def score_inquiry_form(form: dict) -> int:
    """Estimate whether a group of fields is an inquiry form."""

    score = 0
    signals = set()

    for field in form["fields"]:

        metadata = " ".join([
            field["type"],
            field["name"],
            field["id"],
            field["placeholder"],
            field["aria_label"],
            field["labelled_by"],
            field["label"],
            field["autocomplete"],
        ]).lower()

        if re.search(
            r"first.?name|given.?name|firstname",
            metadata,
        ):
            signals.add("first_name")

        if re.search(
            r"last.?name|family.?name|lastname|surname",
            metadata,
        ):
            signals.add("last_name")

        if re.search(
            r"full.?name|your name|\bname\b",
            metadata,
        ):
            signals.add("name")

        if re.search(
            r"email|e-mail",
            metadata,
        ):
            signals.add("email")

        if re.search(
            r"phone|mobile|telephone|\btel\b",
            metadata,
        ):
            signals.add("phone")

        if re.search(
            r"message|comments?|questions?|textarea",
            metadata,
        ):
            signals.add("message")

    if "email" in signals:
        score += 30

    if "phone" in signals:
        score += 30

    if signals.intersection(
        {"name", "first_name", "last_name"}
    ):
        score += 25

    if "message" in signals:
        score += 15

    heading = form.get("heading", "").lower()

    if re.search(
        r"availability|contact|inquiry|information",
        heading,
    ):
        score += 20

    if re.search(
        r"newsletter|subscribe|sign in|login|"
        r"credit application|payment calculator",
        heading,
    ):
        score -= 100

    if not signals.intersection({"email", "phone"}):
        return 0

    return score


def wait_for_inquiry_form(
    page: Page,
) -> dict | None:
    """Wait for a likely inquiry form to become visible."""

    deadline = monotonic() + (
        FORM_LOAD_TIMEOUT / 1000
    )

    forms = []
    while monotonic() < deadline:

        forms = inspect_form_fields(page)

        for form in forms:
            form["score"] = score_inquiry_form(form)

        forms.sort(
            key=lambda form: form["score"],
            reverse=True,
        )

        if forms and forms[0]["score"] >= 55:
            return forms[0]

        page.wait_for_timeout(500)

    logger.info("Inquiry timeout | frames=%d | groups=%d", len(page.frames), len(forms))
    for form in forms:
        logger.info(
            "Inquiry group | frame=%d | container=%s | fields=%d | score=%d",
            form["frame_index"], form["container_tag"], len(form["fields"]), form["score"]
        )
    return None


def display_form_diagnostics(form: dict) -> None:
    """Log form structure without logging customer values."""

    logger.info("=" * 65)
    logger.info("INQUIRY FORM ANALYSIS")
    logger.info("=" * 65)

    logger.info(
        "Form heading: %s",
        form["heading"] or "[No heading]",
    )

    logger.info(
        "Form score: %d",
        form["score"],
    )

    logger.info(
        "Frame index: %d",
        form["frame_index"],
    )

    logger.info(
        "Container type: %s",
        form["container_tag"],
    )

    logger.info(
        "Total fields: %d",
        len(form["fields"]),
    )

    logger.info(
        "CAPTCHA indicator detected: %s",
        form["captcha_detected"],
    )

    for index, field in enumerate(
        form["fields"],
        start=1,
    ):

        logger.info("-" * 65)

        logger.info(
            "Field %d | Tag: %s | Type: %s",
            index,
            field["tag"],
            field["type"],
        )

        logger.info("Name: %s", field["name"])
        logger.info("ID: %s", field["id"])
        logger.info("Label: %s", field["label"])

        logger.info(
            "Placeholder: %s",
            field["placeholder"],
        )

        logger.info(
            "ARIA label: %s",
            field["aria_label"],
        )

        logger.info(
            "Labelled by: %s",
            field["labelled_by"],
        )

        logger.info(
            "Autocomplete: %s",
            field["autocomplete"],
        )

        logger.info(
            "Required: %s",
            field["required"],
        )

        logger.info(
            "Disabled: %s",
            field["disabled"],
        )

        if field["options"]:
            logger.info(
                "Dropdown options: %s",
                field["options"],
            )

    logger.info("=" * 65)
    logger.info("FORM BUTTONS")
    logger.info("=" * 65)

    for button in form["buttons"]:

        logger.info(
            "Button: %s | Type: %s",
            button["text"],
            button["type"],
        )


def save_form_screenshot(
    page: Page,
    prefix: str,
) -> None:
    """Save a screenshot for inquiry form debugging."""

    SCREENSHOTS_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    timestamp = datetime.now().strftime(
        "%Y%m%d_%H%M%S_%f"
    )

    screenshot_path = (
        SCREENSHOTS_DIR / f"{prefix}_{timestamp}.png"
    )

    try:
        page.screenshot(
            path=str(screenshot_path),
            full_page=False,
            timeout=5_000,
        )

        logger.info(
            "Form screenshot saved: %s",
            screenshot_path,
        )

    except PlaywrightError as exc:

        logger.warning(
            "Unable to capture form screenshot: %s",
            exc,
        )


def discover_inquiry_form(
    page: Page,
) -> tuple[Page, dict] | None:
    """Find an existing inquiry form or open an inquiry control."""

    logger.info("=" * 65)
    logger.info("STARTING INQUIRY FORM DISCOVERY")
    logger.info("=" * 65)

    try:
        page.wait_for_load_state("load", timeout=3000)
    except PlaywrightError:
        logger.info("Page still loading after 3s, checking available controls")
    dismiss_cookie_notice(page)

    # First check whether the form is already visible.
    existing_forms = inspect_form_fields(page)

    for form in existing_forms:
        form["score"] = score_inquiry_form(form)

    existing_forms.sort(
        key=lambda form: form["score"],
        reverse=True,
    )

    if existing_forms and existing_forms[0]["score"] >= 55:

        form = existing_forms[0]

        logger.info(
            "Existing inquiry form detected"
        )

        display_form_diagnostics(form)

        save_form_screenshot(
            page,
            "existing_inquiry_form",
        )

        return page, form

    # Wait briefly for dynamically rendered inquiry controls.
    deadline = monotonic() + 10

    candidates = []

    while monotonic() < deadline:

        candidates = discover_inquiry_controls(page)

        if candidates:
            break

        page.wait_for_timeout(500)

    if not candidates:

        logger.error(
            "No vehicle inquiry controls discovered"
        )

        save_form_screenshot(
            page,
            "inquiry_control_missing",
        )

        return None

    original_url = page.url

    for label, control in candidates[:3]:

        try:
            logger.info(
                "Selected inquiry control: %s",
                label,
            )

            control.scroll_into_view_if_needed(
                timeout=FORM_CLICK_TIMEOUT
            )

            # Wait until overlays no longer block the control.
            control.click(
                trial=True,
                timeout=FORM_CLICK_TIMEOUT,
            )

            save_form_screenshot(
                page,
                "vehicle_details_ready",
            )

            existing_pages = set(
                page.context.pages
            )

            # The page can re-render while the screenshot is taken.
            current = control.get_attribute("aria-label", timeout=1500) or control.inner_text(timeout=1500)
            if (" ".join(current.split()).casefold() != " ".join(label.split()).casefold()
                    or _blocked_reason(control)):
                logger.warning("Inquiry control changed before click, skipping")
                continue
            control.click(
                timeout=FORM_CLICK_TIMEOUT
            )

            logger.info(
                "Inquiry control clicked: %s",
                label,
            )

            page.wait_for_timeout(750)

            new_pages = [
                tab
                for tab in page.context.pages
                if tab not in existing_pages
            ]

            target_page = (
                new_pages[-1]
                if new_pages
                else page
            )

            logger.info(
                "Waiting for inquiry form"
            )

            form = wait_for_inquiry_form(
                target_page
            )

            save_form_screenshot(
                target_page,
                "inquiry_form",
            )

            if form:

                display_form_diagnostics(form)

                logger.info("=" * 65)
                logger.info(
                    "INQUIRY FORM DISCOVERED"
                )
                logger.info("=" * 65)

                return target_page, form

            logger.warning(
                "No qualifying inquiry form detected"
            )

            # Avoid interacting with an unexpected new page
            # or an unrecognized dialog.
            if (
                target_page != page
                or page.url != original_url
                or page.locator(
                    '[role="dialog"]:visible, '
                    'dialog[open]:visible'
                ).count() > 0
            ):
                break

        except PlaywrightError as exc:

            logger.warning(
                "Inquiry control interaction failed: %s",
                exc,
            )

    logger.error(
        "Unable to discover an inquiry form"
    )

    return None
