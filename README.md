# System obsługi nieodebranych połączeń (SNP)

Moduł aplikacji realizowany w ramach przedmiotu **Proces wytwarzania oprogramowania** (Uniwersytet WSB Merito Warszawa).

## Cel projektu

Ograniczenie utraty klientów w małych firmach (restauracje, salony, warsztaty) w wyniku nieodebranych połączeń telefonicznych. Po wykryciu nieodebranego połączenia system:
1. Rejestruje zdarzenie na liście połączeń do oddzwonienia (`SNP-5`, `SNP-12`),
2. Wysyła klientowi automatyczny SMS z przeprosinami i obietnicą oddzwonienia (`SNP-6`, `SNP-14`), z zachowaniem limitu 1 SMS / 30 min na ten sam numer (`SNP-15`, `SNP-53`),
3. Powiadamia pracownika w panelu i umożliwia oznaczenie połączenia jako obsłużone (`SNP-7`, `SNP-13`).

## Struktura projektu

```text
aplikacja/
├── .github/workflows/ci.yml   # Automatyczne testy CI w GitHub Actions
├── .env.example               # Szablon zmiennych środowiskowych (bez haseł w kodzie)
├── .editorconfig              # Jednolity standard formatowania (PEP 8)
├── pyproject.toml             # Konfiguracja projektu i pytest
├── requirements.txt           # Zależności Python
├── src/missed_calls/          # Moduł obsługi nieodebranych połączeń
└── tests/                     # Testy jednostkowe i integracyjne (pytest)
```

## Uruchomienie lokalne

```bash
pip install -r requirements.txt
copy .env.example .env
set PYTHONPATH=src
uvicorn missed_calls.api:app --reload
```

Panel pracownika oraz dokumentacja Swagger API są dostępne pod adresami:
- Panel pracownika: `http://127.0.0.1:8000/`
- Dokumentacja API (OpenAPI/Swagger): `http://127.0.0.1:8000/docs`

## Testy automatyczne

```bash
pytest
```

## Zasady pracy w Git

- `main` — stabilna wersja produkcyjna
- `develop` — bieżąca integracja sprintu
- `feature/SNP-XX-...` — gałęzie funkcjonalne scalane wyłącznie przez Pull Request po Code Review

## Zespół projektowy

- **Product Owner:** Gustaw Serowiecki
- **Scrum Master:** Mateusz Żukowski
- **Developers:** Jan Góźdź, Maks Wójcik, Marek Wójcik
