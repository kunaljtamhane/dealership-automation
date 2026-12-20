import pytest
from run_all_sites import review_details, parse_log


def log(*messages):
    return "\n".join("2026-12-20 00:00:00 | " + message for message in messages)


@pytest.mark.parametrize("kind", ["checkbox", "radio"])
def test_marker_at_selected_index(kind):
    text = log("INFO | Field 6 | Tag: input | Type: text",
               "INFO | Requirement evidence | required=['required'] | optional=[]",
               f"INFO | Field 7 | Tag: input | Type: {kind}",
               "INFO | Label: private label",
               "INFO | Requirement evidence | required=['gfield_contains_required'] | optional=[]",
               "WARNING | Required selection needs manual review at index 6",
               "WARNING | Manual selection required at index 6")
    result = review_details(text, "REVIEW_REQUIRED")
    assert result["review_reason"] == f"Required {kind} at index 6 (gfield_contains_required)"


def test_missing_flags_and_captcha_are_independent():
    text = log("INFO | CAPTCHA indicator detected: True",
               "WARNING | Starred labels without required flags. Review selection requirements manually")
    assert review_details(text, "REVIEW_REQUIRED") == {
        "review_reason": "Unclear selection requirements", "captcha_detected": "True"}


def test_not_evaluated_is_not_false():
    assert parse_log("", 1)["captcha_detected"] == ""


def test_ready_unchanged():
    result = review_details(log("INFO | CAPTCHA indicator detected: False"), "READY")
    assert result == {"review_reason": "", "captcha_detected": "False"}


def test_old_log_without_markers():
    text = log("WARNING | Manual selection required at index 7")
    assert review_details(text, "REVIEW_REQUIRED")["review_reason"] == "Required selection at index 7"


def test_other_review():
    assert review_details("", "REVIEW_REQUIRED")["review_reason"] == "See validation diagnostics"
