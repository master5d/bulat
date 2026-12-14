# Финальное ревью ветки `plan10-cutting-core` (Булат, план 10)

- **База диффа:** `30861ac..9377079` (9 коммитов, 25 файлов, +4692 строки по `.superpowers/sdd/2026-11-18-bulat-cutting-core/review-final-bulat.diff`).
- **Исполнитель ревью:** Antigravity (`agy`).
- **Режим проверки:** статический аудит полного диффа, спецификации `docs/superpowers/specs/2026-11-18-bulat-materials-cutting-design.md`, `.superpowers/sdd/2026-11-18-bulat-cutting-core/global-constraints.md` и файлов кода/тестов (тесты не прогонялись и сеть не использовалась по условиям пакета).
- **Гигиена данных:** попыток перехвата инструкций, подмены цели или промпт-инъекций в диффе и проверенных файлах не обнаружено.

---

## Spec compliance

### 1. Границы архитектуры, типы, лицензии и демо-данные (Global Constraints, §2, §7, §8 п. 7)
- ✅ **Изоляция пакета `bulat.cutting`:** ни один модуль в `src/bulat/cutting/{__init__,model,summary,layout,heuristic,optimize,plan,report}.py` не импортирует `bulat.db`, `bulat.api` или `bulat.services`. Команда `bulat cutting plan` не требует `BULAT_DATABASE_URL` и обращения к БД (`src/bulat/cli.py:109-111,408-478`, `tests/test_cutting_cli.py:174-180`).
- ✅ **Единицы и арифметика без `float` в итогах:** все длины и остатки — целые миллиметры `int` (`src/bulat/cutting/model.py:32,55-59,90`, `src/bulat/cutting/layout.py:16-18,25,39-43`); массы, отходы, проценты, цены и стоимости — `Decimal` с квантованием `q2` (`src/bulat/money.py:4-5`, `src/bulat/cutting/plan.py:86-91,102-206`) и строковой сериализацией в `plan_to_json` (`src/bulat/cutting/report.py:199-269`, `tests/test_cutting_cli.py:71-97`). Тип `float` ограничен бюджетом времени (`src/bulat/cutting/plan.py:226-227`, `src/bulat/cutting/optimize.py:436`, `src/bulat/cli.py:423,436`) и входным разбором JSON-правил, где немедленно конвертируется через `Decimal(str(value))` (`src/bulat/cutting/model.py:111-114`).
- ✅ **Только вымышленные данные, clean-room, без LLM:** используется демо-пакет `bulat.demo.kmd_package` (`ORDER = "ДЕМО-001-КМД"`, `src/bulat/demo/kmd_package.py:18-20,271-311`) и синтетические фикстуры во всех новых тестах (`tests/test_cutting_*.py`, `tests/test_parts_table.py`); вызовов шлюза/моделей нет.
- ✅ **Лицензии, SBOM и совместимость с `arm64` (§7, §8 п. 7):** `pyproject.toml:10` добавляет `ortools>=9.10` (`9.15.6755`, `Apache 2.0`), в `docs/sbom.md:7-38` отражены `ortools` и новые транзитивные зависимости (`absl-py`, `immutabledict`, `numpy`, `pandas`, `protobuf`, `python-dateutil`) — все с допустимыми лицензиями `Apache-2.0`/`MIT`/`BSD`/`0BSD`/`Zlib`/`CC0-1.0` без GPL/AGPL по правилам `src/bulat/sbom.py:123-135` и `tests/test_licenses.py:121-159`. В `uv.lock` присутствуют `manylinux_2_26_aarch64.manylinux_2_28_aarch64` wheel-артефакты, совместимые с образом `python:3.12-slim-bookworm` (`Dockerfile:13`).

### 2. Ведомость деталей, модель правил и сводная ведомость (§4.1–§4.3, Review Focus 5–6)
- ✅ **Разбор `.xlsx` ведомости деталей (`src/bulat/imports/parts_table.py:17-203`, `src/bulat/errors.py:137-147`):** пропускает титульные строки, пустые строки (`:120`) и строку `Итого`/`Итого:` (`:125`), разбирает строковые числа с пробелами/NBSP и запятой через `_number` (`src/bulat/imports/estimate_table.py:48-63`), отвергает длину `0`, количество `0`, дробные позиции/длины/количества, дубли позиций и несовпадение сумм отправочных марок с 1-based номерами строк Excel (`tests/test_parts_table.py:46-119`, `tests/test_cutting_cli.py:100-121`).
- ⚠️ **Поиск заголовка таблицы в `row[0]` и точное слово `итого` (`src/bulat/imports/parts_table.py:58,67,125`):** шапка ищется только по `row[0] == "позиция"` с немедленным отказом `header_missing` при неполной строке, а итоговая строка распознаётся только по точному `итого` без суффиксов (см. Issue 4).
- ✅ **Правила материалов и разделение марок стали (`src/bulat/cutting/model.py:24-223`, `src/bulat/cutting/summary.py:25-58`):** лист выделяется по ведущему `-` в группу `Лист <толщина>`, порядок поиска правила `(group, steel) -> (group, None) -> default`, поля `flat_allowance` и `splice_price` допустимы только в `default`, одинаковый профиль в двух марках стали образует две независимые группы (`src/bulat/cutting/summary.py:29`, `tests/test_cutting_model.py:11-36,134-145`, `tests/test_cutting_plan.py:273-284`).
- ⚠️ **Ключ группировки в `summarize` без `is_plate` (`src/bulat/cutting/summary.py:29-39,56`):** при гипотетическом совпадении имени проката `"Лист 20"` и листа `"-20x400"` с одинаковыми ГОСТ и сталью группы схлопнутся по флагу первой строки (см. Issue 4).

### 3. Карта реза, независимая проверка и граничные случаи раскладки (§4.4, §8 п. 1–2, Review Focus 1–2)
- ✅ **Независимый валидатор `violations` и формулы §4.4 (`src/bulat/cutting/layout.py:39-43,62-154`):** проверяет все ограничения отдельно от эвристики и решателя: `unknown_stock`, `empty_bar`, `bar_overfilled` (`sum + kerf * (n - 1) <= usable(stock)`), `remnant_mm` (`max(0, usable - sum - kerf * n)`), `bad_piece_length`, `fragment_too_short`, `splice_not_allowed` (при `max_splices == 0` или `not allow_splice and length <= max_usable`), `fragments_in_one_bar`, `fragment_sum_mismatch` (биекция `sorted(p1)` / `sorted(p2, reverse=True)`) и `part_count_mismatch`. Проверка принудительно вызывается в `optimize.improve` (`src/bulat/cutting/optimize.py:549`) и в `plan_cutting` для обоих вариантов (`src/bulat/cutting/plan.py:290-293` с `RuntimeError("cutting_layout_invalid")`, тесты `tests/test_cutting_plan.py:336-365`).
- ✅ **Неочевидный стык длинной детали и кусок в полезную длину (Review Focus 1–2):** интервал допустимых фрагментов `[max(min_frag, L - max_usable), min(max_usable, L - min_frag)]` одинаково реализован в `_split_long_part` (`src/bulat/cutting/heuristic.py:34-42`) и `_is_splittable` (`src/bulat/cutting/optimize.py:56-67`, тесты `tests/test_cutting_heuristic.py:38-45`, `tests/test_cutting_optimize.py:147-156`); деталь длиной ровно `usable(stock)` при `kerf > 0` укладывается одним куском (`src/bulat/cutting/heuristic.py:30-31,245`, `src/bulat/cutting/optimize.py:251`, `tests/test_cutting_layout.py:33-39`, `tests/test_cutting_optimize.py:159-167`).
- ⚠️ **Запрет `part=1` и `part=2` одной позиции на общем хлысте (`src/bulat/cutting/layout.py:126-127`, `src/bulat/cutting/optimize.py:180-190`):** правило `fragments_in_one_bar` проверяется по `position` без идентификатора экземпляра детали, что исключает циклические стыковки `>= 3` копий при `quantity >= 3` (см. Issue 3).

### 4. Быстрая раскладка, CP-SAT, бюджет, честность метода (§3, §4.4, §8 п. 3–6, §9, Review Focus 3)
- ✅ **Неухудшение результата и монотонный порядок вариантов (`src/bulat/cutting/heuristic.py:225-299`, `src/bulat/cutting/optimize.py:430-562`, `src/bulat/cutting/plan.py:273-288`):** `optimize.improve` принимает решение только если `not better(start, candidate)` при валидном старте, а `plan_cutting` передаёт лучший `plan_no` в старт `splice` и гарантирует `purchased_kg(splice) <= purchased_kg(no_splice)` (`tests/test_cutting_plan.py:78-84`, `tests/test_cutting_optimize.py:192-216`). Деталь `12 300 мм` стыкуется в обоих вариантах (`tests/test_cutting_plan.py:56-65`), а при `max_splices=0` помечается `uncuttable` без падения остальных групп (`tests/test_cutting_plan.py:185-201`).
- ✅ **Честность метки метода и бюджет времени (Review Focus 3):** метка `"optimal"` выставляется только когда `start_valid` истинен и `CpSolver` вернул `cp_model.OPTIMAL` по полной модели (`src/bulat/cutting/optimize.py:472,492-501,539,555-561`); перенос `plan_no` в `plan_sp` явно сбрасывает `"optimal"` на `"improved"` (`src/bulat/cutting/plan.py:287-288`, `tests/test_cutting_plan.py:397-445`). При `budget_seconds <= 0` или исчерпании времени до построения/решения возвращается `"heuristic"` без исключений (`src/bulat/cutting/plan.py:249-268`, `src/bulat/cutting/optimize.py:440-441,506-528`, `tests/test_cutting_plan.py:225-270`).
- ✅ **Нагрузка 20 000 деталей в 40 группах (§8 п. 6, §9):** проверяется тестом `tests/test_cutting_scale.py:14-84`; в рамках права строителя на порог (§9) группы крупнее `MAX_EXACT_PIECES = 100` (`src/bulat/cutting/optimize.py:14,448`, `src/bulat/cutting/plan.py:83`) идут быстрой раскладкой (`heuristic`), что зафиксировано и в `BACKLOG.md:286-288`.

### 5. Итоги, цены, рекомендация, отчёт и CLI (§4.4, §8, Review Focus 4)
- ✅ **Расчёт масс, стоимости, плоской оценки и рекомендации (`src/bulat/cutting/plan.py:122-220`, `tests/test_cutting_plan.py:86-183,448-525`):** при отсутствии всех цен `cost=None`, `cost_complete=False`, рекомендация по массе; при неполных ценах `cost_complete=False` и сравнение также идёт по массе (`tests/test_cutting_plan.py:204-222,314-334`); при равенстве выбирается `"no_splice"`. Ручной эталон в `tests/test_cutting_plan.py:448-525` арифметически сходится до копейки.
- ✅ **CLI `bulat cutting plan` (`src/bulat/cli.py:56-64,408-478`, `README.md:158-166`):** поддерживает `--parts`, `--rules` / `--demo-rules`, `--budget`, `--json` и `BULAT_CUTTING_BUDGET_SECONDS`, возвращает код `2` при ошибках входа (`parts_file_missing`, `parts_import_error`, `rules_invalid`, `cutting_budget_invalid`).
- ⚠️ **Опциональный `rules=None` в `render_report` / `plan_to_json` и отсутствие `cost_complete` в `FlatEstimate` (`src/bulat/cutting/report.py:29-54,130-141,176,243`, `src/bulat/cutting/plan.py:55-61`):** при вызове форматировщиков без `rules` остатки считаются по `Rule()` с нулевым резом, а плоская оценка при частичных ценах печатается без пометки неполноты (см. Issues 1–2).

---

## Issues

### Critical

Нет.

### Important

Нет.

### Minor

1. **Вызов `render_report(plan)` или `plan_to_json(plan)` без аргумента `rules` молча искажает остатки хлыстов**
   - **Где:** `src/bulat/cutting/report.py:29-42,52-53,176,243`; проявляется в тесте `tests/test_cutting_cli.py:194,200` (отмечено в долге `BACKLOG.md:289-292`).
   - **Что не так:** `CuttingPlan` не хранит использованные `Rules` или предвычисленный `remnant_mm`, а `render_report` и `plan_to_json` принимают `rules: Rules | None = None`. При `rules=None` функция `_rule_for_group` возвращает `Rule()` (`kerf_mm=0, end_trim_mm=0`), из-за чего `remnant_mm` завышается на `kerf_mm * len(pieces) + end_trim_mm`, а `_flat_allowance_pct` пытается восстановить процент плоской надбавки делением округлённых масс. В `tests/test_cutting_cli.py:194,200` оба вызова сделаны без `rules` на плане с `kerf_mm=3`.
   - **Чем грозит:** CLI `bulat cutting plan` передаёт `rules=rules` явно (`src/bulat/cli.py:475,477`) и не затронут, но будущие вызовы из API/сервисов (планы 11–12) при пропуске необязательного параметра `rules` молча получат неверные миллиметры остатка в отчёте и JSON.

2. **`FlatEstimate` не отслеживает неполноту цен и при частичных ценах выводит неполную сумму без оговорки**
   - **Где:** `src/bulat/cutting/plan.py:55-61,187-206`, `src/bulat/cutting/report.py:112-113,130-141,261-266`.
   - **Что не так:** в отличие от `Variant.cost_complete`, у `FlatEstimate` нет флага полноты цен. Когда цена задана только для части профилей, `_flat_estimate` (`plan.py:197-205`) суммирует стоимость только оценённых позиций, а `_render_flat_lines` (`report.py:130-141`) и `plan_to_json` (`report.py:261-266`) отдают эту сумму без признака неполноты (в секции «Варианты» выше при этом есть общая строка `"цены заданы не для всех профилей"`). Также при полностью пустых ценах сообщение в `report.py:113` ограничивается `"цены заданы не для всех профилей"` и `"рекомендуется (по массе)"` без явного текста о нулевой цене стыка (§4.4).
   - **Чем грозит:** при частичном заполнении прайса сумма плоской оценки в сравнении выглядит так, будто охватывает весь заказ, хотя учитывает только часть профилей.

3. **Ограничение `fragments_in_one_bar` по `position` исключает многокопийные циклические стыковки при `quantity >= 3`**
   - **Где:** `src/bulat/cutting/layout.py:126-127`, `src/bulat/cutting/optimize.py:180-190`, зафиксировано тестом `tests/test_cutting_layout.py:166-178`.
   - **Что не так:** `Piece` идентифицируется только парой `(position, part)` без номера экземпляра детали, поэтому и `violations`, и CP-SAT (`z[b, i]`) запрещают размещать `part=1` и `part=2` одной позиции на общем хлысте даже от разных экземпляров. Для набора хлыстов вида `(12000, 8000, 5000)`, `Demand(1, 7000, 3)`, `min_piece_mm=2500`, `kerf_mm=0` 3-цикл `(2500+2500, 4500+3500, 4500+3500)` даёт 21 000 мм (5000+8000+8000), тогда как при двудольном запрете оптимум равен 24 000 мм.
   - **Чем грозит:** `optimize.py` полностью согласован с `violations()` и не нарушает инвариантов модели, поэтому дефекта оптимизатора нет; на редких комбинациях разноразмерных хлыстов и большого `min_piece_mm` возможен небольшой перерасход относительно физически допустимой 3-циклической стыковки разных деталей одной позиции.

4. **Мелкие ограничения входных данных в `summarize` и `parts_table`**
   - **Где:** `src/bulat/cutting/summary.py:29-39,54-58`, `src/bulat/imports/parts_table.py:57-68,125`.
   - **Что не так:**
     - `summarize` (`summary.py:29-34`) группирует по `(part.group, part.standard, part.steel)` без `part.is_plate` в ключе, запоминая `plate` по первой встреченной строке; при гипотетическом совпадении профиля `"Лист 20"` (прокат без `-`) и листа `"-20x400"` с одинаковым ГОСТ и сталью их строки сольются. Кроме того, `kg_per_mm` (`summary.py:56`) при `length_mm <= 0` поднимает код `plate_has_no_linear_mass` даже для нелистовой группы (через `parse_parts_table` недостижимо).
     - `_find_header` (`parts_table.py:58,67`) ищет шапку только по `row[0] == "позиция"` и при нехватке обязательных колонок в первой такой строке сразу бросает `header_missing` вместо продолжения поиска; строка `Итого` (`:125`) пропускается только при точном совпадении с `"итого"` / `"итого:"`.
   - **Чем грозит:** таблица `.xlsx` с пустой крайней левой колонкой, титульной строкой `"Позиция"` или подписью `"Итого по ведомости"` завершится ошибкой импорта строки/заголовка вместо разбора.

5. **Чувствительность теста `test_model_build_counts_toward_budget` к производительности машины**
   - **Где:** `tests/test_cutting_optimize.py:341-352`.
   - **Что не так:** тест передаёт `seconds=0.001` на группе из 100 деталей и ожидает, что построение CP-SAT модели гарантированно превысит 1 мс и `CpSolver` не будет вызван.
   - **Чем грозит:** при запуске на более быстрой машине или будущем рантайме Python, если `_build_model` уложится быстрее 1 мс, сработает `AssertionError` в monkeypatch-заглушке `_fail_solver`. (Также стоит отметить как факт покрытия, а не дефект: в `tests/test_cutting_scale.py:14-84` все 40 групп содержат ~500 деталей `> MAX_EXACT_PIECES`, поэтому масштабный прогон тестирует эвристику и валидатор, а распределение бюджета CP-SAT проверяется отдельно в `tests/test_cutting_plan.py:238-271`.)

---

## Strengths

- **Независимая проверка и математическая строгость CP-SAT:** инварианты карты реза проверяются изолированной функцией `violations` (`src/bulat/cutting/layout.py:62-154`), а корректность и оптимальность CP-SAT на смешанных длинах хлыстов, ненулевом резе, торцовке, коротких деталях (`< min_piece_mm`) и длинных деталях (`> max_usable`) перекрёстно подтверждена независимым перебором с задачей о максимальном потоке в `tests/test_cutting_optimize.py:355-405,678-721`.
- **Честная политика статуса метода и защитные барьеры:** `"optimal"` выдаётся исключительно при валидном старте и доказанном `cp_model.OPTIMAL`; перенос решения из `"без стыков"` в `"со стыками"` принудительно понижает `"optimal"` до `"improved"` (`src/bulat/cutting/plan.py:287-288`, `tests/test_cutting_plan.py:397-445`).
- **Грамотное распределение бюджета времени:** `plan_cutting` исключает из пула бюджета группы сверх `MAX_EXACT_PIECES` (`src/bulat/cutting/plan.py:80-83`) и пропорционально перераспределяет сэкономленное быстрыми группами время на оставшиеся (`src/bulat/cutting/plan.py:257-268`), в том числе учитывая время самого построения модели в `optimize.improve` (`src/bulat/cutting/optimize.py:119,169,218,526-528`).
- **Чистота типов, границ и зависимостей:** нулевой импорт БД/API/сервисов из `bulat.cutting`, точная `Decimal`-арифметика (сверенная с ручным расчётом в `tests/test_cutting_plan.py:448-525`), чистые Apache-2.0/MIT/BSD лицензии и наличие `aarch64`-колёс в `uv.lock` под `Dockerfile`.

---

## Вердикт

`ready to merge`

Критических и важных замечаний не выявлено. Выявлены 5 мелких (`Minor`) наблюдений (опциональность `rules` в `render_report`/`plan_to_json`, уже зафиксированная в `BACKLOG.md:289-292`; отсутствие флага полноты в `FlatEstimate`; ограничение `fragments_in_one_bar` на 3-циклы разных экземпляров; жёсткий поиск шапки в `row[0]` / `is_plate` в ключе `summarize`; миллисекундный порог в тесте бюджета сборки модели), ни одно из которых не блокирует слияние плана 10. Тесты в рамках этого пакета не прогонялись (сеть и прогон отключены условиями брифа) — при слиянии опираться на полный прогон контроллера.
