"""Protokoły warstwy danych, bramki SMS i powiadomień pracowników."""

from __future__ import annotations

from datetime import datetime
from typing import Optional, Protocol

from missed_calls.models import (
    CompanyConfig,
    EmployeeNotification,
    MissedCallRecord,
    SmsResult,
)


class CompanyRepository(Protocol):
    """Dostęp do konfiguracji firm."""

    def save(self, company: CompanyConfig) -> CompanyConfig:
        """Zapisuje lub aktualizuje konfigurację firmy."""

    def get_by_id(self, company_id: str) -> Optional[CompanyConfig]:
        """Zwraca konfigurację firmy na podstawie identyfikatora."""

    def get_by_phone(self, phone_number: str) -> Optional[CompanyConfig]:
        """Zwraca konfigurację firmy na podstawie znormalizowanego numeru telefonu."""


class MissedCallRepository(Protocol):
    """Dostęp do rejestru nieodebranych połączeń."""

    def save(self, record: MissedCallRecord) -> MissedCallRecord:
        """Zapisuje nowe nieodebrane połączenie."""

    def update(self, record: MissedCallRecord) -> MissedCallRecord:
        """Aktualizuje istniejący rekord połączenia."""

    def get_by_id(self, call_id: str) -> Optional[MissedCallRecord]:
        """Pobiera rekord połączenia po identyfikatorze."""

    def list_by_company(self, company_id: str) -> list[MissedCallRecord]:
        """Zwraca listę nieodebranych połączeń danej firmy od najnowszych."""

    def find_last_sent_sms_time(
        self, company_id: str, caller_number: str
    ) -> Optional[datetime]:
        """Zwraca czas ostatniej udanej wysyłki SMS do numeru w ramach firmy."""


class SmsGateway(Protocol):
    """Interfejs bramki SMS."""

    def send_sms(self, recipient: str, message: str) -> SmsResult:
        """Wysyła wiadomość SMS pod wskazany numer telefonu."""


class EmployeeNotifier(Protocol):
    """Interfejs kanału powiadamiania pracowników."""

    def notify(self, notification: EmployeeNotification) -> None:
        """Dostarcza powiadomienie o nieodebranym połączeniu."""

    def list_notifications(self, company_id: str) -> list[EmployeeNotification]:
        """Zwraca listę powiadomień dla wskazanej firmy."""


__all__ = [
    "CompanyRepository",
    "EmployeeNotifier",
    "MissedCallRepository",
    "SmsGateway",
]
