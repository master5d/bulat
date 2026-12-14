# План 51. Учёт материала по заказу: журнал движений — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** у заказа есть строки материала (что нужно, в кг или м, давальческий или со склада) и неизменяемый журнал движений
по каждой строке (передано, расход, возврат); итоги «передано / расход / возвращено / на руках / не хватает» считаются из
движений и видны на вкладке карточки заказа.

**Architecture:** две новые таблицы `order_material_lines` и `order_material_movements`; сервис `bulat/services/material_ledger.py`
(итоги не хранятся, считаются запросом с группировкой); шесть действий реестра, три маршрута движений (по одному на действие),
маршруты строк и чтения; веб-вкладка «Учёт материала» в `web/src/ledger/`; демо-засев пары заказов. Существующие «Материалы»
(ведомость деталей и раскрой: `services/materials.py`, `routers/materials.py`, `web/src/materials/`, `demo/materials.py`) не
меняются — новые имена нигде с ними не совпадают.

**Tech Stack:** FastAPI/SQLAlchemy/Alembic/Postgres, React/Vite (vitest), `@desops/ui-kit`.

**Spec:** `docs/superpowers/specs/2026-12-07-bulat-absorb-shop-crm-design.md` (одобрен владельцем 2026-12-07 «да»; решение 2
дизайна: материал — журнал движений, а не правка итогов; единицы разных материалов не суммируются).

## Global Constraints

- Имена контракта (на них ссылается план 52, не переименовывать): таблицы `order_material_lines`, `order_material_movements`;
  перечисления `MaterialUnit` (`kg`, `m`), `MaterialSource` (`client` — «давальческий», `stock` — «со склада»), `MovementKind`
  (`issue`, `use`, `return`) в `bulat/domain.py`; модели `OrderMaterialLine`, `OrderMaterialMovement`; сервис
  `bulat/services/material_ledger.py`: `add_line`, `update_line`, `remove_line`, `record_movement`, `line_totals`,
  `order_material`, `default_source`; действия `material_line.add`, `material_line.update`, `material_line.remove`,
  `material.issue`, `material.use`, `material.return`; веб-каталог `web/src/ledger/`.
- Итоги — только вычисляются: `issued` = сумма `issue`, `used` = сумма `use`, `returned` = сумма `return`,
  `on_hand = issued - used - returned`, `missing = max(0, need - issued + returned)`. Числа — `numeric(14,3)`, в JSON строкой
  с тремя знаками (`entity()`/`fixed()` из `bulat/api/serialize.py`). Общего итога по строкам с разными единицами нет ни в
  сервисе, ни в ответе, ни на экране.
- Движение не правится и не удаляется (ни сервисом, ни маршрутом, ни PATCH/DELETE); исправление — встречным движением.
  Удалить строку можно, только пока у неё нет движений.
- `use` и `return` не больше `on_hand` (ошибки `MaterialUseExceedsOnHand`, `MaterialReturnExceedsOnHand`, HTTP 409,
  код и `detail` по образцу соседей в `bulat/errors.py`). Проверка и вставка — под `SELECT … FOR UPDATE` строки, чтобы два
  одновременных расхода не увели остаток ниже нуля. `qty > 0`, не больше трёх знаков после запятой (лишние знаки — отказ 422,
  не тихое округление).
- Закрытый заказ (`OrderStatus.CLOSED`): `add_line`, `update_line`, `remove_line`, `issue`, `use` отказывают `OrderClosed`;
  `return` проходит. Параметр `allow_closed=True` у сервисных функций нужен только импорту плана 52; из API он недоступен.
- Источник строки по умолчанию: заказ создан из заявки (`Inquiry.order_id == order.id`, `bulat.services.orders.order_inquiry`)
  с `Inquiry.metal_mode == MetalMode.CUSTOMER` → `client`, иначе `stock`; правится при создании и в PATCH.
- Единица `unit` меняется, только пока у строки нет движений (иначе `MaterialUnitLocked`, 409).
- Миграция одна: на ветке `migrations/versions/0021_material_ledger.py` (`revision = "0021"`, `down_revision = "0020"`).
  Номера слияния назначает контроллер (план 43 → 0021, план 49 → 0022, план 51 → 0023): при слиянии файл и `revision`
  переименовываются. Существующие миграции не менять.
- Реестр: все шесть действий — `OFFICE` (`REVIEWERS` входит в `OFFICE`), `risk="low"`, `agent=False`, без `never`. Счётчик
  `len(ACTIONS)` в `tests/test_registry.py` (две проверки) — 92 → 98 на ветке от `main`; при слиянии с другими планами
  контроллер пересчитывает. Каждому действию — сценарий в `SCENARIOS` файла `tests/test_journal_completeness.py` (тест
  требует `set(SCENARIOS) | AGENT_ONLY | DEVICE_ONLY == set(ACTIONS)`).
- Маршруты: `test_route_completeness` требует ровно одно действие на изменяющий маршрут и маршрут на каждое действие, поэтому
  движения — три маршрута `POST /api/v1/material-lines/{id}/issue`, `/use`, `/return` (вместо одного `/movements` из первой
  редакции контракта; план 52 ходит в сервис, не в HTTP). Чтение — `HUMAN_READ` (`reader(False, roles=OFFICE)`).
- Python-тесты на этой машине не идут (Windows ARM64, `pgserver`). Из корня worktree:
  `bash ".superpowers/sdd/2026-12-07-bulat-material-ledger/remote.sh" pytest -q <пути>`, успех —
  последняя строка `REMOTE_RC=0`. Известные падения, не наши: 10 в `tests/test_backup.py` и
  `tests/test_web_fixtures.py::test_every_fixture_has_route`. Веб: `npm --prefix web test`, `npm --prefix web run typecheck`,
  `npm --prefix web run build`. UI — `desops-architect` (семантические токены, `@desops/ui-kit`, тексты в `web/src/i18n/ru.ts`).
- Данные тестов и демо вымышленные; имён, сумм и номеров реального цеха нигде в репозитории нет.
- README правится в той же задаче, что меняет поведение (раздел «Учёт материала по заказу» в задаче 1, абзац про вкладку — в задаче 2).
- Не цели: складской остаток по цеху, ввод движений рабочим с планшета, правка движений, перенос данных из CRM (план 52).

## Review Focus

1. Два одновременных `use` по одной строке не уводят `on_hand` ниже нуля (блокировка строки); `use` ровно на `on_hand`
   проходит, на 0,001 больше — отказ.
2. Строки в кг и в м в одном заказе: итоги раздельные, суммарного поля нет в ответе и на экране.
3. Закрытый заказ: `issue`, `use`, правка и удаление строк отказывают `OrderClosed`; `return` проходит; `allow_closed` из
   API недостижим.
4. Движение не правится и не удаляется: нет PATCH/DELETE на движения; удаление строки с движениями — 409
   `material_line_has_movements`; встречное движение видно в журнале действий отдельной записью.
5. Дробные количества: 0,001 и 99999999999,999 принимаются; 0, отрицательное и четыре знака после запятой — 422; JSON отдаёт
   строки с тремя знаками; веб не теряет точность при показе и вводе (запятая и точка).

---

### Task 1: Сервер — модель, миграция, сервис, действия, маршруты

**Files:**
- Create: `migrations/versions/0021_material_ledger.py`, `src/bulat/services/material_ledger.py`,
  `src/bulat/api/routers/material_ledger.py`, `tests/test_material_ledger.py`
- Modify: `src/bulat/domain.py` (перечисления), `src/bulat/db/models.py` (две модели, `__all__`), `src/bulat/errors.py`,
  `src/bulat/api/schemas.py` (`MaterialLineInput`, `MaterialLinePatch`, `MaterialMovementInput`), `src/bulat/api/app.py`
  (подключить роутер, как `materials.router`), `src/bulat/autonomy/registry.py` (шесть действий), `README.md`,
  `tests/test_registry.py` (счётчик 98), `tests/test_journal_completeness.py` (шесть сценариев)

**Interfaces — Produces:**
- `MaterialUnit`, `MaterialSource`, `MovementKind` (`StrEnum`, значения выше) в `bulat/domain.py`.
- `OrderMaterialLine(id, order_id FK orders, position int, material_name str(255), unit enum, source enum, need numeric(14,3),
  note text null)`: `UNIQUE (order_id, position)`, `CHECK need >= 0`, `CHECK unit IN ('kg','m')`,
  `CHECK source IN ('client','stock')`; `OrderMaterialMovement(id, line_id FK order_material_lines, kind enum, qty numeric(14,3),
  moved_on date, note text null, created_at timestamptz default now)`: `CHECK qty > 0`, `CHECK kind IN ('issue','use','return')`,
  индекс `(line_id, moved_on, created_at)`. Модели в стиле `OrderPart` (`uuid_col`, `active_history=True`, `enum_type`).
- `LineTotals` (`@dataclass(frozen=True)`: `issued`, `used`, `returned`, `on_hand`, `missing` — все `Decimal` на трёх знаках).
- `add_line(s, actor, order_id, *, material_name: str, unit: MaterialUnit, need: Decimal, source: MaterialSource | None = None,
  note: str | None = None, allow_closed: bool = False) -> OrderMaterialLine` — `position` следующий свободный; действие
  `material_line.add`.
- `update_line(s, actor, line_id, changes: dict[str, Any], *, allow_closed: bool = False) -> OrderMaterialLine` — допустимые
  ключи `material_name`, `need`, `source`, `note`, `unit`; действие `material_line.update`.
- `remove_line(s, actor, line_id, *, allow_closed: bool = False) -> None` — `MaterialLineHasMovements`, если есть движения;
  действие `material_line.remove`.
- `record_movement(s, actor, line_id, *, kind: MovementKind, qty: Decimal, moved_on: date, note: str | None = None,
  allow_closed: bool = False) -> OrderMaterialMovement` — действие по `kind`: `material.issue` / `material.use` /
  `material.return`; блокировка строки `FOR UPDATE`.
- `line_totals(s, line_id) -> LineTotals`; `order_material(s, order_id) -> list[tuple[OrderMaterialLine, LineTotals,
  list[OrderMaterialMovement]]]` — одним запросом с группировкой, порядок строк по `position`, движений по
  `(moved_on, created_at)`; `default_source(s, order_id) -> MaterialSource`.
- Ошибки в `bulat/errors.py`: `MaterialUseExceedsOnHand` (`material_use_exceeds_on_hand`), `MaterialReturnExceedsOnHand`
  (`material_return_exceeds_on_hand`) — оба 409, `detail = {"on_hand": "<строка>", "requested": "<строка>"}`;
  `MaterialLineHasMovements` (`material_line_has_movements`, 409); `MaterialUnitLocked` (`material_unit_locked`, 409);
  `MaterialQtyInvalid` (`material_qty_invalid`, 422, больше трёх знаков или не положительное).
- Маршруты (`/api/v1`): `GET /orders/{order_id}/material-lines` (строки без итогов), `POST /orders/{order_id}/material-lines`
  (201, действие `material_line.add`), `PATCH /material-lines/{line_id}` (`material_line.update`),
  `DELETE /material-lines/{line_id}` (`material_line.remove`, 204), `POST /material-lines/{line_id}/issue|use|return`
  (201, тело `{qty, moved_on, note?}`, действия `material.issue|use|return`), `GET /orders/{order_id}/material` →
  `{"order_id", "lines": [{id, order_id, position, material_name, unit, source, need, note, issued, used, returned, on_hand,
  missing, movements: [{id, line_id, kind, qty, moved_on, note, created_at}]}]}`.

- [ ] **Step 1: Тесты** `tests/test_material_ledger.py` (вымышленные заказы через `factories`): итоги считаются из
  движений (issue 100, use 40, return 10 → `on_hand 50`, `missing = max(0, need - 100 + 10)`); `use` ровно на `on_hand`
  проходит, на 0,001 больше — `material_use_exceeds_on_hand`; `return` больше `on_hand` — `material_return_exceeds_on_hand`;
  `qty` 0, отрицательное, четыре знака — 422 `material_qty_invalid`; строки в кг и в м в одном заказе — итоги раздельно,
  в ответе нет суммарного поля; удаление строки с движением — 409 `material_line_has_movements`, без движений — 204; смена
  `unit` при движениях — `material_unit_locked`; закрытый заказ: `add_line`, `issue`, `use`, правка, удаление —
  `order_closed`, `return` проходит, `allow_closed=True` в сервисе проходит; источник по умолчанию: заказ из заявки с
  `metal_mode = customer` → `client`, иначе `stock`, явный `source` перекрывает; поток по HTTP тремя маршрутами движений и
  `GET /orders/{id}/material`; PATCH/DELETE на движение — 404/405; параллельные `use` (два потока, две сессии на одной
  строке) — не более одного проходит сверх `on_hand`; роли: `staff`/`technologist` — 201, `master` — 403; каждое движение
  — своя запись журнала с действием по виду. В `tests/test_registry.py` счётчик 98; в `tests/test_journal_completeness.py`
  шесть сценариев в `SCENARIOS`.
- [ ] **Step 2:** `bash ".superpowers/sdd/2026-12-07-bulat-material-ledger/remote.sh" pytest -q tests/test_material_ledger.py` — FAIL.
- [ ] **Step 3:** реализация: домен, модели, миграция, ошибки, сервис, схемы, маршруты, реестр, подключение в `app.py`.
- [ ] **Step 4:** `tests/test_material_ledger.py`, `tests/test_registry.py`, `tests/test_journal_completeness.py` — PASS; README —
  раздел «Учёт материала по заказу» (таблицы, формулы итогов, правила, маршруты, источник по умолчанию).
- [ ] **Step 5:** сообщение коммита пишет драйвер.

### Task 2: Веб — вкладка «Учёт материала»

**Files:**
- Create: `web/src/ledger/types.ts`, `web/src/ledger/ledger-tab.tsx`, `web/src/ledger/line-form.tsx`,
  `web/src/ledger/movement-form.tsx`, `web/src/ledger/ledger-tab.test.tsx`, `web/src/ledger/line-form.test.tsx`,
  `web/src/ledger/movement-form.test.tsx`, `web/src/test/ledger-reply.ts`, `web/src/test/fixtures/order-material.json`
- Modify: `web/src/orders/order-card.tsx` (вкладка `ledger`), `web/src/orders/orders.test.tsx` (список вкладок),
  `web/src/i18n/ru.ts`, `tests/test_web_fixtures.py` (построитель и запись `order-material.json` в таблицу фикстур),
  `README.md` (абзац про вкладку)

**Interfaces — Consumes** (задача 1): маршруты и форма ответа `GET /orders/{id}/material` из Interfaces задачи 1; запись —
`POST /orders/{id}/material-lines`, `PATCH`/`DELETE /material-lines/{id}`, `POST /material-lines/{id}/issue|use|return`.
**Produces:** `LedgerTab({orderId})`; идентификатор вкладки `ledger` (`order.tab.ledger` = «Учёт материала»: существующая
вкладка «Материалы» — ведомость деталей и раскрой, поэтому подпись другая); `?tab=ledger` открывает её; типы
`LedgerLine`, `LedgerMovement`, `LedgerReply` в `types.ts`.

- [ ] **Step 1: Тесты** `ledger-tab.test.tsx`: загрузка и ошибка блока с повтором; строки с итогами «передано / расход / возвращено /
  на руках / не хватает», значок источника («давальческий» / «со склада»), единицы кг и м раздельно, суммарной строки нет;
  подсказка «не хватает» при `missing > 0` и её отсутствие при 0; список движений строки по датам; кнопки «Добавить
  строку» и три движения видны только офису (`isOffice`), остальным — только чтение; закрытый заказ: кнопки записи
  скрыты, «Вернуть» остаётся; `line-form.test.tsx`: создание и правка, источник по умолчанию из ответа заказа, `unit`
  заблокирован при движениях, запятая и точка в количестве; `movement-form.test.tsx`: количество и дата (по умолчанию
  сегодня по часовому поясу цеха, `useShopDate`), «Отмена» не шлёт запрос, ошибки `material_use_exceeds_on_hand` и
  `material_return_exceeds_on_hand` показываются строкой под полем (не `role="alert"`, если на экране уже есть другой
  alert); `orders.test.tsx` — вкладка в списке. Фикстура `order-material.json` и построитель в `tests/test_web_fixtures.py`
  (первая строка с движением каждого вида).
- [ ] **Step 2:** `npm --prefix web test -- src/ledger src/orders` — FAIL.
- [ ] **Step 3:** реализация: примитивы `@desops/ui-kit`, тексты `ledger.*` и `order.tab.ledger` в `ru.ts`, семантические
  токены, на узком экране ≥ 360 px таблица не уходит за край (строки карточками).
- [ ] **Step 4:** `npm --prefix web test`, `typecheck`, `build` — PASS; `remote.sh pytest -q tests/test_web_fixtures.py` —
  новая фикстура сходится (`test_every_fixture_has_route` в известных падениях, остальное зелёное); README — абзац.
- [ ] **Step 5:** сообщение коммита пишет драйвер.

### Task 3: Демо-засев и сквозной тест

**Files:**
- Create: `src/bulat/demo/ledger.py`, `tests/test_demo_ledger.py`, `tests/test_material_ledger_flow.py`
- Modify: `src/bulat/demo/reset.py` (вызов `seed_ledger` после `seed_materials`), `src/bulat/cli.py` (`bulat demo ledger`,
  как `materials`), `tests/test_demo_reset.py` (счётчики строк и движений в проверке «два сброса дают одно и то же»),
  `README.md` (строка в разделе про демо)

**Interfaces — Consumes:** `add_line`, `record_movement`, `default_source` (задача 1); заказы демо из
`seed_materials` (заказ КМД) и `seed_offers`. **Produces:** `seed_ledger(s) -> dict[str, int]` (`lines`, `movements`),
идемпотентно: повторный вызов ничего не добавляет; отказ `DemoRefused` на чужом цехе, как у соседей в `demo/`.

- [ ] **Step 1: Тесты** `tests/test_demo_ledger.py`: `seed_ledger` создаёт строки у двух демо-заказов (давальческий лист
  в кг с выдачей, расходом и возвратом; профильная труба в м со склада с выдачей и расходом, у части `missing > 0`),
  повторный вызов — те же числа, `DemoRefused` на цехе не «Демо-цех»; `tests/test_demo_reset.py` — после двух сбросов
  подряд счётчики строк и движений равны; `tests/test_material_ledger_flow.py` — сквозной поток по HTTP владельцем:
  заказ → две строки (кг, м) → issue → use → return → `GET /orders/{id}/material` совпадает с ручным расчётом →
  попытка перерасхода 409 → встречное движение → закрытие заказа → `use` отказывает, `return` проходит.
- [ ] **Step 2:** `remote.sh pytest -q tests/test_demo_ledger.py tests/test_material_ledger_flow.py` — FAIL.
- [ ] **Step 3:** реализация; данные вымышленные (названия профилей и количества придуманы, без реальных цифр цеха).
- [ ] **Step 4:** новые тесты и `tests/test_demo_reset.py`, `tests/test_demo_bootstrap.py`, `tests/test_demo_seed.py` — PASS;
  README.
- [ ] **Step 5:** сообщение коммита пишет драйвер.
