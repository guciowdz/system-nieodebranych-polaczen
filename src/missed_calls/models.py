"""Modele domenowe dla modułu obsługi nieodebranych połączeń (SNP-5..SNP-16)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Optional


class CallStatus(str, Enum):
    """Status połączenia przekazywany przez operatora telefonicznego."""

    ANSWERED = "ANSWERED"
    MISSED = "MISSED"
    CANCELLED = "CANCELLED"


class SmsDeliveryStatus(str, Enum):
    """Status automatycznej wysyłki wiadomości SMS do klienta."""

    SENT = "SENT"
    SKIPPED_PRIVATE_NUMBER = "SKIPPED_PRIVATE_NUMBER"
    SKIPPED_RATE_LIMIT = "SKIPPED_RATE_LIMIT"
    FAILED = "FAILED"


class HandlingStatus(str, Enum):
    """Status obsługi nieodebranego połączenia w panelu pracownika (SNP-12, SNP-13)."""

    PENDING = "PENDING"
    HANDLED = "HANDLED"


@dataclass(frozen=True)
class CompanyConfig:
    """Konfiguracja firmy monitorującej połączenia (SNP-8, SNP-9, SNP-14)."""

    company_id: str
    name: str
    phone_number: str
    ring_timeout_seconds: int = 20
    sms_template: str = (
        "Przepraszamy, nie moglismy odebrac polaczenia. Oddzwonimy w ciagu 5 minut."
    )


@dataclass(frozen=True)
class CallEvent:
    """Zdarzenie telefoniczne odebrane z webhooka operatora (SNP-5)."""

    company_phone_number: str
    caller_number: Optional[str]
    status: CallStatus
    ring_duration_seconds: int
    occurred_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )


@dataclass
class MissedCallRecord:
    """Zapisane nieodebrane połączenie wyświetlane na liście pracownika."""

    call_id: str
    company_id: str
    caller_number: Optional[str]
    occurred_at: datetime
    ring_duration_seconds: int
    sms_status: SmsDeliveryStatus
    handling_status: HandlingStatus = HandlingStatus.PENDING
    handled_by: Optional[str] = None
    handled_at: Optional[datetime] = None


@dataclass(frozen=True)
class SmsResult:
    """Wynik wywołania bramki SMS (SNP-6)."""

    recipient: str
    message: str
    sent_at: datetime
    provider_message_id: str


@dataclass(frozen=True)
class EmployeeNotification:
    """Powiadomienie o nieodebranym połączeniu kierowane do pracownika (SNP-7)."""

    notification_id: str
    company_id: str
    call_id: str
    caller_display: str
    message: str
    created_at: datetime
    priority: str = "NORMAL"
    target_url: str = ""


@dataclass(frozen=True)
class UserAccount:
    """Konto użytkownika (właściciela, pracownika lub administratora — SNP-10, SNP-11)."""

    user_id: str
    email: str
    company_id: str
    company_name: str
    role: str
    is_active: bool
    created_at: datetime
