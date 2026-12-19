# Protokół testów akceptacyjnych UAT – Sprint 3 (SNP-48)

- **Projekt:** System obsługi nieodebranych połączeń (`SNP`), wersja `v1.0.0`
- **Data odbioru:** 19.12.2026
- **Prowadzący odbiór (Product Owner):** Gustaw Serowiecki
- **Zakres:** Weryfikacja pełnej ścieżki MVP oraz funkcji Sprintu 2 i Sprintu 3 na środowisku QA (test automatyczny `test_uat_full_business_scenario_sprint3`).

## Wyniki sprawdzenia scenariuszy

| Nr | Scenariusz biznesowy | Zadanie Jira | Wynik |
|---|---|---|---|
| UAT-01 | Rejestracja właściciela, logowanie i wylogowanie | SNP-10, SNP-11 | ZALICZONY |
| UAT-02 | Konfiguracja numeru `+48`, progu `20 s` i własnej treści SMS | SNP-8, SNP-9, SNP-14 | ZALICZONY |
| UAT-03 | Wykrycie nieodebranego połączenia, SMS < 30 s i powiadomienie | SNP-5, SNP-6, SNP-7 | ZALICZONY |
| UAT-04 | Limit 1 SMS na ten sam numer w ciągu 30 minut | SNP-15, SNP-53 | ZALICZONY |
| UAT-05 | Status doręczenia SMS (`wysłany` / `doręczony` / `błąd`) i wyróżnienie błędów | SNP-16 | ZALICZONY |
| UAT-06 | Lista połączeń i oznaczenie połączenia jako obsłużone | SNP-12, SNP-13 | ZALICZONY |
| UAT-07 | Panel administratora: dodanie, blokada i usunięcie konta bez utraty historii | SNP-17 | ZALICZONY |
| UAT-08 | Wykonanie kopii zapasowej bazy i poprawne odtworzenie danych | SNP-18 | ZALICZONY |
| UAT-09 | Brak pełnych numerów telefonów w logach i kontrola uprawnień (RODO) | SNP-47 | ZALICZONY |

## Decyzja odbiorowa
Wszystkie scenariusze akceptacyjne przeszły bez błędów krytycznych. System został zaakceptowany do wydania w wersji **v1.0.0** (`SNP-20`).
