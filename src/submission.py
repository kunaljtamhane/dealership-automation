"""One test inquiry on a verified vehicle details page, with receipt detection."""
import hashlib
import re
from time import monotonic
from urllib.parse import urldefrag, urlsplit

from playwright.sync_api import Error, Page

from src.config import LOGS_DIR
from src.customer import TEST_LEAD
from src.form_filling import normalize_value, populate_field, resolve_field
from src.forms import inspect_form_fields
from src.field_mapping import map_form_fields
from src.inquiry_patterns import INQUIRY_SOURCE, matches_dealer_price
from src.vehicle_verification import extract_vins


ATTEMPTS = LOGS_DIR / "submission_attempts"
ACTION = re.compile(
    r"^(?:(?:submit|send|request)(?: (?:my |your |an? )?(?:inquiry|request|message|information|"
    r"details|question|quote|form|info|more info(?:rmation)?|pricing|e-?price))?|contact (?:me|us|dealer)|"
    r"(?:confirm|check) availability|reveal price|get (?:my |your |a |the )?(?:e-?price|quote|pricing|more info(?:rmation)?))[!.]?$",
    re.I,
)
UNRELATED = re.compile(
    r"reserv(?:e|ation)|credit|newsletter|subscribe|test drive|appointment|"
    r"trade[- ]?in|financ|payment|service request|sign[- ]?up|login|purchase|checkout", re.I
)
RECEIPT = re.compile(
    r"\b(?:thank(?:s| you) for (?:your (?:inquiry|request|message|submission)|"
    r"contacting us|reaching out)|(?:your |the )?(?:inquiry|request|message|form)"
    r" (?:has been |was |is )?(?:successfully )?(?:sent|received|submitted)|"
    r"we(?: have|['’]ve)? received your (?:inquiry|request|message)|"
    r"(?:thank you|thanks)[!. ,]+(?:we|our team|someone)(?:['’]ll| will) "
    r"(?:contact you|be in touch|reach out|get back to you))\b", re.I
)
ERROR = re.compile(
    r"\b(?:unable to (?:send|submit)|(?:submission|request|delivery) failed|"
    r"something went wrong|(?:could not|not) (?:sent|submitted|received)|"
    r"please correct|there was (?:a problem|an error)|invalid (?:email|phone))\b", re.I
)


def _visible_text(frame):
    return " ".join(frame.locator("body").inner_text(timeout=700).split())


def _receipts(text):
    return {match.group().casefold() for match in RECEIPT.finditer(text)}


def _observe(frame, before, seconds):
    previous = _receipts(before)
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        try:
            text = _visible_text(frame)
            if ERROR.search(text):
                return "UNCONFIRMED", "Site displayed an error"
            fresh = _receipts(text) - previous
            if fresh:
                return "CONFIRMED", sorted(fresh)[0]
        except Error:
            # A navigation may temporarily destroy the document.
            if frame.is_detached():
                break
        frame.page.wait_for_timeout(150)
    return "UNCONFIRMED", "No new explicit receipt observed"


def _reserve(homepage, vin):
    site = urlsplit(homepage).netloc.lower().removeprefix("www.")
    key = hashlib.sha256(f"{site}/{vin.upper()}".encode()).hexdigest()
    ATTEMPTS.mkdir(parents=True, exist_ok=True)
    try:
        (ATTEMPTS / key).touch(exist_ok=False)
    except FileExistsError:
        return False
    return True


def _selection_issue(form):
    if form.get("captcha_detected") or form.get("required_flags_uncertain"):
        return "Human verification or unclear requirements"
    preference = map_form_fields(form)["mapped"].get("contact_method", {}).get("field", {})
    for field in form["fields"]:
        if (preference.get("contact_choice") == "email" and field.get("contact_choice")
                and field["name"] == preference["name"]):
            continue
        if field.get("disabled"):
            continue
        if field["required"] and (field["type"] in {"checkbox", "radio"} or field.get("optional_by")):
            return "Required selection or conflicting requirements"
    return ""


def _dialog_action(container):
    """Match a visible modal footer action with the form it represents."""
    modal = container.locator(
        "xpath=ancestor::*[@role='dialog' or @aria-modal='true' or self::dialog "
        "or starts-with(@id, 'modal__')][1]"
    )
    if modal.count() != 1 or modal.locator("form").count() != 1:
        raise ValueError("No unique inquiry dialog")
    form_id = container.get_attribute("id")
    if not form_id or modal.get_attribute("id") != "modal__" + form_id:
        raise ValueError("Inquiry dialog does not identify the form")
    native = container.locator("input[type=submit]")
    if native.count() != 1 or native.is_visible():
        raise ValueError("Ambiguous inquiry submit control")
    label = " ".join(native.input_value().split())
    if not ACTION.fullmatch(label):
        raise ValueError("Unrecognized inquiry action")
    button = modal.get_by_role("button", name=re.compile(r"^\s*" + re.escape(label) + r"\s*$", re.I))
    if button.count() != 1 or not button.evaluate(r"""(el, label) =>
        el.matches('button') && !el.form && !el.hasAttribute('form') &&
        !el.hasAttribute('formaction') && !el.closest('form, a, [inert]') &&
        !!el.closest('footer, [class*="modal-footer"]') &&
        el.innerText.trim().replace(/\s+/g, ' ').toLowerCase() === label.toLowerCase()
        """, label):
        raise ValueError("No unique visible dialog action")
    return button


def _prepare(page, form, mapping, result):
    """Read-only checks shared by preview and submission."""
    issue = _selection_issue(form)
    if issue:
        raise ValueError(issue)
    mapped = mapping["mapped"]
    if mapping["ambiguous"] or any(e["field"]["required"] for e in mapping["unmapped"]):
        raise ValueError("Ambiguous mapping or unsupported required field")
    if not ("full_name" in mapped or {"first_name", "last_name"} <= mapped.keys()):
        raise ValueError("Incomplete customer name")
    if not {"email", "phone"}.intersection(mapped):
        raise ValueError("No contact field")
    if form["container_tag"] not in {"form", "section"} or form["frame_index"] >= len(page.frames):
        raise ValueError("No stable form container")
    frame = page.frames[form["frame_index"]]
    if frame.url != form["frame_url"]:
        raise ValueError("Form frame changed")

    matches = []
    widget = form["container_tag"] == "section"
    if widget and not re.search(r"\b(contact|inquiry|availability|request information)\b", form["heading"], re.I):
        raise ValueError("Missing inquiry heading for widget")
    for container in frame.locator(form["container_tag"] + ":visible").all():
        if widget and (container.locator("form").count() or container.locator("button:visible").count() != 1):
            continue
        if (container.get_attribute("id") or "") != form["container_id"]:
            continue
        fields = {key: resolve_field(container, entry["field"]) for key, entry in mapped.items()}
        if all(fields.values()):
            matches.append((container, fields))
    if len(matches) != 1:
        raise ValueError("Cannot uniquely identify live inquiry form")
    container, fields = matches[0]
    purpose = container.evaluate("""el => [el.id, el.name, el.getAttribute('aria-label'),
        el.closest('dialog, [role=dialog]')?.querySelector('h1,h2,h3')?.innerText,
        el.getAttribute('action')?.split('?')[0]].join(' ')""")
    if UNRELATED.search(form["heading"] + " " + purpose.replace("-", " ").replace("_", " ")):
        raise ValueError("Unrelated or transactional form")
    vins = extract_vins(container.inner_text() + " " + " ".join(
        container.locator('input[type=hidden]').evaluate_all("els => els.map(e => e.value)")
    ))
    if vins and vins != {result["vin"].upper()}:
        raise ValueError("Vehicle identity mismatch")
    if container.evaluate("el => !!el.closest('footer, [role=contentinfo]')"):
        raise ValueError("Footer contact form")
    buttons = container.get_by_role("button", name=ACTION)
    if not buttons.count():
        buttons = container.get_by_role("button", name=re.compile(INQUIRY_SOURCE, re.I))
        if buttons.count() == 1:
            label = buttons.evaluate("el => el.innerText || el.value || el.getAttribute('aria-label') || ''")
            if re.match(r"get the .+ price", label, re.I) and not matches_dealer_price(label, page.url):
                raise ValueError("Unverified branded price button")
    if not buttons.count() and not widget:
        buttons = _dialog_action(container)
    if buttons.count() != 1:
        raise ValueError("No unique inquiry submit button")
    if container.locator('input:checked[type=checkbox], input[type=password], input[type=file]').count():
        raise ValueError("Preselected checkbox or unrelated form controls")

    if mapped.get("contact_method", {}).get("field", {}).get("contact_choice") == "email":
        if fields["contact_method"].evaluate("""el => [...el.form.elements].some(
            item => item.name === el.name && item.checked && item !== el)"""):
            raise ValueError("Existing contact preference differs")
    return frame, container, fields, buttons


def submission_precheck(page, form, mapping, result):
    """Report static blockers without typing, clicking, or reserving an attempt."""
    try:
        _prepare(page, form, mapping, result)
    except ValueError as exc:
        return str(exc)
    except Error:
        return "Could not inspect current controls"
    return "PASSED"


def submit_inquiry(page: Page, form, mapping, result, *, seconds=10):
    """Update the run record in place, including when click delivery is uncertain."""
    def stop(reason):
        result.update(status="BLOCKED", reason=reason)
        return 1

    try:
        frame, container, fields, buttons = _prepare(page, form, mapping, result)
    except ValueError as exc:
        return stop(str(exc))
    values = TEST_LEAD.get_field_values()
    for key, field in fields.items():
        if not populate_field(field, key, values[key]):
            return stop(f"Could not verify {key}")
    for key, field in fields.items():
        value = field.evaluate("el => el.type === 'radio' && !el.checked ? '' : el.selectedOptions ? el.selectedOptions[0]?.text : el.value")
        if normalize_value(key, value) != normalize_value(key, values[key]):
            return stop(f"Value changed for {key}")

    buttons.click(trial=True, timeout=3000)
    refreshed = [candidate for candidate in inspect_form_fields(page)
                 if all(candidate[key] == form[key] for key in
                        ("frame_index", "frame_url", "container_id", "container_tag", "fields"))]
    if len(refreshed) != 1 or _selection_issue(refreshed[0]):
        return stop("Live fields or requirements changed during filling")
    if not container.evaluate("""form =>
        (form.tagName === "FORM" ? form.checkValidity() :
            [...form.querySelectorAll('input,select,textarea')].every(el => el.checkValidity())) &&
        !form.querySelector('[aria-invalid=true], input[type=checkbox]:checked')"""):
        return stop("Browser validation or consent check failed")
    if "vehicle" in result and urldefrag(page.url).url != urldefrag(result["vehicle"]).url:
        return stop("Vehicle page changed during filling")
    # Validate the action again after dynamic updates and trial scrolling.
    try:
        _, _, _, current = _prepare(page, refreshed[0], mapping, result)
    except ValueError as exc:
        return stop(str(exc))
    if not current.evaluate("(el, previous) => el === previous", buttons.element_handle(timeout=1500)):
        return stop("Inquiry action changed during filling")
    before = _visible_text(frame)
    if not _reserve(result["homepage"], result["vin"]):
        return stop("Prior attempt recorded for this dealership and VIN")
    result.update(stage="submission", status="UNCONFIRMED", reason="Click delivery uncertain")
    try:
        buttons.click(timeout=8000)
        result["status"], result["reason"] = _observe(frame, before, seconds)
    except Error:
        return 1
    return 0 if result["status"] == "CONFIRMED" else 1
