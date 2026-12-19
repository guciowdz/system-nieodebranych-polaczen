"""Serwis domenowy obsługujący nieodebrane połączenia, SMS-y i powiadomienia."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from missed_calls.config import DEFAULT_SMS_TEMPLATE
from missed_calls.exceptions import (
    CompanyNotFoundError,
    MissedCallNotFoundError,
    SmsDeliveryError,
    ValidationError,
)
from missed_calls.interfaces import (
    CompanyRepository,
    EmployeeNotifier,
    MissedCallRepository,
    SmsGateway,
)
from missed_calls.models import (
    CallEvent,
    CallStatus,
    CompanyConfig,
    EmployeeNotification,
    HandlingStatus,
    MissedCallRecord,
    SmsDeliveryStatus,
)
from missed_calls.rate_limiter import SmsRateLimiter
from missed_calls.validators import (
    is_private_number,
    mask_phone_number,
    normalize_polish_phone,
    validate_ring_timeout,
    validate_sms_template,
)

logger = logging.getLogger(__name__)


class MissedCallService:
    """Realizuje logikę wykrywania nieodebranych połączeń, wysyłki SMS i powiadomień."""

    def __init__(
        self,
        company_repo: CompanyRepository,
        call_repo: MissedCallRepository,
        sms_gateway: SmsGateway,
        notifier: EmployeeNotifier,
        rate_limiter: Optional[SmsRateLimiter] = None,
    ) -> None:
        self._company_repo = company_repo
        self._call_repo = call_repo
        self._sms_gateway = sms_gateway
        self._notifier = notifier
        self._rate_limiter = rate_limiter or SmsRateLimiter(call_repo)

    def configure_company(
        self,
        company_id: str,
        name: str,
        phone_number: str,
        ring_timeout_seconds: int = 20,
        sms_template: str = DEFAULT_SMS_TEMPLATE,
    ) -> CompanyConfig:
        """Waliduje i zapisuje pełną konfigurację firmy."""
        if not company_id or not company_id.strip():
            raise ValidationError("Identyfikator firmy jest wymagany.")
        if not name or not name.strip():
            raise ValidationError("Nazwa firmy jest wymagana.")

        config = CompanyConfig(
            company_id=company_id.strip(),
            name=name.strip(),
            phone_number=normalize_polish_phone(phone_number),
            ring_timeout_seconds=validate_ring_timeout(ring_timeout_seconds),
            sms_template=validate_sms_template(sms_template),
        )
        return self._company_repo.save(config)

    def update_sms_template(
        self, company_id: str, sms_template: str
    ) -> CompanyConfig:
        """Aktualizuje treść automatycznego SMS-a dla istniejącej firmy."""
        existing = self._company_repo.get_by_id(company_id)
        if existing is None:
            raise CompanyNotFoundError(f"Nie znaleziono firmy o ID '{company_id}'.")

        updated = CompanyConfig(
            company_id=existing.company_id,
            name=existing.name,
            phone_number=existing.phone_number,
            ring_timeout_seconds=existing.ring_timeout_seconds,
            sms_template=validate_sms_template(sms_template),
        )
        return self._company_repo.save(updated)

    def handle_call_event(self, event: CallEvent) -> Optional[MissedCallRecord]:
        """Przetwarza zdarzenie połączenia z webhooka operatora.

        Zwraca zapisany rekord albo None, jeśli połączenie zostało odebrane
        bądź rozłączone przed progiem czasu oczekiwania.
        """
        company = self._resolve_company(event.company_phone_number)
        if not self._is_qualifying_missed_call(event, company):
            return None

        normalized_caller = self._normalize_caller(event.caller_number)
        sms_status = self._dispatch_sms(
            company=company,
            caller_number=normalized_caller,
            occurred_at=event.occurred_at,
        )

        record = MissedCallRecord(
            call_id=f"call-{uuid.uuid4().hex[:10]}",
            company_id=company.company_id,
            caller_number=normalized_caller,
            occurred_at=event.occurred_at,
            ring_duration_seconds=event.ring_duration_seconds,
            sms_status=sms_status,
        )
        self._call_repo.save(record)
        self._notifier.notify(self._build_employee_notification(record))
        return record

    def _resolve_company(self, company_phone_number: str) -> CompanyConfig:
        company_phone = normalize_polish_phone(company_phone_number)
        company = self._company_repo.get_by_phone(company_phone)
        if company is None:
            raise CompanyNotFoundError(
                f"Nie znaleziono firmy dla numeru {mask_phone_number(company_phone)}."
            )
        return company

    @staticmethod
    def _is_qualifying_missed_call(
        event: CallEvent, company: CompanyConfig
    ) -> bool:
        if event.ring_duration_seconds < 0:
            raise ValidationError("Czas dzwonienia nie może być ujemny.")
        return (
            event.status == CallStatus.MISSED
            and event.ring_duration_seconds >= company.ring_timeout_seconds
        )

    @staticmethod
    def _normalize_caller(caller_number: Optional[str]) -> Optional[str]:
        if is_private_number(caller_number):
            return None
        return normalize_polish_phone(caller_number or "")

    def _dispatch_sms(
        self,
        company: CompanyConfig,
        caller_number: Optional[str],
        occurred_at: datetime,
    ) -> SmsDeliveryStatus:
        if caller_number is None:
            logger.info(
                "Nieodebrane połączenie z numeru zastrzeżonego dla firmy %s",
                company.company_id,
            )
            return SmsDeliveryStatus.SKIPPED_PRIVATE_NUMBER

        masked = mask_phone_number(caller_number)
        if not self._rate_limiter.can_send_sms(
            company.company_id, caller_number, occurred_at
        ):
            logger.info(
                "Pominięto SMS (limit %d min) dla numeru %s w firmie %s",
                self._rate_limiter.cooldown_minutes,
                masked,
                company.company_id,
            )
            return SmsDeliveryStatus.SKIPPED_RATE_LIMIT

        try:
            self._sms_gateway.send_sms(caller_number, company.sms_template)
        except SmsDeliveryError as exc:
            logger.warning(
                "Błąd wysyłki SMS do %s w firmie %s: %s",
                masked,
                company.company_id,
                exc,
            )
            return SmsDeliveryStatus.FAILED

        logger.info(
            "Wysłano automatyczny SMS do %s dla firmy %s",
            masked,
            company.company_id,
        )
        return SmsDeliveryStatus.SENT

    @staticmethod
    def _build_employee_notification(
        record: MissedCallRecord,
    ) -> EmployeeNotification:
        caller_label = record.caller_number or "Numer zastrzeżony"
        if record.sms_status == SmsDeliveryStatus.FAILED:
            priority = "HIGH"
            message = (
                f"PILNE: Nie udało się wysłać SMS do {caller_label}. "
                "Oddzwoń w pierwszej kolejności."
            )
        else:
            priority = "NORMAL"
            message = (
                f"Nieodebrane połączenie od {caller_label}. "
                "Oddzwoń w ciągu 5 minut."
            )

        return EmployeeNotification(
            notification_id=f"notif-{uuid.uuid4().hex[:10]}",
            company_id=record.company_id,
            call_id=record.call_id,
            caller_display=caller_label,
            message=message,
            created_at=record.occurred_at,
            priority=priority,
            target_url=f"/api/v1/companies/{record.company_id}/missed-calls",
        )

    def list_missed_calls(
        self, company_id: str, include_handled: bool = False
    ) -> list[MissedCallRecord]:
        """Zwraca listę nieodebranych połączeń (domyślnie tylko nieobsłużone)."""
        if self._company_repo.get_by_id(company_id) is None:
            raise CompanyNotFoundError(f"Nie znaleziono firmy o ID '{company_id}'.")
        records = self._call_repo.list_by_company(company_id)
        if include_handled:
            return records
        return [r for r in records if r.handling_status == HandlingStatus.PENDING]

    def mark_call_as_handled(
        self, call_id: str, employee_name: str
    ) -> MissedCallRecord:
        """Oznacza nieodebrane połączenie jako obsłużone przez pracownika."""
        if not employee_name or not employee_name.strip():
            raise ValidationError("Imię pracownika jest wymagane.")

        record = self._call_repo.get_by_id(call_id)
        if record is None:
            raise MissedCallNotFoundError(
                f"Nie znaleziono połączenia o ID '{call_id}'."
            )

        record.handling_status = HandlingStatus.HANDLED
        record.handled_by = employee_name.strip()
        record.handled_at = datetime.now(timezone.utc)
        return self._call_repo.update(record)

    def update_sms_delivery_status(
        self, call_id: str, new_status: SmsDeliveryStatus
    ) -> MissedCallRecord:
        """Aktualizuje status doręczenia SMS-a z raportu bramki (SNP-16)."""
        allowed = {
            SmsDeliveryStatus.SENT,
            SmsDeliveryStatus.DELIVERED,
            SmsDeliveryStatus.FAILED,
        }
        if new_status not in allowed:
            raise ValidationError(
                "Dozwolone statusy raportu doręczenia: SENT, DELIVERED, FAILED."
            )

        record = self._call_repo.get_by_id(call_id)
        if record is None:
            raise MissedCallNotFoundError(
                f"Nie znaleziono połączenia o ID '{call_id}'."
            )

        record.sms_status = new_status
        updated = self._call_repo.update(record)
        if new_status == SmsDeliveryStatus.FAILED:
            self._notifier.notify(self._build_employee_notification(updated))
        return updated

    def list_notifications(self, company_id: str) -> list[EmployeeNotification]:
        """Zwraca powiadomienia pracownika dla wskazanej firmy."""
        if self._company_repo.get_by_id(company_id) is None:
            raise CompanyNotFoundError(f"Nie znaleziono firmy o ID '{company_id}'.")
        return self._notifier.list_notifications(company_id)
