### Spec Compliance
- ❌ Issues found: набор файлов брифа реализован, но коммит оставляет красными два существующих теста (см. Important 1 и 2).
- ✅ По существу брифа: колонки `requisites` у обеих таблиц (JSONB, `default=dict`, `server_default '{}'::jsonb`, NOT NULL); `clean_requisites` отвергает неизвестные ключи (`unknown_field`), не-строки, длину > 255, `bik` не из 9 и `bank_account` не из 20 ASCII-цифр (`[0-9]` через `fullmatch` после `strip()`, не `\d`); пустая строка и `None` стирают ключ; `missing_legal` у пустого юрлица даёт ровно шесть ключей; действия реестра `OFFICE`, `risk="low"`, `agent=False`, `never=None`; запись идёт через `acting(...)` с действием реестра (`src/bulat/services/settings.py` `_set_requisites`), журнал проверен по `JournalEntry.after`; «мастер» и токен агента получают 403; `RequisitesInvalid` наследует 422 от `BulatError`.
- ✅ Миграция 0015: имён CHECK/ограничений нет, значит соглашение об именах не затронуто. Откат `downgrade()` сбрасывает колонки в обратном порядке. `server_default` в миграции и в модели совпадают, поэтому `test_models_match_migrations` зелёный.
- ✅ `entity()` без правок оправдан: сериализует колонки модели, `requisites` уходит в списки (тест это проверяет).
- ✅ Правки `tests/test_registry.py` (70→72 и новый `test_requisites_actions`) и `tests/test_api_lists.py` (добавлен ключ, проверок не убрано, добавлены `== {}`) проверки не ослабляют, а усиливают.
- ⚠️ Cannot verify from diff: поведение `_RequisitesInput` при не-объектном теле (список/строка) и при ошибке в нескольких полях — берётся только первая ошибка; тестом не покрыто.

### Strengths
- Валидация в одном месте (`clean_requisites`), схема дублирует её только по составу ключей; ошибки единого кода с `detail.field/reason`.
- Тесты проверяют поведение: границы 255/256, 8/10/нецифровой `bik`, 19/21 цифра счёта, журнал с `after`, 404 и в роуте, и в сервисе, три роли.
- Отчёт исполнителя честно назвал оставленные красные тесты.

### Issues

#### Critical (Must Fix)
Нет.

#### Important (Should Fix)
1. `tests/test_journal_completeness.py:645-649` (`test_scenarios_cover_registry`) и параметризованный `test_every_action_journaled_by_human` (:652): в `SCENARIOS` (пример — `"legal_entity.create": _legal_entity_create`, :591) нет сценариев для `legal_entity.requisites` и `counterparty.requisites`. Утверждение `set(SCENARIOS) | AGENT_ONLY == set(ACTIONS)` падает после добавления двух действий в реестр. Тест связан с кодом так же жёстко, как `test_registry.py` (который исполнитель правил), и именно он проверяет пункт «журнал пишется для каждого действия реестра». Бриф файл не назвал, но задача ломает общий контракт — файл надо править в этой же задаче: добавить два сценария (PUT от роли офиса, затем запись журнала). Исполнитель это сам увидел и оставил.
2. `tests/test_migrations.py:41-44` (`include_0012_object`) и `:101` (`test_inquiry_review_downgrade_roundtrip`): сравнение исторической ревизии с `Base.metadata` теперь видит колонки `requisites` у `legal_entities`/`counterparties` и падает (отчёт: `1 failed`). Тест `test_inquiries_downgrade_roundtrip` исполнитель вообще исключил из прогона (`-k "not ..."`) без объяснения причины — вероятно, та же поломка (`include_0011_object` строится поверх `include_0012_object`), не проверено. Нужно добавить `requisites` в исключения колонок (по образцу `REVISION_INQUIRY_COLUMNS`), и желателен тест на `upgrade`/`downgrade` самой 0015. Прогон, на котором исполнитель основывает «зелёное», обходит оба красных места, поэтому статус «готово» неверен: ветка не проходит `uv run pytest -q`.

#### Minor (Nice to Have)
1. `src/bulat/offers/requisites.py:407-416` (`_missing`): `missing_counterparty` тоже проверяет `name`/`tax_id`; бриф говорит об этом только для юрлица. Решение разумное (спека, по словам исполнителя; в спеке по grep не подтверждено), но отклонение от брифа стоит оговорить; тест на него есть. Также `requisites.get` упадёт, если в JSONB окажется не объект; на практике недостижимо.
2. `src/bulat/api/routers/settings.py:118,139` и `src/bulat/services/settings.py:488-492`: PUT полностью заменяет словарь, а `exclude_none` отбрасывает незаданные поля — частичное тело (`{"address": "x"}`) молча стирает остальные реквизиты. Допустимая семантика PUT, но тестом не закреплена (тест допуска шлёт `{"bik": ...}` и ничего не проверяет после).
3. `src/bulat/api/schemas.py:326`: в `detail` попадает только первая ошибка валидации; не блокирует.
4. Редактирование реквизитов архивного юрлица (`archived_at`) не отвергается; в брифе этого нет.

### Assessment
**Task quality:** Needs fixes
**Reasoning:** сама реализация реквизитов корректна и хорошо покрыта, но коммит ломает `test_scenarios_cover_registry`/`test_every_action_journaled_by_human` и миграционные roundtrip-тесты, а полный `pytest -q` из корня AGENTS.md не зелёный. Правка этих двух тестовых файлов — часть задачи.

Вердикт: Needs fixes
