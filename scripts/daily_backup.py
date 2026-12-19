"""Skrypt codziennej kopii zapasowej bazy SQLite (SNP-18).

Przykład uruchomienia (cron / Harmonogram zadań):
    PYTHONPATH=src python scripts/daily_backup.py --db snp_local.db --out backups --retention 30
"""

from __future__ import annotations

import argparse
from pathlib import Path

from missed_calls.backup import SqliteBackupManager
from missed_calls.repositories import SqliteDatabase


def main() -> int:
    """Wykonuje kopię zapasową bazy, weryfikuje integralność i czyści stare kopie."""
    parser = argparse.ArgumentParser(description="Codzienna kopia zapasowa bazy SNP.")
    parser.add_argument("--db", default="snp_local.db", help="Ścieżka do pliku bazy SQLite.")
    parser.add_argument("--out", default="backups", help="Katalog docelowy kopii zapasowych.")
    parser.add_argument(
        "--retention", type=int, default=30, help="Liczba dni przechowywania kopii."
    )
    args = parser.parse_args()

    database = SqliteDatabase(args.db)
    try:
        manager = SqliteBackupManager(Path(args.out), retention_days=args.retention)
        info = manager.create_backup(database)
        removed = manager.prune_old_backups()
    finally:
        database.close()

    status = "OK" if info.integrity_ok else "BŁĄD"
    print(
        f"Kopia utworzona: {info.filename} ({info.size_bytes} B, integralność: {status}). "
        f"Usunięte stare kopie: {len(removed)}."
    )
    return 0 if info.integrity_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
