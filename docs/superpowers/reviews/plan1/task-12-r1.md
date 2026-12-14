# Ревью задачи 12 плана 1 (импорт сметы), раунд починки 1

Источник: `review-task-12-r1.diff` (снимок r0 → рабочее дерево); вне диффа сверены `src/bulat/api/app.py:14-19` (обработчик BulatError кладёт `detail` в тело только если он не None, статус — `exc.http_status`) и `errors.py:1-9` (`http_status = 422` по умолчанию). Прогон ПРОВЕРИТЬ: `169 passed`, rc=0.

## Finding Verdicts

1. **Dimension в read_only xlsx** — ADDRESSED. `estimate_table.py:133` `sheet.reset_dimensions()` стоит перед `iter_rows` внутри `try` (ошибка → `unsupported_format`), `read_only=True` сохранён (:131). Тест `test_xlsx_with_wrong_dimension` подменяет `<dimension>` на `A1` и `A1:H1` и требует равенства с чистым файлом — оба дефекта (bad_header и пустой импорт) закрыты.
2. **Пустой разбор стирал план и смету** — ADDRESSED. `EmptyEstimate` с кодом `empty_estimate`, статус 422 по умолчанию (`errors.py:79-80`); маршрут бросает его по `not plans and not cost_lines` (`orders.py:49-50`) до обеих замен (:51-52). Тело ответа `{"error": "empty_estimate"}` без detail — соответствует обработчику `app.py:17-18`. `test_api_empty_import_keeps_plan` после успешного импорта грузит шаблон, ждёт 422 и проверяет, что 2 строки плана и 2 строки сметы остались.
3. **Строгий формат числа** — ADDRESSED. `estimate_table.py:110-111` `re.fullmatch(r"[+-]?\d+(\.\d+)?", text)` после снятия пробельных символов и замены `,`→`.`; `1_000`, `1e5`, `1,234.50` (→ `1.234.50`) отказывают. `test_invalid_numbers` покрывает все три, плюс NaN/Infinity.
4. **Ставка и объём > 0** — ADDRESSED. `estimate_table.py:155-158` внутри того же `try`, что отдаёт `invalid_number` с номером строки; тесты — строки с ставкой `0` и объёмом `-1` в `test_invalid_numbers`.
5. **Тесты (Minor 1, 2, 3 r0)** — ADDRESSED. `test_api_import` читает `OrderSection`/`OrderCostLine` из БД и проверяет ставку Сборки 450; есть `test_api_import_errors` (404, 400 `actor_required`, 422 с `detail.rows`, план не пишется), `test_number_formats` (U+00A0, U+202F, точка), `test_rejected_files` (txt, битый xlsx, cp1251, пустой файл, короткий заголовок), `test_empty_rows_keep_file_numbering`, `test_header_case_spaces_and_comma_delimiter`, `test_api_template` (content-type, Content-Disposition, `EstimateImport([], [])`), `test_template_parses_empty` сравнивает с `EstimateImport([], [])` целиком. Заявленные 30 тестов и `169 passed` подтверждены прогоном.
6. **Парковано (Minor 5, 6, 8)** — не требовалось чинить; в диффе не тронуто (`orders.py:47`, `file.file.read()`, реэкспорт) — как и решено.

## New Breakage in the Fix Diff

None. Проверено по диффу: `re` импортирован (`estimate_table.py:2`); `reset_dimensions` внутри `try/finally`, `book.close()` сохранён; проверка пустоты в маршруте идёт после 404 и разбора, до записи; частично-пустой импорт (только план или только смета) по-прежнему проходит. Замечание без дефекта: `\d` в Python-регэкспе принимает и не-ASCII цифры, `Decimal` их тоже разбирает — вреда нет.

## Out-of-Scope Observations

- В `task-12-report.md` нет раздела отчёта раунда починки 1: файл заканчивается отчётом исполнителя по первому прогону (`145 passed`). Рубрика ожидает добавленный отчёт; цифры 169/30 проверены мной прогоном, а не по отчёту.
- Пустой импорт отказывает и когда файл верен, но содержит только заголовок; очистка плана — явным `PUT /orders/{id}/sections` пустым списком, по решению контроллера. Для UI части 2 стоит показать сообщение `empty_estimate` понятным текстом.

## Итог раунда

**Fix round:** все находки ADDRESSED, новой поломки Critical/Important нет; Проверка: `uv run --offline pytest -q` → 169 passed, rc=0; не проверено: поведение на xlsx реальных сторонних генераторов (только подмена `<dimension>` в тесте).

VERDICT KEEP | fixes ✅
