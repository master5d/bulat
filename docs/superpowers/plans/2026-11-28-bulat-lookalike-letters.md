# План 19. Латинские двойники кириллицы

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** если латинская «C» стоит на месте кириллической «С» (или наоборот), это больше не меняет ни цену, ни
сведение деталей, ни проверку повтора марки. Расхождение в написании видно на сверке мягкой пометкой.

**Architecture:** чистая функция `lookalike_key` в новом модуле `bulat.text_keys` даёт ключ сравнения. Ключ
используется в трёх местах: в `Rules.rule_for` (правила раскроя и цены), в ключе сведения `_part_key` и в счётчике
марок разбора. Хранимые значения не переписываются. Новая не блокирующая пометка `lookalike_letters` считается в
`intake_flags`.

**Tech Stack:** Python 3.12, стандартный `unicodedata`; новых зависимостей и миграций нет.

**Spec:** `docs/superpowers/specs/2026-11-28-bulat-lookalike-letters-design.md`.

## Global Constraints

- Данные только вымышленные; ИНН демо — с 00.
- Новых зависимостей нет. Таблица двойников — своя, не копия `confusables.txt`.
- Хранимые значения (строки разбора, `inquiry_parts`, правила цеха) не переписываются. Ключ нужен только для сравнения.
- `PartLine`, `inquiry_parts`, отпечаток ведомости, форма ответа API разбора (кроме нового кода пометки) не меняются.
- Цифры ключ не трогает: `С255` ≠ `С2S5`, `0` ≠ `О`.
- Пометка `lookalike_letters` не блокирует приём.
- LLM — только через шлюз по именам пулов. Код плана модель не зовёт; меняется только текст `INTAKE_VISION_PROMPT`.
- Тесты Python гоняются только на Linux-узле через `remote.sh` рабочего каталога SDD. Исполнитель не коммитит,
  индексирует файлы поимённо; коммитит контроллер.

## Решения плана

- Номер 19 берёт этот план; экран загрузки, сверки и приёма сдвигается на план 20. Экранный план ещё не написан.
- Отказ от правил-двойников действует только при сохранении (`set_material_rules`). Чтение уже сохранённых правил
  двойников терпит: такие ключи ищутся только точно, без ключа двойников.
- Пометка ставится на строку без указания поля: форма `Flag` не меняется.

## Форма ключа

`lookalike_key(text)`: NFKC → удалить `U+00AD`, `U+200B`, `U+200C`, `U+200D`, `U+2060`, `U+FEFF`, `U+FE00…U+FE0F` →
`casefold()` → пробельные последовательности в один пробел, `strip()` → посимвольная замена по
`LOOKALIKE_LATIN = {"a": "а", "c": "с", "e": "е", "o": "о", "p": "р", "x": "х", "y": "у", "k": "к", "m": "м",
"t": "т", "b": "в", "h": "н", "×": "х"}`.

## Review Focus

1. В базе уже лежат правила с двойниками (`С255` и `C255` в одной группе). `material_rules()` не падает, точный
   поиск даёт своё правило каждому написанию, третье написание (`c255`) получает правило группы. Тест — задача 2.
2. Пустые и отсутствующие поля (`""`, `None`, только цифры): ключ и пометки не падают, такие значения пометку
   не дают. Тест — задачи 1 и 3.
3. Законная латиница без двойника в разборе (`S235JR`, `AISI 304`, `I20Б1`) не даёт ни пометки, ни слияния.
   Тест — задача 3.
4. Профиль `-10x200`, `-10×200` и `-10х200` в одном разборе: одна позиция, сумма количеств верна, пометка мягкая,
   предел `quantity_too_large` считается по общей сумме. Тест — задача 3.
5. Исключённые строки и таблицы в поиске двойников не участвуют. Тест — задача 3.

---

### Task 1: ключ двойников

**Files:**
- Create: `src/bulat/text_keys.py`
- Test: `tests/test_text_keys.py`

**Interfaces:**
- Produces: `LOOKALIKE_LATIN: Mapping[str, str]`; `lookalike_key(text: str) -> str`;
  `has_mixed_word(text: str) -> bool`. Слово — последовательность по `re.findall(r"[^\W_]+", text)`; оно смешанное,
  если в нём есть кириллическая буква (`unicodedata.name(ch).startswith("CYRILLIC")`) и латинская буква, у которой
  `ch.casefold()` есть в `LOOKALIKE_LATIN`.

- [ ] **Step 1: тесты**

```python
@pytest.mark.parametrize("a, b", [
    ("C255", "С255"), ("-10x200", "-10×200"), ("-10x200", "-10х200"), ("12X18H10T", "12Х18Н10Т"),
    ("ГOCT 8509", "ГОСТ 8509"), ("К1", "K1"), ("С2​55", "С255"), ("  С255 ", "с255"), ("Лист  10", "Лист 10"),
])
def test_same_key(a, b):
    assert lookalike_key(a) == lookalike_key(b)

@pytest.mark.parametrize("a, b", [("S235", "С235"), ("С255", "С2S5"), ("О1", "01"), ("I20Б1", "120Б1")])
def test_different_key(a, b):
    assert lookalike_key(a) != lookalike_key(b)

def test_empty():
    assert lookalike_key("") == ""

@pytest.mark.parametrize("text, mixed", [
    ("ГOCT 8509", True), ("09Г2C", True), ("С255", False), ("C255", False), ("S235JR", False),
    ("I20Б1", False), ("Уголок 50x5", False), ("", False), ("255", False),
])
def test_mixed_word(text, mixed):
    assert has_mixed_word(text) is mixed
```

- [ ] **Step 2:** прогон `remote.sh pytest -q tests/test_text_keys.py` — красный (модуля нет).
- [ ] **Step 3:** код `src/bulat/text_keys.py` по «Форме ключа».
- [ ] **Step 4:** прогон — зелёный.
- [ ] **Step 5:** проиндексировать поимённо; контроллер коммитит `feat(text): ключ латинских двойников кириллицы (план 19, задача 1)`.

### Task 2: правила цеха по ключу

**Files:**
- Modify: `src/bulat/cutting/model.py` (`Rules`, `rule_for`), `src/bulat/services/materials.py` (`set_material_rules`)
- Test: `tests/test_cutting_model.py`, `tests/test_material_rules.py`

**Interfaces:**
- Consumes: `lookalike_key` (задача 1).
- Produces: `Rules.rule_for(group, steel)` с порядком: точное `(group, steel)` → `(key(group), key(steel))` по
  индексу → точное `(group, None)` → `(key(group), None)` по индексу → `default`. Индекс строится один раз при
  создании `Rules` (поле `field(init=False, repr=False, compare=False)`), ключ индекса, на который приходятся два
  разных точных ключа, из индекса выбрасывается. `rules_have_twins(rules: Rules) -> bool` в
  `src/bulat/cutting/model.py`; `set_material_rules` при `True` поднимает тот же `MaterialRulesInvalid`, что и при
  неверном JSON.

- [ ] **Step 1: тесты** в `tests/test_cutting_model.py`:
  - `test_rule_for_latin_steel_finds_cyrillic_rule`: правило `("Труба 80x80x4", "С355")` →
    `rule_for("Труба 80x80x4", "C355")` возвращает его, а не правило группы;
  - `test_rule_for_group_key`: `rule_for("Труба 80х80х4", "С355")` (кириллические «х») → то же правило;
  - `test_rule_for_group_only_by_key`: правило `("Лист 10", None)` → `rule_for("Лиcт 10", "С255")` (латинская «c»
    в группе) → правило группы, а не `default`;
  - `test_stored_twins_are_tolerated` (Review Focus 1): `rules_from_json` с `С255` и `C255` в одной группе не
    падает; `rule_for` точного написания даёт своё правило; `rule_for(group, "c255")` → правило `(group, None)`;
  - `test_rules_have_twins`: `True` для пары выше, `False` для `С255`/`С355`.
  В `tests/test_material_rules.py`: `test_set_material_rules_rejects_twins` — сохранение пары двойников даёт тот же
  ответ, что существующий тест неверных правил (код и статус взять из него), правила в базе не меняются.
- [ ] **Step 2:** прицельный прогон — новые тесты красные.
- [ ] **Step 3:** код.
- [ ] **Step 4:** прогон `tests/test_cutting_model.py tests/test_material_rules.py tests/test_cutting_plan.py` — зелёный.
- [ ] **Step 5:** индекс поимённо; коммит контроллера `feat(cutting): правило раскроя и цена по ключу двойников (план 19, задача 2)`.

### Task 3: разбор — сведение, марки, пометка

**Files:**
- Modify: `src/bulat/intake/flags.py`, `src/bulat/intake/consolidate.py`
- Test: `tests/test_intake_flags.py`, `tests/test_intake_consolidate.py`

**Interfaces:**
- Consumes: `lookalike_key`, `has_mixed_word` (задача 1).
- Produces: `_part_key(part)` → `(key(profile), key(standard), key(steel), length_mm, weight_kg)`. Счётчик марок
  в `intake_flags` — по `lookalike_key(mark)`. Пометка `Flag("lookalike_letters", False, table_id, row_id, page)`
  на строку: среди включённых строк включённых таблиц `kind == "spec"` поле `profile`, `standard` или `steel`
  непусто и (`has_mixed_word(value)` или в разборе есть другое написание того же поля (после `strip()`) с тем же
  ключом). Пометка на таблицу (`row = None`): то же для `mark` среди включённых таблиц. Одна пометка на строку
  или таблицу, даже если совпало несколько полей. `consolidate` выводит в `PartLine` профиль, ГОСТ и сталь первой
  строки группы с `origin == "text"`, а без неё — первой строки группы.

- [ ] **Step 1: тесты** (данные разбора — тем же построителем, что существующие тесты этих файлов):
  - `test_vision_latin_steel_merges_with_text_row`: строка текста `С255` и подтверждённая строка зрения `C255` одной
    детали, у таблиц заданы марки и числа → одна позиция `PartLine` с `steel == "С255"` и суммой количеств;
    то же, когда строка зрения идёт первой — написание всё равно `С255`;
  - `test_twin_marks_are_repeated`: таблицы с марками `К1` и `K1` → `mark_repeated` (блокирующая) у обеих и
    `lookalike_letters` у обеих;
  - `test_lookalike_flag_on_mixed_word`: `standard = "ГOCT 8509"` → у строки `lookalike_letters`, `blocking` ложно,
    `consolidate` на таком разборе не поднимает `intake_blocked`;
  - `test_lookalike_flag_on_twin_spelling`: `C255` и `С255` в разных таблицах → пометка у обеих строк;
  - `test_no_flag_for_plain_latin` (Review Focus 3): `S235JR`, `AISI 304`, `I20Б1` без двойников → пометки нет,
    позиции не слиты;
  - `test_profile_x_variants` (Review Focus 4): `-10x200`, `-10×200`, `-10х200` → одна позиция, количество — сумма;
    `quantity_too_large` срабатывает, когда превышает только общая сумма трёх строк;
  - `test_excluded_rows_ignored` (Review Focus 5): двойник лежит в исключённой строке или исключённой таблице →
    пометки нет;
  - `test_empty_fields_no_flag` (Review Focus 2): пустые `profile`/`standard`, `steel = "255"` → `lookalike_letters` нет.
- [ ] **Step 2:** прицельный прогон — новые тесты красные.
- [ ] **Step 3:** код.
- [ ] **Step 4:** прогон `tests/test_intake_flags.py tests/test_intake_consolidate.py tests/test_inquiry_intake*.py`
  — зелёный.
- [ ] **Step 5:** индекс поимённо; коммит контроллера `feat(intake): сведение и марки по ключу двойников, пометка lookalike_letters (план 19, задача 3)`.

### Task 4: подсказка зрения, документы, полный прогон

**Files:**
- Modify: `src/bulat/dispatcher/prompts.py`, `README.md`, `BACKLOG.md`
- Create: `docs/superpowers/reviews/plan19/acceptance.md`

- [ ] **Step 1:** в `INTAKE_VISION_PROMPT` после фразы «Значения переписывай как написано…» вставить предложение:
  «Буквы переписывай тем алфавитом, что на картинке: марки стали и профили по ГОСТ пишутся кириллицей (С255,
  09Г2С), латиницу ставь, только если на картинке латиница (S235JR).» Тест равенства подсказки в
  `tests/test_dispatcher_intake.py` сравнивает с константой и не меняется.
- [ ] **Step 2:** `README.md`, раздел разбора проекта: ключ двойников (что склеивает, что нет), пометка
  `lookalike_letters` (когда ставится, не блокирует), отказ от правил-двойников при сохранении.
- [ ] **Step 3:** `BACKLOG.md`: строка 19 в таблице планов; «План 19 добавляет экран…» и «К плану 19» → план 20;
  пункт «Зрение подменяет кириллицу латиницей» в «Долге плана 18» — «закрыто планом 19»; раздел «Долг плана 19»:
  импорт деталей из Excel и сводка раскроя по заказу группируют по точной строке (цена верна, строк может быть
  две); тире и дефисы (`8509-93` / `8509–93`) ключ не склеивает; подмены `0`/`О`, `3`/`З` не ловятся; EN `C245` и
  ГОСТ `С245` дали бы одну цену.
- [ ] **Step 4:** полный прогон `remote.sh pytest -q` (в фоне). Зелёный — упали только 11 известных тестов базы.
- [ ] **Step 5 (контроллер):** живой прогон `tests/test_live_intake_acceptance.py` с пулами шлюза на Linux-узле,
  как в плане 18 (ключ по stdin во временный файл 600, удалить после). Записать в `acceptance.md`, вернула ли
  модель `С255` кириллицей после новой подсказки и сколько ячеек из 16 совпало. Если модель снова вернула латиницу,
  это не провал плана: защита — задачи 2 и 3.
- [ ] **Step 6:** индекс поимённо; коммит контроллера `docs(plan19): подсказка зрения, README, долг и приёмка (план 19, задача 4)`.
