"""Serwis domenowy obsługujący nieodebrane połączenia, SMS-y i powiadomienia."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from missed_calls.exceptions import (
    CompanyNotFoundError,
    MissedCallNotFoundError,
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
from missed_calls.validators import (
    is_private_number,
    mask_phone_number,
    normalize_polish_phone,
    validate_ring_timeout,
    validate_sms_template,
)

logger = logging.getLogger(__name__)


class MissedCallService:
    """Orkiestruje proces obsługi nieodebranego połączenia (SNP-5..SNP-15)."""

    def __init__(
        self,
        company_repo: CompanyRepository,
        call_repo: MissedCallRepository,
        sms_gateway: SmsGateway,
        notifier: EmployeeNotifier,
    ) -> None:
        self._company_repo = company_repo
        self._call_repo = call_repo
        self._sms_gateway = sms_gateway
        self._notifier = notifier

    def configure_company(
        self,
        company_id: str,
        name: str,
        phone_number: str,
        ring_timeout_seconds: int = 20,
        sms_template: str = (
            "Przepraszamy, nie moglismy odebrac polaczenia. Oddzwonimy w ciagu 5 minut."
        ),
    ) -> CompanyConfig:
        """Waliduje i zapisuje konfigurację firmy (SNP-8, SNP-9, SNP-14)."""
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

    def handle_call_event(self, event: CallEvent) -> Optional[MissedCallRecord]:
        """Przetwarza zdarzenie połączenia z webhooka operatora (SNP-5, SNP-6, SNP-7, SNP-15).

        Zwraca utworzony rekord MissedCallRecord lub None, jeśli połączenie
        zostało odebrane bądź rozłączone przed progiem czasu oczekiwania.
        """
        company_phone = normalize_polish_phone(event.company_phone_number)
        company = self._company_repo.get_by_phone(company_phone)
        if company is None:
            raise CompanyNotFoundError(
                f"Nie znaleziono firmy dla numeru {company_phone}."
            )

        if event.ring_duration_seconds < 0:
            raise ValidationError("Czas dzwonienia nie może być ujemny.")

        if event.status != CallStatus.MISSED:
            return None

        if event.ring_duration_seconds < company.ring_timeout_seconds:
            return None

        normalized_caller: Optional[str] = None
        if is_private_number(event.caller_number):
            sms_status = SmsDeliveryStatus.SKIPPED_PRIVATE_NUMBER
            logger.info(
                "Nieodebrane połączenie z numeru zastrzeżonego dla firmy %s",
                company.company_id,
            )
        else:
            normalized_caller = normalize_polish_phone(event.caller_number or "")
            last_sent = self._call_repo.find_last_sent_sms_time(
                company.company_id, normalized_caller
            )
            if last_sent is not None and (
                event.occurred_at - last_sent < timedelta(minutes=30)
            ):
                sms_status = SmsDeliveryStatus.SKIPPED_RATE_LIMIT
                logger.info(
                    "Pominięto SMS (limit 30 min) dla numeru %s w firmie %s",
                    mask_phone_number(normalized_caller),
                    company.company_id,
                )
            else:
                self._sms_gateway.send_sms(normalized_caller, company.sms_template)
                sms_status = SmsDeliveryStatus.SENT
                logger.info(
                    "Wysłano automatyczny SMS do %s dla firmy %s",
                    mask_phone_number(normalized_caller),
                    company.company_id,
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

        caller_label = normalized_caller or "Numer zastrzeżony"
        notification = EmployeeNotification(
            notification_id=f"notif-{uuid.uuid4().hex[:10]}",
            company_id=company.company_id,
            call_id=record.call_id,
            caller_display=caller_label,
            message=f"Nieodebrane połączenie od {caller_label}. Oddzwoń w ciągu 5 minut.",
            created_at=event.occurred_at,
            priority="NORMAL",
        )
        self._notifier.notify(notification)
        return record

    def list_missed_calls(self, company_id: str) -> list[MissedCallRecord]:
        """Zwraca listę nieodebranych połączeń dla panelu pracownika (SNP-12)."""
        if self._company_repo.get_by_id(company_id) is None:
            raise CompanyNotFoundError(f"Nie znaleziono firmy o ID '{company_id}'.")
        return self._call_repo.list_by_company(company_id)

    def mark_call_as_handled(
        self, call_id: str, employee_name: str
    ) -> MissedCallRecord:
        """Oznacza nieodebrane połączenie jako obsłużone przez pracownika (SNP-13)."""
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

    def list_notifications(self, company_id: str) -> list[EmployeeNotification]:
        """Zwraca powiadomienia pracownika dla wybranej firmy (SNP-7)."""
        if self._company_repo.get_by_id(company_id) is None:
            raise CompanyNotFoundError(f"Nie znaleziono firmy o ID '{company_id}'.")
        return self._notifier.list_notifications(company_id)
