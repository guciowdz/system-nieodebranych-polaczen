"""Konfiguracja modułu ładowana wyłącznie ze zmiennych środowiskowych.

Brak haseł i kluczy API w kodzie źródłowym — wartości wrażliwe pobierane są z
środowiska uruchomieniowego (np. pliku `.env` nieobjętego kontrolą wersji).
"""

from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_SMS_TEMPLATE = (
    "Przepraszamy, nie moglismy odebrac polaczenia. Oddzwonimy w ciagu 5 minut."
)


@dataclass(frozen=True)
class AppSettings:
    """Niemutowalna konfiguracja uruchomieniowa aplikacji."""

    environment: str
    db_path: str
    sms_gateway_url: str
    sms_api_key: str
    webhook_secret: str
    sms_cooldown_minutes: int
    default_ring_timeout_seconds: int
    default_sms_template: str

    @classmethod
    def from_env(cls) -> "AppSettings":
        """Tworzy obiekt konfiguracji na podstawie zmiennych środowiskowych."""
        return cls(
            environment=os.getenv("SNP_ENV", "dev"),
            db_path=os.getenv("SNP_DB_PATH", "snp_local.db"),
            sms_gateway_url=os.getenv(
                "SNP_SMS_GATEWAY_URL",
                "https://api.sms-gateway.example/v1/send",
            ),
            sms_api_key=os.getenv("SNP_SMS_API_KEY", ""),
            webhook_secret=os.getenv("SNP_WEBHOOK_SECRET", ""),
            sms_cooldown_minutes=int(os.getenv("SNP_SMS_COOLDOWN_MINUTES", "30")),
            default_ring_timeout_seconds=int(
                os.getenv("SNP_DEFAULT_RING_TIMEOUT_SECONDS", "20")
            ),
            default_sms_template=os.getenv(
                "SNP_DEFAULT_SMS_TEMPLATE",
                DEFAULT_SMS_TEMPLATE,
            ),
        )
