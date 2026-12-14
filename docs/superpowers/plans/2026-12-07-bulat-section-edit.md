# План 45. Редактирование участков цеха — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** владелец меняет существующий участок цеха на вкладке «Настройки → Участки».

**Architecture:** новый маршрут `PUT /sections/{id}` поверх `create_section`-семейства в `services/settings.py`, новое
действие реестра `section.update`; в вебе — та же форма `SectionForm` в режиме правки по кнопке «Изменить» в строке.

**Tech Stack:** FastAPI + SQLAlchemy, React/Vite (vitest).

**Spec (короткий дизайн, одобрен владельцем 2026-12-07 «да»):** пилот — владелец завёл 5 участков и не может их
поправить. Поля правки — все поля создания (`name`, `position`, `people`, `shift_hours`, `workdays`, `auto_approve`,
`planned_rate`). Ставка: `order_sections` хранит свою копию (`services/orders.py:143`), поэтому новая ставка действует
только на участки, поставленные в заказ после правки — подсказка под полем. Люди, часы, рабочие дни сразу меняют прогноз
загрузки. Удаление участка — не цель (на участок ссылаются заказы, работники, отметки времени, пользователи-мастера).
Подходы: отдельная форма правки или правка в строке таблицы — отвергнуты, повтор логики и проверок формы создания.

## Global Constraints

- Запись только через `with acting(s, actor, action="section.update")`; действие в `src/bulat/autonomy/registry.py`
  с ролями `OWNER`, как `section.create` (`registry.py:55`); счётчики действий в тестах реестра поправить.
- Тело `PUT` — та же `SectionInput` (`api/schemas.py:376`), полная замена полей. Неизвестный участок — 404 `not_found`.
  Занятое имя — тот же ответ, что у создания при дубле имени (найти текущий код и поле в `tests/`), у поля `name`.
- Python-тесты не идут на этом ноутбуке: `bash ".superpowers/sdd/2026-11-27-bulat-project-intake-model/remote.sh" pytest -q <пути>`
  из корня worktree (известные падения полного прогона: 10 в `tests/test_backup.py`,
  `tests/test_web_fixtures.py::test_every_fixture_has_route`). Веб: `npm --prefix web test`, `typecheck`, `build`.
- Тестовые данные — вымышленные. UI — по скиллу `desops-architect` (семантические токены). README — раздел участков
  в той же задаче, где меняется поведение.
- Коммиты делает контроллер: последний шаг задачи — сообщение во временном каталоге `commit-msg-45-taskN.txt`.

## Review Focus

1. Не владелец (staff, master, агент, устройство) получает 403 на `PUT /sections/{id}` — тест на каждую роль/вид.
2. Правка имени на имя другого участка — ошибка у поля, участок не меняется; правка на своё же имя — успех.
3. После правки ставки уже существующий `order_sections.planned_rate` не меняется — тест.
4. Форма в режиме правки: «Отмена» не шлёт запрос и возвращает таблицу; ошибка 422 остаётся в форме с введёнными
   значениями.
5. Таблица и загрузка участков показывают новые значения сразу после сохранения (перечитывание `/sections`).

---

### Task 1: Сервер — `PUT /sections/{id}`

**Files:**
- Modify: `src/bulat/services/settings.py` (рядом с `create_section`), `src/bulat/api/routers/settings.py:154-161`,
  `src/bulat/autonomy/registry.py`, `README.md`
- Test: `tests/test_section_edit.py` (новый), счётчики в `tests/test_registry.py` / `tests/test_journal_completeness.py`

**Interfaces:**
- Produces: `update_section(s, actor, section_id: UUID, *, name, position, people, shift_hours, workdays: set[int], auto_approve, planned_rate) -> Section`;
  `PUT /api/v1/sections/{section_id}` → 200 `section_payload(section)`.

- [ ] Step 1: тесты `tests/test_section_edit.py`: `test_owner_updates_all_fields` (все поля меняются, журнал
  `section.update` с актором владельца); `test_non_owner_forbidden` (staff, master, агент, рабочий/планшет — 403);
  `test_unknown_section_404`; `test_duplicate_name_is_field_error` и `test_same_name_ok`;
  `test_existing_order_section_rate_unchanged` (заказ с участком по ставке 4000, правка ставки на 4500 → у заказа 4000).
- [ ] Step 2: прогон через remote.sh — FAIL.
- [ ] Step 3: `update_section` + маршрут + действие реестра + README.
- [ ] Step 4: remote.sh: новый файл, `tests/test_registry.py`, `tests/test_journal_completeness.py`, затем полный — PASS
  (кроме известных).
- [ ] Step 5: сообщение коммита `commit-msg-45-task1.txt`.

### Task 2: Веб — «Изменить» в таблице участков

**Files:**
- Modify: `web/src/settings/sections-tab.tsx` (`SectionForm` получает режим правки: `section?: Section`, `onDone`,
  `onCancel`), `web/src/i18n/ru.ts`
- Test: `web/src/settings/sections-tab.test.tsx` (существующий или новый рядом)

**Interfaces:**
- Consumes: `PUT /sections/{id}` из задачи 1 (тело как у `POST /sections`, `sectionBody`).

- [ ] Step 1: тесты: кнопка «Изменить» в строке открывает форму с заполненными полями; «Сохранить» шлёт
  `PUT /sections/<id>` с изменённым полем и после ответа таблица показывает новое значение; «Отмена» — без запроса;
  422 у поля `name` — ошибка у поля, введённое сохранено; подсказка про ставку видна в режиме правки.
- [ ] Step 2: FAIL. Step 3: реализация (форма создания остаётся как есть; в режиме правки заголовок «Участок: <имя>»,
  кнопки «Сохранить»/«Отмена»). Step 4: `npm --prefix web test`, `typecheck`, `build` — PASS.
- [ ] Step 5: сообщение коммита `commit-msg-45-task2.txt`.
