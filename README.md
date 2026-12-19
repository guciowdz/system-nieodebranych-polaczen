# System obsługi nieodebranych połączeń (SNP)

Poglądowy projekt aplikacji przygotowany ze wsparciem narzędzi AI w ramach przedmiotu **Proces wytwarzania oprogramowania** (Uniwersytet WSB Merito Warszawa, Sztuczna inteligencja w biznesie). Repozytorium jest prowadzone spójnie z projektem Scrum w Jira (klucz **SNP**).

## 1. Przeznaczenie aplikacji

System ogranicza utratę klientów w małych firmach (restauracje, salony, warsztaty) z powodu nieodebranych połączeń telefonicznych:
1. Właściciel zakłada konto, loguje się do panelu i konfiguruje numer firmy, czas oczekiwania oraz treść SMS-a (`SNP-8`, `SNP-9`, `SNP-10`, `SNP-11`, `SNP-14`),
2. System wykrywa nieodebrane połączenie i wysyła klientowi automatyczny SMS z obietnicą oddzwonienia w 5 minut (`SNP-5`, `SNP-6`) z limitem 1 SMS / 30 min (`SNP-15`, `SNP-53`),
3. Pracownik dostaje powiadomienie prowadzące do listy nieobsłużonych połączeń ze statusem doręczenia SMS-a (`SNP-7`, `SNP-12`, `SNP-13`, `SNP-16`),
4. Administrator zarządza kontami użytkowników (`SNP-17`) oraz kopiami zapasowymi bazy danych (`SNP-18`).

## 2. Architektura systemu

Aplikacja ma prostą architekturę warstwową:
- **API (`api.py`, `auth.py`, `admin.py`)** – routery REST w FastAPI: rejestracja/logowanie, panel administratora, konfiguracja firmy i szablonu SMS, webhooki operatora i statusów doręczenia SMS, panel pracownika,
- **Serwis domenowy (`service.py`, `rate_limiter.py`)** – wykrywanie nieodebranych połączeń, limit 30 minut, aktualizacja statusów doręczenia i powiadomienia,
- **Walidacja (`validators.py`)** – wspólne sprawdzanie numeru `+48`, czasu 10–60 s, szablonu SMS (10–160 znaków) i maskowanie numerów w logach (RODO),
- **Warstwa danych, bramek i backupu (`repositories.py`, `gateways.py`, `interfaces.py`, `backup.py`)** – baza SQLite z parametryzowanymi zapytaniami, wymienna bramka SMS (`MockSmsGateway` na DEV/QA) oraz kopie zapasowe z weryfikacją integralności.

## 3. Wykorzystane technologie i wymagania

- **Język i framework:** Python 3.12, FastAPI, Uvicorn, Pydantic
- **Baza danych:** SQLite 3 (z modułem codziennych kopii zapasowych `scripts/daily_backup.py`)
- **Testy i jakość kodu:** `pytest`, `pylint`, GitHub Actions (CI)
- **Wymagania:** Python >= 3.11, `pip`, zmienne środowiskowe w `.env` (szablon `.env.example`)

## 4. Instalacja, uruchomienie i kopie zapasowe

```bash
pip install -r requirements.txt
copy .env.example .env
set PYTHONPATH=src
uvicorn missed_calls.api:app --reload
```

Codzienna kopia zapasowa bazy danych (`SNP-18`):
```bash
set PYTHONPATH=src && python scripts/daily_backup.py --db snp_local.db --out backups --retention 30
```

Panel startowy: `http://127.0.0.1:8000/` | Dokumentacja API: `http://127.0.0.1:8000/docs` | Healthcheck: `http://127.0.0.1:8000/health`

### Główne endpointy REST (`v1.0.0`)

- `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `GET /api/v1/auth/me`, `POST /api/v1/auth/logout`
- `PUT /api/v1/companies` – pełna konfiguracja firmy (numer, próg dzwonienia, szablon SMS)
- `PATCH /api/v1/companies/{company_id}/sms-template` – edycja treści SMS (10–160 znaków)
- `POST /api/v1/webhooks/call-event` – odbiór zdarzenia z centrali operatora
- `POST /api/v1/webhooks/sms-delivery` – raport doręczenia SMS (`SENT` / `DELIVERED` / `FAILED`, `SNP-16`)
- `GET /api/v1/companies/{company_id}/missed-calls` – lista połączeń ze statusem SMS i wyróżnieniem błędów (`?include_handled=true` zwraca również obsłużone)
- `GET /api/v1/companies/{company_id}/notifications` – powiadomienia pracownika
- `POST /api/v1/missed-calls/{call_id}/handle` – oznaczenie połączenia jako obsłużone
- `GET/POST /api/v1/admin/users`, `PATCH /api/v1/admin/users/{user_id}/block|unblock`, `DELETE /api/v1/admin/users/{user_id}?confirm=true` – panel administratora (`SNP-17`)
- `POST /api/v1/admin/backups` – utworzenie i weryfikacja kopii zapasowej (`SNP-18`)

## 5. Dokumentacja i testy

- Instrukcja obsługi dla właściciela firmy (`SNP-19`): [`docs/instrukcja_obslugi.md`](docs/instrukcja_obslugi.md)
- Protokół testów akceptacyjnych UAT (`SNP-48`): [`docs/protokol_uat.md`](docs/protokol_uat.md)

```bash
pytest
set PYTHONPATH=src && pylint src/missed_calls --fail-under=9.5
```

## 6. Proces CI/CD i standardy jakości kodu

- Plik `.github/workflows/ci.yml` uruchamia przy każdym `push` i `Pull Request` do `develop`/`main`: testy `pytest` oraz Quality Gate w `pylint` (próg minimum `9.5/10`).
- Standardy: PEP 8 (`.editorconfig`, 4 spacje, linie do 100 znaków), brak haseł w kodzie (`config.py`), maskowanie numerów w logach (RODO, `SNP-47`).
- Gałęzie Git: `main` (wydania), `develop` (integracja sprintu), `feature/SNP-XX-...` / `refactor/...` (zadania).

## 7. Realizacja w sprintach (zgodność z Jira SNP)

- **Sprint 1 (`v0.2.0`):** konfiguracja firmy (`SNP-8`, `SNP-9`), wykrywanie połączeń (`SNP-5`), automatyczny SMS (`SNP-6`), testy bazowe.
- **Sprint 2 (`v0.3.1`):** rejestracja i logowanie (`SNP-10`, `SNP-11`), powiadomienia i lista połączeń z domyślnym filtrem nieobsłużonych (`SNP-7`, `SNP-12`, `SNP-13`), edycja SMS do 160 znaków (`SNP-14`), limit 1 SMS / 30 min (`SNP-15`, zamknięcie `SNP-53`) oraz testy integracyjne (`SNP-46`).
- **Sprint 3 (`v1.0.0`):** status doręczenia SMS i wyróżnienie błędów (`SNP-16`), panel administratora (`SNP-17`), codzienne kopie zapasowe z odtwarzaniem (`SNP-18`), testy bezpieczeństwa/RODO (`SNP-47`), odbiór UAT (`SNP-48`), instrukcja obsługi (`SNP-19`) i wydanie produkcyjne (`SNP-20`).

## 8. Znane ograniczenia wersji demonstracyjnej

- Projekt ma charakter poglądowy – w środowisku DEV/QA używana jest symulowana bramka `MockSmsGateway`.
- Baza SQLite wystarcza do wersji demonstracyjnej; przy większej skali docelowo planowana jest migracja na PostgreSQL.
- Dalsze zadania utrzymaniowe (`SNP-50`, `SNP-51`, `SNP-52`) zaplanowano po uruchomieniu produkcyjnym na styczeń 2027.

## 9. Zespół projektowy

- **Product Owner:** Gustaw Serowiecki
- **Scrum Master:** Mateusz Żukowski
- **Developers:** Jan Góźdź, Maks Wójcik, Marek Wójcik
