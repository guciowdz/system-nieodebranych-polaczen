"""Repozytoria SQLite z parametryzowanymi zapytaniami SQL."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Optional

from missed_calls.models import (
    CompanyConfig,
    HandlingStatus,
    MissedCallRecord,
    SmsDeliveryStatus,
)


class SqliteDatabase:
    """Zarządza połączeniem i schematem bazy SQLite."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self._db_path = db_path
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._initialize_schema()

    @property
    def connection(self) -> sqlite3.Connection:
        """Zwraca aktywne połączenie z bazą SQLite."""
        return self._conn

    def _initialize_schema(self) -> None:
        with self._conn:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS companies (
                    company_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    phone_number TEXT NOT NULL UNIQUE,
                    ring_timeout_seconds INTEGER NOT NULL,
                    sms_template TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS missed_calls (
                    call_id TEXT PRIMARY KEY,
                    company_id TEXT NOT NULL,
                    caller_number TEXT,
                    occurred_at TEXT NOT NULL,
                    ring_duration_seconds INTEGER NOT NULL,
                    sms_status TEXT NOT NULL,
                    handling_status TEXT NOT NULL,
                    handled_by TEXT,
                    handled_at TEXT,
                    FOREIGN KEY (company_id) REFERENCES companies (company_id)
                );

                CREATE INDEX IF NOT EXISTS idx_missed_calls_company_time
                    ON missed_calls (company_id, occurred_at DESC);
                """
            )

    def close(self) -> None:
        """Zamyka połączenie z bazą danych."""
        self._conn.close()


class SqliteCompanyRepository:
    """Repozytorium konfiguracji firm oparte na SQLite."""

    def __init__(self, database: SqliteDatabase) -> None:
        self._db = database

    def save(self, company: CompanyConfig) -> CompanyConfig:
        """Zapisuje lub aktualizuje konfigurację firmy."""
        with self._db.connection:
            self._db.connection.execute(
                """
                INSERT INTO companies (
                    company_id, name, phone_number, ring_timeout_seconds, sms_template
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(company_id) DO UPDATE SET
                    name = excluded.name,
                    phone_number = excluded.phone_number,
                    ring_timeout_seconds = excluded.ring_timeout_seconds,
                    sms_template = excluded.sms_template
                """,
                (
                    company.company_id,
                    company.name,
                    company.phone_number,
                    company.ring_timeout_seconds,
                    company.sms_template,
                ),
            )
        return company

    def get_by_id(self, company_id: str) -> Optional[CompanyConfig]:
        """Zwraca konfigurację firmy na podstawie jej identyfikatora."""
        row = self._db.connection.execute(
            "SELECT * FROM companies WHERE company_id = ?",
            (company_id,),
        ).fetchone()
        return self._row_to_company(row) if row else None

    def get_by_phone(self, phone_number: str) -> Optional[CompanyConfig]:
        """Zwraca konfigurację firmy na podstawie znormalizowanego numeru telefonu."""
        row = self._db.connection.execute(
            "SELECT * FROM companies WHERE phone_number = ?",
            (phone_number,),
        ).fetchone()
        return self._row_to_company(row) if row else None

    @staticmethod
    def _row_to_company(row: sqlite3.Row) -> CompanyConfig:
        return CompanyConfig(
            company_id=row["company_id"],
            name=row["name"],
            phone_number=row["phone_number"],
            ring_timeout_seconds=row["ring_timeout_seconds"],
            sms_template=row["sms_template"],
        )


class SqliteMissedCallRepository:
    """Repozytorium rejestru nieodebranych połączeń oparte na SQLite."""

    def __init__(self, database: SqliteDatabase) -> None:
        self._db = database

    def save(self, record: MissedCallRecord) -> MissedCallRecord:
        """Zapisuje nowy rekord nieodebranego połączenia."""
        with self._db.connection:
            self._db.connection.execute(
                """
                INSERT INTO missed_calls (
                    call_id, company_id, caller_number, occurred_at,
                    ring_duration_seconds, sms_status, handling_status,
                    handled_by, handled_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.call_id,
                    record.company_id,
                    record.caller_number,
                    record.occurred_at.isoformat(),
                    record.ring_duration_seconds,
                    record.sms_status.value,
                    record.handling_status.value,
                    record.handled_by,
                    record.handled_at.isoformat() if record.handled_at else None,
                ),
            )
        return record

    def update(self, record: MissedCallRecord) -> MissedCallRecord:
        """Aktualizuje statusy istniejącego rekordu połączenia."""
        with self._db.connection:
            self._db.connection.execute(
                """
                UPDATE missed_calls
                SET sms_status = ?,
                    handling_status = ?,
                    handled_by = ?,
                    handled_at = ?
                WHERE call_id = ?
                """,
                (
                    record.sms_status.value,
                    record.handling_status.value,
                    record.handled_by,
                    record.handled_at.isoformat() if record.handled_at else None,
                    record.call_id,
                ),
            )
        return record

    def get_by_id(self, call_id: str) -> Optional[MissedCallRecord]:
        """Pobiera rekord połączenia po identyfikatorze."""
        row = self._db.connection.execute(
            "SELECT * FROM missed_calls WHERE call_id = ?",
            (call_id,),
        ).fetchone()
        return self._row_to_record(row) if row else None

    def list_by_company(self, company_id: str) -> list[MissedCallRecord]:
        """Zwraca nieodebrane połączenia firmy posortowane od najnowszych."""
        rows = self._db.connection.execute(
            """
            SELECT * FROM missed_calls
            WHERE company_id = ?
            ORDER BY occurred_at DESC
            """,
            (company_id,),
        ).fetchall()
        return [self._row_to_record(row) for row in rows]

    def find_last_sent_sms_time(
        self, company_id: str, caller_number: str
    ) -> Optional[datetime]:
        """Zwraca datę ostatniego wysłanego SMS-a do numeru w ramach firmy."""
        row = self._db.connection.execute(
            """
            SELECT occurred_at FROM missed_calls
            WHERE company_id = ?
              AND caller_number = ?
              AND sms_status IN (?, ?)
            ORDER BY occurred_at DESC
            LIMIT 1
            """,
            (
                company_id,
                caller_number,
                SmsDeliveryStatus.SENT.value,
                SmsDeliveryStatus.DELIVERED.value,
            ),
        ).fetchone()
        return datetime.fromisoformat(row["occurred_at"]) if row else None

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> MissedCallRecord:
        return MissedCallRecord(
            call_id=row["call_id"],
            company_id=row["company_id"],
            caller_number=row["caller_number"],
            occurred_at=datetime.fromisoformat(row["occurred_at"]),
            ring_duration_seconds=row["ring_duration_seconds"],
            sms_status=SmsDeliveryStatus(row["sms_status"]),
            handling_status=HandlingStatus(row["handling_status"]),
            handled_by=row["handled_by"],
            handled_at=(
                datetime.fromisoformat(row["handled_at"])
                if row["handled_at"]
                else None
            ),
        )
