"""Kopie zapasowe i odtwarzanie bazy danych SQLite (SNP-18)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from typing import Optional

from missed_calls.exceptions import ValidationError
from missed_calls.repositories import SqliteDatabase


@dataclass(frozen=True)
class BackupInfo:
    """Metadane utworzonej kopii zapasowej bazy danych."""

    filename: str
    path: str
    created_at: datetime
    size_bytes: int
    integrity_ok: bool


def verify_sqlite_integrity(db_file: Path) -> bool:
    """Sprawdza integralność pliku bazy SQLite poleceniem PRAGMA integrity_check."""
    if not db_file.exists():
        return False
    conn = sqlite3.connect(str(db_file))
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        return bool(row and row[0] == "ok")
    finally:
        conn.close()


class SqliteBackupManager:
    """Obsługuje codzienne kopie zapasowe, retencję i odtwarzanie bazy SQLite."""

    def __init__(self, backup_dir: Path, retention_days: int = 30) -> None:
        if retention_days < 1:
            raise ValidationError("Okres retencji kopii musi wynosić co najmniej 1 dzień.")
        self._backup_dir = Path(backup_dir)
        self._retention_days = retention_days

    @property
    def backup_dir(self) -> Path:
        """Zwraca katalog docelowy kopii zapasowych."""
        return self._backup_dir

    def create_backup(
        self,
        database: SqliteDatabase,
        now: Optional[datetime] = None,
    ) -> BackupInfo:
        """Tworzy spójną kopię bazy przez SQLite Online Backup API i sprawdza jej integralność."""
        timestamp = now or datetime.now(timezone.utc)
        self._backup_dir.mkdir(parents=True, exist_ok=True)
        filename = f"snp_backup_{timestamp.strftime('%Y%m%d_%H%M%S_%f')}.db"
        target_path = self._backup_dir / filename

        dest_conn = sqlite3.connect(str(target_path))
        try:
            database.connection.backup(dest_conn)
        finally:
            dest_conn.close()

        integrity_ok = verify_sqlite_integrity(target_path)
        return BackupInfo(
            filename=filename,
            path=str(target_path),
            created_at=timestamp,
            size_bytes=target_path.stat().st_size,
            integrity_ok=integrity_ok,
        )

    def restore_backup(self, backup_path: Path, target_db_path: Path) -> bool:
        """Odtwarza bazę danych ze zweryfikowanego pliku kopii zapasowej."""
        source = Path(backup_path)
        target = Path(target_db_path)
        if not source.exists():
            raise ValidationError(f"Plik kopii zapasowej nie istnieje: {source}")
        if not verify_sqlite_integrity(source):
            raise ValidationError("Plik kopii zapasowej jest uszkodzony.")

        target.parent.mkdir(parents=True, exist_ok=True)
        src_conn = sqlite3.connect(str(source))
        dst_conn = sqlite3.connect(str(target))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

        return verify_sqlite_integrity(target)

    def prune_old_backups(self, now: Optional[datetime] = None) -> list[str]:
        """Usuwa pliki kopii starsze niż skonfigurowany okres retencji."""
        if not self._backup_dir.exists():
            return []
        cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=self._retention_days)
        removed: list[str] = []
        for candidate in sorted(self._backup_dir.glob("snp_backup_*.db")):
            modified_at = datetime.fromtimestamp(
                candidate.stat().st_mtime, tz=timezone.utc
            )
            if modified_at < cutoff:
                candidate.unlink()
                removed.append(candidate.name)
        return removed
