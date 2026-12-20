from src.field_mapping import classify_field, map_form_fields


def test_phone_and_postal_code_share_tel_type():
    fields = [
        dict(tag="input", type="tel", label="*Phone:", name="Phone"),
        dict(tag="input", type="tel", label="*Zip Code", name="Zip",
             id="ZipCodeEpriceModal", placeholder="ZIP Code",
             autocomplete="postal-code", required=True),
    ]
    result = map_form_fields({"fields": fields})
    assert result["mapped"]["phone"]["index"] == 0
    assert result["mapped"]["zip_code"]["index"] == 1
    assert not result["ambiguous"]
    assert not result["unmapped"]


def test_section_postal_autocomplete():
    assert classify_field(dict(tag="input", type="tel",
                               autocomplete="shipping postal-code")) == "zip_code"


def test_bare_tel_is_phone():
    assert classify_field(dict(tag="input", type="tel")) == "phone"


def test_phone_label_conflicting_with_postal_code():
    assert classify_field(dict(tag="input", type="tel", label="Phone",
                               autocomplete="postal-code")) is None


def test_phone_autocomplete_conflicting_with_zip():
    assert classify_field(dict(tag="input", type="tel", label="ZIP Code",
                               autocomplete="tel")) is None
