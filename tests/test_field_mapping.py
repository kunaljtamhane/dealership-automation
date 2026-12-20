import pytest

from src.field_mapping import (
    classify_field,
    map_form_fields,
)


@pytest.mark.parametrize(
    "attributes, expected",
    [
        ({"label": "First Name *"}, "first_name"),
        ({"label": "Last Name *"}, "last_name"),
        ({"name": "firstName"}, "first_name"),
        ({"name": "last_name"}, "last_name"),
        ({"name": "fname"}, "first_name"),
        ({"name": "lname"}, "last_name"),
        ({"placeholder": "Full Name"}, "full_name"),
        ({"placeholder": "Email Address"}, "email"),
        ({"type": "email"}, "email"),
        ({"type": "tel"}, "phone"),
        ({"aria_label": "Phone Number"}, "phone"),
        ({"placeholder": "Mobile Phone"}, "phone"),
        ({"label": "ZIP Code *"}, "zip_code"),
        ({"name": "postalCode"}, "zip_code"),
        ({"autocomplete": "given-name"}, "first_name"),
        ({"autocomplete": "family-name"}, "last_name"),
        ({"autocomplete": "postal-code"}, "zip_code"),
        ({"placeholder": "Message (optional)"}, "message"),
        ({"label": "Comments"}, "message"),
        ({"type": "hidden"}, None),
        ({"type": "checkbox", "label": "Email offers"}, None),
        ({"type": "password"}, None),
        ({"type": "submit"}, None),
        ({"label": "Unknown Field"}, None),
        ({"label": "Email", "disabled": True}, None),
        ({"label": "Email", "type": "tel"}, None),
    ],
)
def test_classify_field(attributes, expected):

    field = {
        "tag": "input",
        "type": "text",
        **attributes,
    }

    assert classify_field(field) == expected


def test_dealership_inquiry_form():

    form = {
        "fields": [
            {"tag": "input", "label": "First Name *"},
            {"tag": "input", "label": "Last Name *"},
            {"tag": "input", "type": "email"},
            {"tag": "input", "type": "tel"},
            {"tag": "input", "label": "ZIP Code"},
            {"tag": "textarea", "label": "Message"},
            {"tag": "input", "type": "checkbox"},
        ]
    }

    result = map_form_fields(form)

    assert len(result["mapped"]) == 6
    assert len(result["ignored"]) == 1
    assert len(result["unmapped"]) == 0
    assert len(result["ambiguous"]) == 0


def test_duplicate_email_fields():

    form = {
        "fields": [
            {"tag": "input", "type": "email"},
            {"tag": "input", "type": "email"},
        ]
    }

    result = map_form_fields(form)

    assert "email" not in result["mapped"]
    assert "email" in result["ambiguous"]


def test_required_unknown_field():

    form = {
        "fields": [
            {
                "tag": "input",
                "label": "Reference Code",
                "required": True,
            }
        ]
    }

    result = map_form_fields(form)

    assert len(result["unmapped"]) == 1
    assert result["unmapped"][0]["field"]["required"]

def test_preferred_contact_method():

    field = {
        "tag": "select",
        "type": "select-one",
        "label": "Preferred Method of Contact*",
        "required": True,
        "options": ["Email", "Phone", "Text"],
    }

    assert classify_field(field) == "contact_method"


def test_contact_preference():

    field = {
        "tag": "select",
        "type": "select-one",
        "label": "Contact Preference",
    }

    assert classify_field(field) == "contact_method"


def test_unrelated_dropdown():

    field = {
        "tag": "select",
        "type": "select-one",
        "label": "Vehicle Model",
    }

    assert classify_field(field) is None
@pytest.mark.parametrize(
    "placeholder",
    [
        "How can we help?",
        "How may we help you?",
        "How can we assist you?",
        "What can we help you with?",
        "Tell us more",
        "Additional Details",
    ],
)
def test_conversational_message_fields(placeholder):

    field = {
        "tag": "textarea",
        "type": "textarea",
        "placeholder": placeholder,
    }

    assert classify_field(field) == "message"
