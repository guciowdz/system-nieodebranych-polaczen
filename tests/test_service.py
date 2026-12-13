"""Testy jednostkowe serwisu MissedCallService."""

from datetime import datetime, timedelta, timezone
import logging

import pytest

from missed_calls.config import DEFAULT_SMS_TEMPLATE
from missed_calls.exceptions import CompanyNotFoundError, ValidationError
from missed_calls.gateways import MockSmsGateway, PanelEmployeeNotifier
from missed_calls.models import (
    CallEvent,
    CallStatus,
    HandlingStatus,
    SmsDeliveryStatus,
)
from missed_calls.rate_limiter import SmsRateLimiter
from missed_calls.repositories import (
    SqliteCompanyRepository,
    SqliteDatabase,
    SqliteMissedCallRepository,
)
from missed_calls.service import MissedCallService


@pytest.fixture
def service_bundle():
    db = SqliteDatabase(":memory:")
    company_repo = SqliteCompanyRepository(db)
    call_repo = SqliteMissedCallRepository(db)
    gateway = MockSmsGateway()
    notifier = PanelEmployeeNotifier()
    service = MissedCallService(company_repo, call_repo, gateway, notifier)
    service.configure_company(
        company_id="restauracja-1",
        name="Restauracja Testowa",
        phone_number="+48501000111",
        ring_timeout_seconds=20,
    )
    yield service, gateway, notifier
    db.close()


def test_missed_call_sends_default_sms_and_notifies_employee(service_bundle) -> None:
    service, gateway, notifier = service_bundle
    event = CallEvent(
        company_phone_number="+48501000111",
        caller_number="+48600111222",
        status=CallStatus.MISSED,
        ring_duration_seconds=25,
    )

    record = service.handle_call_event(event)

    assert record is not None
    assert record.sms_status == SmsDeliveryStatus.SENT
    assert record.handling_status == HandlingStatus.PENDING
    assert len(gateway.sent_messages) == 1
    assert gateway.sent_messages[0].recipient == "+48600111222"
    assert gateway.sent_messages[0].message == DEFAULT_SMS_TEMPLATE
    assert len(notifier.list_notifications("restauracja-1")) == 1


def test_answered_call_or_short_ring_is_ignored(service_bundle) -> None:
    service, gateway, notifier = service_bundle

    answered = service.handle_call_event(
        CallEvent(
            company_phone_number="+48501000111",
            caller_number="+48600111222",
            status=CallStatus.ANSWERED,
            ring_duration_seconds=10,
        )
    )
    too_short = service.handle_call_event(
        CallEvent(
            company_phone_number="+48501000111",
            caller_number="+48600111222",
            status=CallStatus.MISSED,
            ring_duration_seconds=12,
        )
    )

    assert answered is None
    assert too_short is None
    assert len(gateway.sent_messages) == 0
    assert len(notifier.list_notifications("restauracja-1")) == 0


def test_private_number_saved_without_sms(service_bundle) -> None:
    service, gateway, notifier = service_bundle
    event = CallEvent(
        company_phone_number="+48501000111",
        caller_number="PRIVATE",
        status=CallStatus.MISSED,
        ring_duration_seconds=22,
    )

    record = service.handle_call_event(event)

    assert record is not None
    assert record.caller_number is None
    assert record.sms_status == SmsDeliveryStatus.SKIPPED_PRIVATE_NUMBER
    assert len(gateway.sent_messages) == 0
    assert len(notifier.list_notifications("restauracja-1")) == 1


def test_rate_limit_blocks_duplicate_sms_within_30_minutes(service_bundle) -> None:
    service, gateway, _ = service_bundle
    base_time = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)

    first = service.handle_call_event(
        CallEvent(
            company_phone_number="+48501000111",
            caller_number="+48600999888",
            status=CallStatus.MISSED,
            ring_duration_seconds=25,
            occurred_at=base_time,
        )
    )
    second = service.handle_call_event(
        CallEvent(
            company_phone_number="+48501000111",
            caller_number="+48600999888",
            status=CallStatus.MISSED,
            ring_duration_seconds=25,
            occurred_at=base_time + timedelta(minutes=10),
        )
    )
    after_window = service.handle_call_event(
        CallEvent(
            company_phone_number="+48501000111",
            caller_number="+48600999888",
            status=CallStatus.MISSED,
            ring_duration_seconds=25,
            occurred_at=base_time + timedelta(minutes=31),
        )
    )

    assert first is not None and first.sms_status == SmsDeliveryStatus.SENT
    assert second is not None and second.sms_status == SmsDeliveryStatus.SKIPPED_RATE_LIMIT
    assert after_window is not None and after_window.sms_status == SmsDeliveryStatus.SENT
    assert len(gateway.sent_messages) == 2


def test_mark_call_as_handled_updates_status_and_default_list(service_bundle) -> None:
    service, _, _ = service_bundle
    record = service.handle_call_event(
        CallEvent(
            company_phone_number="+48501000111",
            caller_number="+48600555444",
            status=CallStatus.MISSED,
            ring_duration_seconds=30,
        )
    )
    assert record is not None
    assert len(service.list_missed_calls("restauracja-1")) == 1

    updated = service.mark_call_as_handled(record.call_id, "Anna Nowak")

    assert updated.handling_status == HandlingStatus.HANDLED
    assert updated.handled_by == "Anna Nowak"
    assert updated.handled_at is not None
    assert service.list_missed_calls("restauracja-1") == []
    assert len(service.list_missed_calls("restauracja-1", include_handled=True)) == 1


def test_update_sms_template_applies_immediately_and_rejects_empty(service_bundle) -> None:
    service, gateway, _ = service_bundle
    custom_text = "Restauracja Smak: oddzwonimy do Ciebie za chwilę."

    updated = service.update_sms_template("restauracja-1", custom_text)
    assert updated.sms_template == custom_text

    with pytest.raises(ValidationError):
        service.update_sms_template("restauracja-1", "   ")

    service.handle_call_event(
        CallEvent(
            company_phone_number="+48501000111",
            caller_number="+48600444333",
            status=CallStatus.MISSED,
            ring_duration_seconds=25,
        )
    )
    assert gateway.sent_messages[-1].message == custom_text


def test_unknown_company_raises_error(service_bundle) -> None:
    service, _, _ = service_bundle
    with pytest.raises(CompanyNotFoundError):
        service.handle_call_event(
            CallEvent(
                company_phone_number="+48599999999",
                caller_number="+48600111222",
                status=CallStatus.MISSED,
                ring_duration_seconds=25,
            )
        )


def test_negative_ring_duration_raises_validation_error(service_bundle) -> None:
    service, _, _ = service_bundle
    with pytest.raises(ValidationError):
        service.handle_call_event(
            CallEvent(
                company_phone_number="+48501000111",
                caller_number="+48600111222",
                status=CallStatus.MISSED,
                ring_duration_seconds=-1,
            )
        )


def test_sms_gateway_failure_records_call_and_sends_high_priority_alert(
    service_bundle,
) -> None:
    service, gateway, notifier = service_bundle
    gateway.should_fail = True

    record = service.handle_call_event(
        CallEvent(
            company_phone_number="+48501000111",
            caller_number="+48600777888",
            status=CallStatus.MISSED,
            ring_duration_seconds=25,
        )
    )

    assert record is not None
    assert record.sms_status == SmsDeliveryStatus.FAILED
    notifications = notifier.list_notifications("restauracja-1")
    assert len(notifications) == 1
    assert notifications[0].priority == "HIGH"
    assert "PILNE" in notifications[0].message


def test_logs_never_contain_full_caller_phone_number(service_bundle, caplog) -> None:
    service, _, _ = service_bundle
    full_number = "+48600123456"

    with caplog.at_level(logging.INFO):
        service.handle_call_event(
            CallEvent(
                company_phone_number="+48501000111",
                caller_number=full_number,
                status=CallStatus.MISSED,
                ring_duration_seconds=25,
            )
        )

    assert full_number not in caplog.text
    assert "+48 *** *** 456" in caplog.text


def test_rate_limiter_supports_custom_cooldown_window() -> None:
    db = SqliteDatabase(":memory:")
    company_repo = SqliteCompanyRepository(db)
    call_repo = SqliteMissedCallRepository(db)
    gateway = MockSmsGateway()
    notifier = PanelEmployeeNotifier()
    limiter = SmsRateLimiter(call_repo, cooldown_minutes=15)
    service = MissedCallService(
        company_repo, call_repo, gateway, notifier, rate_limiter=limiter
    )
    service.configure_company("firma-1", "Warsztat", "+48501111222", 20)

    t0 = datetime(2026, 12, 13, 14, 0, tzinfo=timezone.utc)
    first = service.handle_call_event(
        CallEvent("+48501111222", "+48600111999", CallStatus.MISSED, 25, t0)
    )
    second = service.handle_call_event(
        CallEvent(
            "+48501111222",
            "+48600111999",
            CallStatus.MISSED,
            25,
            t0 + timedelta(minutes=16),
        )
    )
    assert first is not None and first.sms_status == SmsDeliveryStatus.SENT
    assert second is not None and second.sms_status == SmsDeliveryStatus.SENT
    db.close()
