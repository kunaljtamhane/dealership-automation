import logging
import re

from urllib.parse import parse_qs, urlencode, urlsplit
from datetime import datetime
from time import monotonic

from playwright.sync_api import (
    Page,
    Locator,
    Error as PlaywrightError,
    TimeoutError as PlaywrightTimeoutError,
)

from src.config import (
    FORM_LOAD_TIMEOUT,
    FORM_CLICK_TIMEOUT,
    SCREENSHOTS_DIR,
)

from src.vehicle_navigation import dismiss_cookie_notice
from src.vehicle_availability import classify_vehicle_availability, UNAVAILABLE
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
            // Some modal launchers are button-styled anchors with an inert href.
            const vin = el.dataset.vin || "";
            const trackedDialog = el.dataset.elementtype === "FormButton" &&
                el.dataset.doSlideout === "lead-form" &&
                /^[A-HJ-NPR-Z0-9]{17}$/i.test(vin) &&
                location.pathname.toUpperCase().includes(vin.toUpperCase()) &&
                /^TrackGeneralCTA\(this\);?$/.test((el.getAttribute("onclick") || "").trim());
            const launcher = /^javascript:\s*void\(0\);?$/i.test(href) &&
                el.matches('a') && !el.closest('form') && (!el.hasAttribute('onclick') || trackedDialog) &&
                (el.matches('[aria-haspopup=dialog], [role=button]') ||
                 /(?:^|[-_ ])(?:btn|button)(?:$|[-_ ])/i.test(el.className));
            if (href && !launcher && !/^https?:$/i.test(new URL(href, document.baseURI).protocol))
                return "non-web link";
            if (el.matches("a[href]") && /^contact (?:the )?dealer$/i.test(el.innerText.trim())) {
                const destination = new URL(href, document.baseURI);
                if (!destination.search && !destination.hash &&
                    /\/contact[-_]?us\/?$/i.test(destination.pathname)) return "general contact link";
            }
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


def _control_label(control: Locator) -> str:
    """Use the same name at discovery and immediately before clicking."""
    return control.evaluate("""el => {
        const text = el.getAttribute("aria-label") || el.innerText.trim();
        if (text) return text.trim();
        if (el.matches('input[type="button"]')) return el.value.trim();
        const images = el.querySelectorAll('img[alt]');
        return images.length === 1 ? images[0].alt.trim() : "";
    }""", timeout=1500)


def _vehicle_price_dialog(control: Locator) -> bool:
    """An ambiguous savings label needs a same-vehicle pricing form."""
    return control.evaluate(r"""el => {
        if (!el.matches('a[href][target="dialog"],button[type=button][href][target="dialog"]') || el.closest('form,nav,footer') ||
            el.hasAttribute('onclick')) return false;
        const url = new URL(el.getAttribute('href'), document.baseURI);
        const id = url.searchParams.get('vehicleId');
        return url.origin === location.origin && !url.username && !url.password &&
            /\/e-?price-form\.html?$/i.test(url.pathname) &&
            /^[a-f0-9]{32}$/i.test(id || '') &&
            location.pathname.toLowerCase().endsWith('-' + id.toLowerCase() + '.htm') &&
            url.searchParams.getAll('vehicleId').length === 1 &&
            url.searchParams.getAll('itemId').every(value => value === id) &&
            [...url.searchParams.keys()].every(key => ['vehicleId','itemId'].includes(key));
    }""", timeout=1500)


SAVINGS_LABEL = re.compile(r"^(?:unlock (?:additional |more )?savings|get your (?:[\w-]+ ){1,3}price)!?$", re.I)


def _controls_in_document(
    page,
) -> list[tuple[str, Locator]]:
    """Find visible vehicle inquiry controls."""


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

                    label = _control_label(control)
                    if not expression.fullmatch(label):
                        continue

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
    if not candidates:
        for control in page.locator('[href][target="dialog"]:visible').filter(has_text=SAVINGS_LABEL).all():
            try:
                label = _control_label(control)
                if SAVINGS_LABEL.fullmatch(label) and _vehicle_price_dialog(control) and not _blocked_reason(control):
                    candidates.append((label, control))
            except PlaywrightError:
                continue

    return candidates


def discover_inquiry_controls(page: Page) -> list[tuple[str, Locator]]:
    """Look inside visible same-origin frames only if the page has no controls."""
    candidates = _controls_in_document(page)
    if not candidates:
        origin = urlsplit(page.url)
        for frame in page.frames:
            if frame == page.main_frame or frame.is_detached():
                continue
            dest = urlsplit(frame.url)
            if (dest.scheme, dest.netloc) != (origin.scheme, origin.netloc):
                continue
            try:
                owner = frame.frame_element()
                if not owner.is_visible() or owner.evaluate(
                    "el => !!el.closest('footer, nav, [aria-hidden=true], [inert]')"
                ):
                    continue
                candidates = _controls_in_document(frame)
                if candidates:
                    break
            except PlaywrightError:
                continue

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
            if frame != page.main_frame and not frame.frame_element().is_visible():
                continue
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

                    // A nonzero layout box may be entirely clipped by a wrapper.
                    // Don't confuse clipping with fields below the fold or in scrollable dialogs.
                    function fullyClipped(field) {
                        const box = field.getBoundingClientRect();
                        for (let parent = field.parentElement; parent && parent !== document.body;
                             parent = parent.parentElement) {
                            const style = getComputedStyle(parent);
                            const clip = parent.getBoundingClientRect();
                            if (["hidden", "clip"].includes(style.overflowX) &&
                                (box.right <= clip.left || box.left >= clip.right)) return true;
                            if (["hidden", "clip"].includes(style.overflowY) &&
                                (box.bottom <= clip.top || box.top >= clip.bottom)) return true;
                        }
                        return false;
                    }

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

                    function emailPreference(field) {
                        if (field.type !== 'radio' || !field.name || !field.id) return false;
                        const group = field.closest('fieldset, .gfield, [role=radiogroup]');
                        if (!group || !field.form) return false;
                        const heading = group.querySelector(':scope > legend, :scope > .gfield_label');
                        if (!heading) return false;
                        const clean = text => text.toLowerCase().replace(/\s+/g, '');
                        const title = clean(heading.innerText)
                            .replace(/oneof(?:these)?radio(?:inputs|buttons)(?:is|are)required,?notboth\.?$/, '')
                            .replace(/[*:]+$/, '');
                        if (!['preferredmethodofcontact','preferredcontactmethod'].includes(title)) return false;
                        const options = Array.from(field.form.elements).filter(el => el.name === field.name);
                        if (options.length !== 2 || group.querySelectorAll('input').length !== 2 ||
                            !options.every(el => group.contains(el) && el.type === 'radio' && el.id &&
                                visible(el) && !el.matches(':disabled') && el.labels.length === 1 &&
                                clean(el.labels[0].innerText) === el.value.toLowerCase() &&
                                (!el.ariaLabel || clean(el.ariaLabel) === el.value.toLowerCase()) &&
                                !el.hasAttribute('aria-describedby'))) return false;
                        const values = options.map(el => el.value.toLowerCase()).join('');
                        if (!['emailphone','phoneemail'].includes(values)) return false;
                        // Exclude groups containing any additional consent or marketing copy.
                        const rest = clean(group.innerText).replace(clean(heading.innerText), '');
                        return rest === values;
                    }

                    // Some contact dialogs use a section and a JS button.
                    // Never treat the whole page as a submission container.
                    function contactSection(field) {
                        if (field.closest("header,nav,footer,[role=contentinfo]")) return null;
                        for (let node = field.closest("section"); node;
                             node = node.parentElement?.closest("section")) {
                            if (node.querySelector("form, input[type=password], input[type=file]")) break;
                            const buttons = [...node.querySelectorAll("button")].filter(visible);
                            if (buttons.length !== 1 || buttons[0].type !== "button" ||
                                !/^(submit|send (?:message|inquiry))$/i.test(buttons[0].innerText.trim())) continue;
                            if (node.querySelector('input[type=email]') &&
                                node.querySelectorAll('input:not([type=hidden])').length >= 3)
                                return node;
                        }
                        return null;
                    }

                    const groups = new Map();

                    for (const field of fields) {

                        const container =
                            field.closest("form") ||
                            field.closest(
                                '[role="dialog"], dialog, [aria-modal="true"]'
                            ) ||
                            contactSection(field) || field.getRootNode().host?.shadowRoot || document.body;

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

                        // Keep positive and negative evidence separate. An absent
                        // required attribute is not an explicit optional marker.
                        const requiredBy = [];
                        const optionalBy = [];
                        if (field.required) requiredBy.push("required");
                        function flag(el, key, prefix = "") {
                            const value = el.getAttribute(key)?.trim().toLowerCase();
                            if (value === "true" || (key === "data-required" && value === "1"))
                                requiredBy.push(prefix + key);
                            if (value === "false" || (key === "data-required" && value === "0"))
                                optionalBy.push(prefix + key);
                        }
                        flag(field, "aria-required");
                        flag(field, "data-required");
                        flag(field, "data-rule-required");
                        if (field.getAttribute("data-val-required")?.trim())
                            requiredBy.push("data-val-required");
                        const wrapper = field.parentElement?.closest(".gfield, .form-group, [data-required]");
                        if (wrapper && wrapper !== container && wrapper.matches("div,li,span,label") &&
                            wrapper.querySelectorAll('input:not([type=hidden]),select,textarea,[role=textbox],[role=combobox]').length === 1) {
                            flag(wrapper, "data-required", "wrapper.");
                            if (wrapper.classList.contains("gfield_contains_required"))
                                requiredBy.push("gfield_contains_required");
                        }
                        if (["checkbox", "radio"].includes(field.type)) {
                            for (const text of [...labels, labelledBy, field.getAttribute("aria-label") || ""]) {
                                if (/^\s*\*|\*\s*:?\s*$|\(required\)\s*$/i.test(text))
                                    requiredBy.push("selection label");
                                if (/\(optional\)\s*$/i.test(text))
                                    optionalBy.push("selection label");
                            }
                        }

                        if (field.type === "text" && !requiredBy.length &&
                            !labels.some(Boolean) && !labelledBy && !field.placeholder &&
                            !field.getAttribute("aria-label") && !field.autocomplete &&
                            fullyClipped(field)) continue;

                        // A page-wide form can enclose the header search widget.
                        // Its ARIA wrapper belongs to the nested search form.
                        if (!requiredBy.length && field.matches('div[role=combobox]') &&
                            field.closest('header, nav, [role=banner]') &&
                            field.querySelector('form[role=search]')) continue;

                        if (!groups.has(container)) {
                            groups.set(container, []);
                        }

                        groups.get(container).push({
                            ...(emailPreference(field) ? {contact_choice: field.value.toLowerCase()} : {}),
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
                            required: requiredBy.length > 0,
                            required_by: requiredBy,
                            optional_by: optionalBy,
                            disabled: field.matches(":disabled") || Boolean(field.disabled),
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

                            const headingRoot = container.tagName === "SECTION"
                                ? container.parentElement || container : container;
                            const heading = headingRoot.querySelector(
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


def _reward_form(form: dict) -> bool:
    return any(
        re.fullmatch(r"(?:get|claim|redeem)\s+(?:(?:my|your|the)\s+)?reward(?:\s+card)?[! ]*",
                     button.get("text", "").strip(), re.I)
        for button in form.get("buttons", [])
    )


def _dismiss_reward(page: Page, forms: list[dict]) -> None:
    """Only dismiss a positively identified promotion with an explicit close button."""
    for form in forms:
        if not _reward_form(form):
            continue
        logger.info("Ignoring promotional reward form")
        index = form["frame_index"]
        frames = page.frames
        if not index or index >= len(frames) or frames[index].url != form["frame_url"]:
            continue
        frame = frames[index]
        try:
            close = frame.locator(
                'button:visible, [role="button"]:visible'
            ).filter(has_not=frame.locator("input,select,textarea"))
            for button in close.all():
                name = button.evaluate("""el => [
                    el.getAttribute('aria-label'), el.title, el.innerText
                ].find(s => s && s.trim()) || ''""", timeout=800)
                if not re.fullmatch(r"(?:close|dismiss)(?: (?:offer|modal|popup|dialog|window))?|×|x",
                                    name.strip(), re.I):
                    continue
                if _blocked_reason(button) or button.evaluate(
                    "el => !!el.closest('a, [role=link]')", timeout=800
                ):
                    continue
                try:
                    button.click(timeout=2500)
                except PlaywrightTimeoutError:
                    # Custom close controls may only be keyboard-accessible.
                    if not button.evaluate("""el => el.matches('div[role=button][tabindex="0"]')
                            && /^(close|dismiss)$/i.test(el.getAttribute('aria-label') || '')
                            && !el.closest('a, [role=link], [inert], [aria-disabled=true]')""", timeout=800):
                        continue
                    button.press("Enter", timeout=1200)
                button.wait_for(state="hidden", timeout=1500)
                logger.info("Closed promotional frame using its close control")
                return
        except PlaywrightError:
            logger.info("Promotional close control unavailable")


def _availability_url(detail_url: str, href: str) -> str | None:
    """Accept only the dealer's availability dialog for this exact vehicle."""
    detail = urlsplit(detail_url)
    match = re.search(r"-([a-f0-9]{32})\.html?$", detail.path, re.I)
    if not match or detail.scheme != "https" or detail.username is not None:
        return None
    if not href.startswith("/check-availability.htm?"):
        return None
    target = urlsplit(href)
    expected = {"itemId": [match[1]], "vehicleId": [match[1]]}
    if target.fragment or parse_qs(target.query, keep_blank_values=True) != expected:
        return None
    return f"https://{detail.netloc}{target.path}?{urlencode(expected, doseq=True)}"


def _blocked_availability_dialog(page: Page, control: Locator, forms: list[dict]):
    """Follow the button's own read-only dialog link if a known reward iframe covers it."""
    if _blocked_reason(control):
        return None
    href = control.evaluate(
        """el => {
            if (!el.matches('button[type="button"][target="dialog"]') ||
                el.innerText.trim().toLowerCase() !== 'check availability') return null;
            return el.getAttribute('href');
        }""", timeout=1000)
    url = _availability_url(page.url, href or "")
    if not url:
        return None
    for form in forms:
        if not _reward_form(form) or not form["frame_index"]:
            continue
        frames = page.frames
        if form["frame_index"] >= len(frames):
            continue
        frame = frames[form["frame_index"]]
        if frame.url != form["frame_url"] or frame.parent_frame != page.main_frame:
            continue
        blocker = frame.frame_element()
        try:
            covered = control.evaluate(
                """(el, iframe) => {
                    const r = el.getBoundingClientRect();
                    return document.elementFromPoint(r.x+r.width/2, r.y+r.height/2) === iframe;
                }""", blocker, timeout=1000)
        finally:
            blocker.dispose()
        if not covered:
            continue
        logger.info("Reward frame blocks Check Availability. Opening matching vehicle dialog")
        tab = page.context.new_page()
        try:
            response = tab.goto(url, wait_until="domcontentloaded", timeout=FORM_LOAD_TIMEOUT)
            if response and response.ok and tab.url == url:
                result = wait_for_inquiry_form(tab)
                save_form_screenshot(tab, "availability_dialog")
                if result and result["frame_index"] == 0 and tab.url == url:
                    display_form_diagnostics(result)
                    return tab, result
            logger.warning("No verified form at vehicle availability dialog")
        except PlaywrightError:
            tab.close()
            raise
        tab.close()
        return None
    return None


def _click_options(control: Locator) -> dict:
    """Use a visible point on a partially covered link, never a forced click."""
    point = control.evaluate(
        """el => {
            function exposed() {
                const box = el.getBoundingClientRect();
                for (const x of [0.5, 0.2, 0.8, 0.08, 0.92]) {
                    for (const y of [0.5, 0.25, 0.75]) {
                        const dx = Math.floor(el.clientWidth*x);
                        const dy = Math.floor(el.clientHeight*y);
                        const hit = document.elementFromPoint(
                            box.left + el.clientLeft + dx, box.top + el.clientTop + dy);
                        if (hit && el.contains(hit) &&
                            hit.closest('button,a,input,select,textarea,[role=button],[role=link]') === el)
                            return {x: dx, y: dy};
                    }
                }
                return null;
            }
            let point = exposed();
            if (!point) {
                el.scrollIntoView({block: 'center', behavior: 'instant'});
                point = exposed();
            }
            return point;
        }""", timeout=1500
    )
    return {"position": point} if point else {}


def score_inquiry_form(form: dict) -> int:
    """Estimate whether a group of fields is an inquiry form."""

    if _reward_form(form):
        return 0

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


def _missing_required_flags(form: dict) -> bool:
    fields = [f for f in form["fields"] if not f.get("disabled")]
    # Additional wrapper metadata must not suppress the delayed native check.
    if any(f.get("required") and (
        "required_by" not in f or {"required", "aria-required"}.intersection(f["required_by"])
    ) for f in fields):
        return False
    choices = any(f["type"] in ("checkbox", "radio") for f in fields)
    starred = sum(
        bool(re.search(r"^\s*\*|\*\s*:?\s*$", f.get("label", "")))
        for f in fields if f["type"] not in ("checkbox", "radio")
    )
    return choices and starred >= 2


def _recheck_required_flags(page: Page, form: dict) -> dict | None:
    """Recheck contradictory metadata only. Never infer or select consent."""
    if not _missing_required_flags(form):
        return form

    def identity(group):
        return (
            group["frame_index"], group["frame_url"], group["container_id"],
            group["container_tag"],
            tuple((f["tag"], f["type"], f["id"], f["name"]) for f in group["fields"]),
        )

    logger.info("Starred fields have no required flags. Rechecking form")
    key = identity(form)
    for _ in range(8):
        page.wait_for_timeout(250)
        matches = [group for group in inspect_form_fields(page) if identity(group) == key]
        if len(matches) != 1:
            logger.warning("Original inquiry form changed or became ambiguous")
            return None
        form = matches[0]
        form["score"] = score_inquiry_form(form)
        if form["score"] < 55:
            return None

    # Sites may update contact and consent fields in separate render cycles.
    if not _missing_required_flags(form):
        logger.info("Required flags detected during recheck")
        return form
    choices = [f for f in form["fields"]
               if not f["disabled"] and f["type"] in ("checkbox", "radio")]
    if choices and all(f["required"] or f.get("optional_by") for f in choices):
        logger.info("Selection requirements identified from explicit metadata")
    else:
        form["required_flags_uncertain"] = True
    return form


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
            return _recheck_required_flags(page, forms[0])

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
            "Requirement evidence | required=%s | optional=%s",
            field.get("required_by", []), field.get("optional_by", []),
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


def _inventory_interest(page: Page, inventory_url: str, vin: str):
    """Return only to a previously verified listing and its exact VIN."""
    if not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", vin):
        return None
    target = urlsplit(inventory_url)
    if target.scheme != "https" or target.netloc != urlsplit(page.url).netloc:
        return None
    try:
        response = page.goto(inventory_url, wait_until="domcontentloaded", timeout=20000)
        if not response or not response.ok or page.url != inventory_url:
            return None
        dismiss_cookie_notice(page)
        buttons = page.locator('div[role="button"]:visible, button[type="button"]:visible').filter(
            has_text=re.compile(r"^\s*i['’]m\s+interested\s*$", re.I)
        )
        buttons.first.wait_for(state="visible", timeout=6500)
        if not buttons.count():
            return None
        check = r"""
            (el, vin) => {
                if (el.closest('a,form,footer,nav,[inert],[aria-disabled=true]') || el.hasAttribute('href')) return false;
                if (!/^i['’]m\s+interested$/i.test(el.innerText.trim())) return false;
                const label = (el.getAttribute('aria-label') || '').trim();
                if (label && !/^i['’]m interested(?:\s*[-–—]\s*new 20\d\d .+)?$/i.test(label)) return false;
                const vinPattern = /\b[A-HJ-NPR-Z0-9]{17}\b/g;
                let card = el;
                for (let depth = 0; depth < 12 && card && card !== document.body; depth++) {
                    card = card.parentElement;
                    if (!card) break;
                    const text = (card.innerText || '').toUpperCase();
                    if (text.length < 20 || text.length > 4000) continue;
                    const ids = new Set(text.match(vinPattern) || []);
                    const raw = card.getAttribute('data-vehicle');
                    if (raw) {
                        try { ids.add(String(JSON.parse(raw).vin || '').toUpperCase()); }
                        catch {}
                    }
                    if (card.dataset.vin) ids.add(card.dataset.vin.trim().toUpperCase());
                    if (ids.size > 1) continue;
                    if (!ids.has(vin)) continue;
                    if (/\b(?:used|pre[- ]?owned|cpo|sale pending|sold out)\b/i.test(card.innerText)) return false;
                    el._verifiedInventoryCard = card;
                    return true;
                }
                return false;
            }
        """
        matches = []
        for index in range(buttons.count()):
            control = buttons.nth(index)
            if control.is_visible() and not _blocked_reason(control) and control.evaluate(check, vin):
                matches.append(control)
        if len(matches) != 1:
            return None
        control = matches[0]
        options = _click_options(control)
        control.click(trial=True, timeout=FORM_CLICK_TIMEOUT, **options)
        if any(score_inquiry_form(f) >= 55 for f in inspect_form_fields(page)):
            return None
        if page.url != inventory_url or _blocked_reason(control) or not control.evaluate(check, vin):
            return None
        card_text = control.evaluate(r"""(el, vin) => {
            let card = el;
            for (let depth = 0; depth < 12 && card && card !== document.body; depth++) {
                card = card.parentElement;
                if (!card) break;
                const ids = new Set((card.innerText.toUpperCase().match(/\b[A-HJ-NPR-Z0-9]{17}\b/g) || []));
                const raw = card.getAttribute('data-vehicle');
                if (raw) {
                    try { ids.add(String(JSON.parse(raw).vin || '').toUpperCase()); }
                    catch {}
                }
                if (card.dataset.vin) ids.add(card.dataset.vin.trim().toUpperCase());
                if (ids.size === 1 && ids.has(vin)) return card.innerText;
            }
            return "";
        }""", vin)
        if classify_vehicle_availability(card_text) == UNAVAILABLE:
            return None
        logger.info("Selected inquiry control: I'm Interested (inventory card)")
        logger.info("Verified inventory card VIN: %s", vin)
        control.click(timeout=FORM_CLICK_TIMEOUT, **options)
        result = wait_for_inquiry_form(page)
        save_form_screenshot(page, "inventory_card_inquiry")
        if result and page.url == inventory_url:
            display_form_diagnostics(result)
            return page, result
    except PlaywrightError as exc:
        logger.warning("Inventory inquiry unavailable: %s", str(exc).splitlines()[0])
    return None


def discover_inquiry_form(
    page: Page,
    *, inventory_url: str = "", vehicle: dict | None = None,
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
    if any(_reward_form(form) for form in existing_forms):
        _dismiss_reward(page, existing_forms)
        existing_forms = inspect_form_fields(page)

    for form in existing_forms:
        form["score"] = score_inquiry_form(form)

    existing_forms.sort(
        key=lambda form: form["score"],
        reverse=True,
    )

    if existing_forms and existing_forms[0]["score"] >= 55:

        form = _recheck_required_flags(page, existing_forms[0])
        if form is None:
            return None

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
        # A widget may render the form directly, without a launcher.
        late = inspect_form_fields(page)
        for form in late:
            form["score"] = score_inquiry_form(form)
        best = max(late, key=lambda item: item["score"], default=None)
        if best and best["score"] >= 55:
            ready = _recheck_required_flags(page, best)
            if ready:
                logger.info("Delayed inquiry form detected")
                display_form_diagnostics(ready)
                save_form_screenshot(page, "delayed_inquiry_form")
                return page, ready

    if not candidates:

        if vehicle and inventory_url and any(
            re.fullmatch(r"i['’]m\s+interested", (item.get("text") or "").strip(), re.I)
            for item in vehicle.get("interactive_elements", [])
        ):
            logger.info("No detail inquiry button. Checking verified inventory card")
            result = _inventory_interest(page, inventory_url, vehicle["vin"])
            if result:
                return result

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

            options = _click_options(control)
            # Wait until overlays no longer block the control.
            try:
                control.click(trial=True, **options, timeout=FORM_CLICK_TIMEOUT)
            except PlaywrightTimeoutError:
                if page.url == original_url and label.casefold() == "check availability":
                    dialog = _blocked_availability_dialog(page, control, inspect_form_fields(page))
                    if dialog:
                        return dialog
                raise

            save_form_screenshot(
                page,
                "vehicle_details_ready",
            )

            existing_pages = set(
                page.context.pages
            )

            # The page can re-render while the screenshot is taken.
            current = _control_label(control)
            if (" ".join(current.split()).casefold() != " ".join(label.split()).casefold()
                    or (SAVINGS_LABEL.fullmatch(label) and not matches_dealer_price(label, page.url)
                        and not re.fullmatch(INQUIRY_SOURCE, label, re.I) and not _vehicle_price_dialog(control))
                    or _blocked_reason(control)):
                logger.warning("Inquiry control changed before click, skipping")
                continue
            control.click(
                **options, timeout=FORM_CLICK_TIMEOUT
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

            save_form_screenshot(page, "inquiry_interaction_failed")
            logger.warning(
                "Inquiry control interaction failed: %s",
                exc,
            )

    logger.error(
        "Unable to discover an inquiry form"
    )

    return None
