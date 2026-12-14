# План 26. Отчёт готовности цеха к расчёту и выпуску КП

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** один читающий запрос и один MCP-вызов отвечают, чего не хватает цеху, чтобы рассчитать предрасчёт и выпустить
КП: каждая строка отчёта называет, что и где задать. Отчёт ничего не пишет и не считает «процент готовности».

**Architecture:** чистая читающая функция `services/readiness.py::offer_readiness(s)`; маршрут
`GET /api/v1/settings/offer-readiness` в роутере настроек; инструмент MCP `get_offer_readiness`; путь добавляется в
`AGENT_READABLE` реестра.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, PostgreSQL, pytest.

**Spec:** `docs/superpowers/specs/2026-11-28-bulat-quote-design.md` (§5.5, §6 «План 26»).

## Global Constraints

- Отчёт только читает: ни одной записи в БД и в журнал, ни одного `acting(...)`, ни `flush` с изменениями.
- Без оценок: никаких процентов, баллов, «готовность N %»; только список строк и флаг `ready` (= список пуст).
- Данные только вымышленные; ИНН демо — с `00`. Миграций нет. Деньги не участвуют.
- Строки идут в стабильном порядке: сначала настройки цеха (в порядке таблицы ниже), затем юрлица по имени.
- Проверка: Python-тесты на Linux-узле `bash .superpowers/sdd/<план>/remote.sh pytest [аргументы]` (локально Windows ARM64
  не идут). Исполнитель не коммитит; `git add` поимённо.

## Review Focus

1. Совсем пустой цех (только создан): все строки уровня цеха присутствуют, `ready == false`; ни одно исключение не
   вылетает на пустых таблицах.
2. Архивные юрлица не дают строк; юрлицо с полными реквизитами — нет строки; с частично заполненными — строка
   называет именно недостающие поля.
3. Демо-цех после `bulat demo seed` + `bulat demo inquiries` + настроенных реквизитов — пустой отчёт, `ready == true`.
4. Агент читает отчёт с ролью `OFFICE` через токен агента; мастер получает 403.
5. Повторный вызов даёт тот же ответ; таблицы и журнал не меняются (сравнить счётчики до и после).

---

### Task 1: Читающая функция отчёта

**Files:**
- Create: `src/bulat/services/readiness.py`, `tests/test_readiness.py`

**Interfaces:**
- Consumes: `TonnageTariff`, `Operation`, `OperationRate`, `LegalEntity` (`bulat.db.models`);
  `services.materials.material_rules(s)` (правила материалов цеха; пустые — не заданы);
  `bulat.offers.requisites.missing_legal(entity) -> list[str]`.
- Produces: `offer_readiness(s: Session) -> dict` вида
  `{"ready": bool, "items": [{"code": str, "scope": "shop" | "legal_entity", "entity_id": str | None, "entity_name":
  str | None, "missing": list[str], "where": str, "what": str}]}`; `where` — путь API (с подставленным id), `what` —
  короткая фраза по-русски «что задать».
  Строки уровня цеха (в этом порядке), код → условие → `where`:
  1. `tariffs_empty` — нет ни одного `TonnageTariff` → `/settings/tariffs`;
  2. `operations_empty` — нет ни одной `Operation` с хотя бы одной `OperationRate` → `/settings/operations`;
  3. `material_rules_empty` — правила материалов не заданы (пустая структура) → `/settings/material-rules`;
  4. `legal_entity_none` — нет ни одного не архивного юрлица → `/legal-entities`.
  Строка на каждое не архивное юрлицо с недостающими реквизитами: `code="legal_requisites_incomplete"`,
  `scope="legal_entity"`, `entity_id`, `entity_name`, `missing` = результат `missing_legal`, `where` =
  `/legal-entities/{id}/requisites`. У строк цеха `missing` — пустой список, `entity_id` и `entity_name` —
  `None`.

- [ ] **Step 1: Тесты `tests/test_readiness.py`:** пустая база после создания цеха — четыре строки цеха в указанном
  порядке, `ready is False`; добавление тарифа убирает `tariffs_empty` и только её; операция без ставки не снимает
  `operations_empty`, со ставкой — снимает; `set_material_rules` с непустыми правилами убирает
  `material_rules_empty`; юрлицо без реквизитов даёт `legal_requisites_incomplete` с полным списком `missing`,
  частично заполненное — только недостающие поля, полностью заполненное — строки нет; архивное юрлицо строки не даёт;
  `legal_entity_none` пропадает при появлении юрлица; полностью настроенный цех → `{"ready": True, "items": []}`;
  счётчики строк `journal` и ключевых таблиц до и после вызова равны (ничего не пишется); повторный вызов даёт
  равный результат.
- [ ] **Step 2:** реализовать `offer_readiness`; без побочных записей, один проход запросов. Прогнать
  `remote.sh pytest -q tests/test_readiness.py` — зелёный. Не коммитить.

### Task 2: API, MCP, демо-приёмка, README

**Files:**
- Modify: `src/bulat/api/routers/settings.py`, `src/bulat/autonomy/registry.py` (путь в `AGENT_READABLE`),
  `src/bulat/mcp/server.py` (инструмент `get_offer_readiness`), `README.md` (раздел «КП»), `BACKLOG.md` (строка
  плана 26, «Долг плана 26»)
- Create: `docs/superpowers/reviews/plan26/acceptance.md`
- Test: `tests/test_offer_readiness_api.py`, `tests/test_mcp.py`, `tests/test_registry.py`

**Interfaces:**
- Consumes: Task 1.
- Produces: `GET /api/v1/settings/offer-readiness` → результат `offer_readiness`, доступ как у
  `/settings/tariffs` (`OFFICE_AGENT_READ`: офис, технолог — по правилам `reader`, агент читает); `/settings/offer-readiness`
  входит в `AGENT_READABLE`; MCP-инструмент `get_offer_readiness` (`GET`, путь `/settings/offer-readiness`, без
  аргументов, описание «Чего не хватает цеху для расчёта и выпуска КП»).

- [ ] **Step 1: Тесты:** `tests/test_offer_readiness_api.py` — пустой цех: 200, `ready false`, четыре кода по порядку;
  после настройки через API (тариф, операция со ставкой, правила материалов, юрлицо с реквизитами) — `ready true`,
  `items == []`; мастер получает 403; токен агента читает; метод POST/PUT на адрес — 405. `tests/test_mcp.py` —
  инструмент `get_offer_readiness` есть, множество путей READ_TOOLS по-прежнему равно `AGENT_READABLE - MCP_HIDDEN`;
  `tests/test_registry.py` — путь в `AGENT_READABLE`.
- [ ] **Step 2:** реализовать маршрут, запись в реестре и MCP; README — раздел «Отчёт готовности цеха» (адрес, формат
  строки, что отчёт ничего не меняет и не оценивает); BACKLOG — строка плана 26 и «Долг плана 26»: умолчание условий
  оплаты юрлица (§5.3) в отчёт не входит, потому что настройки в коде нет; блок на экране — план 27.
- [ ] **Step 3:** каркас `docs/superpowers/reviews/plan26/acceptance.md` по образцу `plan25/acceptance.md` («Стенд —
  заполнит контроллер»); полный `remote.sh pytest -q`, известные 12 красных (test_backup × 10, test_delivery 1,
  test_every_fixture_has_route) записать с выводом. Не коммитить.
