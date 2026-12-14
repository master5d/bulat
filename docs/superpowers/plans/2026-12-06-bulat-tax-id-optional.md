# План 40. ИНН — предупреждение, а не блокер

Дата: 2026-12-06. Решение владельца 2026-12-06: «отсутствие ИНН сделай просто предупреждением но не блокером».

**Зачем.** Пилот в цехе: клиенты из прежней CRM цеха заведены без ИНН (поле пустое у всех). Сейчас `counterparties.tax_id`
и `legal_entities.tax_id` — `NOT NULL`, `create_counterparty` / `create_legal_entity` отказывают `invalid_tax_id`, выпуск КП
требует ИНН сторон. Нужно заводить контрагентов и юрлицо без ИНН, а нехватку ИНН показывать предупреждением.

**Global constraints.**
- Пустой ИНН (`None`, `""`, пробелы) хранится как `NULL`. Непустой ИНН проверяется, как раньше (`invalid_tax_id`), то же для КПП.
- Сопоставление платежей (`src/bulat/matching.py`, `services/allocation.py`) не должно сопоставлять по пустому ИНН:
  `NULL` у контрагента никогда не совпадает с операцией. Тест на это обязателен.
- Синхронизация с Эльбой (`country/ru/elba/sync.py`) без ИНН не падает (поиск контрагента без ИНН — по имени или пропуск
  с понятным кодом; что делает сейчас — сохранить, если уже безопасно).
- Документы КП печатают «не указан» (`_text_or_missing`), как сейчас для пустых полей.
- Журнал (`acting`) пишется, как раньше. Демо-засев не меняется.
- Данные только вымышленные; данных цеха в репо нет.

## Задача 1. Сервер
Files:
- Create: `migrations/versions/0017_tax_id_optional.py` (`counterparties.tax_id`, `legal_entities.tax_id` → nullable; downgrade
  ставит NOT NULL обратно и падает понятным сообщением, если есть NULL)
- Modify: `src/bulat/db/models.py`, `src/bulat/services/settings.py`, `src/bulat/api/schemas.py`,
  `src/bulat/offers/requisites.py`, `src/bulat/services/offers.py`, `src/bulat/services/readiness.py`, `src/bulat/matching.py`
  (типы), `src/bulat/services/allocation.py` (если нужно), `src/bulat/country/ru/elba/sync.py` (если нужно)
- Test: `tests/test_tax_id_optional.py`

Поведение:
- `create_counterparty(..., tax_id=None)` и `create_legal_entity(..., tax_id=None)` создают запись с `tax_id IS NULL`;
  правка (если есть сервис правки) так же.
- API: `CounterpartyInput.tax_id`, `LegalEntityInput.tax_id` — `str | None = None`; ответы отдают `null`.
- Выпуск КП: отсутствие `tax_id` у юрлица или контрагента не попадает в блокирующий `missing`; ответ готовности КП
  получает отдельный список `warnings` (например `["counterparty.tax_id"]`). Прочие реквизиты блокируют, как раньше.
- Готовность (`services/readiness.py`): нехватка ИНН юрлица — предупреждение, не блокер (тем же способом).
- Тесты: создание без ИНН (сервис и API), пустая строка → NULL, неверный непустой ИНН → `invalid_tax_id`, КП выпускается
  без ИНН контрагента и несёт `warnings`, сопоставление платежа не связывает операцию без ИНН / с ИНН со счётом контрагента
  без ИНН, миграция вверх-вниз на пустой базе.

## Задача 2. Интерфейс
Files:
- Modify: `web/src/settings/requisites-tab.tsx`, `web/src/money/allocate-dialog.tsx`, `web/src/money/rules-tab.tsx`,
  экран готовности/выпуска КП в `web/src/inquiries/` (где показывается `missing`), `web/src/i18n/ru.ts`, типы `tax_id: string | null`
- Test: тесты рядом с изменёнными экранами

Поведение:
- Форма контрагента и юрлица сохраняет без ИНН; под полем — предупреждение «ИНН не указан: документы выйдут без ИНН».
- В списках контрагентов/юрлиц у записи без ИНН — значок-предупреждение со словами (цвет не говорит один).
- На выпуске КП `warnings` показываются предупреждением, выпуск не блокируют.

**Проверка.** Из корня: `uv run pytest -q` (на Linux-узле через `remote.sh`), `npm --prefix web test`,
`npm --prefix web run typecheck`, `npm --prefix web run build`.

**Review Focus.**
1. Нигде `NULL`-ИНН не совпадает с другим `NULL` (платежи, правила, дубли, Эльба).
2. Непустой неверный ИНН по-прежнему отказывает.
3. Выпуск КП без ИНН не блокируется, но предупреждение доходит до экрана.

## Задача 3. Контакты контрагента
Расширение плана словом владельца 2026-12-06: «Контакты и телефоны клиентов некуда положить — нужно починить».

Files:
- Modify: `src/bulat/offers/requisites.py` (`COUNTERPARTY_CONTACT_FIELDS`, лимиты длины по полю), `src/bulat/services/settings.py`
  (`create_counterparty(..., contact_name=None, phone=None, note=None)`, правка реквизитов контрагента — слиянием),
  `src/bulat/api/schemas.py` (`CounterpartyInput`, `CounterpartyRequisitesInput`)
- Modify: `web/src/settings/requisites-tab.tsx` (блок «Контрагенты»: список и форма), `web/src/i18n/ru.ts`
- Test: `tests/test_counterparty_contacts.py`, `web/src/settings/requisites-tab.test.tsx`

Поведение:
- Необязательные поля контрагента `contact_name` («Контактное лицо»), `phone` («Телефон»), `note` («Примечание») хранятся
  в `counterparties.requisites` (JSONB), новой колонки нет. В `COUNTERPARTY_FIELDS` (обязательные для КП) не входят, выпуск
  КП не блокируют, документы КП их не печатают.
- Обрезка пробелов; пустое значение не хранится. Длина `contact_name`, `phone` ≤ 255, `note` ≤ 2000, иначе
  `requisites_invalid` / `too_long`. Телефон — свободный текст, формат не проверяется.
- `PUT /counterparties/{id}/requisites` сливает: поле, не названное в запросе, остаётся; пустая строка стирает. Так форма
  адреса в КП (шлёт только адрес) не стирает контакты.
- `POST /counterparties` и `create_counterparty` принимают контакты сразу; журнал `counterparty.create` несёт их в `requisites`.
- Интерфейс: «Настройки → Реквизиты» — блок «Контрагенты»: у каждого имя, ИНН (или предупреждение «ИНН не указан»),
  контактное лицо, телефон ссылкой `tel:`; форма правки адреса, контактного лица, телефона и примечания.

## Задача 4. Правки по ревью
Files:
- Modify: `src/bulat/country/ru/elba/sync.py`, `src/bulat/country/ru/elba/client.py` (`search_contractors(..., name=)`),
  `src/bulat/services/settings.py`, `src/bulat/autonomy/registry.py`, `src/bulat/api/schemas.py`, `src/bulat/api/routers/settings.py`,
  `src/bulat/services/offers.py`, `src/bulat/services/readiness.py`
- Create: `web/src/settings/tax-id-form.tsx`; Modify: `web/src/settings/counterparties-block.tsx`, `web/src/settings/requisites-tab.tsx`,
  `web/src/i18n/ru.ts`
- Test: `tests/test_plan40_review.py`, правки `tests/test_tax_id_optional.py`, `tests/test_registry.py`,
  `tests/test_journal_completeness.py`, web-тесты блока контрагентов и вкладки реквизитов

Поведение:
1. Эльба, контрагент без ИНН: связь контрагента пишется в базу вместе с документом, а при сбое шага (запрос API откатывает
   сессию целиком) теряется, хотя контрагент в Эльбе уже заведён. Поэтому до создания ищем по имени
   (`filter.name`) и берём только точное совпадение имени без ИНН; тёзка с ИНН — другое лицо. Повтор после сбоя
   `create_bill` переиспользует контрагента, дубля нет.
2. Правка ИНН: `set_counterparty_tax_id(s, actor, counterparty_id, *, tax_id, tax_branch_code=None)` и
   `set_legal_entity_tax_id(s, actor, entity_id, *, tax_id, tax_branch_code=None)` — проверки как при создании
   (пустое → NULL, неверный → `invalid_tax_id`, КПП по правилам контрагента / юрлица); журнал `counterparty.tax_id` /
   `legal_entity.tax_id`; действия в реестре, роль OFFICE, только человек. API `PUT /counterparties/{id}/tax-id`,
   `PUT /legal-entities/{id}/tax-id`. Связь с Эльбой хранится по id записи, не по ИНН: после правки ИНН следующий синк
   идёт по сохранённой связи, нового контрагента не заводит (в Эльбе у него остаётся прежний ИНН — правится там руками).
   Веб: форма «ИНН и КПП» в карточке контрагента и юрлица, ошибки формата и отказы сервера — у поля.
3. Снимок сторон КП копирует из реквизитов контрагента только `COUNTERPARTY_FIELDS` (без контактов).
4. Форма контрагента шлёт только изменённые поля; без изменений запрос не уходит («Изменений нет.»).
5. `offer_readiness` зовёт `warnings_legal` один раз на юрлицо.
