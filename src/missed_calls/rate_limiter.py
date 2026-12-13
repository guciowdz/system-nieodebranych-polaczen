"""Moduł ograniczania częstotliwości wysyłki SMS (SNP-15, SNP-53, zasada SRP)."""

from __future__ import annotations

from datetime import datetime, timedelta

from missed_calls.exceptions import ValidationError
from missed_calls.interfaces import MissedCallRepository


class SmsRateLimiter:
    """Egzekwuje limit jednego SMS-a do tego samego numeru w zadanym oknie czasu."""

    def __init__(
        self,
        call_repo: MissedCallRepository,
        cooldown_minutes: int = 30,
    ) -> None:
        if cooldown_minutes <= 0:
            raise ValidationError(
                "Okno limitu SMS (cooldown_minutes) musi być dodatnią liczbą minut."
            )
        self._call_repo = call_repo
        self._cooldown = timedelta(minutes=cooldown_minutes)

    @property
    def cooldown_minutes(self) -> int:
        """Zwraca skonfigurowany czas blokady w minutach."""
        return int(self._cooldown.total_seconds() // 60)

    def can_send_sms(
        self,
        company_id: str,
        caller_number: str,
        now: datetime,
    ) -> bool:
        """Zwraca True, jeśli numer nie otrzymał SMS-a w bieżącym oknie blokady."""
        last_sent = self._call_repo.find_last_sent_sms_time(
            company_id, caller_number
        )
        if last_sent is None:
            return True
        return (now - last_sent) >= self._cooldown
