"""Testy rejestracji, logowania, sesji i widoku powiadomień."""

from __future__ import annotations

from fastapi.testclient import TestClient

from missed_calls.api import create_app
from missed_calls.config import AppSettings, DEFAULT_SMS_TEMPLATE


def _make_client() -> TestClient:
    settings = AppSettings(
        environment="test",
        db_path=":memory:",
        sms_gateway_url="https://mock.local/sms",
        sms_api_key="test-key",
        webhook_secret="",
        sms_cooldown_minutes=30,
        default_ring_timeout_seconds=20,
        default_sms_template=DEFAULT_SMS_TEMPLATE,
    )
    return TestClient(create_app(settings=settings))


def test_register_owner_success_redirects_to_settings() -> None:
    client = _make_client()
    resp = client.post(
        "/api/v1/auth/register",
        json={
            "email": "wlasciciel@smak.pl",
            "password": "HasloTestowe123",
            "company_name": "Restauracja Smak",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["email"] == "wlasciciel@smak.pl"
    assert body["company_name"] == "Restauracja Smak"
    assert body["role"] == "OWNER"
    assert body["next_step"] == "/settings"


def test_register_duplicate_email_rejected() -> None:
    client = _make_client()
    payload = {
        "email": "duplikat@smak.pl",
        "password": "HasloTestowe123",
        "company_name": "Restauracja Smak",
    }
    assert client.post("/api/v1/auth/register", json=payload).status_code == 200
    second = client.post("/api/v1/auth/register", json=payload)
    assert second.status_code == 400
    assert "już istnieje" in second.json()["detail"]


def test_register_invalid_email_and_short_password_rejected() -> None:
    client = _make_client()
    bad_email = client.post(
        "/api/v1/auth/register",
        json={
            "email": "niepoprawny-email",
            "password": "HasloTestowe123",
            "company_name": "Firma",
        },
    )
    short_pw = client.post(
        "/api/v1/auth/register",
        json={
            "email": "test@smak.pl",
            "password": "12345",
            "company_name": "Firma",
        },
    )
    assert bad_email.status_code == 400
    assert short_pw.status_code == 400


def test_login_me_and_logout_flow() -> None:
    client = _make_client()
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "jan@smak.pl",
            "password": "HasloTestowe123",
            "company_name": "Restauracja Smak",
        },
    )
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"email": "jan@smak.pl", "password": "HasloTestowe123"},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["session_token"]

    me_resp = client.get("/api/v1/auth/me", headers={"X-Session-Token": token})
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "jan@smak.pl"

    logout_resp = client.post("/api/v1/auth/logout", headers={"X-Session-Token": token})
    assert logout_resp.status_code == 200

    after_logout = client.get("/api/v1/auth/me", headers={"X-Session-Token": token})
    assert after_logout.status_code == 401


def test_login_invalid_credentials_same_error_message() -> None:
    client = _make_client()
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "istnieje@smak.pl",
            "password": "HasloTestowe123",
            "company_name": "Restauracja Smak",
        },
    )
    bad_pw = client.post(
        "/api/v1/auth/login",
        json={"email": "istnieje@smak.pl", "password": "ZleHaslo999"},
    )
    no_user = client.post(
        "/api/v1/auth/login",
        json={"email": "brak@smak.pl", "password": "ZleHaslo999"},
    )
    assert bad_pw.status_code == 401
    assert no_user.status_code == 401
    assert bad_pw.json()["detail"] == no_user.json()["detail"]


def test_notification_links_to_missed_calls_and_default_pending_filter() -> None:
    client = _make_client()
    client.put(
        "/api/v1/companies",
        json={
            "company_id": "smak-1",
            "name": "Restauracja Smak",
            "phone_number": "+48501234567",
            "ring_timeout_seconds": 20,
        },
    )
    ev = client.post(
        "/api/v1/webhooks/call-event",
        json={
            "company_phone_number": "+48501234567",
            "caller_number": "+48600111222",
            "status": "MISSED",
            "ring_duration_seconds": 25,
        },
    )
    assert ev.status_code == 200
    call_id = ev.json()["call_id"]

    notifs = client.get("/api/v1/companies/smak-1/notifications").json()
    assert len(notifs) == 1
    assert notifs[0]["target_url"] == "/api/v1/companies/smak-1/missed-calls"

    pending_before = client.get("/api/v1/companies/smak-1/missed-calls").json()
    assert len(pending_before) == 1

    client.post(
        f"/api/v1/missed-calls/{call_id}/handle",
        json={"employee_name": "Anna Nowak"},
    )
    pending_after = client.get("/api/v1/companies/smak-1/missed-calls").json()
    all_calls = client.get(
        "/api/v1/companies/smak-1/missed-calls?include_handled=true"
    ).json()
    assert len(pending_after) == 0
    assert len(all_calls) == 1
