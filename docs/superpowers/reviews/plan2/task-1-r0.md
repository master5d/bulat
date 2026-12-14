# Ревью задачи 1 плана 2 Булата — раунд 0

Ревьюер: Claude (делегат контроллера). База `08e5669`, голова — рабочее дерево (не закоммичено по правилу лаборатории, не находка).
Диф прочитан целиком из `review-task-1-r0.diff`; вне дифа сделаны три точечные проверки, каждая названа ниже.

### Spec Compliance

- ✅ По списку Files и Interfaces брифа всё на месте, каждый файл со своим хунком:
  - Protocol: три метода — `src/bulat/country/__init__.py:13-17`; RU: `src/bulat/country/ru.py:42-51` (10 цифр → КПП нужен; `{"vat","usn"}`; `== "vat"`).
  - Три ошибки с кодами брифа — `src/bulat/errors.py:24-33`.
  - `create_legal_entity`: КПП `str | None = None`, обе ветки правила → `InvalidTaxBranchCode`, затем `InvalidVatMode` — `src/bulat/services/settings.py:103-115`.
  - `create_order`: неплательщик и `vat_rate != 0` → `InvalidVatRate` — `src/bulat/services/orders.py:74-78`.
  - `replace_payment_stages`: `InvalidShare` раньше проверки суммы — `src/bulat/services/orders.py:170-172`.
  - Схемы: все восемь полей с `Field(gt=0)` / `Field(ge=0, lt=1)` / `Field(gt=0, le=1)` — диф `schemas.py` (`PayRateInput`, `OrderInput`, `OrderSectionInput`, `PaymentStageInput`, `CostLineInput`, `CostInput`).
  - Демо: ИП через сервис, прямая вставка, `acting` и комментарий убраны — `src/bulat/demo/seed.py:128`.
  - `"standard"` → `"vat"`: `tests/factories.py:58`, `tests/test_services_settings.py:24-27`, `tests/test_api.py:25`.
  - Все шесть требуемых тестов есть, с нужными случаями (`test_api.py` — 9 параметров ровно по списку брифа).
- ⚠️ Cannot verify from diff:
  - Предупреждение в прогоне (`191 passed, 1 warning`): мой прогон ПРОВЕРИТЬ показал источник — `StarletteDeprecationWarning` из `.venv/.../fastapi/testclient.py:1` (httpx в `starlette.testclient`). Оно идёт от зависимости, а не от этой задачи; вывод тестов при этом не чистый — завести в BACKLOG (фильтр в `pyproject.toml` или переход тест-клиента), в эту задачу не чинить.
  - Отчёт исполнителя (`task-1-report.md:36-154`) испорчен: после списка файлов приклеен обрывок диффа и строка `ERROR codex_core::session: failed to record rollout items`. Улик TDD это не отменяет (RED/GREEN описаны в п. 2), но DB-тесты исполнитель сам не прогнал (`23 passed, 35 errors` — PermissionError на каталог PostgreSQL); зелёный полный прогон есть только у обёртки.

### Strengths

- Правило КПП собрано ровно по брифу и не пропускает ни одной комбинации: 10 цифр без КПП, 10 цифр с плохим КПП, 12 цифр с КПП — все в `InvalidTaxBranchCode` (`services/settings.py:109-113`); всё российское осталось в `country/ru.py`, сервисы зовут только Protocol — граница §10 п. 0 соблюдена.
- `create_order` берёт пакет страны цеха (`orders.py:76`), а не зашивает `"usn"` — правило «плательщик/неплательщик» переносимо на другую страну.
- Демо больше не обходит сервис: ИП проходит ту же проверку и тот же журнал (`seed.py:128`); неиспользуемые импорты `LegalEntity`, `acting` убраны.
- Тест `test_stage_share_must_be_positive` берёт доли с суммой 1 (`[1.5, -0.5]`) — это и доказывает, что проверка доли стоит раньше проверки суммы.
- Новый импорт `orders.py → settings.get_shop` цикла не даёт: проверил grep'ом, `services/settings.py` из `services.orders` ничего не импортирует (тот же приём уже есть в `reports.py:36`, `time_entries.py:34`).

### Issues

#### Critical (Must Fix)

нет

#### Important (Should Fix)

1. `src/bulat/api/routers/settings.py:47` — ИП через API создать нельзя. Роутер подменяет отсутствующий КПП пустой строкой: `tax_branch_code=body.tax_branch_code or ""`. Для 12-значного ИНН сервис теперь требует `None`, а `""` не `None` → ветка `elif tax_branch_code is not None` (`services/settings.py:112`) → 422 `invalid_tax_branch_code` на любой `POST /api/v1/legal-entities` с ИНН ИП, даже когда клиент прислал `"tax_branch_code": null` или не прислал поле (схема уже допускает `None`, `api/schemas.py:34`). Правило реквизитов из Global Constraints («ИП: при 12-значном ИНН КПП нет») выполнено в сервисе, но единственный вход человека его отменяет; в задачах 2–9 юрлица ИП через API не заведутся.
   - Проверка (названный риск — «контракт `create_legal_entity` изменился, проверить вызовы»): grep вызовов `create_legal_entity` в `src/` — сид передаёт `None` корректно, роутер — `or ""`.
   - Происхождение: файл роутера не в списке Files брифа — это дыра брифа, а не самоволие исполнителя; исполнитель держался границ.
   - Как чинить: `service.create_legal_entity(session, actor, **body.model_dump())` (поле уже `str | None`). Для ООО без КПП поведение не меняется: `None` даёт тот же `invalid_tax_branch_code`. Добавить в `tests/test_api.py` случай: `POST /legal-entities` с `tax_id` `"001234567887"`, без КПП, `vat_mode` `"usn"` → 201 и `tax_branch_code` `null`.

#### Minor (Nice to Have)

1. `tests/test_services_settings.py:35` и `tests/test_services_orders.py:48` — ИНН ИП зашит литералом `"001234567887"`, бриф просит `complete_inn("0012345678")`. Значение то же (проверил: `complete_inn("0012345678") == "001234567887"`), но литерал прячет, откуда контрольные цифры, и молча разойдётся, если голову поменяют. Чинить: `complete_inn("0012345678")`, как в `tests/test_country_ru.py:61`.
2. `tests/test_api.py:202-233` — один тест на девять случаев через цепочку `if/elif` по строке. Читается тяжело, а опечатка в имени случая молча уходит в ветку `else` (pay-rate). Лучше параметризовать кортежем `(method, url_builder, json)` или хотя бы заменить `else` на `elif case == "pay_rate_zero"` + `else: pytest.fail(case)`.
3. Схемные ограничения без тестов: `mass_t > 0`, `planned_rate > 0`, `planned_quantity > 0`, `share > 1` на API (`src/bulat/api/schemas.py:87`, `:98-99`, `:107`). Бриф их не требовал в тестах — покрытие, не дефект.
4. `src/bulat/services/orders.py:76-78` — сервис проверяет долю, но не ставку НДС и не `price_net`; диапазоны этих полей держит только API-схема. Для задач плана 2, которые зовут `create_order` из сервиса напрямую (демо, импорт), отрицательная цена пройдёт. Бриф этого не просил — записываю как наблюдение на финальное ревью ветки.

### Assessment

**Task quality:** Needs fixes

**Reasoning:** Всё, что бриф перечислил, сделано точно и чисто, с нужными тестами и без лишнего; но роутер `legal-entities` (`api/routers/settings.py:47`) превращает отсутствующий КПП в `""`, и новое правило «ИП без КПП» через API не работает ни для одного ИП — это неверное поведение на единственном человеческом входе, чинится одной строкой и одним API-тестом.

VERDICT DROP | api/routers/settings.py:47 превращает пустой КПП в "" — ИП через POST /legal-entities всегда 422; передать body.model_dump() как есть и добавить API-тест на ИП без КПП
