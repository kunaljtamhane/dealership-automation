from dataclasses import replace

import pytest

from src.customer import TEST_CUSTOMER

from src.form_validation import (
    READY,
    REVIEW_REQUIRED,
    NOT_READY,
    validate_email,
    validate_phone,
    validate_zip_code,
    validate_form_readiness,
    combine_validation_results,
)


def make_form():

    return {
        "fields": [
            {
                "tag": "input",
                "type": "text",
                "label": "First Name",
                "required": True,
            },
            {
                "tag": "input",
                "type": "text",
                "label": "Last Name",
                "required": True,
            },
            {
                "tag": "input",
                "type": "email",
                "label": "Email",
                "required": True,
            },
            {
                "tag": "input",
                "type": "tel",
                "label": "Phone",
                "required": True,
            },
            {
                "tag": "input",
                "type": "text",
                "label": "ZIP Code",
                "required": True,
            },
        ]
    }


def make_result():

    return {
        "filled": [
            "first_name",
            "last_name",
            "email",
            "phone",
            "zip_code",
        ],
        "failed": [],
        "skipped": [],
        "ambiguous": [],
        "ignored": 0,
        "unmapped": 0,
    }


@pytest.mark.parametrize(
    "value, expected",
    [
        ("alex@example.com", True),
        ("alex.test@example.com", True),
        ("alex+test@example.co.uk", True),
        ("invalid", False),
        ("alex@", False),
        ("@example.com", False),
        ("alex@example", False),
        ("alex test@example.com", False),
        ("", False),
    ],
)
def test_email_validation(value, expected):

    assert validate_email(value) is expected


@pytest.mark.parametrize(
    "value, expected",
    [
        ("3125550142", True),
        ("(312) 555-0142", True),
        ("312-555-0142", True),
        ("+1 312 555 0142", True),
        ("12345", False),
        ("abcdefghij", False),
        ("3125550142abc", False),
        ("", False),
    ],
)
def test_phone_validation(value, expected):

    assert validate_phone(value) is expected


@pytest.mark.parametrize(
    "value, expected",
    [
        ("60540", True),
        ("00501", True),
        ("60540-1234", True),
        ("6054", False),
        ("605400", False),
        ("ABCDE", False),
        ("", False),
    ],
)
def test_zip_validation(value, expected):

    assert validate_zip_code(value) is expected


def test_valid_form():

    result = validate_form_readiness(
        make_form(),
        make_result(),
        TEST_CUSTOMER,
    )

    assert result["status"] == READY
    assert len(result["validated"]) == 5
    assert not result["errors"]
    assert not result["warnings"]


def test_invalid_email():

    customer = replace(
        TEST_CUSTOMER,
        email="invalid-email",
    )

    result = validate_form_readiness(
        make_form(),
        make_result(),
        customer,
    )

    assert result["status"] == NOT_READY


def test_invalid_phone():

    customer = replace(
        TEST_CUSTOMER,
        phone="123",
    )

    result = validate_form_readiness(
        make_form(),
        make_result(),
        customer,
    )

    assert result["status"] == NOT_READY


def test_invalid_zip_code():

    customer = replace(
        TEST_CUSTOMER,
        zip_code="ABC",
    )

    result = validate_form_readiness(
        make_form(),
        make_result(),
        customer,
    )

    assert result["status"] == NOT_READY


def test_missing_required_value():

    customer = replace(
        TEST_CUSTOMER,
        first_name="",
    )

    result = validate_form_readiness(
        make_form(),
        make_result(),
        customer,
    )

    assert result["status"] == NOT_READY


def test_failed_field():

    filling = make_result()

    filling["filled"].remove("email")
    filling["failed"].append("email")

    result = validate_form_readiness(
        make_form(),
        filling,
        TEST_CUSTOMER,
    )

    assert result["status"] == NOT_READY


def test_skipped_required_field():

    filling = make_result()

    filling["filled"].remove("phone")
    filling["skipped"].append("phone")

    result = validate_form_readiness(
        make_form(),
        filling,
        TEST_CUSTOMER,
    )

    assert result["status"] == NOT_READY


def test_unmapped_required_field():

    form = make_form()

    form["fields"].append({
        "tag": "input",
        "type": "text",
        "label": "Customer Reference Number",
        "required": True,
    })

    result = validate_form_readiness(
        form,
        make_result(),
        TEST_CUSTOMER,
    )

    assert result["status"] == NOT_READY


def test_ambiguous_required_field():

    form = make_form()

    form["fields"].append({
        "tag": "input",
        "type": "email",
        "label": "Email",
        "required": True,
    })

    result = validate_form_readiness(
        form,
        make_result(),
        TEST_CUSTOMER,
    )

    assert result["status"] == NOT_READY

    assert any(
        "Ambiguous required field" in error
        for error in result["errors"]
    )


def test_optional_consent_ignored():

    form = make_form()

    form["fields"].append({
        "tag": "input",
        "type": "checkbox",
        "label": "Marketing consent",
        "required": False,
    })

    result = validate_form_readiness(
        form,
        make_result(),
        TEST_CUSTOMER,
    )

    assert result["status"] == READY


def test_required_consent_needs_review():

    form = make_form()

    form["fields"].append({
        "tag": "input",
        "type": "checkbox",
        "label": "I agree to the terms",
        "required": True,
    })

    result = validate_form_readiness(
        form,
        make_result(),
        TEST_CUSTOMER,
    )

    assert result["status"] == REVIEW_REQUIRED
    assert result["warnings"]


def test_empty_form():

    form = {"fields": []}

    result = validate_form_readiness(
        form,
        make_result(),
        TEST_CUSTOMER,
    )

    assert result["status"] == NOT_READY


def test_submission_always_disabled():

    result = validate_form_readiness(
        make_form(),
        make_result(),
        TEST_CUSTOMER,
    )

    assert result["submission_enabled"] is False

@pytest.mark.parametrize(
    "field_status, browser_status, expected",
    [
        (READY, READY, READY),
        (READY, REVIEW_REQUIRED, REVIEW_REQUIRED),
        (REVIEW_REQUIRED, READY, REVIEW_REQUIRED),
        (
            REVIEW_REQUIRED,
            REVIEW_REQUIRED,
            REVIEW_REQUIRED,
        ),
        (READY, NOT_READY, NOT_READY),
        (NOT_READY, READY, NOT_READY),
        (NOT_READY, REVIEW_REQUIRED, NOT_READY),
        (REVIEW_REQUIRED, NOT_READY, NOT_READY),
        (NOT_READY, NOT_READY, NOT_READY),
    ],
)
def test_combined_validation(
    field_status,
    browser_status,
    expected,
):

    field_result = {
        "status": field_status,
        "validated": ["email", "phone"],
        "errors": [],
        "warnings": [],
    }

    browser_result = {
        "status": browser_status,
        "checked": 2,
        "errors": [],
        "warnings": [],
    }

    result = combine_validation_results(
        field_result,
        browser_result,
    )

    assert result["status"] == expected
    assert result["submission_enabled"] is False
    assert result["browser_checked"] == 2


def test_combined_validation_preserves_errors():

    field_result = {
        "status": NOT_READY,
        "validated": [],
        "errors": ["Invalid email"],
        "warnings": [],
    }

    browser_result = {
        "status": NOT_READY,
        "checked": 1,
        "errors": ["Pattern mismatch"],
        "warnings": [],
    }

    result = combine_validation_results(
        field_result,
        browser_result,
    )

    assert result["status"] == NOT_READY
    assert len(result["errors"]) == 2


def test_combined_validation_preserves_warnings():

    field_result = {
        "status": REVIEW_REQUIRED,
        "validated": ["email"],
        "errors": [],
        "warnings": ["Manual review required"],
    }

    browser_result = {
        "status": READY,
        "checked": 1,
        "errors": [],
        "warnings": [],
    }

    result = combine_validation_results(
        field_result,
        browser_result,
    )

    assert result["status"] == REVIEW_REQUIRED
    assert len(result["warnings"]) == 1