"""Moduł rejestracji i logowania użytkowników do panelu firmy (SNP-10, SNP-11)."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import re
import secrets
from typing import Optional
import uuid

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from missed_calls.exceptions import AuthError, ValidationError
from missed_calls.models import UserAccount
from missed_calls.repositories import SqliteDatabase

_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_MIN_PASSWORD_LEN = 8
_INVALID_CREDENTIALS_MSG = "Nieprawidłowy adres e-mail lub hasło."


class RegisterPayload(BaseModel):
    """Dane rejestracji nowego konta właściciela firmy (SNP-10)."""

    email: str = Field(..., examples=["wlasciciel@restauracja.pl"])
    password: str = Field(..., examples=["BezpieczneHaslo123"])
    company_name: str = Field(..., min_length=1, examples=["Restauracja Smak"])


class LoginPayload(BaseModel):
    """Dane logowania do panelu firmy (SNP-11)."""

    email: str = Field(..., examples=["wlasciciel@restauracja.pl"])
    password: str = Field(..., examples=["BezpieczneHaslo123"])


def _hash_password(password: str, salt: Optional[str] = None) -> tuple[str, str]:
    """Zwraca parę (sól, skrót PBKDF2-HMAC-SHA256) dla podanego hasła."""
    used_salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        used_salt.encode("utf-8"),
        100_000,
    ).hex()
    return used_salt, digest


def _verify_password(password: str, salt: str, expected_digest: str) -> bool:
    """Porównuje hasło ze skrótem w czasie stałym."""
    _, actual = _hash_password(password, salt=salt)
    return hmac.compare_digest(actual, expected_digest)


class AuthService:
    """Obsługa rejestracji właścicieli, logowania i sesji w SQLite (SNP-10, SNP-11)."""

    def __init__(self, database: SqliteDatabase) -> None:
        self._db = database
        self._initialize_auth_tables()

    def _initialize_auth_tables(self) -> None:
        with self._db.connection:
            self._db.connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    password_salt TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    company_id TEXT NOT NULL,
                    company_name TEXT NOT NULL,
                    role TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users (user_id)
                );
                """
            )

    def register_owner(
        self, email: str, password: str, company_name: str
    ) -> UserAccount:
        """Zakłada konto właściciela firmy po walidacji e-maila i hasła (SNP-10)."""
        clean_email = (email or "").strip().lower()
        clean_company = (company_name or "").strip()
        if not _EMAIL_PATTERN.match(clean_email):
            raise ValidationError("Podaj poprawny adres e-mail.")
        if not password or len(password) < _MIN_PASSWORD_LEN:
            raise ValidationError(
                f"Hasło musi mieć co najmniej {_MIN_PASSWORD_LEN} znaków."
            )
        if not clean_company:
            raise ValidationError("Nazwa firmy jest wymagana.")

        existing = self._db.connection.execute(
            "SELECT user_id FROM users WHERE email = ?", (clean_email,)
        ).fetchone()
        if existing is not None:
            raise ValidationError("Konto dla podanego adresu e-mail już istnieje.")

        salt, digest = _hash_password(password)
        now = datetime.now(timezone.utc)
        account = UserAccount(
            user_id=f"usr-{uuid.uuid4().hex[:10]}",
            email=clean_email,
            company_id=f"comp-{uuid.uuid4().hex[:8]}",
            company_name=clean_company,
            role="OWNER",
            is_active=True,
            created_at=now,
        )
        with self._db.connection:
            self._db.connection.execute(
                """
                INSERT INTO users (
                    user_id, email, password_salt, password_hash,
                    company_id, company_name, role, is_active, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    account.user_id,
                    account.email,
                    salt,
                    digest,
                    account.company_id,
                    account.company_name,
                    account.role,
                    1,
                    account.created_at.isoformat(),
                ),
            )
        return account

    def login(self, email: str, password: str) -> tuple[str, UserAccount]:
        """Weryfikuje dane logowania i tworzy aktywny token sesji (SNP-11)."""
        clean_email = (email or "").strip().lower()
        row = self._db.connection.execute(
            "SELECT * FROM users WHERE email = ?", (clean_email,)
        ).fetchone()
        if row is None or not row["is_active"]:
            raise AuthError(_INVALID_CREDENTIALS_MSG)
        if not _verify_password(
            password or "", row["password_salt"], row["password_hash"]
        ):
            raise AuthError(_INVALID_CREDENTIALS_MSG)

        token = secrets.token_urlsafe(32)
        with self._db.connection:
            self._db.connection.execute(
                "INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)",
                (token, row["user_id"], datetime.now(timezone.utc).isoformat()),
            )
        return token, self._row_to_account(row)

    def get_current_user(self, token: Optional[str]) -> UserAccount:
        """Zwraca zalogowanego użytkownika dla poprawnego tokenu sesji (SNP-11)."""
        if not token:
            raise AuthError("Wymagane zalogowanie do panelu.")
        row = self._db.connection.execute(
            """
            SELECT u.* FROM sessions s
            JOIN users u ON u.user_id = s.user_id
            WHERE s.token = ? AND u.is_active = 1
            """,
            (token,),
        ).fetchone()
        if row is None:
            raise AuthError("Sesja wygasła lub została wylogowana.")
        return self._row_to_account(row)

    def logout(self, token: Optional[str]) -> None:
        """Unieważnia bieżącą sesję użytkownika (SNP-11)."""
        if not token:
            return
        with self._db.connection:
            self._db.connection.execute(
                "DELETE FROM sessions WHERE token = ?", (token,)
            )

    @staticmethod
    def _row_to_account(row) -> UserAccount:
        return UserAccount(
            user_id=row["user_id"],
            email=row["email"],
            company_id=row["company_id"],
            company_name=row["company_name"],
            role=row["role"],
            is_active=bool(row["is_active"]),
            created_at=datetime.fromisoformat(row["created_at"]),
        )


def build_auth_router(auth_service: AuthService) -> APIRouter:
    """Tworzy router FastAPI dla rejestracji, logowania i wylogowania (SNP-10, SNP-11)."""
    router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

    @router.post("/register")
    def register(payload: RegisterPayload) -> dict[str, object]:
        try:
            account = auth_service.register_owner(
                email=payload.email,
                password=payload.password,
                company_name=payload.company_name,
            )
            return {
                "user_id": account.user_id,
                "email": account.email,
                "company_id": account.company_id,
                "company_name": account.company_name,
                "role": account.role,
                "next_step": "/settings",
            }
        except ValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/login")
    def login(payload: LoginPayload) -> dict[str, object]:
        try:
            token, account = auth_service.login(payload.email, payload.password)
            return {
                "session_token": token,
                "user_id": account.user_id,
                "email": account.email,
                "company_id": account.company_id,
                "company_name": account.company_name,
                "role": account.role,
            }
        except AuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

    @router.get("/me")
    def me(
        x_session_token: Optional[str] = Header(default=None, alias="X-Session-Token"),
    ) -> dict[str, object]:
        try:
            account = auth_service.get_current_user(x_session_token)
            return {
                "user_id": account.user_id,
                "email": account.email,
                "company_id": account.company_id,
                "company_name": account.company_name,
                "role": account.role,
            }
        except AuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

    @router.post("/logout")
    def logout(
        x_session_token: Optional[str] = Header(default=None, alias="X-Session-Token"),
    ) -> dict[str, str]:
        auth_service.logout(x_session_token)
        return {"status": "logged_out"}

    return router
