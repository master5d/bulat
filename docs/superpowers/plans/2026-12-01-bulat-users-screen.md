# План 35. Экран «Пользователи» и смена своего пароля

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** владелец в кабине видит пользователей, добавляет, меняет пароль, отключает и снимает замок; любой сотрудник меняет свой пароль.

**Architecture:** вкладка `users` в `web/src/settings/settings-page.tsx` (владелец) и страница `/password` для любого вошедшего человека.
Бэкенд готов (план 34, влит в `main`). Тексты через `t(...)`/`i18n/ru.ts`, компоненты `components/*` и `@desops/ui-kit`, токены `DESIGN.md`.

**Tech Stack:** React 18, TypeScript, Tailwind (токены DesOps), vitest + Testing Library.

**Spec:** `docs/superpowers/specs/2026-11-30-bulat-users-screen-design.md`.

## Global Constraints

- API (план 34): `GET /users` → `[{id, login, display_name, role: "owner"|"staff"|"technologist"|"master", active, locked, created_at}]` по логину;
  `POST /users` `{login, display_name, role: "owner"|"staff"|"technologist", password}` → 201; `PUT /users/{login}/password` `{password}` → 200;
  `POST /users/{login}/deactivate` → 200; `POST /users/{login}/unlock` → 200; `PUT /auth/password` `{current_password, new_password}` → 204.
  Ошибки: `422 invalid_login`, `422 invalid_password` (`detail: {min: 12, max: 256}`), `422 same_password` (новый равен текущему), `409 login_taken`, `409 last_owner`, `409 self_deactivate`, `401 invalid_credentials`, `404 not_found`.
- Длина пароля 12–256 знаков; логин `^[a-z0-9][a-z0-9._-]{1,63}$`; имя 1–255. Проверка на клиенте только удобство, ответ сервера главный.
- Пароль не хранится ни в состоянии после отправки, ни в `localStorage`/`sessionStorage`, ни в тексте ошибок; поля `type="password"`, `autoComplete="new-password"` (для текущего — `current-password`).
- Только токены `DESIGN.md`, примитивы `@desops/ui-kit` и `components/*`; текст через `t(...)`; данные вымышленные; на 390 px таблица прокручивается (`Table`), форма в одну колонку.
- Образцы: `web/src/settings/shop-tab.tsx` (форма, `failureOf`, `FormField`, `useFocusFirstInvalid`), `web/src/components/confirm-dialog.tsx`, `web/src/credentials/tablets-list.tsx`, `web/src/auth/login-page.tsx`.
- Права и существующие тесты не ослаблять. Проверка: `cd web && npx vitest run --dir .. <путь теста>`, `npm run typecheck`. Исполнитель не коммитит; `git add` поимённо. README и BACKLOG корня правит контроллер.

## Review Focus

1. Вкладка «Пользователи» видна только `owner`; `staff` на `/settings` получает отказ роли, как сегодня; запросы `/users` без вкладки не уходят.
2. Нельзя отключить себя в интерфейсе (кнопка у своей строки отсутствует или неактивна); `409 last_owner`/`self_deactivate` показываются словами, диалог остаётся.
3. Пароль не попадает в DOM как текст, не остаётся в состоянии после успеха; поля очищаются; повтор не совпал — ошибка у поля без запроса.
4. Смена своего пароля: неверный текущий (`401`) — ошибка у поля «Текущий пароль», сеанс не сбрасывается (401-обработчик клиента не должен выкинуть на вход при этой ошибке: см. задачу 2); успех — «Пароль изменён».
5. Состояние «заблокирован» и действие «Снять замок» только при `locked`; «Отключить» только у активных; отключённые видны с пометкой, без действий пароля.

---

### Task 1: Вкладка «Пользователи»

**Files:**
- Create: `web/src/settings/users-tab.tsx`, `web/src/settings/users-tab.test.tsx`
- Modify: `web/src/settings/settings-page.tsx`, `web/src/i18n/ru.ts`, `web/src/settings/settings.test.tsx` (вкладки)

**Interfaces:**
- Consumes: `useApi`, `apiFetch`, `errorText` (`web/src/api/*`), `useAuth().me.login` (`web/src/auth/auth-context.tsx`), `ConfirmDialog`, `Dialog`, `Table`, `FormField`, `TextInput`, `Select`, `failureOf`.
- Produces: `UsersTab()` без пропсов; тип `UserRow = {id: number; login: string; display_name: string; role: string; active: boolean; locked: boolean; created_at: string}`;
  вкладка `users` в `TABS` после `workers`, ключ `settings.tab.users`; строка `settings.users_cli` заменяется (в CLI остаётся только master и привязка к рабочему).

- [ ] **Step 1: Тесты** (`users-tab.test.tsx`, образец — `requisites-tab.test.tsx`): таблица показывает логин, имя, роль, статус «активен/отключён/заблокирован»; у активного — «Сменить пароль» и «Отключить», у заблокированного добавляется «Снять замок», у отключённого действий нет;
  у собственной строки «Отключить» отсутствует; форма «Добавить пользователя» (логин, имя, роль owner|staff|technologist, пароль) отправляет `POST /users` с ровно этими полями, после успеха список перечитан, поля пусты;
  `422 invalid_password` показывает «пароль 12–256 знаков» у поля, `409 login_taken` — у логина; «Сменить пароль» открывает диалог с полем, `PUT /users/{login}/password`; «Отключить» открывает подтверждение, `POST …/deactivate`, `409 last_owner` — строкой в диалоге; «Снять замок» → `POST …/unlock`;
  на `/settings?tab=users` для `staff` запрос `GET /users` не уходит (страница за `RequireRole`, см. `settings.test.tsx`).
- [ ] **Step 2: Реализация:** `UsersTab` по образцу `shop-tab.tsx` и `tablets-list.tsx`; тексты в `ru.ts` (`settings.tab.users`, `users.*`); вкладка в `settings-page.tsx`, комментарий про `bulat users add` и строку `settings.users_cli` привести к правде
  (CLI нужен только для роли `master` и привязки к рабочему). Прогон теста, `npm run typecheck`, `lint-design` на `web/src`. Не коммитить.

### Task 2: Страница «Сменить пароль»

**Files:**
- Create: `web/src/auth/change-password-page.tsx`, `web/src/auth/change-password.test.tsx`
- Modify: `web/src/app/routes.tsx`, `web/src/app/app-shell.tsx`, `web/src/i18n/ru.ts`, при необходимости `web/src/api/client.ts`

**Interfaces:**
- Consumes: `apiFetch`, `ApiError`, `errorText`, `useAuth`, `FormField`, `TextInput`.
- Produces: `ChangePasswordPage()` по маршруту `/password` внутри `AppShell` для любой роли; ссылка «Сменить пароль» в шапке рядом с «Выйти».

- [ ] **Step 1: Тесты:** поля «Текущий пароль», «Новый пароль», «Повтор»; новый короче 12 или длиннее 256 — ошибка у поля, запроса нет; повтор не совпал — ошибка у «Повтор», запроса нет;
  отправка `PUT /auth/password` ровно с `{current_password, new_password}`; успех (204) — «Пароль изменён», поля очищены; `401 invalid_credentials` — ошибка у «Текущий пароль», пользователь остаётся на странице (не выброшен на вход);
  `422 same_password` — у «Новый пароль»; ссылка есть у `staff` и `owner`.
- [ ] **Step 2: Реализация:** страница по образцу `login-page.tsx` и `shop-tab.tsx`. Глобальный обработчик 401 (`setUnauthorizedHandler`) завершает сеанс при любом `401`: ответ `invalid_credentials` на `PUT /auth/password`
  не должен его вызывать — выбрать способ в `client.ts` (например, признак запроса «ожидает 401 как ошибку поля» в `ApiRequestInit`) и покрыть тестом в `client.test.ts`; остальные запросы поведения не меняют.
  Маршрут и ссылка в шапке, тексты в `ru.ts`. Прогон тестов, `npm run typecheck`, `lint-design`. Не коммитить.
