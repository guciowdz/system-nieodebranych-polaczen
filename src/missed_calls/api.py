"""Warstwa REST API (FastAPI) dla systemu obsługi nieodebranych połączeń."""

from __future__ import annotations

from datetime import datetime, timezone
import hmac
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from missed_calls import __version__
from missed_calls.admin import build_admin_router
from missed_calls.auth import AuthService, build_auth_router
from missed_calls.config import AppSettings, DEFAULT_SMS_TEMPLATE
from missed_calls.exceptions import (
    CompanyNotFoundError,
    MissedCallNotFoundError,
    ValidationError,
    WebhookAuthError,
)
from missed_calls.gateways import MockSmsGateway, PanelEmployeeNotifier
from missed_calls.models import CallEvent, CallStatus, SmsDeliveryStatus
from missed_calls.rate_limiter import SmsRateLimiter
from missed_calls.repositories import (
    SqliteCompanyRepository,
    SqliteDatabase,
    SqliteMissedCallRepository,
)
from missed_calls.service import MissedCallService

_PANEL_HTML = """<!DOCTYPE html>
<html lang="pl">
<head>
  <meta charset="utf-8" />
  <title>System nieodebranych połączeń — Panel</title>
  <style>
    body {
      font-family: system-ui, sans-serif;
      max-width: 820px;
      margin: 2rem auto;
      padding: 0 1rem;
      color: #1b263b;
    }
    .card {
      border: 1px solid #d1d5db;
      border-radius: 8px;
      padding: 1rem 1.25rem;
    }
    code {
      background: #f3f4f6;
      padding: 0.15rem 0.35rem;
      border-radius: 4px;
    }
  </style>
</head>
<body>
  <h1>System obsługi nieodebranych połączeń (SNP)</h1>
  <div class="card">
    <p>Dokumentacja REST API dostępna pod adresem <a href="/docs">/docs</a>.</p>
    <ul>
      <li><code>POST /api/v1/auth/register</code> i <code>/login</code> — konto właściciela</li>
      <li><code>PUT /api/v1/companies</code> — konfiguracja numeru i czasu oczekiwania</li>
      <li><code>PATCH /api/v1/companies/{company_id}/sms-template</code> — edycja treści SMS</li>
      <li><code>POST /api/v1/webhooks/call-event</code> i <code>/sms-delivery</code> — zdarzenia operatora i status SMS</li>
      <li><code>GET /api/v1/companies/{company_id}/missed-calls</code> — lista połączeń i status doręczenia SMS</li>
      <li><code>GET /api/v1/companies/{company_id}/notifications</code> — powiadomienia</li>
      <li><code>POST /api/v1/missed-calls/{call_id}/handle</code> — oznaczenie jako obsłużone</li>
      <li><code>/api/v1/admin/users</code> i <code>/backups</code> — panel administratora i kopie zapasowe</li>
    </ul>
  </div>
</body>
</html>"""


class CompanyConfigPayload(BaseModel):
    """Dane konfiguracji firmy."""

    company_id: str = Field(..., min_length=1, examples=["restauracja-smak"])
    name: str = Field(..., min_length=1, examples=["Restauracja Smak"])
    phone_number: str = Field(..., examples=["+48501234567"])
    ring_timeout_seconds: int = Field(default=20, examples=[20])
    sms_template: str = Field(default=DEFAULT_SMS_TEMPLATE)


class SmsTemplatePayload(BaseModel):
    """Nowa treść automatycznego SMS-a."""

    sms_template: str = Field(..., examples=[DEFAULT_SMS_TEMPLATE])


class CallWebhookPayload(BaseModel):
    """Dane zdarzenia przychodzącego z webhooka operatora telefonicznego."""

    company_phone_number: str = Field(..., examples=["+48501234567"])
    caller_number: Optional[str] = Field(default=None, examples=["+48600111222"])
    status: CallStatus = Field(..., examples=["MISSED"])
    ring_duration_seconds: int = Field(..., examples=[25])
    occurred_at: Optional[datetime] = None


class MarkHandledPayload(BaseModel):
    """Dane pracownika oznaczającego połączenie jako obsłużone."""

    employee_name: str = Field(..., min_length=1, examples=["Anna Nowak"])


class SmsDeliveryWebhookPayload(BaseModel):
    """Raport doręczenia SMS-a zwracany przez bramkę SMS (SNP-16)."""

    call_id: str = Field(..., min_length=1, examples=["call-1234567890"])
    sms_status: SmsDeliveryStatus = Field(..., examples=["DELIVERED"])


def _verify_webhook_secret(provided: Optional[str], expected: str) -> None:
    """Weryfikuje nagłówek X-Webhook-Secret w czasie stałym."""
    if not expected:
        return
    if not provided or not hmac.compare_digest(provided, expected):
        raise WebhookAuthError("Nieprawidłowy lub brakujący nagłówek X-Webhook-Secret.")


def _build_meta_router(environment: str) -> APIRouter:
    router = APIRouter(tags=["meta"])

    @router.get("/", response_class=HTMLResponse)
    def panel_home() -> str:
        return _PANEL_HTML

    @router.get("/health")
    def healthcheck() -> dict[str, str]:
        return {"status": "ok", "env": environment}

    return router


def _build_company_router(service: MissedCallService) -> APIRouter:
    router = APIRouter(prefix="/api/v1/companies", tags=["companies"])

    @router.put("")
    def upsert_company(payload: CompanyConfigPayload) -> dict[str, object]:
        try:
            company = service.configure_company(
                company_id=payload.company_id,
                name=payload.name,
                phone_number=payload.phone_number,
                ring_timeout_seconds=payload.ring_timeout_seconds,
                sms_template=payload.sms_template,
            )
            return {
                "company_id": company.company_id,
                "name": company.name,
                "phone_number": company.phone_number,
                "ring_timeout_seconds": company.ring_timeout_seconds,
                "sms_template": company.sms_template,
            }
        except ValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/{company_id}/sms-template")
    def update_sms_template(
        company_id: str, payload: SmsTemplatePayload
    ) -> dict[str, object]:
        try:
            company = service.update_sms_template(company_id, payload.sms_template)
            return {
                "company_id": company.company_id,
                "sms_template": company.sms_template,
            }
        except ValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except CompanyNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    return router


def _build_webhook_router(
    service: MissedCallService, webhook_secret: str
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/webhooks", tags=["webhooks"])

    @router.post("/call-event")
    def receive_call_webhook(
        payload: CallWebhookPayload,
        x_webhook_secret: Optional[str] = Header(
            default=None, alias="X-Webhook-Secret"
        ),
    ) -> dict[str, object]:
        try:
            _verify_webhook_secret(x_webhook_secret, webhook_secret)
            event = CallEvent(
                company_phone_number=payload.company_phone_number,
                caller_number=payload.caller_number,
                status=payload.status,
                ring_duration_seconds=payload.ring_duration_seconds,
                occurred_at=payload.occurred_at or datetime.now(timezone.utc),
            )
            record = service.handle_call_event(event)
            if record is None:
                return {
                    "recorded": False,
                    "reason": "Połączenie nie spełnia kryteriów nieodebranego.",
                }
            return {
                "recorded": True,
                "call_id": record.call_id,
                "sms_status": record.sms_status.value,
                "handling_status": record.handling_status.value,
            }
        except WebhookAuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except ValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except CompanyNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/sms-delivery")
    def receive_sms_delivery_report(
        payload: SmsDeliveryWebhookPayload,
        x_webhook_secret: Optional[str] = Header(
            default=None, alias="X-Webhook-Secret"
        ),
    ) -> dict[str, object]:
        try:
            _verify_webhook_secret(x_webhook_secret, webhook_secret)
            record = service.update_sms_delivery_status(
                payload.call_id, payload.sms_status
            )
            return {
                "call_id": record.call_id,
                "sms_status": record.sms_status.value,
                "sms_status_label": record.sms_status.label_pl,
                "is_sms_error": record.sms_status == SmsDeliveryStatus.FAILED,
            }
        except WebhookAuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except ValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except MissedCallNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    return router


def _build_calls_router(service: MissedCallService) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["missed-calls"])

    @router.get("/companies/{company_id}/missed-calls")
    def get_missed_calls(
        company_id: str, include_handled: bool = False
    ) -> list[dict[str, object]]:
        try:
            records = service.list_missed_calls(
                company_id, include_handled=include_handled
            )
            return [
                {
                    "call_id": r.call_id,
                    "caller_number": r.caller_number,
                    "occurred_at": r.occurred_at.isoformat(),
                    "ring_duration_seconds": r.ring_duration_seconds,
                    "sms_status": r.sms_status.value,
                    "sms_status_label": r.sms_status.label_pl,
                    "is_sms_error": r.sms_status == SmsDeliveryStatus.FAILED,
                    "handling_status": r.handling_status.value,
                    "handled_by": r.handled_by,
                }
                for r in records
            ]
        except CompanyNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/missed-calls/{call_id}/handle")
    def mark_handled(call_id: str, payload: MarkHandledPayload) -> dict[str, object]:
        try:
            record = service.mark_call_as_handled(call_id, payload.employee_name)
            return {
                "call_id": record.call_id,
                "handling_status": record.handling_status.value,
                "handled_by": record.handled_by,
                "handled_at": record.handled_at.isoformat() if record.handled_at else None,
            }
        except ValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except MissedCallNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.get("/companies/{company_id}/notifications")
    def get_notifications(company_id: str) -> list[dict[str, object]]:
        try:
            items = service.list_notifications(company_id)
            return [
                {
                    "notification_id": n.notification_id,
                    "call_id": n.call_id,
                    "caller_display": n.caller_display,
                    "message": n.message,
                    "priority": n.priority,
                    "target_url": n.target_url,
                    "created_at": n.created_at.isoformat(),
                }
                for n in items
            ]
        except CompanyNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    return router


def create_app(
    settings: Optional[AppSettings] = None,
    sms_gateway: Optional[MockSmsGateway] = None,
    backup_dir: Optional[Path] = None,
) -> FastAPI:
    """Tworzy instancję aplikacji FastAPI ze wstrzykniętymi zależnościami."""
    app_settings = settings or AppSettings.from_env()
    database = SqliteDatabase(app_settings.db_path)
    call_repo = SqliteMissedCallRepository(database)
    gateway = sms_gateway or MockSmsGateway()
    service = MissedCallService(
        company_repo=SqliteCompanyRepository(database),
        call_repo=call_repo,
        sms_gateway=gateway,
        notifier=PanelEmployeeNotifier(),
        rate_limiter=SmsRateLimiter(call_repo, app_settings.sms_cooldown_minutes),
    )
    auth_service = AuthService(database)
    resolved_backup_dir = backup_dir or Path("backups")

    api_app = FastAPI(
        title="System obsługi nieodebranych połączeń (SNP)",
        version=__version__,
        description="Wykrywanie nieodebranych połączeń, automatyczne SMS-y i panel pracownika.",
    )
    api_app.include_router(_build_meta_router(app_settings.environment))
    api_app.include_router(build_auth_router(auth_service))
    api_app.include_router(
        build_admin_router(auth_service, database, resolved_backup_dir)
    )
    api_app.include_router(_build_company_router(service))
    api_app.include_router(_build_webhook_router(service, app_settings.webhook_secret))
    api_app.include_router(_build_calls_router(service))

    api_app.state.service = service
    api_app.state.auth_service = auth_service
    api_app.state.sms_gateway = gateway
    api_app.state.database = database
    return api_app


app = create_app()
