"""Implementacje bramek zewnętrznych i powiadomień dla środowiska DEV/testowego."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from missed_calls.exceptions import SmsDeliveryError
from missed_calls.models import EmployeeNotification, SmsResult
from missed_calls.validators import mask_phone_number

logger = logging.getLogger(__name__)


class MockSmsGateway:
    """Symulowana bramka SMS używana lokalnie oraz w testach automatycznych."""

    def __init__(self, should_fail: bool = False) -> None:
        self.should_fail = should_fail
        self.sent_messages: list[SmsResult] = []

    def send_sms(self, recipient: str, message: str) -> SmsResult:
        """Symuluje wysyłkę SMS-a i loguje operację z zamaskowanym numerem."""
        if self.should_fail:
            raise SmsDeliveryError("Bramka SMS tymczasowo niedostępna.")

        result = SmsResult(
            recipient=recipient,
            message=message,
            sent_at=datetime.now(timezone.utc),
            provider_message_id=f"sms-{uuid.uuid4().hex[:10]}",
        )
        self.sent_messages.append(result)
        logger.info(
            "SMS wysłany do %s (id=%s)",
            mask_phone_number(recipient),
            result.provider_message_id,
        )
        return result


class PanelEmployeeNotifier:
    """Kanał powiadomień pracowników w panelu webowym."""

    def __init__(self) -> None:
        self._notifications: list[EmployeeNotification] = []

    def notify(self, notification: EmployeeNotification) -> None:
        """Dodaje nowe powiadomienie na początek listy dla firmy."""
        self._notifications.insert(0, notification)
        logger.info(
            "Powiadomienie %s dla firmy %s (priorytet=%s)",
            notification.notification_id,
            notification.company_id,
            notification.priority,
        )

    def list_notifications(self, company_id: str) -> list[EmployeeNotification]:
        """Zwraca listę powiadomień wygenerowanych dla wskazanej firmy."""
        return [
            item for item in self._notifications if item.company_id == company_id
        ]
