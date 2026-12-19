# Instrukcja obsługi systemu dla właściciela firmy (SNP-19)

Krótki przewodnik konfiguracji i codziennej pracy z **Systemem obsługi nieodebranych połączeń (SNP)** w wersji `v1.0.0`.

## 1. Założenie konta i logowanie
1. Zarejestruj konto firmy (`POST /api/v1/auth/register`) podając adres e-mail, hasło (minimum 8 znaków) i nazwę firmy. Po utworzeniu konta system kieruje do kroku konfiguracji (`/settings`).
2. Zaloguj się (`POST /api/v1/auth/login`), aby uzyskać token sesji (`X-Session-Token`).
3. Po zakończeniu pracy wyloguj się (`POST /api/v1/auth/logout`).

## 2. Konfiguracja numeru firmy i czasu oczekiwania
1. Zapisz konfigurację firmy (`PUT /api/v1/companies`):
   - numer telefonu firmy w formacie polskim (np. `+48 501 234 567` lub `501234567`),
   - czas dzwonienia z zakresu `10–60` sekund (domyślnie `20 s`), po którym nieodebrane połączenie uruchamia wysyłkę SMS.
2. Opcjonalnie edytuj treść SMS-a (`PATCH /api/v1/companies/{company_id}/sms-template`, od `10` do `160` znaków), np.:
   > *„Przepraszamy, w tej chwili nie możemy odebrać. Postaramy się oddzwonić w ciągu 5 minut.”*

## 3. Obsługa listy nieodebranych połączeń
- Widok domyślny (`GET /api/v1/companies/{company_id}/missed-calls`) zwraca **wyłącznie połączenia nieobsłużone**. Pełna historia jest dostępna z parametrem `?include_handled=true`.
- Każde połączenie ma status SMS-a: **wysłany**, **doręczony**, **błąd** albo **pominięty** (numer zastrzeżony / limit 1 SMS na 30 min).
- Połączenia ze statusem **błąd** (`is_sms_error: true`) są wyróżnione i generują pilne powiadomienie — oddzwoń na te numery w pierwszej kolejności.
- Po oddzwonieniu oznacz połączenie jako obsłużone (`POST /api/v1/missed-calls/{call_id}/handle`), aby zespół nie dzwonił dwa razy do tego samego klienta.

## 4. Konta zespołu i kopie zapasowe (Administrator)
- Administrator może dodawać konta (`OWNER`, `EMPLOYEE`, `ADMIN`), blokować konta (co natychmiast unieważnia sesję) oraz usuwać konta po potwierdzeniu (`confirm=true`, bez usuwania historii połączeń firmy).
- Codzienną kopię zapasową wykonuje skrypt `scripts/daily_backup.py` (retencja 30 dni); kopię na żądanie uruchamia `POST /api/v1/admin/backups`.
