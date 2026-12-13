"""Wyjątki domenowe modułu obsługi nieodebranych połączeń."""

from __future__ import annotations


class MissedCallModuleError(Exception):
    """Bazowy wyjątek dla wszystkich błędów domenowych modułu."""


class ValidationError(MissedCallModuleError):
    """Zgłaszany, gdy dane wejściowe nie spełniają reguł walidacji."""


class CompanyNotFoundError(MissedCallModuleError):
    """Zgłaszany, gdy nie znaleziono konfiguracji firmy dla danego numeru lub ID."""


class MissedCallNotFoundError(MissedCallModuleError):
    """Zgłaszany, gdy nie znaleziono rekordu nieodebranego połączenia."""


class SmsDeliveryError(MissedCallModuleError):
    """Zgłaszany, gdy bramka SMS nie zdołała wysłać wiadomości."""


class WebhookAuthError(MissedCallModuleError):
    """Zgłaszany przy nieautoryzowanym wywołaniu webhooka operatora."""


class AuthError(MissedCallModuleError):
    """Zgłaszany przy błędnych danych logowania lub nieważnej sesji (SNP-11)."""
