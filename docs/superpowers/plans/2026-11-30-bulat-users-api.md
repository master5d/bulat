# План 34. API учётных записей: список, добавление, пароль, отключение, замок, смена своего пароля

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** владелец управляет пользователями через API, любой вошедший сотрудник меняет свой пароль; всё в журнале.

**Architecture:** тонкие маршруты над готовым сервисом `src/bulat/services/users.py` (`add_user`, `set_password`, `deactivate_user`,
`unlock_user`, `check_password`, `login`). Новый роутер `src/bulat/api/routers/users.py`; смена своего пароля — в `auth.py`. Действия владельца
регистрируются в `src/bulat/autonomy/registry.py`. Фронтенд — план 35.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, PostgreSQL (pgserver в тестах), pytest.

**Spec:** `docs/superpowers/specs/2026-11-30-bulat-users-screen-design.md`.

## Global Constraints

- Пароль и `password_hash` никогда не попадают в ответ, журнал и сообщения ошибок. Длина пароля 12–256 (`check_password`), логин `^[a-z0-9][a-z0-9._-]{1,63}$` (`normalize_login`).
- Роль `owner` — единственная для `GET/POST /users…`; агенты и прочие роли получают 403. Смена своего пароля доступна любому вошедшему человеку (`ANY_HUMAN`), агентам нельзя.
- Нельзя отключить себя и последнего активного `owner`: `409` с кодом `last_owner` (себя — тот же код, если владелец единственный; иначе `409 self_deactivate`).
- Смена пароля и отключение отзывают все человеческие токены пользователя (как в сервисе); при смене СВОЕГО пароля текущий токен остаётся действующим.
- Неверный текущий пароль при смене своего: `401 invalid_credentials` и счётчик замка входа растёт так же, как при `POST /auth/login` (ответ, а не исключение, чтобы счётчик не откатывался: см. `post_login`).
- Роли `master` и привязка к рабочему вне плана: `POST /users` принимает только `owner|staff|technologist` (`422` для `master`).
- Данные вымышленные. Существующие тесты (`tests/test_users.py`, `tests/test_auth_api.py`, `tests/test_journal_completeness.py`, гварды реестра действий) остаются зелёными.
- Проверка из корня: `uv run pytest -q <путь>`, затем полный `uv run pytest -q`. Исполнитель не коммитит; `git add` поимённо. README и BACKLOG правит контроллер.

## Review Focus

1. Хеш и пароль не видны ни в одном ответе и записи журнала; `GET /users` не отдаёт `password_hash`.
2. Права: `staff`/`technologist`/агент/без токена на `/users…` — 403/401; `PUT /auth/password` агенту — 403.
3. Нельзя отключить себя и последнего активного владельца; отключение и смена пароля отзывают токены пользователя.
4. Смена своего пароля: неверный текущий даёт 401 и считается в замок; успех не обрывает текущий сеанс, но отзывает остальные токены.
5. Каждое действие пишется в журнал с действием `user.*`; дубль логина `409 login_taken`, слабый пароль `422 invalid_password` с `min/max`.

---

### Task 1: Маршруты управления пользователями (владелец)

**Files:**
- Create: `src/bulat/api/routers/users.py`
- Modify: `src/bulat/api/app.py`, `src/bulat/api/schemas.py`, `src/bulat/autonomy/registry.py`, `src/bulat/services/users.py`, `src/bulat/errors.py`, `tests/test_registry.py`, `tests/test_journal_completeness.py`, `tests/test_users.py`
- Test: `tests/test_users_api.py`

**Interfaces:**
- Produces:
  - `GET /api/v1/users` → список `{id, login, display_name, role, active, locked, created_at}` по логину; `locked` истинно, если `login_locked_until` в будущем.
  - `POST /api/v1/users` `{login, display_name, role: "owner"|"staff"|"technologist", password}` → 201 с пользователем (те же поля).
  - `PUT /api/v1/users/{login}/password` `{password}` → 200 `{login, revoked}`.
  - `POST /api/v1/users/{login}/deactivate` → 200 пользователь (`active: false`, `revoked`).
  - `POST /api/v1/users/{login}/unlock` → 200 пользователь.
  - Действия реестра `user.add`, `user.passwd`, `user.deactivate`, `user.unlock` для роли `OWNER` (как `shop.update`).
  - Ошибки: `422 invalid_login`, `422 invalid_password` (`detail: {min, max}`), `409 login_taken`, `404 not_found`, `409 last_owner`, `409 self_deactivate`.

- [ ] **Step 1: Тесты** (`tests/test_users_api.py`, образец клиента — `tests/test_auth_api.py`): владелец создаёт `staff` → 201, в ответе нет `password`/`password_hash`; `GET /users` содержит созданного и поля `locked`;
  дубль логина → 409 `login_taken`; пароль из 11 символов → 422 `invalid_password`; логин `Bad Login` → 422 `invalid_login`; роль `master` → 422; `staff` на `GET /users` → 403, без токена → 401;
  смена пароля: старый пароль больше не входит, новый входит, старые токены пользователя отозваны; отключение: вход закрыт, токены отозваны; снятие замка после пяти неверных паролей: вход снова работает;
  отключение последнего активного владельца и себя → 409; запись в журнале для каждого действия (`user.add`, `user.passwd`, `user.deactivate`, `user.unlock`) без пароля и хеша.
- [ ] **Step 2: Реализация:** роутер `users.py` по образцу `settings.py` (`human_action("user.add")` и т.д.), схемы запросов с `extra=forbid`; сериализация пользователя без хеша; ответы ошибок через существующие `BulatError`
  (`InvalidLogin`, `InvalidPassword`, `LoginTaken`, `NotFound`; для `last_owner`/`self_deactivate` — новые ошибки в `errors.py` или код в `InvalidUser`, по соседним образцам); проверка «последний владелец» — в сервисе `deactivate_user`
  (или рядом) по числу активных `owner`, не в роутере; подключить роутер в `app.py` с `dependencies=authed`; зарегистрировать четыре действия в `registry.py`. Согласовать существующие проверки с новым контрактом: `tests/test_registry.py` (число действий `ACTIONS` растёт на добавленные), `tests/test_journal_completeness.py` (сценарии `SCENARIOS` для `user.add|passwd|deactivate|unlock`), `tests/test_users.py::test_cli_users_add_passwd_deactivate` (перед отключением владельца завести второго активного владельца — запрет последнего владельца остаётся). Красные `tests/test_backup.py` (pg_dump), `tests/test_delivery.py::test_install_unsupported_os_rc2` (нет dirname/date в контейнере) и `tests/test_web_fixtures.py::test_every_fixture_has_route` — не связаны с пакетом, не чинить, назвать в отчёте. Прогон `uv run pytest -q tests/test_users_api.py tests/test_users.py tests/test_auth_api.py tests/test_registry.py tests/test_journal_completeness.py`. Не коммитить.

### Task 2: Смена своего пароля

**Files:**
- Modify: `src/bulat/api/routers/auth.py`, `src/bulat/services/users.py`, `src/bulat/errors.py`, `src/bulat/api/schemas.py`, `src/bulat/autonomy/registry.py`, `tests/test_registry.py`, `tests/test_journal_completeness.py`
- Test: `tests/test_auth_api.py`

**Interfaces:**
- Consumes: `check_password`, `verify_password`, `_count_failure`, `_revoke_human_tokens` (`users.py`), зависимость `reader(True, roles=ANY_HUMAN)` из `get_me`.
- Produces: `PUT /api/v1/auth/password` `{current_password, new_password}` → 204; новая функция сервиса `change_own_password(s, principal, current_password, new_password, *, now)`;
  действие реестра `auth.password` (для всех человеческих ролей, как у соседних действий).

- [ ] **Step 1: Тесты** (`tests/test_auth_api.py`): верный текущий + корректный новый → 204, вход со старым паролем невозможен, с новым возможен, текущий токен остаётся рабочим (`GET /auth/me` 200), остальные токены пользователя отозваны;
  неверный текущий → 401 `invalid_credentials` и счётчик замка вырос (после пяти неверных — вход закрыт, как у `POST /auth/login`); новый пароль короче 12 → 422 `invalid_password`; новый равен текущему → 422 `invalid_password` с причиной `same_password`; агентский токен → 403;
  пароль и хеш не в журнале; отключённый пользователь пароль сменить не может (токен отозван → 401).
- [ ] **Step 2: Реализация:** `change_own_password` в `users.py`: проверка текущего через `verify_password` и счётчик неверных попыток тем же путём, что вход; ответ 401 строится в роутере как `post_login` (не исключением, чтобы счётчик не откатился);
  при успехе — `set_password` для пользователя, затем остальные человеческие токены отозвать, текущий оставить. Маршрут в `auth.py`; действие `auth.password` добавить в реестр и привести к новому размеру `tests/test_registry.py` и сценариям `tests/test_journal_completeness.py`. Прогон `uv run pytest -q tests/test_auth_api.py tests/test_users.py tests/test_registry.py tests/test_journal_completeness.py`. Не коммитить.
