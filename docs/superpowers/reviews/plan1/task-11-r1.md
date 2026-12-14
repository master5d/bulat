# Повторное ревью задачи 11 плана 1, раунд починки 1

Проверка: `uv run --offline pytest -q` → 139 passed, rc=0 (прогон ревьюера на рабочем дереве); `ruff check --select F src/bulat/api src/bulat/cli.py` → All checks passed; `cmp tests/test_api.py task-11-fix1-test_api.py` → идентичны. Не проверено: мутационный прогон контроллера (взято из пакета как заявление).

## Finding Verdicts

0. **`make_coefficients` не импортирован в `tests/test_api.py`** — ADDRESSED. `tests/test_api.py` побайтно равен эталону; полный прогон зелёный (139 passed), `NameError` нет.
1. **`**body` у pydantic-модели → 500** — ADDRESSED. `src/bulat/api/routers/settings.py:67`, `:72`, `:82` — `**body.model_dump()`; остальные роутеры (`orders.py:79`, `time_entries.py:32`, `:37`) тоже через `model_dump()`.
2. **Движок на каждый запрос; `serve` без `BULAT_DATABASE_URL`** — ADDRESSED. `src/bulat/api/deps.py:13-15` — `_session_factory` под `functools.cache`; `deps.py:19` — сессия из `_session_factory(os.environ["BULAT_DATABASE_URL"])`. `src/bulat/cli.py:20-22` — проверка и `return 2` со строкой в stderr до `import uvicorn` (`cli.py:23`).
3. **Деньги/доли мимо `q2`, HALF_EVEN, POST≠GET** — ADDRESSED. `src/bulat/api/serialize.py:40-50` — единый `entity()`: каждое `Numeric` строкой по шкале колонки; шкала 2 → `money` → `q2` (`serialize.py:30-31`), остальное `fixed` с `ROUND_HALF_UP` (`serialize.py:34-37`). Словари `decimals` в роутерах отсутствуют; POST и GET оба идут через `entity` (`settings.py:37`, `:42`).
4. **Покрыты 6 из 27 маршрутов** — ADDRESSED. `tests/test_api.py` — 16 тестов, равен эталону; отчёт исполнителя называет файл; прогон ревьюера 139 passed.
5. **`_json` угадывает тип по `hasattr`** — ADDRESSED. `serialize.py:19`, `:21` — `isinstance(value, Enum)`, `isinstance(value, UUID)`.
6. **Обработчик на `fastapi.HTTPException` не ловит 404/405** — ADDRESSED. `src/bulat/api/app.py:6` — импорт из `starlette.exceptions`; `app.py:25-32` — тело с `error` в `detail` как есть, иначе `{"error": код}` (404 → `not_found`, 405 → `method_not_allowed`, прочие → `invalid_request`), `headers=exc.headers`.
7. **Скрытый цикл `app.py` ↔ роутеры** — ADDRESSED. Хелперы в `src/bulat/api/serialize.py`; роутеры импортируют `bulat.api.serialize` (`settings.py:7`, `orders.py:9`, `reports.py:8`, `time_entries.py:5`); `app.py:69` — `__all__ = ["create_app"]`.
8. **Недостижимая проверка `workdays`** — ADDRESSED. `settings.py:55-57` — `create_section` вызывается без повторной проверки; валидация только в `schemas.py:53-58`.
9. **Приватный `service._order`** — ADDRESSED. `src/bulat/api/routers/orders.py:43-45` — `session.get(Order, order_id)`, `None` → `raise NotFound()`.
10. **Неиспользуемые импорты** — ADDRESSED. `ruff --select F` по `src/bulat/api` и `cli.py` чисто.
11. **`vat_mode` контрагента молча выбрасывается** — ADDRESSED. `schemas.py:31-41` — `LegalEntityInput` с обязательным `vat_mode`, `CounterpartyInput` без него; `APIModel` с `extra="forbid"` (`schemas.py:10-11`) → поле в теле даёт 422 `invalid_request` через `app.py:21-23`.
12. **Тестовое переопределение не закрывает сессию** — ADDRESSED. `app.py:49` — комментарий закрепляет, что сессию закрывает фикстура.

## New Breakage in the Fix Diff

Critical/Important — нет.

- **Minor.** `src/bulat/api/routers/time_entries.py:25` — `JSONResponse` импортируется внутри функции; перенести в верх модуля. Как чинить: `from fastapi.responses import JSONResponse` рядом с остальными импортами.
- **Minor.** `src/bulat/api/routers/orders.py:24-25`, `time_entries.py:16-17` — `_order`/`_entry` — пустые обёртки над `entity`. Как чинить: звать `entity` напрямую.

## Out-of-Scope Observations

- `src/bulat/api/serialize.py:44-48` — у `Numeric` без шкалы `column.type.scale` равен `None`, и `fixed(value, None)` упадёт; сейчас таких колонок нет (все `Numeric(p, s)` в `db/models.py`), но ловушка для будущих миграций.
- `src/bulat/api/serialize.py:16` — `astimezone` у наивного `datetime` считает его местным временем сервера; колонки `DateTime` нужно держать с `timezone=True`.
- `src/bulat/api/deps.py:19` — при отсутствии `BULAT_DATABASE_URL` в запросе (не через `serve`) будет `KeyError` → 500; `serve` это закрывает, остаётся только для прямого запуска ASGI.

## Итог раунда

Все 13 находок (0–12) ADDRESSED, новой поломки Critical/Important нет; два Minor выше — по желанию контроллера.

VERDICT KEEP | fixes ✅
