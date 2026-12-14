# План 52. Импорт JSON-копии самописной CRM цеха в Булат — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** команда `bulat crm import <файл.json>` переносит копию CRM (схема 2) в Булат: заказчики, сделки (заявка или заказ
по стадии), этапы оплат, поступления, материал; по умолчанию — сухой прогон с отчётом, ничего не пишущий; повторный запуск
ничего не дублирует и не перезаписывает, а называет расхождения.

**Architecture:** пакет `src/bulat/crm_import/`: `schema.py` (разбор и проверка файла, чистые функции), `mapping.py`
(файл соответствий: ответственные, типы заказа), `importer.py` (перенос через сервисы с `acting`/`frame`, привязка через
`ExternalLink`), `materials.py` (материал через сервисы плана 51), `report.py` (отчёт). Одна миграция снимает ограничения
`external_links` под `system = "shop-crm"`. Сухой прогон — тот же код в транзакции, которая откатывается: числа отчёта
совпадают с боевыми по построению.

**Tech Stack:** Python, SQLAlchemy, Alembic, argparse-CLI (`src/bulat/cli.py`).

**Spec:** `docs/superpowers/specs/2026-12-07-bulat-absorb-shop-crm-design.md` (одобрен владельцем 2026-12-07 «да»).
План 52 строится ПОВЕРХ планов 49 (срок, ответственный, тип заказа) и 51 (учёт материала); поле `ready` в `sdd.json`
описывает main после их слияния.

## Что план меняет в дизайне (решения строителя планов, видны владельцу)

Дизайн (разделы «Решения» и «Формат JSON-копии») сверен с кодом; расхождения решены так:

1. **Миграция нужна.** `ExternalLink` ограничен `CHECK system IN ('elba')` и списком `kind` Эльбы. Миграция разрешает
   `system = 'shop-crm'` и виды `customer`, `deal`, `material_line` и добавляет частичный уникальный индекс по внешней
   стороне (`system, kind, external_id, organization_id` где `system = 'shop-crm'`). Для Эльбы поведение не меняется.
2. **Номер CRM — во внешней ссылке и в номере сущности.** `ExternalLink.local_id` — идентификатор записи Булата, номер CRM
   там держать нельзя. Идентификатор CRM — `external_id`, номер CRM — `ExternalLink.number`. Булат не генерирует номера
   заказов и заявок (их задаёт вызывающий), поэтому номер сущности = `<префикс><номер CRM>`, префикс по умолчанию `CRM-`
   (`--number-prefix`): коллизий с номерами цеха нет, происхождение видно в списке.
3. **Стадия «Согласование» не даёт выданного КП.** КП требует расчёта и слепка; у заявки из CRM их нет. Сделки на стадиях
   «Расчёт» и «Согласование» становятся заявкой в статусе `review`; исходная стадия CRM сохраняется в `ExternalLink.data`
   и в примечании заявки. Доска плана 50 покажет их как «Расчёт».
4. **«Подготовка», «В работе», «Готово» → заказ `active`.** Отметок рабочих и завершённых участков в CRM нет; доска плана 50
   покажет такие заказы как «Подготовка». Исходная стадия — в `ExternalLink.data` и в отчёте (счёт по стадиям CRM).
5. **«Закрыта» → заказ `closed`; «Отказ» → заявка с исходом `client_declined`** (кто отказал, CRM не знает; причина
   «Перенесено из CRM, стадия «Отказ»»; вопрос владельцу ниже). Время исхода — момент переноса.
6. **Пометки «архивный» у заказчика в Булате нет.** Переносятся заказчики, на которых ссылается хоть одна сделка (в том
   числе архивные), и неархивные; архивные без сделок не переносятся, число — в отчёте.
7. **План оплат CRM неполный.** Этапы Булата хранят доли, сумма долей обязана быть ровно 1 (`SharesMustSumToOne`), поэтому
   «ничего не придумывать» буквально невозможно. Правило: сумма этапов CRM = сумма сделки → доли из сумм, последний этап
   добирает округление; сумма этапов < суммы сделки → к этапам CRM добавляется явный последний этап «Остаток (в CRM не
   задан)» без срока, сделка попадает в отчёт кодом `payment_plan_incomplete` с недостающей суммой; сумма этапов > суммы
   сделки или этапов нет → этапы не создаются, код `payment_plan_exceeds` / `payment_plan_missing`. Этапы CRM хранятся
   в `ExternalLink.data` в любом случае.
8. **Поступления CRM — операции счёта «Перенесено из CRM».** Счёт `MoneyAccount(kind=CASH)` создаётся при первом боевом
   запуске; поступление — `MoneyOperation` прихода с `external_id = "crm:<id поступления>"` (повтор отсекается дедупликацией
   выписки), разнесённое на заказ категорией `client_receipt`. Поступления у сделок-заявок (заказа нет) операциями не
   становятся: код `receipt_without_order` в отчёте, данные в `ExternalLink.data`.
9. **В заказе нет текстового поля.** Примечание и история CRM лежат в `ExternalLink.data` заказа и (для заявок) в примечании
   заявки; в интерфейсе заказа их не видно — вопрос владельцу ниже.
10. **Действие `crm.import` — запись журнала команды CLI, не действие реестра:** идёт в `JOURNAL_ONLY` (как `elba.sync`),
    потому что у действия реестра обязан быть маршрут.

## Global Constraints

- Номер миграции: на ветке плана — `migrations/versions/0021_crm_import_links.py` (`revision = "0021"`,
  `down_revision = "0020"`, как у планов 49 и 51 на их ветках). Номера слияния назначает контроллер: план 43 → 0021,
  49 → 0022, 51 → 0023, 52 → 0024; он же переименует файл и обе ревизии. Существующие миграции не менять.
- Данные цеха в репозиторий не попадают: ни имён заказчиков, телефонов, сумм, номеров сделок, ни написаний ответственных.
  Синтетический файл `tests/data/crm_backup_sample.json` создаёт задача 1 (схема 2, вымышленные значения); тесты строят
  варианты из него. Настоящий файл лежит вне репозиториев; в тестах, сообщениях и коммитах его путь не упоминается.
- Отчёт в stdout — только числа и коды (номера сделок CRM, названия полей и кодов); имена заказчиков, телефоны и суммы
  построчно в stdout не печатаются. Отчёт `--report <файл.json>` — локальный файл владельца, в нём построчно коды, номера
  сделок и суммы расхождений.
- Соответствия — файл JSON, передаваемый `--map`: `{"owners": {"<написание в CRM>": "<login пользователя Булата>" | null},
  "extra_order_types": ["…"]}`. Файл — вне репозитория. Ответственный без соответствия не теряется: сделка переносится
  без ответственного, значение остаётся в `ExternalLink.data["owner"]`, код `owner_unmapped` в отчёте. Написание
  сравнивается без регистра и пробелов по краям. Типы заказа создаются для каждого значения `orderType`, встреченного в
  данных, плюс `extra_order_types` (через `bulat.services.order_types.add_order_type`; существующий тип — не дубль).
- Режимы: без `--apply` — сухой прогон (транзакция откатывается, журнал не пишется); `--apply` — боевой запуск. Запуск
  (сухой и боевой) отказывает (rc 2, код `vat_choice_required`), если не задан ровно один из `--vat-included` / `--vat-excluded`;
  боевой отказывает (rc 2, `problems_present`), если в отчёте есть строки-проблемы, кроме явного `--skip-problem-rows`.
  `--legal-entity <id|имя>` (если юрлицо в базе одно — по умолчанию оно), `--vat-rate` (по умолчанию из юрлица/страны,
  как у `create_order`), `--number-prefix` (по умолчанию `CRM-`), `--report <файл>`, `--map <файл>`.
- Идемпотентность: сущность с `ExternalLink` (`system="shop-crm"`, `kind`, `external_id`) повторно не создаётся и не
  перезаписывается; изменившиеся в CRM поля (название, сумма, стадия, срок, итоги материала) попадают в отчёт кодом
  `changed_in_crm` (число, без правки Булата). Тип сущности по ссылке не меняется (заявка не превращается в заказ): код
  `stage_moved_after_import`. Поступления отсекаются по `external_id` операции. `organization_id` ссылки — константа
  `"shop-crm"`.
- Запись — только через сервисы (`create_order`, `set_order_status`, `replace_payment_stages`, `set_order_meta`,
  `create_inquiry`, `close_inquiry`, `create_account`, `import_statement`, `allocate_operation`, `add_order_type`,
  `add_line`, `record_movement`) и `acting`; сырых вставок в таблицы сущностей нет, кроме `ExternalLink` и `Counterparty`
  (как делают маршруты — по образцу действия `counterparty.create`). Весь перенос — под одним `frame(s, reason=
  "Перенос из CRM", source_doc=<имя файла и первые 12 знаков sha256>)`; внешняя запись журнала — `acting(…,
  action="crm.import")`.
- Материал: через сервис плана 51 с `allow_closed=True` (закрытый заказ). Каждая ненулевая сумма строки CRM
  (`issued`, `used`, `returned`) → одно стартовое движение `issue` / `use` / `return` с `moved_on` = день переноса и
  заметкой «Перенесено из CRM (итоги)»; порядок — `issue`, затем `use`, затем `return`. Единицы `кг` → `kg`, `м` → `m`,
  иное — строка-проблема `unit_unknown`. Движение, отказанное сервисом (`use` или `return` больше остатка), пропускается и
  попадает в отчёт `material_inconsistent`, строка при этом создаётся. `materialCatalog` — только подсказка названия, если
  у строки пустое имя; справочника материалов Булат не получает.
- Стадии → состояние (см. выше п. 3–5): `new` → заявка `draft`; `calc`, `approval` → заявка `review`; `prep`, `work`, `done`
  → заказ `active`; `closed` → заказ `closed`; `declined` → заявка с исходом `client_declined`; иное значение —
  строка-проблема `stage_unknown`. Для заявок срок/ответственный/тип поля заказа не заполняются (их нет у заявки): `due`,
  ответственный и тип остаются в `ExternalLink.data`. Для заказов `due` → `ready_by`, ответственный и тип — через
  `set_order_meta` (план 49).
- Сумма сделки трактуется по `--vat-included` (цена без НДС = сумма / (1 + ставка), округление до копейки) или
  `--vat-excluded` (цена без НДС = сумма); проверка суммы поступлений и этапов — по сумме с НДС.
- Python-тесты на этой машине не идут (Windows ARM64, `pgserver`). Из корня worktree:
  `bash ".superpowers/sdd/2026-12-07-bulat-crm-import/remote.sh" pytest -q <пути>`, успех — последняя
  строка `REMOTE_RC=0`. Известные падения, не наши: 10 в `tests/test_backup.py`,
  `tests/test_web_fixtures.py::test_every_fixture_has_route`. Веба в плане нет.
- README правится в той же задаче, что меняет поведение. Дифф `design/identity.json`, `uv.lock`, `web/package-lock.json`,
  `compose.yaml` не входит. Новых зависимостей нет.

## Review Focus

1. Повторный запуск на той же копии: ни одной новой строки в `counterparties`, `inquiries`, `orders`, `payment_stages`,
   `money_operations`, `money_allocations`, `order_material_lines`, `order_material_movements`; расхождение с CRM — только
   в отчёте, данные Булата не перезаписаны.
2. Сухой прогон не оставляет ни строки (в том числе в журнале) и называет те же числа, что боевой запуск; боевой запуск
   без `--apply` невозможен; без явной ставки НДС (`--vat-included` или `--vat-excluded`) боевой запуск отказывает.
3. Суммы: сумма поступлений по сделке в Булате равна CRM до копейки; сумма этапов оплат (с доборным этапом) равна сумме
   сделки; сделка с неполным планом оплат названа в отчёте, добор назван явно и не выдан за данные CRM.
4. Стадии: «Закрыта» — заказ `closed`, «Отказ» — заявка с исходом; ни одна закрытая или отказная сделка не осталась
   активной; ответственный без соответствия не потерян и назван в отчёте; поступление у сделки-заявки не создаёт
   операцию.
5. Репозиторий и stdout чисты: нет настоящих имён, телефонов, сумм и номеров; отчёт в stdout — числа и коды.

---

### Task 1: Миграция, модель связи, разбор и проверка файла, соответствия, синтетическая копия

**Files:**
- Create: `migrations/versions/0021_crm_import_links.py`, `src/bulat/crm_import/__init__.py`,
  `src/bulat/crm_import/schema.py`, `src/bulat/crm_import/mapping.py`, `tests/data/crm_backup_sample.json`,
  `tests/test_crm_import_schema.py`
- Modify: `src/bulat/db/models.py` (CheckConstraint-ы `ExternalLink`: `system_known`, `kind_known`; индекс по внешней
  стороне), `tests/test_migrations.py`

**Interfaces — Produces:**
- Миграция `0021`: `DROP`/`CREATE` ограничений `ck_external_links_system_known` (`system IN ('elba', 'shop-crm')`) и
  `ck_external_links_kind_known` (виды Эльбы + `customer`, `deal`, `material_line`); частичный уникальный индекс
  `uq_external_links_shop_crm_external` по `(kind, external_id, organization_id) WHERE system = 'shop-crm'`;
  `downgrade` возвращает старые ограничения и удаляет индекс (при наличии строк `shop-crm` downgrade их удаляет явным
  `DELETE`, а не падает на проверке). Модель `ExternalLink` приведена к тому же (имена ограничений не меняются).
- `bulat.crm_import.schema`: `@dataclass(frozen=True)`: `CrmReceipt(id, amount: Decimal, date: date | None, note)`,
  `CrmPayment(id, name, amount: Decimal, due: date | None, receipts: tuple[CrmReceipt, ...])`,
  `CrmMaterial(id, material_id, name, source: str, unit: str, need: Decimal, issued: Decimal, used: Decimal,
  returned: Decimal)`, `CrmDeal(id, number: int, title, client, customer_id, order_type, stage, owner, note, amount: Decimal,
  due: date | None, payments, materials, history: tuple[tuple[date | None, str], ...])`,
  `CrmCustomer(id, name, contact, phone, inn, note, archived: bool)`, `CrmCatalogItem(id, name, unit, note, archived)`,
  `CrmBackup(schema: int, next_number: int, deals, customers, material_catalog, problems: tuple[Problem, ...])`;
  `Problem(code: str, deal_number: int | None, field: str | None, detail: str)` (в `detail` — только названия полей и
  коды, значений данных нет).
- `parse_backup(raw: bytes | str) -> CrmBackup` — структурные ошибки (не JSON, корень не объект, `schema != 2`, нет
  списков `deals`/`customers`) → `CrmFileError(code)` с кодами `not_json`, `bad_root`, `schema_unsupported`,
  `lists_missing`; построчные проблемы не бросают, а копятся в `problems` и строка пропускается: `duplicate_id`,
  `stage_unknown` (восемь ключей: `new`, `calc`, `approval`, `prep`, `work`, `done`, `closed`, `declined`),
  `amount_invalid` (не число, отрицательное, больше двух знаков после запятой), `date_invalid`, `source_unknown`
  (не `client`/`stock`), `unit_unknown` (не `кг`/`м`), `quantity_invalid` (не число, отрицательное, больше трёх знаков),
  `customer_missing` (`customerId` не найден — сделка остаётся, заказчик ищется по `client`; нет и его — проблема).
  Числа приходят JSON-числами или строками; `Decimal` строится из текста, не из `float`.
- `bulat.crm_import.mapping`: `OwnerMap`, `load_map(path) -> OwnerMap`, `OwnerMap.resolve(spelling) -> str | None` (без
  регистра и краёв), `OwnerMap.extra_order_types`; неверный файл → `MapFileError`.
- `tests/data/crm_backup_sample.json` — синтетическая копия схемы 2: 9 сделок, по одной на каждую из восьми стадий и
  девятая «закрытая с материалом в обеих единицах»; 4 заказчика (один архивный без сделок, один архивный со сделкой, один
  без телефона, у одной сделки `customerId` указывает на несуществующего — только `client`); ответственные — три написания,
  среди них два написания одного вымышленного человека; тип заказа — четыре вымышленных значения; материал `client` и `stock`
  в `кг` и `м`, строки с нулями; планы оплат: полный, неполный (сумма этапов меньше), отсутствующий; поступления частичные и
  полные, одно — у сделки-заявки. Все имена, суммы и номера выдуманы (вид «Заказчик-1», «Тест-Цех»), номера сделок — малые
  целые, не похожие на цеховые.

- [ ] **Step 1: Тесты** `tests/test_crm_import_schema.py` (парсер без базы): образец разбирается без `problems`;
  восемь стадий присутствуют; `Decimal` точно (`"1234.50"`, число и строка дают одно значение); каждая проблема из списка —
  вариант образца с одной порчей даёт ровно один `Problem` с нужным кодом и пропуск строки, остальное цело; `schema: 3`,
  не JSON, корень-список, нет `deals` → `CrmFileError` с кодом; `detail` проблем не содержит ни одного значения данных образца
  (проверка: ни одна строка-значение образца не входит в `detail` и `str(problem)`); `load_map`: регистр и пробелы,
  `null` значение, неверный тип, лишние ключи → `MapFileError`. `tests/test_migrations.py`: голова одна, `upgrade` на базе
  со строкой Эльбы оставляет её, `ExternalLink(system="shop-crm", kind="deal")` вставляется, `system="other"` — нет, второй
  `shop-crm`/`deal`/тот же `external_id` — отказ индекса, одинаковый `external_id` у `system="elba"` — допустим;
  `downgrade` убирает строки `shop-crm`, возвращает ограничения.
- [ ] **Step 2:** новые тесты через `remote.sh` — FAIL.
- [ ] **Step 3:** реализация по Interfaces (миграция по образцу `0008`/`0009` и `0017_tax_id_optional.py`; имена
  ограничений через `op.f(...)` как там; модель приведена к миграции).
- [ ] **Step 4:** `tests/test_crm_import_schema.py`, `tests/test_migrations.py`, `tests/test_registry.py`,
  `tests/test_journal_completeness.py` — PASS; полный прогон тремя кусками (`always`).
- [ ] **Step 5:** сообщение коммита пишет драйвер.

### Task 2: Перенос — заказчики, сделки, этапы оплат, поступления, отчёт, идемпотентность

**Files:**
- Create: `src/bulat/crm_import/importer.py`, `src/bulat/crm_import/report.py`, `tests/crm_fixture.py`,
  `tests/test_crm_import.py`
- Modify: `src/bulat/autonomy/registry.py` (`JOURNAL_ONLY` += `"crm.import"`)

**Interfaces — Consumes:** задача 1 (`parse_backup`, `CrmBackup`, `OwnerMap`, ограничения `external_links`), сервисы плана 49
(`set_order_meta`, `UNSET`, `add_order_type`, `list_order_types`) и существующие (`create_order`, `set_order_status`,
`replace_payment_stages`, `PaymentStageInput`, `create_inquiry`, `close_inquiry`, `create_account`, `import_statement`,
`OperationInput`, `allocate_operation`, `AllocationInput`), `acting`, `frame`.

**Interfaces — Produces:**
- `ImportOptions(legal_entity_id, vat_rate, vat_included: bool, number_prefix: str = "CRM-", skip_problem_rows: bool = False,
  import_day: date)` и `import_backup(s, actor, backup, owner_map, options) -> ImportReport` — один вызов, ничего не
  коммитит; вызывающий откатывает (сухой прогон) или коммитит.
- `ImportReport`: `counts` (создано/связано/пропущено/расхождений по видам: customers, inquiries, orders, stages,
  receipts, accounts, order_types), `by_crm_stage` (сделок на каждой стадии CRM), `items: list[ReportItem]`, где
  `ReportItem(code, deal_number | None, field | None, amount_gap: Decimal | None)`; коды: `owner_unmapped`,
  `payment_plan_incomplete`, `payment_plan_exceeds`, `payment_plan_missing`, `receipt_without_order`,
  `changed_in_crm`, `stage_moved_after_import`, `customer_linked_existing`, `customer_archived_skipped`,
  `receipt_amount_mismatch` (плюс проблемы разбора из задачи 1). `render_text(report) -> str` — только числа и коды,
  без значений данных; `render_json(report) -> dict` — для `--report`.
- Поведение: (1) заказчик: по ссылке `shop-crm/customer`; иначе существующий `Counterparty` с тем же именем
  (без регистра и краёв) — привязать, код `customer_linked_existing`; иначе создать (`acting(…, action="counterparty.create")`,
  ИНН пуст — допустимо по плану 40; контакт и телефон — в `requisites`, если схема реквизитов их допускает, иначе только в
  `ExternalLink.data`); (2) сделка по стадии — заявка (`create_inquiry` с номером `<префикс><номер>`, датой первой записи
  `history` или днём переноса, примечанием: стадия CRM, ответственный, срок, тип, примечание CRM, сумма) либо заказ
  (`create_order` с `price_net` по правилу НДС, `estimate_date` = `due` или первая дата истории или день переноса, затем
  `set_order_status`, `set_order_meta`); (3) этапы оплат по правилу п. 7 выше через `replace_payment_stages`;
  (4) счёт «Перенесено из CRM» (`AccountKind.CASH`, без юрлица и реквизитов; создаётся один раз) и поступления одной
  выпиской за запуск (`import_statement` с `OperationInput(day, IN, amount, external_id="crm:<id>")`), затем
  `allocate_operation` на заказ, `client_receipt`; повторный запуск — дубли отсекает `external_id`; (5) `ExternalLink`
  заказчика и сделки с `data` = полная запись CRM (без потерь), `number` = номер CRM строкой.
- Заказ создаётся с `legal_entity_id` и ставкой из `ImportOptions`; ошибка сервиса по одной сделке (например
  `InvalidVatRate`) не рвёт перенос остальных: сделка — строка-проблема `deal_failed` с кодом ошибки, откат только её
  (`begin_nested`).

- [ ] **Step 1: Тесты** `tests/test_crm_import.py` (построители вариантов — в `tests/crm_fixture.py`, из образца задачи 1;
  вымышленные пользователи через `factories`): на образце — сделки по стадиям дают заявки `draft`/`review`, заказы
  `active`/`closed`, заявку с исходом `client_declined`; заказ получает `ready_by`, ответственного (по `--map`), тип;
  три написания → два пользователя, неизвестное → `owner_unmapped`; типы: четыре из данных + `extra_order_types`, повтор
  имени — не дубль; заказчики: архивный без сделок пропущен (`customer_archived_skipped`), архивный со сделкой перенесён,
  заказчик с таким же именем в базе — привязан, не продублирован; номера `CRM-<n>`; сумма: `vat_included` и `vat_excluded`
  дают разные `price_net` по формуле; этапы: полный план — сумма долей 1, суммы этапов восстанавливаются до копейки;
  неполный — добор «Остаток (в CRM не задан)» и код `payment_plan_incomplete` с недостающей суммой; нет этапов —
  `payment_plan_missing`, этапов у заказа нет; поступления: сумма операций заказа = сумма поступлений CRM,
  `client_receipt`, счёт «Перенесено из CRM» один, у сделки-заявки — операции нет и `receipt_without_order`;
  идемпотентность: второй `import_backup` на той же копии не меняет ни один счётчик строк (`counterparties`, `inquiries`,
  `orders`, `payment_stages`, `money_operations`, `money_allocations`, `external_links`), отчёт содержит `changed_in_crm`
  только для изменённых полей варианта (изменили `title` и `amount` — два кода, Булат не перезаписан), смена стадии
  заявка→«в работе» — `stage_moved_after_import`, заявка остаётся заявкой; сухой прогон: `import_backup` + откат —
  счётчики всех таблиц и числа журнала равны исходным, `counts` совпадают с боевым вариантом; `deal_failed` не рвёт остальные
  (юрлицо без НДС и ставка 0,2 → заказы-проблемы, заявки целы); журнал: каждая запись переноса несёт причину «Перенос из
  CRM» и `source_doc`; `stdout`-отчёт (`render_text`) не содержит ни одного значения-строки образца (имена, телефоны, номера
  сделок построчно допустимы только как числа в кодах). `tests/test_registry.py` — `crm.import` в `JOURNAL_ONLY`,
  `len(ACTIONS)` не изменился.
- [ ] **Step 2:** `tests/test_crm_import.py` через `remote.sh` — FAIL.
- [ ] **Step 3:** реализация по Interfaces; одна операция переноса сделки — одна вложенная транзакция.
- [ ] **Step 4:** `tests/test_crm_import.py`, `tests/test_crm_import_schema.py`, `tests/test_registry.py`,
  `tests/test_journal_completeness.py` — PASS; полный прогон тремя кусками.
- [ ] **Step 5:** сообщение коммита пишет драйвер.

### Task 3: Материал, CLI `bulat crm import`, README, сквозной тест

**Files:**
- Create: `src/bulat/crm_import/materials.py`, `tests/test_crm_import_materials.py`, `tests/test_crm_import_cli.py`
- Modify: `src/bulat/crm_import/importer.py` (вызов шага материала после сделки), `src/bulat/crm_import/report.py`
  (коды материала), `src/bulat/cli.py` (подкоманда `crm import`), `README.md`

**Interfaces — Consumes:** задача 2 (`import_backup`, `ImportReport`, `ReportItem`), план 51 (`add_line`, `record_movement`,
`MaterialUnit`, `MaterialSource`, `MovementKind`, `MaterialUseExceedsOnHand`, `MaterialReturnExceedsOnHand`,
`allow_closed=True`), CLI-образец `_statement_import` в `src/bulat/cli.py` (разбор аргументов, актор, коммит).

**Interfaces — Produces:**
- `materials.import_deal_materials(s, actor, order, deal, import_day) -> list[ReportItem]`: по строке — `ExternalLink`
  `shop-crm/material_line` (повтор не создаёт строку; изменение итогов CRM — `changed_in_crm`); `add_line(material_name=
  name or имя из materialCatalog, unit, need, source, allow_closed=True)`; стартовые движения по правилу Global Constraints;
  отказ сервиса — `material_inconsistent` (строка и прошедшие движения остаются); у сделки-заявки (заказа нет) материал не
  переносится, код `material_without_order`, данные — в `ExternalLink.data` сделки.
- CLI: `bulat crm import <файл> [--apply] [--map файл] [--legal-entity X] [--vat-rate R] (--vat-included | --vat-excluded)
  [--number-prefix P] [--skip-problem-rows] [--report файл]`. Выходной код: 0 — успех (сухой прогон или боевой), 2 —
  отказ запуска (`file_error`, `map_error`, `vat_choice_required`, `problems_present`, `legal_entity_required`), 1 —
  непредвиденная ошибка; в stdout — `render_text`, строка режима «СУХОЙ ПРОГОН — ничего не записано» или «ПЕРЕНЕСЕНО».
  Выбор НДС обязателен в обоих режимах (без него суммы не посчитать): иначе rc 2, `vat_choice_required`.
  Боевой запуск коммитит один раз в конце, при исключении откатывает всё.

- [ ] **Step 1: Тесты.** `tests/test_crm_import_materials.py`: строка `client`/`stock`, `кг`/`м` раздельно; ненулевые
  итоги → движения `issue`/`use`/`return` в этом порядке, нулевые не создаются, остаток строки = `issued − used − returned`;
  закрытый заказ принимает строку и движения (`allow_closed`); `used` больше `issued` → `material_inconsistent`, строка и
  `issue` на месте, `use` нет; неизвестная единица — проблема разбора (строка не переносится, остальные целы); повтор —
  ничего нового, изменение `need` в CRM — `changed_in_crm`; сделка-заявка — `material_without_order`. `tests/test_crm_import_cli.py`
  (`bulat.cli.main`, временный файл копии из образца и файл соответствий): сухой прогон — rc 0, строка режима, базa не
  изменилась; без `--vat-*` — rc 2 `vat_choice_required`; оба `--vat-*` — ошибка разбора аргументов; `--apply` на образце —
  rc 0, заказы и заявки на месте; повторный `--apply` — rc 0, ничего нового, в отчёте `changed_in_crm` нет;
  образец с порчей → без `--skip-problem-rows` rc 2 `problems_present`, с ключом rc 0 и порченая строка пропущена;
  `--report` пишет JSON с кодами и номерами, stdout его значений не содержит; `file_error` для несуществующего пути и для
  `schema: 3`. Сквозной: образец → `--apply` → `GET`-уровень сервисов: у каждого заказа сумма этапов 1, у заказов-«в
  работе» тип и ответственный, журнал содержит «Перенос из CRM».
- [ ] **Step 2:** новые тесты через `remote.sh` — FAIL.
- [ ] **Step 3:** реализация; README — раздел «Перенос из CRM цеха» (команда, режимы, соответствия, правила стадий и этапов
  оплат, идемпотентность, что и где хранится, чего нет: примечание заказа, архив заказчика).
- [ ] **Step 4:** `tests/test_crm_import*.py`, `tests/test_registry.py`, `tests/test_journal_completeness.py` — PASS;
  полный прогон тремя кусками.
- [ ] **Step 5:** сообщение коммита пишет драйвер.

## Перенос данных цеха (шаги контроллера, не задачи исполнителя)

Выполняет контроллер после слияния планов 43, 49–52 в `main`; данные цеха в репозиторий и в сообщения не идут.

1. Файл копии CRM — вне репозиториев (у владельца он лежит в `bulat-crm-export`). Копия актуальна на момент окна:
   перед боевым запуском владелец скачивает свежую.
2. Заранее у цеха выяснить и записать в файл соответствий (вне репозитория): написания ответственных → логины Булата
   (одному человеку — одно значение), список типов заказа из выпадающего списка CRM (четыре, «гибка» нет в данных), а также
   включает ли «сумма сделки» CRM НДС → `--vat-included` или `--vat-excluded`; ставка и юрлицо.
3. Бэкап базы Булата: `bulat backup run`, проверить контрольную сумму.
4. Сухой прогон: `bulat crm import <копия> --map <соответствия> --legal-entity <…> --vat-<…> --report <отчёт.json>`;
   разобрать отчёт с цехом: `owner_unmapped`, `payment_plan_incomplete` (решение по остатку), `stage_unknown`, расхождения
   сумм.
5. Боевой запуск тем же набором аргументов с `--apply` в окне, когда в CRM никто не работает; затем повтор без правок — ожидаем
   «ничего нового».
6. Сверка по доске «Сделки»: число сделок по стадиям против `by_crm_stage`, сумма поступлений по заказам против CRM.
7. Одна-две недели CRM в режиме «только чтение», затем выключение (решение владельца).

## Вопросы владельцу (до боевого запуска; на сухой прогон не влияют)

1. Включает ли «сумма сделки» НДС? Ответ выбирает `--vat-included` или `--vat-excluded`.
2. «Отказ» в CRM — это отказ клиента или цеха? План ставит «отказ клиента» всем.
3. Добор неполного плана оплат этапом «Остаток (в CRM не задан)» — принять или оставить такие сделки без этапов?
4. Примечание и история CRM сохраняются в записи переноса, в интерфейсе заказа их не видно: достаточно ли, или нужно поле
   «Примечание» у заказа (отдельный план)?
5. Стадии «Согласование», «В работе», «Готово» в Булате станут «Расчёт» и «Подготовка» (нет выданного КП и отметок
   рабочих): принять или завести вручную КП/отметки для нескольких живых сделок?
