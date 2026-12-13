"""Testy jednostkowe walidatorów danych wejściowych."""

import pytest

from missed_calls.exceptions import ValidationError
from missed_calls.validators import (
    is_private_number,
    mask_phone_number,
    normalize_polish_phone,
    validate_ring_timeout,
    validate_sms_template,
)


class TestPhoneValidation:
    def test_normalizes_valid_polish_formats(self) -> None:
        assert normalize_polish_phone("+48501234567") == "+48501234567"
        assert normalize_polish_phone("+48 501-234-567") == "+48501234567"
        assert normalize_polish_phone("501 234 567") == "+48501234567"
        assert normalize_polish_phone("0048501234567") == "+48501234567"

    @pytest.mark.parametrize("raw", ["", "12345", "+49123456789", "abc", "+4850123456"])
    def test_rejects_invalid_phone_numbers(self, raw: str) -> None:
        with pytest.raises(ValidationError):
            normalize_polish_phone(raw)

    @pytest.mark.parametrize("raw", [None, "", "PRIVATE", "anonymous", "WITHHELD"])
    def test_detects_private_numbers(self, raw) -> None:
        assert is_private_number(raw) is True

    def test_recognizes_regular_number_as_not_private(self) -> None:
        assert is_private_number("+48600111222") is False

    def test_masks_phone_number_for_rodo_safe_logging(self) -> None:
        assert mask_phone_number("+48600111222") == "+48 *** *** 222"
        assert mask_phone_number("PRIVATE") == "PRIVATE"
        assert mask_phone_number(None) == "PRIVATE"


class TestRingTimeoutAndTemplateValidation:
    @pytest.mark.parametrize("seconds", [10, 20, 45, 60])
    def test_accepts_valid_timeout_range(self, seconds: int) -> None:
        assert validate_ring_timeout(seconds) == seconds

    @pytest.mark.parametrize("seconds", [0, 9, 61, -5, True])
    def test_rejects_out_of_range_timeout(self, seconds) -> None:
        with pytest.raises(ValidationError):
            validate_ring_timeout(seconds)

    def test_accepts_valid_sms_template_up_to_160_chars(self) -> None:
        text = "  Przepraszamy, oddzwonimy w 5 minut!  "
        assert validate_sms_template(text) == "Przepraszamy, oddzwonimy w 5 minut!"
        assert len(validate_sms_template("a" * 160)) == 160

    @pytest.mark.parametrize("template", ["", "   ", "Za krótki", "x" * 161])
    def test_rejects_invalid_sms_template(self, template: str) -> None:
        with pytest.raises(ValidationError):
            validate_sms_template(template)
