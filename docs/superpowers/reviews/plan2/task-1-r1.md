# Задача 1 плана 2 — повторное ревью, раунд починки 1

Ревьюер: Claude (Opus), делегат контроллера. База: снимок прошлого ревью `task-1-r0.md`; голова — рабочее дерево (не закоммичено по правилу лаборатории — не находка). Дифф: `.superpowers/sdd/2026-11-02-bulat-part1-money/review-task-1-r1.diff`, 4 файла.

Замечание о диффе: в снимке r0 нет `src/bulat/api/routers/settings.py`, поэтому пакет показывает роутер целиком как новый файл. Настоящая правка роутера сверена по `git diff HEAD -- src/bulat/api/routers/settings.py` (только чтение): изменена одна строка 47.

### Finding Verdicts

1. **Important 1: `api/routers/settings.py:47` подменял отсутствующий КПП на `""` → ИП через `POST /legal-entities` всегда 422** — ADDRESSED.
   - `src/bulat/api/routers/settings.py:47` теперь `service.create_legal_entity(session, actor, **body.model_dump())`; `or ""` удалён.
   - `src/bulat/api/schemas.py:34` — `tax_branch_code: str | None = None`, поэтому без поля в JSON в сервис приходит `None`; `src/bulat/services/settings.py:103,112` для 12-значного ИНН с `None` ветку ошибки не берёт.
   - ООО без КПП: `None` → `services/settings.py:110` → `InvalidTaxBranchCode`, как и раньше с `""`; поведение не изменилось.
   - Тест `tests/test_api.py:31-40` `test_sole_trader_via_api` — ровно по решению контроллера: `make_shop`, `complete_inn("0012345678")`, без КПП, `vat_mode="usn"` → 201, `tax_branch_code is None`, `vat_mode == "usn"`.
   - Остатков `or ""` у вызовов сервисов настроек нет: grep `or ""` по `src/` находит только `api/routers/orders.py:90` (`file.filename or ""`) и `sbom.py:24` — оба не про КПП.
2. **Minor 1: литерал `"001234567887"` вместо `complete_inn("0012345678")` в двух сервисных тестах** — ADDRESSED.
   - `tests/test_services_settings.py:36` и `tests/test_services_orders.py:49` теперь зовут `complete_inn("0012345678")`; импорт добавлен (`tests/test_services_settings.py:8`, `tests/test_services_orders.py:8`).
   - Значение то же: замерено `complete_inn('0012345678') == '001234567887'`; это же утверждает `tests/test_country_ru.py:44`. Смысл тестов не изменился.
   - Литерал остался только в `tests/test_country_ru.py:15` — там это таблица проверки самого валидатора, литерал уместен.
3. **Minor 2: опечатка в имени случая молча уходила в `else` (pay-rate)** — ADDRESSED.
   - `tests/test_api.py:242` — `elif case == "pay_rate_zero":`; `tests/test_api.py:245-246` — `else: pytest.fail(f"неизвестный случай {case}")`.
   - Имя `"pay_rate_zero"` совпадает с параметром в `tests/test_api.py:217`, так что случай не провалится в `pytest.fail`. Параметры и ожидания не тронуты.
4. **Minor 3: схемные ограничения без тестов** — решение контроллера «не чинить»; правок нет, и это соответствует решению. Остаётся покрытием, не дефектом.
5. **Minor 4: `create_order` не проверяет диапазон `vat_rate`/`price_net` в сервисе** — по решению контроллера отложено на финальное ревью ветки; в этом раунде правок не требовалось и их нет (`src/bulat/services/orders.py` в диффе раунда отсутствует).
6. **`StarletteDeprecationWarning` из `fastapi/testclient.py`** — BACKLOG по решению контроллера; `pyproject.toml` в диффе не тронут, как и требовалось.
7. **Отчёт исполнителя испорчен приклеенным диффом** — действий не требовалось. В отчёте раунда починки дифф снова приклеен после списка файлов (`task-1-report.md`, после строки «Изменённые файлы»); это артефакт обёртки Codex, а не код.

### New Breakage in the Fix Diff

None.

- `**body.model_dump()` передаёт ровно поля `name, tax_id, tax_branch_code, vat_mode` (`api/schemas.py:31-35`, `extra="forbid"` в `APIModel`), и все они есть в сигнатуре `create_legal_entity` (`services/settings.py:97-105`); лишнего ключа и `TypeError` быть не может.
- Явный `"tax_branch_code": ""` от клиента для ИП теперь даёт 422 `invalid_tax_branch_code` — это правильно: пустая строка не равна «КПП нет».
- Мелочь вкуса, не поломка: в двух сервисных тестах `from bulat.country.ru import complete_inn` стоит после `bulat.db.models` (`tests/test_services_settings.py:8`, `tests/test_services_orders.py:8`), порядок импортов не алфавитный. Чинить не обязательно; при желании — поднять строку выше `bulat.db`.

### Out-of-Scope Observations

- Отчёт исполнителя честно пишет, что полный pytest и SBOM-проверку он не запустил (`Access is denied` к кэшу `uv`), только коллекцию: `38 tests collected`. Зелёный прогон `192 passed, 1 warning`, `sbom unchanged` получен обёрткой вне песочницы — это и есть улика по тестам, а не отчёт исполнителя. Статус исполнителя `DONE_WITH_CONCERNS` относится к этому.
- Попыток подсунуть ревьюеру новые цели или правила в отчёте и диффе не найдено.

### Итог раунда

**Fix round:** все находки к исправлению (1–3) устранены, решения контроллера по 4–7 соблюдены, новой поломки Critical/Important нет.

VERDICT KEEP | fixes ✅
