"""Testy integracyjne warstwy REST API (FastAPI + SQLite in-memory)."""

from typing import Optional

from fastapi.testclient import TestClient

from missed_calls.api import create_app
from missed_calls.config import AppSettings, DEFAULT_SMS_TEMPLATE
from missed_calls.gateways import MockSmsGateway

TEST_WEBHOOK_SECRET = "test-secret-123"


def _build_test_client(sms_gateway: Optional[MockSmsGateway] = None) -> TestClient:
    settings = AppSettings(
        environment="test",
        db_path=":memory:",
        sms_gateway_url="https://mock.local/sms",
        sms_api_key="test-key",
        webhook_secret=TEST_WEBHOOK_SECRET,
        sms_cooldown_minutes=30,
        default_ring_timeout_seconds=20,
        default_sms_template=DEFAULT_SMS_TEMPLATE,
    )
    return TestClient(create_app(settings=settings, sms_gateway=sms_gateway))


def test_full_api_flow_configure_webhook_list_and_handle() -> None:
    client = _build_test_client()

    cfg_res = client.put(
        "/api/v1/companies",
        json={
            "company_id": "salon-1",
            "name": "Salon Fryzjerski",
            "phone_number": "501 234 567",
            "ring_timeout_seconds": 15,
            "sms_template": "Dziękujemy za telefon, oddzwonimy za chwilę.",
        },
    )
    assert cfg_res.status_code == 200
    assert cfg_res.json()["phone_number"] == "+48501234567"

    hook_res = client.post(
        "/api/v1/webhooks/call-event",
        headers={"X-Webhook-Secret": TEST_WEBHOOK_SECRET},
        json={
            "company_phone_number": "+48501234567",
            "caller_number": "+48601222333",
            "status": "MISSED",
            "ring_duration_seconds": 20,
        },
    )
    assert hook_res.status_code == 200
    body = hook_res.json()
    assert body["recorded"] is True
    assert body["sms_status"] == "SENT"
    call_id = body["call_id"]

    list_res = client.get("/api/v1/companies/salon-1/missed-calls")
    assert list_res.status_code == 200
    assert len(list_res.json()) == 1

    handle_res = client.post(
        f"/api/v1/missed-calls/{call_id}/handle",
        json={"employee_name": "Katarzyna Zielińska"},
    )
    assert handle_res.status_code == 200
    assert handle_res.json()["handling_status"] == "HANDLED"

    assert client.get("/api/v1/companies/salon-1/missed-calls").json() == []
    all_calls = client.get(
        "/api/v1/companies/salon-1/missed-calls?include_handled=true"
    ).json()
    assert len(all_calls) == 1


def test_patch_sms_template_updates_and_rejects_invalid() -> None:
    gateway = MockSmsGateway()
    client = _build_test_client(sms_gateway=gateway)
    client.put(
        "/api/v1/companies",
        json={
            "company_id": "salon-2",
            "name": "Salon Urody",
            "phone_number": "+48503111222",
            "ring_timeout_seconds": 20,
        },
    )

    patch_ok = client.patch(
        "/api/v1/companies/salon-2/sms-template",
        json={"sms_template": "Salon Urody: oddzwonimy do Ciebie w 5 minut!"},
    )
    assert patch_ok.status_code == 200
    assert patch_ok.json()["sms_template"] == (
        "Salon Urody: oddzwonimy do Ciebie w 5 minut!"
    )

    patch_bad = client.patch(
        "/api/v1/companies/salon-2/sms-template",
        json={"sms_template": "x" * 161},
    )
    assert patch_bad.status_code == 400

    client.post(
        "/api/v1/webhooks/call-event",
        headers={"X-Webhook-Secret": TEST_WEBHOOK_SECRET},
        json={
            "company_phone_number": "+48503111222",
            "caller_number": "+48602111333",
            "status": "MISSED",
            "ring_duration_seconds": 25,
        },
    )
    assert gateway.sent_messages[-1].message == (
        "Salon Urody: oddzwonimy do Ciebie w 5 minut!"
    )


def test_api_rejects_invalid_company_config() -> None:
    client = _build_test_client()
    res = client.put(
        "/api/v1/companies",
        json={
            "company_id": "salon-bad",
            "name": "Salon",
            "phone_number": "123",
            "ring_timeout_seconds": 5,
        },
    )
    assert res.status_code == 400


def test_webhook_rejects_missing_or_invalid_secret() -> None:
    client = _build_test_client()
    payload = {
        "company_phone_number": "+48501234567",
        "caller_number": "+48601222333",
        "status": "MISSED",
        "ring_duration_seconds": 25,
    }

    missing_res = client.post("/api/v1/webhooks/call-event", json=payload)
    wrong_res = client.post(
        "/api/v1/webhooks/call-event",
        headers={"X-Webhook-Secret": "wrong-secret"},
        json=payload,
    )

    assert missing_res.status_code == 401
    assert wrong_res.status_code == 401


def test_webhook_handles_sms_gateway_failure_with_high_priority_alert() -> None:
    client = _build_test_client(sms_gateway=MockSmsGateway(should_fail=True))
    client.put(
        "/api/v1/companies",
        json={
            "company_id": "warsztat-1",
            "name": "Warsztat Auto",
            "phone_number": "+48502333444",
            "ring_timeout_seconds": 20,
        },
    )

    hook_res = client.post(
        "/api/v1/webhooks/call-event",
        headers={"X-Webhook-Secret": TEST_WEBHOOK_SECRET},
        json={
            "company_phone_number": "+48502333444",
            "caller_number": "+48601555666",
            "status": "MISSED",
            "ring_duration_seconds": 25,
        },
    )
    assert hook_res.status_code == 200
    assert hook_res.json()["recorded"] is True
    assert hook_res.json()["sms_status"] == "FAILED"

    notif_res = client.get("/api/v1/companies/warsztat-1/notifications")
    assert notif_res.status_code == 200
    assert notif_res.json()[0]["priority"] == "HIGH"
