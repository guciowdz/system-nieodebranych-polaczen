"""Panel administracyjny: zarządzanie kontami (SNP-17) i kopie zapasowe (SNP-18)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from missed_calls.auth import AuthService, serialize_user_account
from missed_calls.backup import SqliteBackupManager
from missed_calls.exceptions import (
    AuthError,
    ForbiddenError,
    UserNotFoundError,
    ValidationError,
)
from missed_calls.models import UserAccount
from missed_calls.repositories import SqliteDatabase


class AdminCreateUserPayload(BaseModel):
    """Dane nowego konta tworzonego przez administratora."""

    email: str = Field(..., examples=["pracownik@restauracja.pl"])
    password: str = Field(..., examples=["BezpieczneHaslo123"])
    company_name: str = Field(..., min_length=1, examples=["Restauracja Smak"])
    role: str = Field(default="EMPLOYEE", examples=["EMPLOYEE"])
    company_id: Optional[str] = None


def _serialize_user(account: UserAccount) -> dict[str, object]:
    return serialize_user_account(account, include_admin_fields=True)


def _ensure_admin(auth_service: AuthService, token: Optional[str]) -> UserAccount:
    try:
        return auth_service.require_admin(token)
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except ForbiddenError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


def build_admin_router(
    auth_service: AuthService,
    database: SqliteDatabase,
    backup_dir: Path,
) -> APIRouter:
    """Tworzy router administracyjny zabezpieczony rolą ADMIN."""
    router = APIRouter(prefix="/api/v1/admin", tags=["admin"])
    backup_manager = SqliteBackupManager(backup_dir)

    @router.get("/users")
    def list_users(
        x_session_token: Optional[str] = Header(default=None, alias="X-Session-Token"),
    ) -> list[dict[str, object]]:
        _ensure_admin(auth_service, x_session_token)
        return [_serialize_user(u) for u in auth_service.list_users()]

    @router.post("/users")
    def create_user(
        payload: AdminCreateUserPayload,
        x_session_token: Optional[str] = Header(default=None, alias="X-Session-Token"),
    ) -> dict[str, object]:
        _ensure_admin(auth_service, x_session_token)
        try:
            account = auth_service.create_user(
                email=payload.email,
                password=payload.password,
                company_name=payload.company_name,
                role=payload.role,
                company_id=payload.company_id,
            )
            return _serialize_user(account)
        except ValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.patch("/users/{user_id}/block")
    def block_user(
        user_id: str,
        x_session_token: Optional[str] = Header(default=None, alias="X-Session-Token"),
    ) -> dict[str, object]:
        _ensure_admin(auth_service, x_session_token)
        try:
            return _serialize_user(auth_service.set_user_active(user_id, False))
        except UserNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.patch("/users/{user_id}/unblock")
    def unblock_user(
        user_id: str,
        x_session_token: Optional[str] = Header(default=None, alias="X-Session-Token"),
    ) -> dict[str, object]:
        _ensure_admin(auth_service, x_session_token)
        try:
            return _serialize_user(auth_service.set_user_active(user_id, True))
        except UserNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.delete("/users/{user_id}")
    def delete_user(
        user_id: str,
        confirm: bool = False,
        x_session_token: Optional[str] = Header(default=None, alias="X-Session-Token"),
    ) -> dict[str, str]:
        _ensure_admin(auth_service, x_session_token)
        try:
            auth_service.delete_user(user_id, confirm=confirm)
            return {"status": "deleted", "user_id": user_id}
        except ValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except UserNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @router.post("/backups")
    def trigger_backup(
        x_session_token: Optional[str] = Header(default=None, alias="X-Session-Token"),
    ) -> dict[str, object]:
        _ensure_admin(auth_service, x_session_token)
        info = backup_manager.create_backup(database)
        return {
            "filename": info.filename,
            "created_at": info.created_at.isoformat(),
            "size_bytes": info.size_bytes,
            "integrity_ok": info.integrity_ok,
        }

    return router
