# Ревью задачи 12 плана 1 (импорт сметы), раунд 0

База 9e6db0f, HEAD — рабочее дерево. Источник: review-task-12-r0.diff; вне диффа сверены `src/bulat/errors.py` (BulatError, http_status 422), `src/bulat/api/deps.py` (get_session), `services/orders.py:102-159` (replace_*), `db/models.py:87` (Section.name unique). Тесты не перезапускались сверх ПРОВЕРИТЬ.

## Spec Compliance

- ✅ Spec compliant. Все файлы брифа есть: `imports/__init__.py`, `imports/estimate_table.py`, `tests/test_estimate_import.py`, правки `routers/orders.py` и `errors.py`.
  - HEADER, RowError, EstimateImport, `parse_estimate_table`, `estimate_template_xlsx` — по интерфейсу (estimate_table.py:141-158, 217, 277).
  - Формат: xlsx — первый лист (:207-209); csv — `utf-8-sig`, `;` если есть в заголовке, иначе `,` (:197-202).
  - Заголовок без регистра/краевых пробелов → `bad_header` (:221-225).
  - Участок: поиск по `casefold` (:236), нормо-часы > 0 (:241-243), пустая ставка → None (:248), position — порядковый номер строки участка (:255).
  - Нетрудовые типы, сумма > 0 (:261-269); `invalid_type` (:271); пустые строки пропускаются (:232).
  - Числа: все пробельные символы, включая U+00A0/U+202F (`str.isspace`), убираются (:179). Ошибки собираются с номером строки как в файле (:230, 272).
  - Маршруты: POST `estimate-import` → 200 `{"sections","cost_lines"}`, GET шаблона (orders.py:60-78).
  - Решения контроллера, проверены: пустые ставка/объём/ед → None (:248-249, 259); пустые нормо-часы/сумма → `invalid_number` (:177, `required=True`); NaN/Infinity → `invalid_number` (:184); int/float xlsx → `str()` (:166); `unsupported_format` / `bad_encoding` / пустой файл → `bad_header` (:199, 204, 211, 220); номер считается для пустых строк (enumerate с 2, :230); актор обязателен (`A`), 404 до разбора, разбор до записи, обе замены в одной транзакции запроса (rollback в `get_session`), 422 через `BulatError.http_status` и `detail.rows`; шаблон — одна строка HEADER, attachment `estimate.xlsx`.
- ⚠️ Не проверено по диффу: 422-ответ `estimate_import_error` с `detail.rows` собирается в обработчике `app.py` (не в диффе; в тестах не покрыт). Контроллеру — убедиться, что обработчик кладёт `detail` в тело.

## Strengths

- Разбор отделён от БД: чистая функция без сессии. Запись начинается только после полного успешного разбора, поэтому частичного импорта нет.
- Ошибки копятся по всем строкам, номера строк сквозные, включая пустые.
- `_number` аккуратен: Decimal, без float; NaN/Infinity отсекаются; `isspace` покрывает Excel-пробелы. `read_only` xlsx закрывается в `finally`.
- Дубль участка в файле ловит сервис (`duplicate_section`, orders.py:107), закрытый заказ — `_open_for_plan`; вторая замена откатывается вместе с первой.

## Issues

### Critical (Must Fix)

нет.

### Important (Should Fix)

нет.

### Minor (Nice to Have)

1. `tests/test_estimate_import.py:351-358` — `test_api_import` проверяет только счётчики; `zag`/`sb` — неиспользуемые переменные; состав записанных строк (`OrderSection`, `OrderCostLine`) не сверяется. Добавить чтение из БД: две строки плана с нужными section_id, ставка Сборки = 450 (подхват ставки участка), две cost_lines.
2. Тесты не покрывают решения контроллера и маршрут: 404 неизвестного заказа, 422 с `detail.rows`, отсутствие актора, `unsupported_format`, `bad_encoding`, `bad_header` (пустой файл и неверный заголовок), NaN/Infinity, U+00A0 в числе (в OK только обычный пробел), пустые нормо-часы, GET шаблона (тип, Content-Disposition). Добавить 1–2 параметризованных теста на парсер и 2 теста на маршруты.
3. `tests/test_estimate_import.py:347-348` — по брифу шаблон разбирается в `EstimateImport([], [])`; тест проверяет только `.plans == []`. Сравнить с `EstimateImport([], [])` целиком.
4. `estimate_table.py:179-181` — `Decimal` принимает `1_000` и экспоненту (`1e5`, `1E+400`): подчёркивание проходит как число, а огромное значение дойдёт до `Numeric` в БД и даст 500 вместо `invalid_number`. Ограничить регэкспом `^[+-]?\d+(\.\d+)?$` после нормализации.
5. `orders.py:64-65` — `{name.strip().casefold(): id}`: имена уникальны по точному значению (`models.py:90`), поэтому «Сборка» и «сборка» молча схлопнутся, победит последний. Определить коллизию и отдать ошибку, либо задокументировать. В цеху маловероятно.
6. `orders.py:66` — `file.file.read()` без ограничения размера. API локальный (127.0.0.1), блокировки нет; план 3 стоит закрыть лимитом.
7. `estimate_table.py:207` — `read_only=True` у openpyxl не доверяет `dimension` в файлах сторонних генераторов (может отдать одну ячейку). Тест roundtrip идёт через openpyxl и этого не ловит. Для сметы малого размера надёжнее обычная загрузка (`read_only=False`).
8. `imports/__init__.py:11` — реэкспорт `EstimateImportError` из `bulat.errors`: лишняя поверхность, брифом не требовалась. Не мешает.

## Assessment

**Task quality:** Approved

**Reasoning:** Реализация соответствует брифу и принятым решениям контроллера, разбор отделён от записи, транзакционность и обработка ошибок верны; находки — только покрытие тестами и защитные мелочи на входе.

VERDICT KEEP | spec ✅ | quality Approved
