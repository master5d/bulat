# План 10 — расчётное ядро раскроя проката (1D) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** модуль без базы, который по таблице ведомости деталей считает сводную ведомость металла и два варианта
раскроя проката («без стыков», «со стыками»), и команда `bulat cutting plan`, которая это печатает.

**Architecture:** пакет `src/bulat/cutting/` — чистые функции над неизменяемыми dataclass-ами, без SQLAlchemy и
FastAPI. Раскладка группы: быстрая (`heuristic.pack`) → улучшение CP-SAT (`optimize.improve`) → независимая проверка
карты реза (`layout.violations`). План 11 положит результат в базу, план 12 — на экран; поэтому всё, что они возьмут,
названо в блоках Interfaces.

**Tech Stack:** Python 3.12, OR-Tools CP-SAT (`ortools`, Apache-2.0), openpyxl, pytest.

**Spec:** `docs/superpowers/specs/2026-11-18-bulat-materials-cutting-design.md` (§4.1–4.4, §8 «План 10», §9).

**Исполнение:** делегатами через драйвер SDD (слово владельца 2026-11-18); коммиты делает контроллер. Задачу 1
выполняет контроллер сам: делегат работает без сети (`uv run --offline`), `uv.lock` у него под охраной.

## Global Constraints

- Данные — только вымышленные: демо-пакет `bulat.demo.kmd_package`. Настоящих проектов нет ни в коде, ни в тестах.
- Вызовов модели нет; шлюз не используется.
- Clean-room: формат таблиц и тексты — свои.
- GPL и AGPL внутрь не берём; `docs/sbom.md` — только командой `uv run bulat sbom --write`.
- Длины — целые миллиметры (`int`); массы и деньги — `Decimal`; `float` в расчётах итогов не появляется.
- Пакет `bulat.cutting` не импортирует `bulat.db`, `bulat.api`, `bulat.services`.
- Проверка: `uv run pytest -q`, `npm --prefix web test`, `npm --prefix web run typecheck`, `npm --prefix web run build`.

## Review Focus

- Деталь длиннее хлыста, которую можно разделить только неочевидно (первая часть не «во весь хлыст»): если есть хоть
  одна пара частей, обе ≥ минимальной и обе ≤ полезной длины, деталь раскраивается, а не уходит в «не раскраивается».
- Кусок ровно в полезную длину хлыста при ненулевом резе — входит (один кусок, резов между кусками нет).
- Бюджет времени 0 или меньше времени одной группы — ответ есть, метод «быстрая раскладка», исключений нет.
- Все цены пусты — стоимость `None`, рекомендация по массе, признак неполной цены выставлен.
- Таблица ведомости «из жизни»: пустые строки, итоговая строка, числа строками с пробелами («5 980»), длина 0,
  количество 0 — ошибка строки с номером, а не падение решателя.
- Один профиль в двух марках стали — две группы, хлысты не смешиваются.

---

### Task 1: Зависимость OR-Tools и SBOM (контроллер)

**Files:**
- Modify: `pyproject.toml`, `uv.lock`, `docs/sbom.md`

- [ ] **Step 1:** `uv add "ortools>=9.10"`.
- [ ] **Step 2:** в `uv.lock` у `ortools` и у `numpy` есть колёса `win_amd64`, `manylinux…x86_64` и
  `manylinux…aarch64` для cp312 (`grep -n "aarch64" uv.lock`); нет — стоп, вопрос владельцу (поставка arm64).
- [ ] **Step 3:** `uv run bulat sbom --write`; `uv run pytest -q tests/test_licenses.py` — зелёный. Запрещённая
  лицензия у транзитивной зависимости — стоп, вопрос владельцу.
- [ ] **Step 4:** `uv run python -c "from ortools.sat.python import cp_model; print(cp_model.CpModel())"` — без ошибок.
- [ ] **Step 5: Commit** `chore(plan10): зависимость ortools (Apache-2.0), SBOM`.

### Task 2: Модель, правила, разбор ведомости, сводная ведомость

**Files:**
- Create: `src/bulat/cutting/__init__.py`, `src/bulat/cutting/model.py`, `src/bulat/cutting/summary.py`
- Create: `src/bulat/imports/parts_table.py`
- Modify: `src/bulat/errors.py` (класс `PartsImportError`, код `parts_import_error`, по образцу `EstimateImportError`)
- Test: `tests/test_cutting_model.py`, `tests/test_parts_table.py`

**Interfaces:**
- Produces (`bulat.cutting.model`, все dataclass — `frozen=True`):
  - `PartLine(position: int, profile: str, standard: str, steel: str, length_mm: int, quantity: int,
    weight_kg: Decimal, marks: tuple[tuple[str, int], ...] = ())`; свойства `is_plate: bool` (профиль начинается
    с «-»), `group: str` (прокат — `profile`; лист «-20x400» → «Лист 20»).
  - `Rule(stock_lengths_mm: tuple[int, ...] = (12000,), kerf_mm: int = 0, end_trim_mm: int = 0, max_splices: int = 1,
    min_piece_mm: int = 0, price_per_tonne: Decimal | None = None)`; `Rule.usable(stock_mm: int) -> int`.
  - `Rules(default: Rule = Rule(), by_key: Mapping[tuple[str, str | None], Rule] = {},
    flat_allowance: Decimal = Decimal("0"), splice_price: Decimal = Decimal("0"))`;
    `Rules.rule_for(group: str, steel: str) -> Rule` — `(group, steel)` → `(group, None)` → `default`.
  - `rules_from_json(data: Mapping) -> Rules` — вид: `{"default": {поля Rule…, "flat_allowance": "0.03",
    "splice_price": "1500"}, "rules": [{"group": "…", "steel": "С355" | null, поля Rule…}]}`; неверное поле —
    `ValueError("rules_invalid")`. Допустимо: `stock_lengths_mm` непустой, все > 0; `kerf_mm`, `end_trim_mm`,
    `min_piece_mm` ≥ 0; `max_splices` ∈ {0, 1}; `end_trim_mm` < min(`stock_lengths_mm`).
  - `Demand(position: int, length_mm: int, quantity: int)`.
- Produces (`bulat.cutting.summary`): `GroupSummary(group: str, standard: str, steel: str, plate: bool,
  parts: int, length_mm: int, net_kg: Decimal)`; `summarize(parts: Sequence[PartLine]) -> list[GroupSummary]` —
  ключ `(group, standard, steel)`, порядок первого появления; `kg_per_mm(summary: GroupSummary) -> Decimal`
  (`net_kg / length_mm`, для листа не вызывается).
- Produces (`bulat.imports.parts_table`): `parse_parts_table(data: bytes, filename: str) -> list[PartLine]`;
  при ошибках — `PartsImportError` с `errors: list[RowError]` (`RowError` — из `bulat.imports.estimate_table`).

- [ ] **Step 1: Тесты** `tests/test_cutting_model.py`:
  - `test_plate_group_by_thickness` — «-20x400» → `is_plate`, `group == "Лист 20"`; «Швеллер 20П» → не лист, группа
    равна профилю;
  - `test_rule_lookup_order` — правила `("Труба 80x80x4", "С355")`, `("Труба 80x80x4", None)`, default: сталь С355 →
    первое, С255 → второе, «Уголок 100x8» → default;
  - `test_usable_length` — `Rule(end_trim_mm=20).usable(12000) == 11980`;
  - `test_rules_from_json_roundtrip_and_errors` — годный словарь разбирается; `stock_lengths_mm: []`, `kerf_mm: -1`,
    `max_splices: 2`, `end_trim_mm: 12000` → `ValueError("rules_invalid")`;
  - `test_summary_of_demo_package` — `summarize(parse_parts_table(build_package()[FILES["parts"]], "p.xlsx"))`:
    11 групп; «Швеллер 20П», С255: `parts == 60`, `length_mm == 359_280`, `net_kg == Decimal("6610.68")`;
    «Труба 140x140x5», С355: `parts == 21`, `length_mm == 212_800`; сумма `net_kg` == `Decimal("22554.26")`;
  - `test_same_profile_two_steels_two_groups` — две строки одного профиля, С255 и С355 → две группы.
- [ ] **Step 2: Тесты** `tests/test_parts_table.py`:
  - `test_parses_demo_package` — 17 строк; позиция 13: `quantity == 160`,
    `marks == (("П1", 96), ("П2", 24), ("РС1", 40))`; позиция 6: `length_mm == 12_300`;
  - `test_skips_title_block_blank_rows_and_total` — пустая строка между данными и строка «Итого» не дают ни строки,
    ни ошибки;
  - `test_numbers_as_text` — «5 980» и «110,03» читаются как `5980` и `Decimal("110.03")`;
  - `test_row_errors_carry_row_numbers` — по одной строке на код: нет шапки → `header_missing` (row 0);
    позиция не целое → `bad_position`; пустой профиль → `profile_missing`; пустая сталь → `steel_missing`; длина 0 или
    дробная → `bad_length`; количество 0 → `bad_quantity`; масса ≤ 0 → `bad_weight`; повтор позиции →
    `duplicate_position`; сумма марок ≠ количеству (когда марки заданы) → `marks_mismatch`; все ошибки собираются
    за один проход, `row` — номер строки листа с 1;
  - `test_not_xlsx_refused` — имя `p.csv` → `PartsImportError`, код строки `unsupported_format`.
- [ ] **Step 3:** прогнать оба файла — падают (модулей нет).
- [ ] **Step 4: Реализация.** Шапка таблицы — первая строка, чья первая ячейка «Позиция» (сравнение без регистра и
  пробелов); колонки ищутся по именам шапки демо-пакета: «Позиция», «Профиль», «ГОСТ профиля», «Марка стали»,
  «Длина, мм», «Кол-во», «Масса детали, кг», «Отправочные марки» (последняя необязательна). Марки — «К1 (14); ФС1 (7)».
  Разбор чисел — как `_number` в `estimate_table.py`.
- [ ] **Step 5:** оба файла зелёные; `uv run pytest -q` зелёный.
- [ ] **Step 6: Commit** `feat(plan10): модель раскроя, правила материалов, разбор ведомости деталей, сводная ведомость`.

### Task 3: Проверка карты реза и быстрая раскладка

**Files:**
- Create: `src/bulat/cutting/layout.py`, `src/bulat/cutting/heuristic.py`
- Test: `tests/test_cutting_layout.py`, `tests/test_cutting_heuristic.py`

**Interfaces:**
- Consumes: `Rule`, `Demand` (задача 2).
- Produces (`bulat.cutting.layout`):
  - `Piece(position: int, length_mm: int, part: int)` — `part`: 0 — деталь целиком, 1 и 2 — части детали со стыком;
  - `Bar(stock_mm: int, pieces: tuple[Piece, ...])`;
  - `GroupPlan(bars: tuple[Bar, ...], uncuttable: tuple[int, ...], method: str, lower_bound_bars: int)` — `method` ∈
    `"optimal" | "improved" | "heuristic"`; `uncuttable` — позиции деталей;
  - `remnant_mm(bar: Bar, rule: Rule) -> int` = `max(0, usable − Σ кусков − kerf × n)`;
  - `splices(plan: GroupPlan) -> int` — число кусков с `part == 1`;
  - `purchased_mm(plan: GroupPlan) -> int` — Σ `stock_mm`;
  - `violations(plan: GroupPlan, demand: Sequence[Demand], rule: Rule, *, allow_splice: bool) -> list[str]` — пустой
    список = карта верна. Коды: `bar_overfilled` (Σ кусков + kerf × (n − 1) > usable), `unknown_stock`,
    `part_count_mismatch` (деталь разложена не `quantity` раз и не в `uncuttable`), `fragment_sum_mismatch` (части 1 и
    2 не дают длину детали или идут не парой), `fragment_too_short` (< `min_piece_mm`), `splice_not_allowed`
    (`max_splices == 0`, либо `allow_splice` ложно и деталь входит в хлыст целиком), `empty_bar`.
  - `better(a: GroupPlan, b: GroupPlan) -> bool` — `a` строго лучше: меньше `uncuttable`, затем меньше
    `purchased_mm`, затем меньше `splices`.
- Produces (`bulat.cutting.heuristic`): `pack(demand: Sequence[Demand], rule: Rule, *, allow_splice: bool) ->
  GroupPlan` — `method == "heuristic"`, `lower_bound_bars = ceil(Σ длин раскраиваемых деталей / max usable)`.

- [ ] **Step 1: Тесты** `tests/test_cutting_layout.py` (правило по умолчанию в файле: `Rule(kerf_mm=3,
  min_piece_mm=500)`):
  - `test_two_pieces_fit_with_one_kerf` — хлыст 12000, куски 5980 + 5980: нарушений нет, `remnant_mm == 34`;
  - `test_two_pieces_overfill_by_kerf` — 6020 + 5980 → `["bar_overfilled"]`;
  - `test_piece_equal_to_usable_fits` — один кусок 12000 при `kerf_mm=3`: нарушений нет, остаток 0;
  - `test_end_trim_reduces_usable` — `end_trim_mm=50`, кусок 11960 → `bar_overfilled`;
  - по тесту на каждый остальной код из списка `violations`;
  - `test_better_orders_by_uncuttable_then_length_then_splices`.
- [ ] **Step 2: Тесты** `tests/test_cutting_heuristic.py`:
  - `test_demo_channel_without_splices` — 48 × 5980 и 12 × 6020, `Rule(kerf_mm=3, min_piece_mm=500)`,
    `allow_splice=False` → 36 хлыстов, стыков 0, нарушений нет;
  - `test_long_part_is_spliced_even_without_allow` — деталь 12300 → две части в разных хлыстах, обе ≥ 500;
  - `test_long_part_with_tight_min_piece` — хлыст 12000, kerf 0, деталь 12100, `min_piece_mm=600` → раскроена (например
    11500 + 600), не `uncuttable`;
  - `test_splice_forbidden_marks_uncuttable` — `max_splices=0`, детали 12300 и 5000 → `uncuttable == (позиция
    12300,)`, 5000 разложена;
  - `test_part_longer_than_two_bars_is_uncuttable` — деталь 25000;
  - `test_picks_shorter_stock` — `stock_lengths_mm=(12000, 6000)`, одна деталь 5000 → один хлыст 6000;
  - `test_allow_splice_never_worse` — на демо-швеллере `pack(allow_splice=True)` не хуже по `better`, чем без стыков;
  - `test_random_instances_are_valid` — 50 наборов от `random.Random(n)`: 1–40 позиций, длины 300–13000, количества
    1–30, оба значения `allow_splice` → `violations == []`.
- [ ] **Step 3:** прогнать — падают.
- [ ] **Step 4: Реализация.** `pack`: детали длиннее максимальной полезной длины делятся на две части (выбор длин —
  любой, проходящий правило; нет такого — `uncuttable`); куски раскладываются по убыванию длины в первый хлыст, куда
  входят; новый хлыст — самая короткая длина из правила, в которую кусок входит. При `allow_splice=True` — затем
  проход, заполняющий остатки частями ещё не разложенных или стоящих в последних хлыстах деталей; если итог не лучше
  раскладки без стыков, вернуть раскладку без стыков.
- [ ] **Step 5:** оба файла зелёные; `uv run pytest -q` зелёный.
- [ ] **Step 6: Commit** `feat(plan10): проверка карты реза и быстрая раскладка проката`.

### Task 4: Улучшение CP-SAT

**Files:**
- Create: `src/bulat/cutting/optimize.py`
- Test: `tests/test_cutting_optimize.py`

**Interfaces:**
- Consumes: `pack`, `GroupPlan`, `violations`, `better`, `purchased_mm`, `splices` (задача 3).
- Produces: `improve(demand: Sequence[Demand], rule: Rule, *, allow_splice: bool, start: GroupPlan,
  seconds: float) -> GroupPlan`; константа `MAX_EXACT_PIECES: int` — группа с большим числом кусков возвращает `start`
  без запуска решателя.

**Контракт `improve`:**
- цель — минимум `purchased_mm`, при равенстве — минимум `splices`; `uncuttable` берётся из `start` и не меняется;
- `seconds <= 0` или кусков больше `MAX_EXACT_PIECES` → `start` (метод «heuristic»);
- решатель доказал оптимум → `method == "optimal"`; нашёл строго лучше `start`, но не доказал → `"improved"`; иначе →
  `start` как есть;
- возвращаемый план проходит `violations`; если план решателя её не проходит — возвращается `start` (и это ошибка
  реализации, которую ловит тест случайных наборов);
- решатель получает `start` подсказкой и число хлыстов `start` верхней границей; параметры — `max_time_in_seconds =
  seconds`, `num_search_workers = 1` (воспроизводимость), фиксированный `random_seed`;
- `lower_bound_bars` — как у `start`.

- [ ] **Step 1: Тесты** `tests/test_cutting_optimize.py`:
  - `test_beats_first_fit_decreasing` — хлыст 6100, kerf 0, длины 4400, 2400, 2400, 2200, 2100, 1700, 800, 800, 600,
    600 (по одной): `pack` даёт 4 хлыста, `improve(seconds=10)` — 3, `method == "optimal"`;
  - `test_splice_saves_a_bar` — хлыст 12000, kerf 0, `min_piece_mm=500`, 3 × 7000: без стыков 3 хлыста; со стыками 2
    хлыста и 1 стык;
  - `test_equal_length_prefers_fewer_splices` — хлыст 12000, kerf 0, 2 × 6000 при `allow_splice=True` → 1 хлыст,
    стыков 0;
  - `test_mixed_stock_minimises_length` — `stock_lengths_mm=(12000, 6000)`, kerf 0, детали 5000 и 7000 → 12000 мм
    закупки (один хлыст 12000), не 18000;
  - `test_demo_channel_with_splices` — демо-швеллер, `Rule(kerf_mm=3, min_piece_mm=500)`, `seconds=10`: хлыстов
    от 30 до 35 включительно, нарушений нет;
  - `test_zero_budget_returns_start` — `seconds=0` → тот же объект `start`;
  - `test_oversized_group_returns_start` — `MAX_EXACT_PIECES + 1` кусков → `start`, решатель не вызывается
    (monkeypatch `cp_model.CpSolver` на заглушку, которая падает);
  - `test_never_worse_and_valid_on_random` — 30 наборов от `random.Random(n)` (до 12 позиций, количества до 6), оба
    значения `allow_splice`, `seconds=2`: `violations == []`, `not better(start, result)`.
- [ ] **Step 2:** прогнать — падают.
- [ ] **Step 3: Реализация.** Формулировка модели — за исполнителем (спека §9). Обязательное: одинаковые детали —
  целочисленными количествами, а не булевой переменной на штуку; длины хлыстов — выбор на хлыст; части детали — целые
  мм в пределах `[min_piece_mm, usable]`.
- [ ] **Step 4:** файл зелёный; `uv run pytest -q` зелёный.
- [ ] **Step 5: Commit** `feat(plan10): улучшение раскладки проката решателем CP-SAT`.

### Task 5: План раскроя заказа — варианты, итоги, стоимость, рекомендация

**Files:**
- Create: `src/bulat/cutting/plan.py`
- Modify: `src/bulat/cutting/__init__.py` (экспорт `plan_cutting`, `CuttingPlan`, `Rules`, `Rule`, `PartLine`)
- Modify: `src/bulat/demo/kmd_package.py` (функция `demo_rules()`)
- Test: `tests/test_cutting_plan.py`

**Interfaces:**
- Consumes: `summarize`, `kg_per_mm`, `pack`, `improve`, `violations`, `better`, `remnant_mm`, `splices`,
  `purchased_mm`, `Rules`.
- Produces (`bulat.cutting.plan`, dataclass `frozen=True`):
  - `GroupResult(group: str, standard: str, steel: str, plan: GroupPlan, bars_by_stock: Mapping[int, int],
    net_kg: Decimal, purchased_kg: Decimal, waste_kg: Decimal, splices: int, cost: Decimal | None)`;
  - `Variant(key: str, groups: tuple[GroupResult, ...], net_kg: Decimal, purchased_kg: Decimal, waste_kg: Decimal,
    waste_pct: Decimal, splices: int, plate_kg: Decimal, cost: Decimal | None, cost_complete: bool,
    uncuttable: tuple[int, ...])` — `key` ∈ `"no_splice" | "splice"`;
  - `FlatEstimate(rolled_kg: Decimal, plate_kg: Decimal, cost: Decimal | None)`;
  - `CuttingPlan(summary: tuple[GroupSummary, ...], variants: tuple[Variant, Variant], flat: FlatEstimate,
    recommended: str | None, recommended_by: str)` — `recommended_by` ∈ `"cost" | "mass" | "none"`;
  - `plan_cutting(parts: Sequence[PartLine], rules: Rules, *, budget_seconds: float = 20.0,
    clock: Callable[[], float] = time.monotonic) -> CuttingPlan`.
- Produces (`bulat.demo.kmd_package`): `demo_rules() -> Rules` — вымышленные значения: default — хлыст 12000, рез 3,
  торцовка 0, стыков 1, минимальная часть 500, цена 90 000 за тонну, `flat_allowance` 0.03, `splice_price` 1500;
  `("Труба 80x80x4", None)` — хлысты (12000, 6000), минимальная часть 400; `("Труба 140x140x5", "С355")` — минимальная
  часть 700, цена 105 000; `("Лист 20", "С355")` — цена 98 000; прочие поля — как у default.

**Правила расчёта (спека §4.4):**
- массы округляются до 0,01 кг один раз — в итогах группы; `waste_kg = purchased_kg − net_kg` раскроенных деталей;
  `waste_pct = waste_kg / purchased_kg × 100`, до 0,1; при `purchased_kg == 0` — 0;
- `purchased_kg` группы = `purchased_mm × kg_per_mm`; детали из `uncuttable` в `net_kg` варианта не входят;
- лист: `plate_kg` = Σ чистой массы листа × (1 + `flat_allowance`), одинаков в обоих вариантах; цена — по правилу
  группы «Лист t» и стали;
- `cost` группы = `purchased_kg / 1000 × price_per_tonne`; варианта = Σ групп + лист + `splices × splice_price`;
  нет цены хотя бы у одной группы или листа → `cost_complete = False`, `cost` — сумма по тому, что с ценой;
- `flat`: `rolled_kg` = чистая масса проката × (1 + `flat_allowance`); `cost` — по тем же ценам, `None`, если нет ни
  одной цены;
- рекомендация: варианты с `uncuttable` не рассматриваются; оба такие → `recommended = None`, `"none"`; у обоих
  `cost_complete` → дешевле по `cost` (`"cost"`), иначе — меньше `purchased_kg` (`"mass"`); равенство → `"no_splice"`;
- бюджет: делится между парами (группа, вариант) пропорционально числу кусков; не израсходованное переходит
  следующим; время берётся из `clock`; когда бюджет исчерпан, остальные группы идут с `seconds=0`;
- вариант «со стыками» по каждой группе не хуже «без стыков»: если хуже по `better` — берётся план «без стыков»;
- каждая группа перед выдачей проходит `violations`; нарушение — `RuntimeError("cutting_layout_invalid")`.

- [ ] **Step 1: Тесты** `tests/test_cutting_plan.py` (вход — демо-пакет и `demo_rules()`, `budget_seconds=20`,
  фикстура уровня модуля — план считается один раз):
  - `test_every_part_is_cut_once` — по каждой группе обоих вариантов `violations == []`; `uncuttable == ()`;
  - `test_long_part_spliced_in_both_variants` — позиция 6 (12300 мм) в обоих вариантах идёт частями 1 и 2, 7 пар;
  - `test_channel_group` — «Швеллер 20П»: «без стыков» — 36 хлыстов 12000; «со стыками» — не больше 35;
  - `test_splice_variant_never_buys_more` — `purchased_kg` «со стыками» ≤ «без стыков» по каждой группе и в сумме;
  - `test_totals_add_up` — `net_kg` варианта == сумме `net_kg` проката из `summary`; `purchased_kg − net_kg ==
    waste_kg`; `plate_kg` == чистая масса листа × 1.03, до 0,01;
  - `test_tube_80_uses_short_stock_when_cheaper` — у «Труба 80x80x4» в `bars_by_stock` только длины 12000 и 6000;
    `purchased_mm` не больше, чем при правиле с одним хлыстом 12000;
  - `test_cost_and_flat_estimate` — `cost_complete` истинно у обоих; `flat.rolled_kg ==` чистая масса проката × 1.03;
    `recommended_by == "cost"`, `recommended` — ключ варианта с меньшим `cost`;
  - `test_splices_forbidden` — правила с `max_splices=0` в default и без правила трубы 140: `uncuttable == (6,)` в
    обоих вариантах, `recommended is None`, остальные группы посчитаны;
  - `test_no_prices_recommends_by_mass` — правила без цен: `cost is None`, `cost_complete` ложно,
    `recommended_by == "mass"`;
  - `test_zero_budget_is_heuristic` — `budget_seconds=0`: все `method == "heuristic"`, план верен;
  - `test_budget_is_respected` — `clock` — счётчик, прибавляющий 1.0 за вызов, `budget_seconds=3`: в `improve`
    (monkeypatch) ни разу не передано `seconds` больше оставшегося бюджета, после исчерпания — только 0;
  - `test_two_steels_do_not_share_bars` — две детали одного профиля в С255 и С355 по 5000 → две группы, два хлыста;
  - `test_demo_rules_are_valid` — `demo_rules()` проходит те же проверки, что `rules_from_json`.
- [ ] **Step 2:** прогнать — падают.
- [ ] **Step 3: Реализация** по правилам выше.
- [ ] **Step 4:** файл зелёный; `uv run pytest -q` зелёный.
- [ ] **Step 5: Commit** `feat(plan10): план раскроя заказа — два варианта, итоги, стоимость, рекомендация`.

### Task 6: Команда `bulat cutting plan`, большой набор, документы

**Files:**
- Create: `src/bulat/cutting/report.py`
- Modify: `src/bulat/cli.py`, `README.md`, `BACKLOG.md`
- Test: `tests/test_cutting_cli.py`, `tests/test_cutting_scale.py`

**Interfaces:**
- Consumes: `parse_parts_table`, `rules_from_json`, `demo_rules`, `plan_cutting`, `CuttingPlan`.
- Produces: `render_report(plan: CuttingPlan) -> str` (текст) и `plan_to_json(plan: CuttingPlan) -> dict` (план 11
  хранит этот вид); команда `bulat cutting plan --parts FILE [--rules FILE | --demo-rules] [--budget SECONDS]
  [--json]`. Без `--rules` и `--demo-rules` — `Rules()`. База не нужна (ветка до проверки `BULAT_DATABASE_URL`).
  Бюджет по умолчанию — `BULAT_CUTTING_BUDGET_SECONDS`, иначе 20; значение ≤ 0 в переменной или не число — rc 2,
  `cutting_budget_invalid` в stderr; `--budget 0` допустим.

**Текст отчёта** (`render_report`), разделы по порядку: «Сводная ведомость» (группа, сталь, деталей, м, кг);
«Варианты» (по строке на вариант: хлыстов, к закупке кг, отход кг и %, стыков, стоимость или «—», пометка
«рекомендуется» и чем — по стоимости или по массе; «цены заданы не для всех профилей», если `cost_complete` ложно);
«Плоская оценка N %» (кг и стоимость); «Не раскраивается» (позиции; раздел есть только при непустом списке); «Карта
реза» рекомендуемого варианта (если рекомендации нет — «без стыков»): по группе — метод словами («оптимум доказан»,
«улучшено за отведённое время», «быстрая раскладка»), нижняя граница хлыстов, затем одинаковые хлысты одной строкой
`×N  12000: 5980 + 5980 | остаток 34`, часть детали — `5400·ч.1 (поз. 12)`.

- [ ] **Step 1: Тесты** `tests/test_cutting_cli.py`:
  - `test_cli_prints_report_for_demo_package` — пакет из `bulat demo kmd-package` во временный каталог,
    `main(["cutting", "plan", "--parts", файл, "--demo-rules", "--budget", "5"]) == 0`; в stdout есть «Сводная
    ведомость», «Варианты», «Плоская оценка 3 %», «Карта реза», «Швеллер 20П», строка с «×» и «остаток»;
  - `test_cli_json_matches_plan` — `--json`: stdout — JSON; `variants` длины 2, ключи `no_splice` и `splice`; у
    каждого `groups[*].bars[*].pieces[*]` поля `position`, `length_mm`, `part`; `recommended`; все числа масс и денег
    — строки десятичных;
  - `test_cli_bad_table_lists_row_errors` — таблица с длиной 0 в одной строке → rc 2, stderr содержит
    `parts_import_error` и `bad_length` с номером строки; stdout пуст;
  - `test_cli_missing_file_and_bad_rules` — нет файла → rc 2 `parts_file_missing`; `--rules` с `kerf_mm: -1` → rc 2
    `rules_invalid`;
  - `test_cli_budget_env` — `BULAT_CUTTING_BUDGET_SECONDS=abc` → rc 2 `cutting_budget_invalid`;
  - `test_cli_works_without_database_url` — переменная `BULAT_DATABASE_URL` снята → rc 0;
  - `test_report_marks_uncuttable_and_method` — план с `max_splices=0`: раздел «Не раскраивается» с позицией 6;
    план с `budget_seconds=0`: «быстрая раскладка».
- [ ] **Step 2: Тест** `tests/test_cutting_scale.py::test_large_order_within_budget` — набор от `random.Random(10)`:
  40 групп (профиль `П{n}`), в группе 15 разных длин 400–11800 мм кратно 10, количества подобраны так, чтобы всего
  было 20 000 деталей; правило `Rule(kerf_mm=3, min_piece_mm=500)`; бюджет — `float(os.environ.get(
  "BULAT_CUTTING_BENCH_BUDGET", "5"))`. Проверки: время `plan_cutting` ≤ бюджет + 40 с; у каждой группы `method` из
  трёх допустимых; `violations == []` по всем группам обоих вариантов; `uncuttable == ()`.
- [ ] **Step 3:** прогнать — падают.
- [ ] **Step 4: Реализация** `report.py` и ветки `cutting` в `cli.py`.
- [ ] **Step 5: Документы.** `README.md` — абзац о команде рядом с `demo kmd-package` (вход, ключи, что печатает, что
  база не нужна, `BULAT_CUTTING_BUDGET_SECONDS`). `BACKLOG.md` — строка плана 10 в таблице планов и раздел «Долг плана
  10» с тем, что отложено спекой (§10 открытые вопросы) и найдено по ходу.
- [ ] **Step 6:** `uv run pytest -q`, `npm --prefix web test`, `npm --prefix web run typecheck`,
  `npm --prefix web run build` — зелёные.
- [ ] **Step 7: Commit** `feat(plan10): команда bulat cutting plan, отчёт и JSON плана, проверка на 20 000 деталей`.

---

## Приёмка плана 10 (контроллер, после слияния задач)

Пункты §8 спеки → чем закрыты:

| П. | Чем проверяется |
|---|---|
| 1 | `test_every_part_is_cut_once`, `tests/test_cutting_layout.py`; проверка — `layout.violations`, не решатель |
| 2 | `fragment_too_short`, `fragment_sum_mismatch`, `splice_not_allowed` в `violations`; случайные наборы задач 3 и 4 |
| 3 | `test_long_part_spliced_in_both_variants` |
| 4 | `test_splice_variant_never_buys_more`, `test_never_worse_and_valid_on_random` |
| 5 | `test_splices_forbidden`, `test_report_marks_uncuttable_and_method` |
| 6 | `test_large_order_within_budget`; контроллер один раз гоняет его с `BULAT_CUTTING_BENCH_BUDGET=20` и пишет время |
| 7 | `tests/test_licenses.py`, `docs/sbom.md` из задачи 1 |

Контроллер запускает `bulat cutting plan` на демо-пакете с `--demo-rules`, читает отчёт глазами и кладёт его и замер
п. 6 в `docs/superpowers/reviews/plan10/acceptance.md`.
