"""Warstwa REST API (FastAPI) oraz prosty panel pracownika dla modułu missed_calls."""

from __future__ import annotations

from datetime import datetime, timezone
import hmac
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from missed_calls.auth import AuthService, build_auth_router
from missed_calls.config import AppSettings
from missed_calls.exceptions import (
    CompanyNotFoundError,
    MissedCallNotFoundError,
    ValidationError,
    WebhookAuthError,
)
from missed_calls.gateways import MockSmsGateway, PanelEmployeeNotifier
from missed_calls.models import CallEvent, CallStatus
from missed_calls.rate_limiter import SmsRateLimiter
from missed_calls.repositories import (
    SqliteCompanyRepository,
    SqliteDatabase,
    SqliteMissedCallRepository,
)
from missed_calls.service import MissedCallService


class CompanyConfigPayload(BaseModel):
    """Dane wejściowe do konfiguracji firmy (SNP-8, SNP-9, SNP-14)."""

    company_id: str = Field(..., min_length=1, examples=["restauracja-smak"])
    name: str = Field(..., min_length=1, examples=["Restauracja Smak"])
    phone_number: str = Field(..., examples=["+48501234567"])
    ring_timeout_seconds: int = Field(default=20, examples=[20])
    sms_template: str = Field(
        default="Przepraszamy, nie moglismy odebrac polaczenia. Oddzwonimy w ciagu 5 minut."
    )


class CallWebhookPayload(BaseModel):
    """Dane zdarzenia przychodzącego z webhooka operatora telefonicznego (SNP-5)."""

    company_phone_number: str = Field(..., examples=["+48501234567"])
    caller_number: Optional[str] = Field(default=None, examples=["+48600111222"])
    status: CallStatus = Field(..., examples=["MISSED"])
    ring_duration_seconds: int = Field(..., examples=[25])
    occurred_at: Optional[datetime] = None


class MarkHandledPayload(BaseModel):
    """Dane oznaczenia połączenia jako obsłużonego przez pracownika (SNP-13)."""

    employee_name: str = Field(..., min_length=1, examples=["Anna Nowak"])


def _verify_webhook_secret(provided: Optional[str], expected: str) -> None:
    """Weryfikuje nagłówek X-Webhook-Secret w czasie stałym (ochrona przed timing attack)."""
    if not expected:
        return
    if not provided or not hmac.compare_digest(provided, expected):
        raise WebhookAuthError("Nieprawidłowy lub brakujący nagłówek X-Webhook-Secret.")


def create_app(
    settings: Optional[AppSettings] = None,
    sms_gateway: Optional[MockSmsGateway] = None,
) -> FastAPI:
    """Fabryka aplikacji FastAPI ułatwiająca wstrzykiwanie zależności w testach."""
    app_settings = settings or AppSettings.from_env()
    database = SqliteDatabase(app_settings.db_path)
    company_repo = SqliteCompanyRepository(database)
    call_repo = SqliteMissedCallRepository(database)
    gateway = sms_gateway or MockSmsGateway()
    notifier = PanelEmployeeNotifier()
    rate_limiter = SmsRateLimiter(
        call_repo=call_repo,
        cooldown_minutes=app_settings.sms_cooldown_minutes,
    )
    service = MissedCallService(
        company_repo=company_repo,
        call_repo=call_repo,
        sms_gateway=gateway,
        notifier=notifier,
        rate_limiter=rate_limiter,
    )

    api_app = FastAPI(
        title="System obsługi nieodebranych połączeń (SNP)",
        version="0.3.0",
        description=(
            "Moduł wykrywania nieodebranych połączeń, automatycznych SMS-ów "
            "i panelu pracownika."
        ),
    )
    auth_service = AuthService(database)
    api_app.include_router(build_auth_router(auth_service))
    api_app.state.service = service
    api_app.state.auth_service = auth_service
    api_app.state.sms_gateway = gateway
    api_app.state.database = database

    @api_app.get("/", response_class=HTMLResponse)
    def panel_home() -> str:
        return """<!DOCTYPE html>
<html lang="pl">
<head>
  <meta charset="utf-8" />
  <title>System nieodebranych połączeń — Panel pracownika</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 840px; margin: 2rem auto; padding: 0 1rem; color: #1b263b; }
    .card { border: 1px solid #d1d5db; border-radius: 8px; padding: 1rem 1.25rem; margin-bottom: 1rem; }
    code { background: #f3f4f6; padding: 0.15rem 0.35rem; border-radius: 4px; }
  </style>
</head>
<body>
  <h1>System obsługi nieodebranych połączeń (SNP)</h1>
  <div class="card">
    <p>Moduł aktywny. Dokumentacja interaktywna REST API dostępna pod adresem <a href="/docs">/docs</a>.</p>
    <ul>
      <li><code>PUT /api/v1/companies</code> — konfiguracja numeru, czasu oczekiwania i treści SMS</li>
      <li><code>POST /api/v1/webhooks/call-event</code> — odbiór zdarzenia od operatora</li>
      <li><code>GET /api/v1/companies/{company_id}/missed-calls</code> — lista nieodebranych połączeń</li>
      <li><code>POST /api/v1/missed-calls/{call_id}/handle</code> — oznaczenie połączenia jako obsłużone</li>
    </ul>
  </div>
</body>
</html>"""

    @api_app.get("/health")
    def healthcheck() -> dict[str, str]:
        return {"status": "ok", "env": app_settings.environment}

    @api_app.put("/api/v1/companies")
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

    @api_app.post("/api/v1/webhooks/call-event")
    def receive_call_webhook(
        payload: CallWebhookPayload,
        x_webhook_secret: Optional[str] = Header(
            default=None, alias="X-Webhook-Secret"
        ),
    ) -> dict[str, object]:
        try:
            _verify_webhook_secret(x_webhook_secret, app_settings.webhook_secret)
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

    @api_app.get("/api/v1/companies/{company_id}/missed-calls")
    def get_missed_calls(
        company_id: str, only_pending: bool = False
    ) -> list[dict[str, object]]:
        try:
            records = service.list_missed_calls(company_id, only_pending=only_pending)
            return [
                {
                    "call_id": r.call_id,
                    "caller_number": r.caller_number,
                    "occurred_at": r.occurred_at.isoformat(),
                    "ring_duration_seconds": r.ring_duration_seconds,
                    "sms_status": r.sms_status.value,
                    "handling_status": r.handling_status.value,
                    "handled_by": r.handled_by,
                }
                for r in records
            ]
        except CompanyNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @api_app.post("/api/v1/missed-calls/{call_id}/handle")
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

    @api_app.get("/api/v1/companies/{company_id}/notifications")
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

    return api_app


app = create_app()
