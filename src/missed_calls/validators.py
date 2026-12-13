"""Walidacja i normalizacja danych wejściowych modułu (zasada DRY)."""

from __future__ import annotations

import re
from typing import Optional

from missed_calls.exceptions import ValidationError

MIN_RING_TIMEOUT_SECONDS = 10
MAX_RING_TIMEOUT_SECONDS = 60
MIN_SMS_TEMPLATE_LENGTH = 10
MAX_SMS_TEMPLATE_LENGTH = 320

_POLISH_E164_PATTERN = re.compile(r"^\+48\d{9}$")
_PRIVATE_CALLER_MARKERS = {"", "PRIVATE", "ANONYMOUS", "WITHHELD", "UNKNOWN"}


def is_private_number(phone_number: Optional[str]) -> bool:
    """Zwraca True, jeśli numer dzwoniącego jest zastrzeżony lub pusty (TC-03)."""
    if phone_number is None:
        return True
    return phone_number.strip().upper() in _PRIVATE_CALLER_MARKERS


def mask_phone_number(phone_number: Optional[str]) -> str:
    """Maskuje numer telefonu na potrzeby logów zgodnie z RODO (SNP-47, DoD #5).

    Przykład: ``+48600111222`` -> ``+48 *** *** 222``.
    """
    if is_private_number(phone_number):
        return "PRIVATE"
    raw = (phone_number or "").strip()
    digits = re.sub(r"\D", "", raw)
    if len(digits) >= 3:
        prefix = "+48 " if raw.startswith("+48") or len(digits) == 11 else ""
        return f"{prefix}*** *** {digits[-3:]}"
    return "***"


def normalize_polish_phone(phone_number: str) -> str:
    """Waliduje i normalizuje polski numer telefonu do formatu +48XXXXXXXXX (SNP-8).

    Akceptuje numery z opcjonalnymi spacjami lub myślnikami oraz 9-cyfrowe
    numery krajowe (dodając prefiks +48).
    """
    if not phone_number or not isinstance(phone_number, str):
        raise ValidationError("Numer telefonu firmy jest wymagany.")

    cleaned = re.sub(r"[\s\-()]+", "", phone_number.strip())
    if cleaned.startswith("0048") and len(cleaned) == 13:
        cleaned = "+" + cleaned[2:]
    elif len(cleaned) == 9 and cleaned.isdigit():
        cleaned = "+48" + cleaned

    if not _POLISH_E164_PATTERN.match(cleaned):
        raise ValidationError(
            "Nieprawidłowy format numeru telefonu. Oczekiwano formatu +48XXXXXXXXX."
        )
    return cleaned


def validate_ring_timeout(seconds: int) -> int:
    """Waliduje czas oczekiwania na odebranie w zakresie 10–60 s (SNP-9)."""
    if not isinstance(seconds, int) or isinstance(seconds, bool):
        raise ValidationError("Czas oczekiwania musi być liczbą całkowitą.")
    if not (MIN_RING_TIMEOUT_SECONDS <= seconds <= MAX_RING_TIMEOUT_SECONDS):
        raise ValidationError(
            f"Czas oczekiwania musi mieścić się w przedziale "
            f"{MIN_RING_TIMEOUT_SECONDS}–{MAX_RING_TIMEOUT_SECONDS} sekund."
        )
    return seconds


def validate_sms_template(template: str) -> str:
    """Waliduje treść szablonu SMS konfigurowaną przez właściciela firmy (SNP-14)."""
    if not template or not isinstance(template, str):
        raise ValidationError("Treść szablonu SMS nie może być pusta.")
    normalized = template.strip()
    if len(normalized) < MIN_SMS_TEMPLATE_LENGTH:
        raise ValidationError(
            f"Treść SMS musi zawierać co najmniej {MIN_SMS_TEMPLATE_LENGTH} znaków."
        )
    if len(normalized) > MAX_SMS_TEMPLATE_LENGTH:
        raise ValidationError(
            f"Treść SMS może zawierać maksymalnie {MAX_SMS_TEMPLATE_LENGTH} znaków."
        )
    return normalized
