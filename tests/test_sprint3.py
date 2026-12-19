"""Testy Sprintu 3: status SMS (SNP-16), panel admina (SNP-17), backup (SNP-18), RODO (SNP-47) i UAT (SNP-48)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import os
from pathlib import Path

from fastapi.testclient import TestClient

from missed_calls.api import create_app
from missed_calls.backup import SqliteBackupManager
from missed_calls.config import AppSettings, DEFAULT_SMS_TEMPLATE
from missed_calls.repositories import SqliteDatabase

WEBHOOK_SECRET = "sprint3-secret"


def _make_app_and_client(
    tmp_path: Path, db_path: str = ":memory:"
) -> tuple[TestClient, str]:
    settings = AppSettings(
        environment="qa",
        db_path=db_path,
        sms_gateway_url="https://mock.local/sms",
        sms_api_key="qa-key",
        webhook_secret=WEBHOOK_SECRET,
        sms_cooldown_minutes=30,
        default_ring_timeout_seconds=20,
        default_sms_template=DEFAULT_SMS_TEMPLATE,
    )
    app = create_app(settings=settings, backup_dir=tmp_path / "backups")
    app.state.auth_service.create_user(
        email="admin@snp.pl",
        password="AdminHaslo123",
        company_name="SNP Admin",
        role="ADMIN",
        company_id="admin-org",
    )
    client = TestClient(app)
    admin_login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@snp.pl", "password": "AdminHaslo123"},
    )
    assert admin_login.status_code == 200
    return client, admin_login.json()["session_token"]


def test_sms_delivery_status_updates_and_highlights_failed_calls(tmp_path: Path) -> None:
    """SNP-16: statusy wysłany/doręczony/błąd oraz wyróżnienie błędów na liście."""
    client, _ = _make_app_and_client(tmp_path)
    client.put(
        "/api/v1/companies",
        json={
            "company_id": "bistro-1",
            "name": "Bistro Kwadrat",
            "phone_number": "+48501111222",
            "ring_timeout_seconds": 20,
        },
    )

    first = client.post(
        "/api/v1/webhooks/call-event",
        headers={"X-Webhook-Secret": WEBHOOK_SECRET},
        json={
            "company_phone_number": "+48501111222",
            "caller_number": "+48600100100",
            "status": "MISSED",
            "ring_duration_seconds": 25,
        },
    ).json()
    second = client.post(
        "/api/v1/webhooks/call-event",
        headers={"X-Webhook-Secret": WEBHOOK_SECRET},
        json={
            "company_phone_number": "+48501111222",
            "caller_number": "+48600200200",
            "status": "MISSED",
            "ring_duration_seconds": 25,
        },
    ).json()

    deliv = client.post(
        "/api/v1/webhooks/sms-delivery",
        headers={"X-Webhook-Secret": WEBHOOK_SECRET},
        json={"call_id": first["call_id"], "sms_status": "DELIVERED"},
    )
    assert deliv.status_code == 200
    assert deliv.json()["sms_status_label"] == "doręczony"
    assert deliv.json()["is_sms_error"] is False

    failed = client.post(
        "/api/v1/webhooks/sms-delivery",
        headers={"X-Webhook-Secret": WEBHOOK_SECRET},
        json={"call_id": second["call_id"], "sms_status": "FAILED"},
    )
    assert failed.status_code == 200
    assert failed.json()["sms_status_label"] == "błąd"
    assert failed.json()["is_sms_error"] is True

    calls = {
        c["call_id"]: c
        for c in client.get("/api/v1/companies/bistro-1/missed-calls").json()
    }
    assert calls[first["call_id"]]["sms_status_label"] == "doręczony"
    assert calls[first["call_id"]]["is_sms_error"] is False
    assert calls[second["call_id"]]["sms_status_label"] == "błąd"
    assert calls[second["call_id"]]["is_sms_error"] is True

    notifs = client.get("/api/v1/companies/bistro-1/notifications").json()
    assert any(
        n["call_id"] == second["call_id"] and n["priority"] == "HIGH"
        for n in notifs
    )


def test_admin_user_lifecycle_and_preserved_call_history(tmp_path: Path) -> None:
    """SNP-17: dodawanie, blokowanie (unieważnienie sesji) i usuwanie konta bez utraty połączeń."""
    client, admin_token = _make_app_and_client(tmp_path)
    admin_headers = {"X-Session-Token": admin_token}

    # Brak tokenu -> 401
    assert client.get("/api/v1/admin/users").status_code == 401

    # Utworzenie konta pracownika przez admina
    created = client.post(
        "/api/v1/admin/users",
        headers=admin_headers,
        json={
            "email": "pracownik@bistro.pl",
            "password": "HasloPracownika1",
            "company_name": "Bistro Kwadrat",
            "role": "EMPLOYEE",
            "company_id": "bistro-1",
        },
    )
    assert created.status_code == 200
    user_id = created.json()["user_id"]
    assert "password_hash" not in created.json()

    # Logowanie pracownika + sprawdzenie, że nie ma uprawnień admina (403)
    emp_login = client.post(
        "/api/v1/auth/login",
        json={"email": "pracownik@bistro.pl", "password": "HasloPracownika1"},
    )
    assert emp_login.status_code == 200
    emp_token = emp_login.json()["session_token"]
    assert (
        client.get(
            "/api/v1/admin/users", headers={"X-Session-Token": emp_token}
        ).status_code
        == 403
    )

    # Zapis połączenia dla firmy pracownika przed usunięciem jego konta
    client.put(
        "/api/v1/companies",
        json={
            "company_id": "bistro-1",
            "name": "Bistro Kwadrat",
            "phone_number": "+48501111222",
            "ring_timeout_seconds": 20,
        },
    )
    client.post(
        "/api/v1/webhooks/call-event",
        headers={"X-Webhook-Secret": WEBHOOK_SECRET},
        json={
            "company_phone_number": "+48501111222",
            "caller_number": "+48600300400",
            "status": "MISSED",
            "ring_duration_seconds": 22,
        },
    )

    # Blokada konta unieważnia aktywną sesję i uniemożliwia ponowne logowanie
    block_res = client.patch(
        f"/api/v1/admin/users/{user_id}/block", headers=admin_headers
    )
    assert block_res.status_code == 200
    assert block_res.json()["is_active"] is False
    assert (
        client.get("/api/v1/auth/me", headers={"X-Session-Token": emp_token}).status_code
        == 401
    )
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": "pracownik@bistro.pl", "password": "HasloPracownika1"},
        ).status_code
        == 401
    )

    # Usunięcie wymaga potwierdzenia (confirm=true)
    no_confirm = client.delete(
        f"/api/v1/admin/users/{user_id}", headers=admin_headers
    )
    assert no_confirm.status_code == 400

    with_confirm = client.delete(
        f"/api/v1/admin/users/{user_id}?confirm=true", headers=admin_headers
    )
    assert with_confirm.status_code == 200

    # Historia połączeń firmy pozostaje nienaruszona
    calls = client.get("/api/v1/companies/bistro-1/missed-calls").json()
    assert len(calls) == 1


def test_backup_restore_and_retention(tmp_path: Path) -> None:
    """SNP-18: kopia zapasowa SQLite, weryfikacja integralności, odtworzenie i retencja."""
    source_db_file = tmp_path / "source.db"
    client, admin_token = _make_app_and_client(tmp_path, db_path=str(source_db_file))
    client.put(
        "/api/v1/companies",
        json={
            "company_id": "warsztat-bkp",
            "name": "Warsztat Backup",
            "phone_number": "+48502444555",
            "ring_timeout_seconds": 20,
        },
    )
    client.post(
        "/api/v1/webhooks/call-event",
        headers={"X-Webhook-Secret": WEBHOOK_SECRET},
        json={
            "company_phone_number": "+48502444555",
            "caller_number": "+48601999888",
            "status": "MISSED",
            "ring_duration_seconds": 25,
        },
    )

    bkp_res = client.post(
        "/api/v1/admin/backups", headers={"X-Session-Token": admin_token}
    )
    assert bkp_res.status_code == 200
    body = bkp_res.json()
    assert body["integrity_ok"] is True
    assert body["size_bytes"] > 0

    backup_file = tmp_path / "backups" / body["filename"]
    restored_db_file = tmp_path / "restored" / "snp_restored.db"
    manager = SqliteBackupManager(tmp_path / "backups", retention_days=30)
    assert manager.restore_backup(backup_file, restored_db_file) is True

    restored_db = SqliteDatabase(str(restored_db_file))
    try:
        rows = restored_db.connection.execute(
            "SELECT caller_number FROM missed_calls WHERE company_id = ?",
            ("warsztat-bkp",),
        ).fetchall()
        assert len(rows) == 1
        assert rows[0]["caller_number"] == "+48601999888"
    finally:
        restored_db.close()

    # Test retencji: postarzenie pliku o 35 dni usuwa go przy prune_old_backups
    old_ts = (datetime.now(timezone.utc) - timedelta(days=35)).timestamp()
    os.utime(backup_file, (old_ts, old_ts))
    removed = manager.prune_old_backups()
    assert body["filename"] in removed


def test_rodo_no_full_phone_numbers_in_logs(tmp_path: Path, caplog) -> None:
    """SNP-47: pełny numer dzwoniącego nie może pojawiać się w logach aplikacji."""
    client, _ = _make_app_and_client(tmp_path)
    client.put(
        "/api/v1/companies",
        json={
            "company_id": "rodo-1",
            "name": "Klinika RODO",
            "phone_number": "+48509888777",
            "ring_timeout_seconds": 20,
        },
    )
    secret_caller = "+48600777888"
    with caplog.at_level(logging.INFO, logger="missed_calls"):
        resp = client.post(
            "/api/v1/webhooks/call-event",
            headers={"X-Webhook-Secret": WEBHOOK_SECRET},
            json={
                "company_phone_number": "+48509888777",
                "caller_number": secret_caller,
                "status": "MISSED",
                "ring_duration_seconds": 24,
            },
        )
    assert resp.status_code == 200
    full_logs = "\n".join(caplog.messages)
    assert secret_caller not in full_logs
    assert "+48 *** *** 888" in full_logs


def test_uat_full_business_scenario_sprint3(tmp_path: Path) -> None:
    """SNP-48: pełny scenariusz akceptacyjny UAT od rejestracji do kopii zapasowej."""
    client, admin_token = _make_app_and_client(tmp_path)

    reg = client.post(
        "/api/v1/auth/register",
        json={
            "email": "szef@pizzeria.pl",
            "password": "PizzeriaHaslo123",
            "company_name": "Pizzeria Roma",
        },
    )
    assert reg.status_code == 200
    company_id = reg.json()["company_id"]

    login = client.post(
        "/api/v1/auth/login",
        json={"email": "szef@pizzeria.pl", "password": "PizzeriaHaslo123"},
    )
    assert login.status_code == 200

    cfg = client.put(
        "/api/v1/companies",
        json={
            "company_id": company_id,
            "name": "Pizzeria Roma",
            "phone_number": "505 606 707",
            "ring_timeout_seconds": 20,
        },
    )
    assert cfg.status_code == 200

    # Pierwsze nieodebrane połączenie -> SMS wysłany i doręczony
    call1 = client.post(
        "/api/v1/webhooks/call-event",
        headers={"X-Webhook-Secret": WEBHOOK_SECRET},
        json={
            "company_phone_number": "+48505606707",
            "caller_number": "+48601123456",
            "status": "MISSED",
            "ring_duration_seconds": 25,
        },
    ).json()
    assert call1["sms_status"] == "SENT"

    client.post(
        "/api/v1/webhooks/sms-delivery",
        headers={"X-Webhook-Secret": WEBHOOK_SECRET},
        json={"call_id": call1["call_id"], "sms_status": "DELIVERED"},
    )

    # Drugie połączenie z tego samego numeru w <30 min -> limit 30 min (SNP-15)
    call2 = client.post(
        "/api/v1/webhooks/call-event",
        headers={"X-Webhook-Secret": WEBHOOK_SECRET},
        json={
            "company_phone_number": "+48505606707",
            "caller_number": "+48601123456",
            "status": "MISSED",
            "ring_duration_seconds": 25,
        },
    ).json()
    assert call2["sms_status"] == "SKIPPED_RATE_LIMIT"

    # Pracownik oznacza pierwsze połączenie jako obsłużone
    handled = client.post(
        f"/api/v1/missed-calls/{call1['call_id']}/handle",
        json={"employee_name": "Piotr Kelner"},
    )
    assert handled.status_code == 200

    # Kopia zapasowa działa i przechodzi weryfikację integralności
    bkp = client.post(
        "/api/v1/admin/backups", headers={"X-Session-Token": admin_token}
    )
    assert bkp.status_code == 200
    assert bkp.json()["integrity_ok"] is True
