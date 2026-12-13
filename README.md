# System obsługi nieodebranych połączeń (SNP)

Poglądowy projekt aplikacji przygotowany ze wsparciem narzędzi AI w ramach przedmiotu **Proces wytwarzania oprogramowania** (Uniwersytet WSB Merito Warszawa, Sztuczna inteligencja w biznesie). Repozytorium jest prowadzone spójnie z projektem Scrum w Jira (klucz **SNP**).

## 1. Przeznaczenie aplikacji

System ogranicza utratę klientów w małych firmach (restauracje, salony, warsztaty) z powodu nieodebranych połączeń telefonicznych:
1. Właściciel zakłada konto, loguje się do panelu i konfiguruje numer firmy, czas oczekiwania oraz treść SMS-a (`SNP-8`, `SNP-9`, `SNP-10`, `SNP-11`, `SNP-14`),
2. System wykrywa nieodebrane połączenie i wysyła klientowi automatyczny SMS z obietnicą oddzwonienia w 5 minut (`SNP-5`, `SNP-6`) z limitem 1 SMS / 30 min (`SNP-15`, `SNP-53`),
3. Pracownik dostaje powiadomienie prowadzące do listy połączeń i oznacza połączenie jako obsłużone (`SNP-7`, `SNP-12`, `SNP-13`).

## 2. Architektura systemu

Aplikacja ma prostą architekturę warstwową:
- **API (`api.py`, `auth.py`)** – endpointy REST (FastAPI): rejestracja/logowanie, webhook operatora, panel pracownika,
- **Serwis domenowy (`service.py`, `rate_limiter.py`)** – wykrywanie nieodebranych połączeń, limit 30 minut i powiadomienia,
- **Walidacja (`validators.py`)** – wspólne sprawdzanie numeru `+48`, czasu 10–60 s, szablonu SMS i maskowanie numerów w logach (RODO),
- **Warstwa danych i bramek (`repositories.py`, `gateways.py`, `interfaces.py`)** – baza SQLite oraz wymienna bramka SMS (`MockSmsGateway` na DEV/QA).

## 3. Wykorzystane technologie i wymagania środowiskowe

- **Język i framework:** Python 3.12, FastAPI, Uvicorn, Pydantic
- **Baza danych:** SQLite 3 (parametryzowane zapytania SQL)
- **Testy i jakość kodu:** `pytest`, `pylint`, GitHub Actions (CI)
- **Wymagania:** Python >= 3.12, `pip`, zmienne środowiskowe w `.env` (szablon `.env.example`)

## 4. Instalacja i uruchomienie

```bash
pip install -r requirements.txt
copy .env.example .env
set PYTHONPATH=src
uvicorn missed_calls.api:app --reload
```

Panel pracownika: `http://127.0.0.1:8000/` | Dokumentacja API: `http://127.0.0.1:8000/docs` | Healthcheck: `http://127.0.0.1:8000/health`

## 5. Wykonywanie testów i audytu jakości

```bash
pytest
set PYTHONPATH=src && pylint src/missed_calls --fail-under=9.5
```

## 6. Proces CI/CD i standardy jakości kodu

- Plik `.github/workflows/ci.yml` uruchamia przy każdym `push` i `Pull Request` do `develop`/`main`: instalację zależności, testy `pytest` oraz Quality Gate w `pylint` (próg minimum `9.5/10` – niepowodzenie blokuje wdrożenie).
- Standardy: PEP 8 (`.editorconfig`, 4 spacje, linie do 100 znaków), brak haseł w kodzie (`config.py`), maskowanie numerów w logach (RODO), obowiązkowe Code Review przy każdym PR.
- Gałęzie Git: `main` (produkcja), `develop` (integracja sprintu), `feature/SNP-XX-...` (zadania).

## 7. Realizacja w sprintach (zgodność z Jira SNP)

- **Sprint 1 (`v0.2.0`):** konfiguracja firmy (`SNP-8`, `SNP-9`), wykrywanie połączeń (`SNP-5`), automatyczny SMS (`SNP-6`), testy bazowe.
- **Sprint 2 (`v0.3.0`):** rejestracja i logowanie (`SNP-10`, `SNP-11`), domknięcie powiadomienia i listy połączeń (`SNP-7`, `SNP-12`, `SNP-13`), edycja SMS (`SNP-14`), limit 1 SMS / 30 min (`SNP-15`, zamknięcie `SNP-53`) i testy integracyjne (`SNP-46`).
- **Sprint 3 (planowany `v1.0.0`):** status doręczenia SMS (`SNP-16`), panel administratora (`SNP-17`), kopie zapasowe (`SNP-18`), testy RODO/UAT (`SNP-47`, `SNP-48`), instrukcja (`SNP-19`) i wdrożenie produkcyjne (`SNP-20`).

## 8. Znane ograniczenia obecnej wersji

- Projekt ma charakter poglądowy – w środowisku DEV/QA używana jest symulowana bramka `MockSmsGateway`.
- Baza SQLite wystarcza do wersji demonstracyjnej i pilotażu; przy większej skali planowana jest migracja na PostgreSQL.
- Panel administratora (`SNP-17`) i automatyczne kopie zapasowe (`SNP-18`) są przewidziane do realizacji w Sprincie 3.

## 9. Zespół projektowy

- **Product Owner:** Gustaw Serowiecki
- **Scrum Master:** Mateusz Żukowski
- **Developers:** Jan Góźdź, Maks Wójcik, Marek Wójcik
