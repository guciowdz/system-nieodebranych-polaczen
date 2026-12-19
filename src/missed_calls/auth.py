"""Rejestracja właścicieli firm, logowanie oraz obsługa sesji w panelu."""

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

from missed_calls.exceptions import (
    AuthError,
    ForbiddenError,
    UserNotFoundError,
    ValidationError,
)
from missed_calls.models import UserAccount
from missed_calls.repositories import SqliteDatabase

_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_MIN_PASSWORD_LEN = 8
_ALLOWED_ROLES = {"OWNER", "EMPLOYEE", "ADMIN"}
_INVALID_CREDENTIALS_MSG = "Nieprawidłowy adres e-mail lub hasło."


class RegisterPayload(BaseModel):
    """Dane rejestracji nowego konta właściciela firmy."""

    email: str = Field(..., examples=["wlasciciel@restauracja.pl"])
    password: str = Field(..., examples=["BezpieczneHaslo123"])
    company_name: str = Field(..., min_length=1, examples=["Restauracja Smak"])


class LoginPayload(BaseModel):
    """Dane logowania do panelu firmy."""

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
    """Porównuje podane hasło ze skrótem w czasie stałym."""
    _, actual = _hash_password(password, salt=salt)
    return hmac.compare_digest(actual, expected_digest)


class AuthService:
    """Obsługuje konta właścicieli i sesje logowania w bazie SQLite."""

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
        """Zakłada konto właściciela firmy po walidacji e-maila i hasła."""
        return self.create_user(
            email=email,
            password=password,
            company_name=company_name,
            role="OWNER",
        )

    def create_user(
        self,
        email: str,
        password: str,
        company_name: str,
        role: str = "OWNER",
        company_id: Optional[str] = None,
    ) -> UserAccount:
        """Tworzy nowe konto użytkownika o wskazanej roli (OWNER/EMPLOYEE/ADMIN)."""
        clean_email = (email or "").strip().lower()
        clean_company = (company_name or "").strip()
        clean_role = (role or "").strip().upper()
        if not _EMAIL_PATTERN.match(clean_email):
            raise ValidationError("Podaj poprawny adres e-mail.")
        if not password or len(password) < _MIN_PASSWORD_LEN:
            raise ValidationError(
                f"Hasło musi mieć co najmniej {_MIN_PASSWORD_LEN} znaków."
            )
        if not clean_company:
            raise ValidationError("Nazwa firmy jest wymagana.")
        if clean_role not in _ALLOWED_ROLES:
            raise ValidationError(
                "Nieprawidłowa rola użytkownika. Dozwolone: OWNER, EMPLOYEE, ADMIN."
            )

        existing = self._db.connection.execute(
            "SELECT user_id FROM users WHERE email = ?", (clean_email,)
        ).fetchone()
        if existing is not None:
            raise ValidationError("Konto dla podanego adresu e-mail już istnieje.")

        salt, digest = _hash_password(password)
        account = UserAccount(
            user_id=f"usr-{uuid.uuid4().hex[:10]}",
            email=clean_email,
            company_id=(company_id or "").strip() or f"comp-{uuid.uuid4().hex[:8]}",
            company_name=clean_company,
            role=clean_role,
            is_active=True,
            created_at=datetime.now(timezone.utc),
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

    def require_admin(self, token: Optional[str]) -> UserAccount:
        """Sprawdza, czy token należy do aktywnego konta administratora."""
        account = self.get_current_user(token)
        if account.role != "ADMIN":
            raise ForbiddenError("Wymagane uprawnienia administratora.")
        return account

    def list_users(self) -> list[UserAccount]:
        """Zwraca listę wszystkich kont użytkowników (bez danych haseł)."""
        rows = self._db.connection.execute(
            "SELECT * FROM users ORDER BY created_at ASC"
        ).fetchall()
        return [self._row_to_account(row) for row in rows]

    def set_user_active(self, user_id: str, is_active: bool) -> UserAccount:
        """Blokuje lub odblokowuje konto; blokada unieważnia aktywne sesje."""
        row = self._db.connection.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
        if row is None:
            raise UserNotFoundError(f"Nie znaleziono użytkownika o ID '{user_id}'.")

        with self._db.connection:
            self._db.connection.execute(
                "UPDATE users SET is_active = ? WHERE user_id = ?",
                (1 if is_active else 0, user_id),
            )
            if not is_active:
                self._db.connection.execute(
                    "DELETE FROM sessions WHERE user_id = ?", (user_id,)
                )
        updated = self._db.connection.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
        return self._row_to_account(updated)

    def delete_user(self, user_id: str, confirm: bool = False) -> None:
        """Usuwa konto po potwierdzeniu, zachowując historię połączeń firmy."""
        if not confirm:
            raise ValidationError(
                "Usunięcie konta wymaga potwierdzenia (confirm=true)."
            )
        row = self._db.connection.execute(
            "SELECT user_id FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
        if row is None:
            raise UserNotFoundError(f"Nie znaleziono użytkownika o ID '{user_id}'.")
        with self._db.connection:
            self._db.connection.execute(
                "DELETE FROM sessions WHERE user_id = ?", (user_id,)
            )
            self._db.connection.execute(
                "DELETE FROM users WHERE user_id = ?", (user_id,)
            )

    def login(self, email: str, password: str) -> tuple[str, UserAccount]:
        """Weryfikuje dane logowania i zwraca nowy token sesji oraz konto."""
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
        """Zwraca zalogowanego użytkownika dla aktywnego tokenu sesji."""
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
        """Usuwa aktywną sesję użytkownika."""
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


def serialize_user_account(
    account: UserAccount, include_admin_fields: bool = False
) -> dict[str, object]:
    """Serializuje bezpieczne pola konta użytkownika (bez danych haseł)."""
    data: dict[str, object] = {
        "user_id": account.user_id,
        "email": account.email,
        "company_id": account.company_id,
        "company_name": account.company_name,
        "role": account.role,
    }
    if include_admin_fields:
        data["is_active"] = account.is_active
        data["created_at"] = account.created_at.isoformat()
    return data


def build_auth_router(auth_service: AuthService) -> APIRouter:
    """Tworzy router FastAPI dla rejestracji, logowania i wylogowania."""
    router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

    @router.post("/register")
    def register(payload: RegisterPayload) -> dict[str, object]:
        try:
            account = auth_service.register_owner(
                email=payload.email,
                password=payload.password,
                company_name=payload.company_name,
            )
            return {**serialize_user_account(account), "next_step": "/settings"}
        except ValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/login")
    def login(payload: LoginPayload) -> dict[str, object]:
        try:
            token, account = auth_service.login(payload.email, payload.password)
            return {"session_token": token, **serialize_user_account(account)}
        except AuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

    @router.get("/me")
    def me(
        x_session_token: Optional[str] = Header(default=None, alias="X-Session-Token"),
    ) -> dict[str, object]:
        try:
            account = auth_service.get_current_user(x_session_token)
            return serialize_user_account(account)
        except AuthError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

    @router.post("/logout")
    def logout(
        x_session_token: Optional[str] = Header(default=None, alias="X-Session-Token"),
    ) -> dict[str, str]:
        auth_service.logout(x_session_token)
        return {"status": "logged_out"}

    return router
