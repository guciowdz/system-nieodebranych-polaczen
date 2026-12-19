"""Wyjątki domenowe modułu obsługi nieodebranych połączeń."""

from __future__ import annotations


class MissedCallModuleError(Exception):
    """Bazowy wyjątek dla błędów domenowych modułu."""


class ValidationError(MissedCallModuleError):
    """Dane wejściowe nie spełniają reguł walidacji."""


class CompanyNotFoundError(MissedCallModuleError):
    """Nie znaleziono konfiguracji firmy dla podanego numeru lub ID."""


class MissedCallNotFoundError(MissedCallModuleError):
    """Nie znaleziono rekordu nieodebranego połączenia."""


class SmsDeliveryError(MissedCallModuleError):
    """Bramka SMS nie zdołała wysłać wiadomości."""


class WebhookAuthError(MissedCallModuleError):
    """Nieautoryzowane wywołanie webhooka operatora."""


class AuthError(MissedCallModuleError):
    """Błędne dane logowania lub nieważna sesja użytkownika."""


class ForbiddenError(MissedCallModuleError):
    """Brak uprawnień do wykonania operacji administracyjnej."""


class UserNotFoundError(MissedCallModuleError):
    """Nie znaleziono wskazanego konta użytkownika."""
