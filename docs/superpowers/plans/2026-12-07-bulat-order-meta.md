# План 49. Срок готовности, ответственный и тип заказа — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** заказ хранит срок готовности, ответственного (пользователь Булата) и тип заказа (справочник цеха, правится в
настройках); список заказов показывает срок и ответственного и сортируется по сроку.

**Architecture:** три nullable-колонки в `orders` и таблица `order_types`; одна миграция; сервис `set_order_meta` и CRUD
типов с действиями реестра и записью в журнал; маршруты `PATCH /orders/{id}/meta`, `/order-types`, `/users/assignable`;
имена (ответственный, тип) добавляются в чтение заказа и в строки `/reports/orders`; веб — блок на карточке заказа,
вкладка настроек «Типы заказов», столбцы и порядок в списке.

**Tech Stack:** FastAPI/SQLAlchemy/Alembic, React/Vite (vitest).

**Spec:** `docs/superpowers/specs/2026-12-07-bulat-absorb-shop-crm-design.md` (одобрен владельцем 2026-12-07 «да»).

## Global Constraints

- Номера миграций: на ветке плана — `migrations/versions/0021_order_meta.py` (`revision = "0021"`, `down_revision = "0020"`).
  Номера слияния назначает контроллер: план 43 → 0021, план 49 → 0022, план 51 → 0023; он же переименует файл и обе
  ревизии при слиянии. Существующие миграции не менять.
- Контракт имён (на него ссылаются планы 50 и 52, не переименовывать): таблица `order_types(id, name unique not null,
  position int not null, archived bool default false)`; колонки `orders.ready_by` (date), `orders.responsible_user_id`
  (FK `users.id`), `orders.order_type_id` (FK `order_types.id`), все nullable; сервис
  `set_order_meta(s, actor, order_id, *, ready_by, responsible_user_id, order_type_id)` в `bulat.services.orders`
  (ключевые аргументы по умолчанию `UNSET`: не переданный не меняется, `None` очищает; `actor` — как у всех сервисов
  кодовой базы); действия реестра `order.meta`, `order_type.add`, `order_type.rename`, `order_type.archive` (роли `OFFICE`:
  владелец, диспетчер, технолог; не агентские); поля чтения заказа `ready_by`, `responsible_user_id`, `responsible_name`,
  `order_type_id`, `order_type_name`.
- Тип заказа — справочник цеха: названий типов в коде и миграции нет. Исключение — вымышленные типы демо-засева.
- Ответственный — активный пользователь с ролью из `OFFICE`; иначе 422 `invalid_responsible`. Метаданные правятся на
  заказе любого статуса, в том числе закрытом (импорт плана 52 ставит их закрытым заказам).
- Позиция типа — место в списке с 1; `PATCH` с `position` атомарно переставляет и перенумеровывает все типы 1..n
  (значение больше n = последнее, меньше 1 = 422).
- Ошибки: `OrderTypeExists` (409 `order_type_exists`, имя сравнивается без регистра и пробелов по краям), `OrderTypeArchived`
  (409 `order_type_archived`: нельзя назначить архивный тип заказу, у которого он ещё не стоит), `InvalidResponsible`
  (422 `invalid_responsible`); неизвестный заказ или тип — `NotFound`.
- Python-тесты на этой машине не идут. Из корня worktree:
  `bash ".superpowers/sdd/2026-12-07-bulat-order-meta/remote.sh" pytest -q <пути>`, успех — последняя
  строка `REMOTE_RC=0`. Известные падения, не наши: 10 в `tests/test_backup.py`,
  `tests/test_web_fixtures.py::test_every_fixture_has_route`. Веб: `npm --prefix web test`, `npm --prefix web run typecheck`,
  `npm --prefix web run build`. UI — `desops-architect` (семантические токены, `@desops/ui-kit`, тексты в `web/src/i18n/ru.ts`),
  контраст AA, смысл не передаётся одним цветом. Данные тестов и засева вымышленные; имена, суммы и номера реального цеха
  нигде не пишутся.
- README правится в той же задаче, что меняет поведение. Дифф `design/identity.json`, `uv.lock`, `web/package-lock.json`,
  `compose.yaml` не входит.

## Review Focus

1. Архивный тип: у заказов, где он уже стоит, он по-прежнему виден и сохраняется при правке других полей; другому заказу
   архивный тип не назначить (409); в выборе карточки архивные типы не предлагаются.
2. Частичный `PATCH /orders/{id}/meta`: не переданное поле не меняется, `null` очищает; ответственный — неактивный,
   мастер, рабочий или неизвестный → 422; неизвестный тип → 404; закрытый заказ правится.
3. Имя типа `Резка` и ` резка ` — дубль (409); переименование типа в собственное имя — успех; два типа с разным регистром
   не создаются гонкой двух запросов (уникальность держит и база).
4. Список заказов: строки без срока идут в конце при сортировке по сроку, а не в начале; «срок прошёл» только у заказов
   не в статусе `closed` и считается от даты цеха (`useShopDate`), а не от часового пояса браузера.
5. Миграция: `upgrade` на базе с существующими заказами оставляет новые колонки `NULL`, `downgrade` возвращает схему,
   голова одна; демо-засев и повторный `bulat demo reset` дают одинаковые типы и метаданные заказов.

---

### Task 1: Сервер — модель, миграция, сервис, реестр, маршруты, демо-засев

**Files:**
- Create: `migrations/versions/0021_order_meta.py`, `src/bulat/services/order_types.py`, `src/bulat/api/routers/order_types.py`,
  `tests/test_order_meta.py`, `tests/test_order_types.py`, `web/src/test/fixtures/order-types.json`,
  `web/src/test/fixtures/assignable-users.json`
- Modify: `src/bulat/db/models.py` (класс `OrderType`, три колонки `Order`, `__all__`), `src/bulat/errors.py`,
  `src/bulat/services/orders.py` (`UNSET`, `set_order_meta`), `src/bulat/autonomy/registry.py`,
  `src/bulat/api/schemas.py`, `src/bulat/api/serialize.py`, `src/bulat/api/routers/orders.py`,
  `src/bulat/api/routers/users.py`, `src/bulat/api/app.py`, `src/bulat/services/reports.py` (`orders_report`),
  `src/bulat/demo/seed.py`, `README.md`, `web/src/test/fixtures/order.json`, `web/src/test/fixtures/reports-orders.json`
- Test: `tests/test_registry.py`, `tests/test_journal_completeness.py`, `tests/test_web_fixtures.py`,
  `tests/test_migrations.py`, `tests/test_demo_seed.py`, `tests/test_demo_reset.py`, `tests/test_orders_report.py`,
  `tests/test_users_api.py`

**Interfaces — Produces:**
- `bulat.db.models.OrderType` (`id`, `name`, `position`, `archived`); `Order.ready_by: date | None`,
  `Order.responsible_user_id: UUID | None`, `Order.order_type_id: UUID | None`.
- `bulat.services.orders.UNSET` и `set_order_meta(s, actor, order_id, *, ready_by=UNSET, responsible_user_id=UNSET,
  order_type_id=UNSET) -> Order`; одно `acting(s, actor, action="order.meta")`.
- `bulat.services.order_types`: `list_order_types(s, *, include_archived=False) -> list[OrderType]` (порядок `position`,
  `name`), `add_order_type(s, actor, *, name) -> OrderType` (в конец списка, действие `order_type.add`),
  `update_order_type(s, actor, type_id, *, name=UNSET, position=UNSET) -> OrderType` (действие `order_type.rename`),
  `set_order_type_archived(s, actor, type_id, *, archived: bool) -> OrderType` (действие `order_type.archive`).
- `GET /api/v1/order-types?include_archived=false` (читают роли `OFFICE`, в том числе по агентскому токену) → `[{"id",
  "name", "position", "archived"}]`; `POST /api/v1/order-types` `{"name"}` → 201 строка; `PATCH /api/v1/order-types/{id}`
  `{"name"?, "position"?, "archived"?}` (хотя бы одно поле, иначе 422; поля `name`/`position` — действие
  `order_type.rename`, `archived` — `order_type.archive`; оба сразу — оба действия в одной транзакции) → 200 строка.
- `PATCH /api/v1/orders/{id}/meta` `{"ready_by"?, "responsible_user_id"?, "order_type_id"?}` → 200, тело — деталь заказа.
- `GET /api/v1/users/assignable` (роли `OFFICE`) → `[{"id", "display_name"}]`: активные пользователи с ролью из `OFFICE`,
  порядок `display_name`, `id`. Маршрут стоит выше любых `/users/{…}` по пути.
- Чтение заказа (`GET /orders`, `GET /orders/{id}`, ответ `PATCH meta`) дополнено полями `ready_by`, `responsible_user_id`,
  `responsible_name`, `order_type_id`, `order_type_name` (`null`, если не заданы); имена берутся одним запросом на список,
  не по запросу на строку. Строки `GET /reports/orders` получают `ready_by`, `responsible_name`, `order_type_name`.
- Реестр: `order.meta` («Срок, ответственный и тип заказа»), `order_type.add` («Тип заказа»), `order_type.rename`
  («Правка типа заказа»), `order_type.archive` («Архивация типа заказа»), все `OFFICE`, `risk="low"`.

- [ ] **Step 1: Тесты.** `tests/test_order_meta.py`: `test_meta_set_and_read`, `test_meta_partial_patch_keeps_omitted`,
  `test_meta_null_clears`, `test_meta_closed_order_editable`, `test_meta_invalid_responsible` (неактивный, мастер,
  неизвестный id → 422 `invalid_responsible`), `test_meta_unknown_type_404`, `test_meta_archived_type_rules`,
  `test_meta_roles` (владелец, диспетчер, технолог — 200; мастер, рабочий, планшет, агент — 403),
  `test_reports_orders_rows_carry_meta` (в `tests/test_orders_report.py`), `test_assignable_users` (в `tests/test_users_api.py`). `tests/test_order_types.py`: `test_add_appends`,
  `test_duplicate_name_casefold_and_trim_409`, `test_rename_to_own_name_ok`, `test_reorder_renumbers_atomically`
  (перенос на 1, на больше n, 0 → 422), `test_archive_and_restore`, `test_list_hides_archived_by_default`, `test_roles`,
  `test_patch_requires_a_field`. `tests/test_migrations.py` — голова `0021`, upgrade/downgrade на базе с заказом.
  Демо: `tests/test_demo_seed.py` (типы и метаданные заказов есть), `tests/test_demo_reset.py` (повторный сброс — те же числа
  типов и заказов с типом). Счётчики `tests/test_registry.py` — живая цифра `ACTIONS` из кода + 4 (не по памяти);
  `tests/test_journal_completeness.py` — по сценарию на каждое из четырёх действий. `tests/test_web_fixtures.py` —
  построители `order-types.json`, `assignable-users.json` и обновление `order.json`, `reports-orders.json`.
- [ ] **Step 2:** новые тесты через `remote.sh` — FAIL.
- [ ] **Step 3:** реализация по Interfaces (модель + миграция; ошибки; сервисы; реестр; схемы; маршруты; сериализация;
  отчёт заказов; фикстуры веба из ответов сервера; засев: 4 вымышленных типа цеха, заказам засева — срок от даты засева,
  ответственный из пользователей засева с ролью `OFFICE`, тип по кругу; все значения вычисляются из `today` и номера, без
  случайности).
- [ ] **Step 4:** новые и затронутые тесты — PASS; полный прогон тремя кусками; README — раздел «Срок, ответственный и тип
  заказа» (поля, правило ответственного, типы, архив, маршруты).
- [ ] **Step 5:** сообщение коммита пишет драйвер.

### Task 2: Веб — блок на карточке, вкладка «Типы заказов», столбцы и порядок в списке

**Files:**
- Create: `web/src/orders/order-meta-block.tsx`, `web/src/orders/order-meta-block.test.tsx`,
  `web/src/settings/order-types-tab.tsx`, `web/src/settings/order-types-tab.test.tsx`
- Modify: `web/src/orders/order-card.tsx` (поля в типе `Order`, блок под шапкой), `web/src/orders/orders-page.tsx` (`OrderRow`,
  столбцы «Срок» и «Ответственный», тип вторым текстом под названием, порядок), `web/src/orders/orders.test.tsx`,
  `web/src/settings/settings-page.tsx` (вкладка `order-types`), `web/src/settings/settings.test.tsx`, `web/src/i18n/ru.ts`,
  `README.md`

**Interfaces — Consumes:** маршруты и фикстуры задачи 1 (`order.json`, `reports-orders.json`, `order-types.json`,
`assignable-users.json`); `isOffice` (`web/src/auth/roles`), `useShopDate`, `formatDate`.

- [ ] **Step 1: Тесты.** `order-meta-block.test.tsx`: поля показывают текущие значения; «Сохранить» недоступна, пока нет
  правки, и шлёт `PATCH /orders/{id}/meta` только с изменёнными полями (очищенное — `null`); текущий архивный тип остаётся в
  выборе с пометкой «(архив)», чужих архивных нет; роль не из `OFFICE` видит значения текстом без полей; «срок прошёл» —
  текстом с иконкой у незакрытого заказа и не у закрытого; ошибка сохранения — одна строка с повтором, без второго
  `role="alert"`. `orders.test.tsx`: столбцы срока и ответственного; порядок «по сроку» — строки без срока в конце, при равных
  сроках по номеру; порядок «по номеру» — как отдал сервер. `order-types-tab.test.tsx`: список; добавить; переименовать;
  дубль — сообщение `order_type_exists`; «выше/ниже» шлёт `PATCH` с `position`; архив и возврат; «Показать архив»;
  пустой список — текст. `settings.test.tsx` — вкладка есть.
- [ ] **Step 2:** новые тесты — FAIL.
- [ ] **Step 3:** реализация по правилам `desops-architect`; тексты — в `ru.ts`; даты — `formatDate`, «сегодня» — дата цеха.
- [ ] **Step 4:** `npm --prefix web test`, `typecheck`, `build` — PASS; тесты других экранов, читающих `order.json` и
  `reports-orders.json` (утро, деньги, материалы, диалог заказа), зелёные без правки их ожиданий; README — абзац про
  веб-экраны в разделе задачи 1.
- [ ] **Step 5:** сообщение коммита пишет драйвер.
