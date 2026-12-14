# Review: Plan 3, Task 3, round 0

## Spec Compliance

- ✅ `src/bulat/api/deps.py:42-76` добавляет `Principal`, `get_principal`, `current_actor` и UTC `now`; Bearer без токена, с неверной схемой, пустым или мёртвым токеном возвращает 401 `auth_required` с `WWW-Authenticate: Bearer`.
- ✅ `src/bulat/services/users.py:203-213` и `src/bulat/api/deps.py:66-71` закрывают Review Focus 1: отозванный, истёкший и принадлежащий деактивированному пользователю токен не принимается.
- ✅ `src/bulat/api/routers/auth.py:36-60` реализует `/auth/login`, `/auth/logout` и `/auth/me`; агентский logout даёт `humans_only`, а ответы содержат требуемые поля.
- ✅ `src/bulat/api/app.py:21-25` удаляет из 422 поля `input`, `ctx` и другие присланные значения, оставляя только `loc`, `type`, `msg`; `src/bulat/api/app.py:65-73` защищает все прикладные роутеры, оставляя открытыми только вход, шаблон сметы и OpenAPI.
- ✅ `src/bulat/api/routers/settings.py:8-16`, `src/bulat/api/routers/orders.py:8-25`, `src/bulat/api/routers/time_entries.py:4-13` и `src/bulat/api/routers/money.py:9-34` заменяют `get_actor` на токенный `current_actor`; `src/bulat/api/routers/reports.py:38-48` не содержит мутаций или актора и закрывается зависимостью при подключении.
- ✅ `tests/test_auth_api.py:18-105` покрывает десять тестов шага 1, включая живость токена, журнал/redaction, игнорирование `X-Bulat-Actor`, безопасный 422 и открытые маршруты. Изменения остаются в разрешённом списке файлов; запрещённые пути не затронуты.

## Strengths

- Сервер сам выводит актора из проверенного токена (`src/bulat/api/deps.py:59-71`), поэтому присланный `X-Bulat-Actor` не участвует в журналировании; это явно проверено в `tests/test_auth_api.py:81-85`.
- Вход использует сервис задачи 2 и сохраняет токен только в хэшированном виде, а logout меняет только `revoked_at` (`src/bulat/services/users.py:145-168`); тест проверяет отсутствие сырого токена и SHA-256 в журнале (`tests/test_auth_api.py:63-78`).
- Фикстуры создают пользователя и токен только в `tests/conftest.py:31-64`, а обычные API-тесты больше не передают заголовок актора (`tests/test_api.py:17-52`).

## Issues

### Critical

None.

### Important

None.

### Minor

- `src/bulat/api/deps.py:49-52` полагается на инвариант `Principal` и передаёт потенциально Optional-поля `agent_name`/`user` в `Actor`/`login`; текущий `resolve_token` гарантирует их наличие для соответствующего вида токена (`src/bulat/services/users.py:209-213`), поэтому это не дефект соответствия. При дальнейшем расширении `Principal` стоит добавить явные assert/ветви для более ранней диагностики.
- `tests/conftest.py:22` фиксирует savepoint через `session.commit()` при открытии каждого клиента. Исполнитель отдельно описал это решение в отчёте; внешний полный прогон подтвердил его совместимость, поэтому оно не блокирует приёмку.

## Assessment

Реализация соответствует брифу, покрывает оба review focus задачи и не ослабляет эталонные проверки. Решения, отмеченные исполнителем там, где бриф молчит (закрытие роутеров в `app.py`, общая тестовая сессия и единая форма `/auth/me`), согласованы с поведением и не создают находки. По предоставленному свидетельству полный внешний прогон дал `304 passed`, `sbom unchanged`; локальный прогон acceptance-команды выполняется отдельно ниже.

VERDICT KEEP | spec ✅ | quality Approved
