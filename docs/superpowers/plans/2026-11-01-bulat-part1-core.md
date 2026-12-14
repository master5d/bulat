# Булат, часть 1, план 1 из 8: ядро — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** ядро Булата — репозиторий, модель цеха, заказы и сметы, отметки времени, себестоимость, смета/факт/прогноз
заказа и загрузка участков на PostgreSQL, журнал только на дописывание, HTTP API и засев демо-цеха одной командой.

**Architecture:** чистые расчётные модули (`workcal`, `costing`, `economics`, `timeclock`, `load`) работают на
неизменяемых dataclass без БД. Хранение — SQLAlchemy 2 + Alembic на PostgreSQL 16. Каждое изменение строк пишет в
журнал слушатель `before_flush`, а саму таблицу журнала защищает триггер. Сервисы читают БД, зовут чистые расчёты,
FastAPI отдаёт JSON. Всё страновое лежит за интерфейсом `CountryPackage`.

**Tech Stack:** Python 3.12, uv, SQLAlchemy 2, Alembic, psycopg 3, FastAPI, pytest, pgserver 0.1.4 (встроенный
PostgreSQL 16.2 для тестов, проверен на этой машине 2026-11-01), openpyxl.

**Spec:** `docs/superpowers/specs/2026-11-01-bulat-design.md`. До задачи 1 дизайн и этот план лежат в
`<scratch>/bulat-design\`;
задача 1 переносит их в репозиторий.

## Место плана в части 1

Часть 1 дизайна (§7) разбита на восемь планов [агент]. Каждый даёт работающее и проверяемое ПО. Следующий план
пишется, когда принят предыдущий: его интерфейсы берутся из готового кода, а не из догадок. Порядок — по §10 п. 0:
«Внутри части 1 сначала строятся ядро и демо-цех, российские адаптеры — последними». ИНН и КПП — часть российского
пакета, но не адаптер: проверка реквизитов нужна ядру с первой миграции, поэтому она в этом плане.

| План | Что даёт | Пункты приёмки §7.8 |
|---|---|---|
| **1. Ядро (этот)** | модель цеха, заказы и сметы, отметки, себестоимость, смета/факт/прогноз, загрузка, журнал, API, демо-цех | 2, 3 (сервер), 5 (журнал), 7 (демо-данные) |
| 2. Деньги | счета юрлиц, операции по счетам без привязки к формату банка, журнал кассы, внутренние переводы, разнесение правилами, свой список счетов клиентам, прибыль месяца и база | 1, 6 (правила), 9 |
| 3. Решения и автономия | пользователи и роли, реестр действий, очередь решений, список «никогда» на сервере, MCP-сервер, тест на подложенный вход | 4, 5 |
| 4. Агент-диспетчер (узкий конвейер) | разнесение остатка через шлюз, черновики счетов, напоминания, утренняя сводка | 6 |
| 5. Веб-кабина | «Утро», заказы с графиком и полосами денег, решения, деньги, настройки; DesOps, i18n | 1, 2 (экран) |
| 6. Приложение рабочего | PWA, QR и ПИН, офлайн-очередь, режим мастера, сводка рабочего, маршрутный лист A4 с QR | 3 |
| 7. Поставка демо-цеха | Docker Compose одной командой на чистую ВМ, бэкап | 7 |
| 8. Российские адаптеры | импорт «Клиент-банк» (`kl_to_1c.txt`), адаптер Эльбы на заглушке по опубликованной спецификации OpenAPI | 6 (выписка «Клиент-банк»), 8 |

## Global Constraints

- Стек: «Python 3.12+, FastAPI, PostgreSQL 16+, SQLAlchemy и Alembic» (§10 п. 1). Python закреплён на 3.12: у
  pgserver нет колёс для 3.13.
- «Журнал только дописывается» (§10 п. 2). В нём: «кто (агент или человек), что, было и стало, почему (кратко), из
  какого документа» (§5).
- «Всё страновое лежит за интерфейсом «страновой пакет»» (§10 п. 0): ИНН, КПП и прочее российское — только в
  `src/bulat/country/ru.py`.
- Лицензии (§11): «разрешены MIT, Apache-2.0, BSD, LGPL как библиотека; GPL и AGPL внутрь не берём». SBOM с первого
  дня — `docs/sbom.md`. После любого `uv add` выполнить `uv run bulat sbom --write`, иначе упадёт `test_sbom_is_current`.
- Clean-room (§11): тексты, экраны и названия функций Monograph (Money Gantt и др.) не берём.
- Правовая граница (баннер дизайна): в цех в РФ ничего не передаётся; данные только вымышленные; ИНН в демо
  начинаются с «00» (налогового органа с таким кодом нет).
- Персональные данные (§11): «ФИО, табельный номер, часы, наряды; паспорта и здоровье не собирать»; «ФИО, табельные
  номера и часы не уходят иностранным сервисам (LLM-API, аналитика, трекинг ошибок)». Внешних сервисов в этом плане нет.
- Секреты — в env-файле установки, не в коде (§10). Адрес БД — переменная `BULAT_DATABASE_URL`.
- API этого плана без аутентификации (её даёт план 3): слушать только `127.0.0.1`.
- API отвечает машинными кодами ошибок (`{"error": "invalid_tax_id"}`), без русских текстов: строки интерфейса —
  забота кабины (i18n, план 5).
- Деньги, часы, количества — только `Decimal`. Округление до 0,01 (ROUND_HALF_UP) — только на выходе API (`money.q2`).
- Правила лаборатории: UTF-8 без BOM, концы строк LF; `git add` только поимённо; перед каждым коммитом — полный
  прогон `uv run pytest -q` из корня; коммит кончается строкой `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`;
  push — только по слову владельца.
- Исполнение (слово владельца 2026-11-01 «1 на кодексе и выжигай api credit»): задачи пишет Codex через обёртку
  делегации лаборатории, ревью — Claude через гейтвей на кредите Anthropic API. Сети у исполнителя нет: все зависимости
  плана ставит контроллер в задаче 1, команды uv исполнитель зовёт с `--offline`. Шаг «Коммит» исполнитель не
  выполняет: коммитит контроллер после приёмки, по списку файлов из отчёта.

## Review Focus

1. Заказ без факта: нет утверждённых отметок и затрат → `fact_total` = `null` («факта нет»), а не 0 и не маржа,
   равная цене (задачи 5, 11).
2. Повтор отправки отметки после офлайна: тот же UUID → одна строка и ответ 200 с той же записью; тот же UUID с
   другими данными → 409, исходная запись не меняется (задачи 9, 11).
3. Готовность у краёв: меньше 10 % → прогноз = большее из сметы и факта, а не факт ÷ 0,01; 100 % и больше без
   закрытия участка → прогноз = факт (задача 5).
4. Окладник без отметок или с переработкой: 0 часов → весь оклад в накладные, без деления на ноль; отмечено больше
   нормы → доли в сумме 1, в накладные 0 (задача 4).
5. Интервал через обед или через полночь: обед вычитается только в пересечении; через полночь — часы целиком, дата
   работы — дата начала; конец не позже начала → отказ (задачи 6, 9).

## Решения плана (дизайн их не фиксирует; строитель может предложить иначе — через контроллера)

- Плановая ставка участка — без начислений; смета и факт считаются одинаково: зарплата × (1 + начисления) + накладные
  (коэффициент × зарплата).
- Оклад: доля месяца = часы ÷ max(норма месяца, все отмеченные часы месяца); неотмеченное — в накладные (аналог F3/F5
  Monograph, где роль часов накладных играет неотмеченное время).
- В факт идут только утверждённые отметки; автоутверждение включается на участке.
- Готовность ниже `READINESS_FLOOR = 0.10` — прогноз = большее из сметы и факта. Готовность 1 и больше у незакрытого
  участка — прогноз = факт. Участок закрыт, а факта нет, — прогноз = смета, а не ноль.
- Сдельная расценка задаётся на участок (₽ за единицу участка, история с датой начала), а не на рабочего.
- В факт входят все четыре вида нетрудовых затрат. В §9 логистика есть в смете, но не названа в формуле факта; считаю
  это пропуском и логистику в факт включаю.
- Нетрудовые строки (материалы, покупные, субподряд, логистика): пока заказ открыт — прогноз = большее из сметы и
  факта по виду; закрыт — факт.
- Участок входит в план заказа не больше одного раза (`UNIQUE (order_id, section_id)`).
- Отметка по участку, которого нет в плане, — отдельная строка со сметой 0 и методом `unplanned`.
- Закрытый заказ не принимает правки плана и сметы и новые отметки, но принимает фактические затраты (поздние счета).

## Карта файлов

```
<корень репозитория>
  pyproject.toml  uv.lock  .python-version  .gitattributes  .gitignore  alembic.ini
  README.md  AGENTS.md  BACKLOG.md
  docs/superpowers/specs/2026-11-01-bulat-design.md
  docs/superpowers/plans/2026-11-01-bulat-part1-core.md
  docs/research/{A-monograph-reverse,B-market-similar-software,C-building-blocks-ru}.md
  docs/design/mockups/home-screen-v2.html
  docs/sbom.md
  migrations/{env.py,script.py.mako,versions/0001_core.py}
  src/bulat/
    __init__.py  py.typed  errors.py  money.py  domain.py  sbom.py  cli.py
    workcal.py  costing.py  economics.py  timeclock.py  load.py      # чистые расчёты
    country/__init__.py  country/ru.py                               # страновой пакет
    db/__init__.py  db/base.py  db/models.py  db/session.py          # хранение
    journal.py                                                       # журнал
    services/{__init__,settings,orders,time_entries,reports}.py
    api/{__init__,app,deps,schemas}.py  api/routers/{settings,orders,time_entries,reports}.py
    imports/{__init__,estimate_table}.py
    demo/{__init__,seed}.py
  tests/  conftest.py  factories.py  test_<модуль>.py
```

---

### Task 1: Репозиторий, инструменты, документы, тестовый PostgreSQL

**Files:**
- Create: каталог `<корень репозитория>`; через `uv init` — `pyproject.toml`, `.python-version`,
  `src/bulat/__init__.py`, `src/bulat/py.typed`; вручную — `.gitattributes`, `.gitignore`, `README.md`, `AGENTS.md`,
  `BACKLOG.md`, `tests/conftest.py`, `tests/test_smoke_pg.py`
- Copy: дизайн, этот план, рисерч A/B/C, набросок (шаг 4)
- Кто делает: шаги 1–4 и замену имени в наброске (первый пункт шага 5) — контроллер до запуска исполнителя: у Codex
  закрыта сеть, а обёртка делегации стартует только в существующем git-дереве. Исполнитель начинает с шага 5.

**Interfaces:**
- Produces: фикстуры `pg_server` (session, `pgserver.PostgresServer`), `database_url` (session, `str` со схемой
  `postgresql+psycopg://`, база `bulat_test`), `engine` (session, `sqlalchemy.Engine`).

- [ ] **Step 1: Каркас.** Создать `<корень репозитория>`. В нём выполнить
  `uv init --lib --name bulat --python 3.12 --vcs none --no-readme --no-workspace --author-from none`, затем
  `git init -b main`, пустой первый коммит на `main`, работа плана — в ветке `plan1-core`. В `src/bulat/__init__.py`
  оставить только `__version__ = "0.1.0"`.
- [ ] **Step 2: Зависимости — сразу все для плана** (у исполнителя сети нет): `uv add "sqlalchemy>=2.0"
  "alembic>=1.13" "psycopg[binary]>=3.2" tzdata packaging fastapi uvicorn openpyxl python-multipart` и
  `uv add --dev pytest "pgserver==0.1.4" httpx`. В `pyproject.toml` добавить `[tool.pytest.ini_options]` с
  `testpaths = ["tests"]`.
- [ ] **Step 3: Служебные файлы.**
  - `.gitattributes`: `* text=auto eol=lf` и `*.xlsx binary`.
  - `.gitignore`: `.venv/`, `__pycache__/`, `.pytest_cache/`, `*.egg-info/`, `.env`, `dist/`, `.superpowers/`.
- [ ] **Step 4: Перенести документы.** Корень временного каталога —
  `<scratch>/`.

  | Откуда (от корня временного каталога) | Куда (от корня репозитория) |
  |---|---|
  | `bulat-design\2026-11-01-bulat-design.md` | `docs/superpowers/specs/2026-11-01-bulat-design.md` |
  | `bulat-design\2026-11-01-bulat-part1-core-plan.md` | `docs/superpowers/plans/2026-11-01-bulat-part1-core.md` |
  | `bulat-research\A-monograph-reverse.md`, `B-market-similar-software.md`, `C-building-blocks-ru.md` | `docs/research/` |
  | `bulat-brainstorm\.superpowers\brainstorm\1085416-1793587842\content\home-screen-v2.html` | `docs/design/mockups/home-screen-v2.html` |

  Промежуточные файлы рисерча (`c-head.md`, `c-tail.md`, `part-*.md`, `repos1.tsv`) не переносить.
- [ ] **Step 5: Правки копий.**
  - Набросок: подпись владельца с реальным именем (строки 88, 158, 214 исходника) → `Владелец цеха`. Имя реального
    человека в репозиторий не идёт; замену делает контроллер до первого коммита, иначе имя осталось бы в истории git.
  - Дизайн, абзац статуса под заголовком → «Дата: 2026-11-01. Статус: **одобрен владельцем 2026-11-01**. Планы —
    `docs/superpowers/plans/`.»
  - Дизайн, §8: «`home-screen-v2.html` (временном каталоге сессии). В репозитории — `docs/design/mockups/`.» →
    «`docs/design/mockups/home-screen-v2.html`.»
  - Дизайн, §15: пути `bulat-research/` → `docs/research/`; «Все три лежат во временном каталоге сессии; в репозитории будут в
    `docs/research/`.» → «Все три — в `docs/research/`.»; «`home-screen-v2.html` (выбран вариант B)» →
    «`docs/design/mockups/home-screen-v2.html` (выбран вариант B)».

  Проверка (Git Bash): `grep -c "· владелец" docs/design/mockups/home-screen-v2.html` → 0, `grep -c "Владелец цеха"
  docs/design/mockups/home-screen-v2.html` → 3, `grep -rn "временный каталог" docs/superpowers/specs` ничего не печатает
  (код выхода 1). Сверено заранее: в дизайне и рисерче имени нет.
- [ ] **Step 6: Документы репозитория.**
  - `README.md` — 5–8 строк: что такое Булат, ссылка на дизайн, статус «часть 1, план 1», команда `uv run pytest -q`.
  - `AGENTS.md` — контракт проекта:
    1. правовая граница из баннера дизайна (варианты 1 и 3) дословно;
    2. «данные только вымышленные; ИНН демо — с 00»;
    3. правила лаборатории из общих правил агентов лаборатории действуют, особенно LLM только через шлюз LLM по алиасам пулов;
    4. лицензии и SBOM;
    5. clean-room;
    6. проверка — `uv run pytest -q` из корня, полный прогон, PostgreSQL поднимают сами тесты (pgserver);
    7. `git add` поимённо, push только по слову владельца.
  - `BACKLOG.md` — таблица планов 2–8 из раздела «Место плана в части 1» этого плана, статус «ждёт».
- [ ] **Step 7: Падающий тест.** `tests/test_smoke_pg.py`:

```python
from sqlalchemy import text

def test_postgres_is_16(engine):
    with engine.connect() as c:
        assert c.execute(text("select version()")).scalar_one().startswith("PostgreSQL 16")
```

- [ ] **Step 8: Прогнать.** `uv run pytest -q` → ERROR `fixture 'engine' not found`.
- [ ] **Step 9: Фикстуры в `tests/conftest.py`.**
  - `pg_server` = `pgserver.get_server(tmp_path_factory.mktemp("pgdata"), cleanup_mode="stop")`, после `yield` —
    `.cleanup()`.
  - `database_url`: `pg_server.psql("CREATE DATABASE bulat_test;")`, затем `pg_server.get_uri("bulat_test")` с заменой
    `postgresql://` на `postgresql+psycopg://`.
  - `engine` = `create_engine(database_url)`, после `yield` — `dispose()`.
- [ ] **Step 10: Прогнать.** `uv run pytest -q` → `1 passed`. Если pgserver не поднимается — СТОП, доложить
  контроллеру (запасной путь — бинарники PostgreSQL 16 под отдельным каталогом агента; решает контроллер).
- [ ] **Step 11: Коммит.**

```bash
git add pyproject.toml uv.lock .python-version .gitattributes .gitignore README.md AGENTS.md BACKLOG.md src/bulat/__init__.py src/bulat/py.typed tests/conftest.py tests/test_smoke_pg.py docs/superpowers/specs/2026-11-01-bulat-design.md docs/superpowers/plans/2026-11-01-bulat-part1-core.md docs/research/A-monograph-reverse.md docs/research/B-market-similar-software.md docs/research/C-building-blocks-ru.md docs/design/mockups/home-screen-v2.html
git commit -m "chore: репозиторий Булата — дизайн, рисерч, набросок, тестовый PostgreSQL"
```

---

### Task 2: Лицензии и SBOM

**Files:**
- Create: `src/bulat/sbom.py`, `src/bulat/cli.py`, `docs/sbom.md`, `tests/test_licenses.py`
- Modify: `pyproject.toml` (`[project.scripts] bulat = "bulat.cli:main"`; `packaging` поставлен в задаче 1)

**Interfaces:**
- Produces: `DistInfo(name: str, version: str, license: str)` (frozen dataclass);
  `runtime_distributions(root: str = "bulat") -> list[DistInfo]`; `is_denied(license: str) -> bool | None`;
  `render_sbom(dists: list[DistInfo]) -> str`; `bulat.cli.main(argv: list[str] | None = None) -> int` с подкомандой
  `sbom [--write]`. Следующие задачи добавляют подкоманды в `main`.

- [ ] **Step 1: Падающие тесты.** `tests/test_licenses.py`:

```python
from pathlib import Path
import pytest
from bulat.sbom import is_denied, render_sbom, runtime_distributions

@pytest.mark.parametrize("lic,expected", [
    ("MIT", False), ("Apache-2.0", False), ("BSD-3-Clause", False),
    ("LGPL-3.0-only", False), ("GNU Lesser General Public License v3 (LGPLv3)", False),
    ("GPL-3.0-only", True), ("AGPL-3.0-or-later", True),
    ("GNU General Public License v3 (GPLv3)", True), ("", None),
])
def test_is_denied(lic, expected):
    assert is_denied(lic) is expected

def test_runtime_closure_has_core_and_no_dev_tools():
    names = {d.name for d in runtime_distributions()}
    assert {"sqlalchemy", "alembic", "psycopg", "psycopg-binary"} <= names
    assert not names & {"pytest", "pgserver"}

# Пакеты без лицензии в метаданных: имя → лицензия, сверенная по репозиторию пакета (URL — в комментарии).
OVERRIDES: dict[str, str] = {}

def test_runtime_licenses_allowed():
    bad = [f"{d.name}=={d.version}: {OVERRIDES.get(d.name, d.license)!r}" for d in runtime_distributions()
           if is_denied(OVERRIDES.get(d.name, d.license)) is not False]
    assert not bad, "запрещённая или неизвестная лицензия: " + "; ".join(bad)

def test_sbom_is_current():
    sbom = Path(__file__).parents[1] / "docs" / "sbom.md"
    assert sbom.read_text(encoding="utf-8") == render_sbom(runtime_distributions())
```

- [ ] **Step 2: Прогнать.** `uv run pytest tests/test_licenses.py -q` → FAIL `ModuleNotFoundError: bulat.sbom`.
- [ ] **Step 3: Реализовать `sbom.py`.**
  - Обход зависимостей начинается с `importlib.metadata.requires("bulat")`. Каждая строка — `packaging.requirements.Requirement`.
  - Маркер оценивается с `{"extra": e}` для каждого запрошенного extra и с `{"extra": ""}`.
  - Имена приводятся через `packaging.utils.canonicalize_name`. Пакеты, которых нет в окружении (маркер платформы), пропускаются.
  - Лицензия берётся по первому найденному: `License-Expression`; первая строка `License`, если она короче 100 знаков; классификаторы `License :: …` через «; »; иначе пустая строка.
  - `is_denied`: пустая строка → `None`; GPL или AGPL (но не LGPL и не «Lesser») → `True`; иначе `False`.
  - `render_sbom`:
    - заголовок `# SBOM — зависимости времени выполнения`;
    - строка «Генерируется командой `uv run bulat sbom --write`. Не править руками.»;
    - таблица `| Пакет | Версия | Лицензия |` с сортировкой по имени.
- [ ] **Step 4: CLI.** `cli.main` на `argparse`: `sbom` печатает SBOM, `sbom --write` пишет `docs/sbom.md` в UTF-8 без
  BOM. Выполнить `uv run bulat sbom --write`.
- [ ] **Step 5: Прогнать.** `uv run pytest -q` → всё зелёное. Если какая-то лицензия неизвестна — сверить её по
  репозиторию пакета и внести в `OVERRIDES` с URL. Если лицензия запрещённая — СТОП, доложить.
- [ ] **Step 6: Коммит.** `git add pyproject.toml uv.lock src/bulat/sbom.py src/bulat/cli.py docs/sbom.md tests/test_licenses.py`;
  сообщение `feat(core): проверка лицензий и SBOM`.

---

### Task 3: Деньги, рабочий календарь, страновой пакет

**Files:**
- Create: `src/bulat/errors.py`, `src/bulat/money.py`, `src/bulat/workcal.py`, `src/bulat/country/__init__.py`,
  `src/bulat/country/ru.py`, `tests/test_money.py`, `tests/test_workcal.py`, `tests/test_country_ru.py`

**Interfaces:**
- Produces:
  - `errors.BulatError(Exception)`: у класса есть атрибуты `code: str` и `http_status: int = 422`, конструктор — `BulatError(detail: dict | None = None, *, code: str | None = None)`; `code` экземпляра перекрывает код класса (так устроены ошибки «код задаётся при вызове», например `InvalidState(code="entry_not_pending")`). Подклассы задаются там, где нужны. Здесь: `UnknownCountry` (`"unknown_country"`), `InvalidTaxId` (`"invalid_tax_id"`), `InvalidTaxBranchCode` (`"invalid_tax_branch_code"`).
  - `money.q2(value: Decimal) -> Decimal`.
  - `workcal.WorkCalendar(workdays: frozenset[int], holidays: frozenset[date])` — frozen dataclass, 0 = пн … 6 = вс.
  - Функции `workcal`:
    - `mask_to_workdays(mask: int) -> frozenset[int]`;
    - `workdays_to_mask(days: Iterable[int]) -> int`;
    - `is_working_day(cal, day) -> bool`;
    - `working_days(cal, start: date, end: date) -> list[date]` — включительно, при `start > end` пусто;
    - `month_norm_hours(cal, year: int, month: int, shift_hours: Decimal) -> Decimal`;
    - `capacity_hours(cal, day: date, people: int, shift_hours: Decimal) -> Decimal`.
  - `country.CountryPackage` (Protocol): `code: str`, `validate_tax_id(value: str) -> bool` (ИНН для РФ), `validate_tax_branch_code(value: str) -> bool` (КПП для РФ).
  - `country.get_package(code: str) -> CountryPackage`.
  - `country.ru.RU` (код `"ru"`) и `country.ru.complete_inn(head: str) -> str` — дописывает контрольные цифры к 9 или 10 первым цифрам.

- [ ] **Step 1: Падающие тесты.**

```python
# tests/test_money.py
from decimal import Decimal as D
from bulat.money import q2

def test_q2_half_up():
    assert q2(D("1.005")) == D("1.01") and q2(D("-1.005")) == D("-1.01") and str(q2(D("2"))) == "2.00"
```

```python
# tests/test_workcal.py
from datetime import date
from decimal import Decimal as D
from bulat.workcal import (WorkCalendar, capacity_hours, mask_to_workdays, month_norm_hours,
                           working_days, workdays_to_mask)

NOV = WorkCalendar(frozenset({0, 1, 2, 3, 4}), frozenset({date(2026, 11, 4)}))

def test_mask_roundtrip():
    assert mask_to_workdays(31) == frozenset({0, 1, 2, 3, 4})
    assert workdays_to_mask({0, 1, 2, 3, 4, 5}) == 63

def test_november_2026():
    assert len(working_days(NOV, date(2026, 11, 1), date(2026, 11, 30))) == 20
    assert month_norm_hours(NOV, 2026, 11, D("8")) == D("160")

def test_capacity():
    assert capacity_hours(NOV, date(2026, 11, 5), 4, D("8")) == D("32")
    assert capacity_hours(NOV, date(2026, 11, 4), 4, D("8")) == 0   # праздник
    assert capacity_hours(NOV, date(2026, 11, 7), 4, D("8")) == 0   # суббота

def test_empty_range():
    assert working_days(NOV, date(2026, 11, 10), date(2026, 11, 9)) == []
```

```python
# tests/test_country_ru.py
import pytest
from bulat.country import get_package
from bulat.country.ru import RU, complete_inn
from bulat.errors import UnknownCountry

# Синтетические ИНН и КПП с «00»: налогового органа с таким кодом нет, реальных лиц за номерами нет.
# 0010000000 — случай, когда сумма mod 11 = 10 и контрольная цифра = 0.
@pytest.mark.parametrize("inn,ok", [
    ("0012345673", True), ("0010000000", True), ("001234567887", True),
    ("0012345674", False), ("001234567886", False), ("00123456731", False), ("00123456a3", False), ("", False)])
def test_inn(inn, ok):
    assert RU.validate_tax_id(inn) is ok

@pytest.mark.parametrize("kpp,ok", [("001601001", True), ("0016AB001", True), ("00160100", False), ("0016ab001", False)])
def test_kpp(kpp, ok):
    assert RU.validate_tax_branch_code(kpp) is ok

def test_complete_inn():
    assert complete_inn("001234567") == "0012345673" and complete_inn("0012345678") == "001234567887"

def test_get_package():
    assert get_package("ru") is RU
    with pytest.raises(UnknownCountry):
        get_package("zz")
```

- [ ] **Step 2: Прогнать.** `uv run pytest -q` → FAIL `ModuleNotFoundError`.
- [ ] **Step 3: Реализовать.**
  - `q2` — `quantize(Decimal("0.01"), ROUND_HALF_UP)`.
  - Контрольное число ИНН = (Σ вес × цифра) mod 11 mod 10, веса такие:
    - 10 цифр: `(2, 4, 10, 3, 5, 9, 4, 6, 8)`;
    - 12 цифр, 11-я цифра: `(7, 2, 4, 10, 3, 5, 9, 4, 6, 8)`;
    - 12 цифр, 12-я цифра: `(3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)`.
  - КПП — `^\d{4}[0-9A-Z]{2}\d{3}$`.
- [ ] **Step 4: Прогнать.** `uv run pytest -q` → всё зелёное.
- [ ] **Step 5: Коммит.** `git add src/bulat/errors.py src/bulat/money.py src/bulat/workcal.py src/bulat/country/__init__.py src/bulat/country/ru.py tests/test_money.py tests/test_workcal.py tests/test_country_ru.py`;
  `feat(core): деньги, рабочий календарь, российский страновой пакет (ИНН, КПП)`.

---

### Task 4: Себестоимость труда

**Files:**
- Create: `src/bulat/domain.py`, `src/bulat/costing.py`, `tests/test_costing.py`
- Modify: `src/bulat/errors.py` (+`NoEffectiveRate`, `"no_effective_rate"`)

**Interfaces:**
- Produces (`domain.py`, frozen dataclass и StrEnum):
  - `PayScheme`: `SALARY="salary"`, `HOURLY="hourly"`, `PIECE="piece"`;
  - `Coefficients(valid_from: date, payroll_charges: Decimal, overhead: Decimal)`;
  - `PayRate(valid_from: date, scheme: PayScheme, amount: Decimal)` — оклад в ₽/мес, почасовая в ₽/ч, у сдельной 0;
  - `PieceRate(valid_from: date, rate: Decimal)` — ₽ за единицу участка;
  - `Entry(id: UUID, worker_id: UUID, order_id: UUID, section_id: UUID, work_date: date, hours: Decimal, quantity: Decimal | None)`;
  - `EntryCost(entry: Entry, wages: Decimal, charges: Decimal, overhead: Decimal)`.
- Produces (`costing.py`):
  - `effective[T](items: Sequence[T], on: date) -> T` — элемент с наибольшим `valid_from`, не позже `on` (порядок входа не важен); если такого нет — `NoEffectiveRate(detail={"on": on.isoformat()})`;
  - `salary_wages(monthly, norm_hours, marked_hours, hours) -> Decimal`;
  - `salary_unmarked_wages(monthly, norm_hours, marked_hours) -> Decimal`;
  - `cost_entries(entries, pay_rates: Mapping[UUID, Sequence[PayRate]], piece_rates: Mapping[UUID, Sequence[PieceRate]], coefficients: Sequence[Coefficients], month_norm_hours: Mapping[tuple[UUID, int, int], Decimal], month_marked_hours: Mapping[tuple[UUID, int, int], Decimal]) -> list[EntryCost]` — в порядке входа. Ставки сдельщины — по `section_id`, ключи месяцев — `(worker_id, year, month)`; `month_marked_hours` — все утверждённые часы работника за месяц по всем заказам.

- [ ] **Step 1: Падающие тесты.** `tests/test_costing.py`:

```python
from datetime import date
from decimal import Decimal as D
from uuid import uuid4
import pytest
from bulat.costing import cost_entries, salary_unmarked_wages, salary_wages
from bulat.domain import Coefficients, Entry, PayRate, PayScheme, PieceRate
from bulat.errors import NoEffectiveRate

W, A, B, S = uuid4(), uuid4(), uuid4(), uuid4()
COEF = [Coefficients(date(2026, 1, 1), D("0.30"), D("0.50"))]
HOURLY = [PayRate(date(2026, 1, 1), PayScheme.HOURLY, D("400"))]
SALARY = [PayRate(date(2026, 1, 1), PayScheme.SALARY, D("64000"))]

def entry(day, hours, order=A, qty=None):
    return Entry(uuid4(), W, order, S, day, D(hours), None if qty is None else D(qty))

def run(entries, rates, piece=(), marked="0", coef=COEF):
    key = {(W, e.work_date.year, e.work_date.month) for e in entries}
    return cost_entries(entries, {W: rates}, {S: list(piece)}, coef,
                        {k: D("160") for k in key}, {k: D(marked) for k in key})

def test_hourly():
    [c] = run([entry(date(2026, 11, 10), "7.5")], HOURLY)
    assert (c.wages, c.charges, c.overhead) == (D("3000"), D("900"), D("1500"))

def test_piece():
    rates, piece = [PayRate(date(2026, 1, 1), PayScheme.PIECE, D("0"))], [PieceRate(date(2026, 1, 1), D("2500"))]
    assert run([entry(date(2026, 11, 10), "8", qty="1.2")], rates, piece)[0].wages == D("3000")
    assert run([entry(date(2026, 11, 10), "8")], rates, piece)[0].wages == 0

def test_salary_shares():   # ноябрь 2026: норма 160 ч
    a, b = run([entry(date(2026, 11, 10), "80"), entry(date(2026, 11, 11), "40", order=B)], SALARY, marked="120")
    assert (a.wages, b.wages) == (D("32000"), D("16000"))
    assert salary_unmarked_wages(D("64000"), D("160"), D("120")) == D("16000")

def test_salary_without_marks_goes_to_overhead():
    assert salary_unmarked_wages(D("64000"), D("160"), D("0")) == D("64000")
    assert salary_unmarked_wages(D("64000"), D("0"), D("0")) == D("64000")
    assert salary_wages(D("64000"), D("0"), D("0"), D("0")) == 0

def test_salary_overtime():
    a, b = run([entry(date(2026, 11, 10), "120"), entry(date(2026, 11, 11), "80", order=B)], SALARY, marked="200")
    assert (a.wages, b.wages) == (D("38400"), D("25600"))
    assert salary_unmarked_wages(D("64000"), D("160"), D("200")) == 0

def test_rate_history():
    rates = HOURLY + [PayRate(date(2026, 3, 1), PayScheme.HOURLY, D("450"))]
    old, new = run([entry(date(2026, 2, 28), "7"), entry(date(2026, 3, 1), "7")], rates)
    assert (old.wages, new.wages) == (D("2800"), D("3150"))

def test_no_effective_rate():
    with pytest.raises(NoEffectiveRate):
        run([entry(date(2025, 12, 31), "8")], HOURLY)

def test_coefficients_history():
    coef = COEF + [Coefficients(date(2026, 7, 1), D("0.32"), D("0.50"))]
    assert run([entry(date(2026, 7, 1), "7.5")], HOURLY, coef=coef)[0].charges == D("960")
```

- [ ] **Step 2: Прогнать.** `uv run pytest tests/test_costing.py -q` → FAIL `ModuleNotFoundError`.
- [ ] **Step 3: Реализовать.**
  - Почасовая: `amount × hours`.
  - Сдельная: `ставка участка на дату × (quantity или 0)`.
  - Оклад: `salary_wages`, где знаменатель = `max(norm, marked)`. Если знаменатель равен 0 → 0.
  - `salary_unmarked_wages`: при знаменателе 0 → весь оклад; иначе `monthly × (знаменатель − marked) / знаменатель`.
  - Начисления = `wages × payroll_charges` на дату записи, накладные = `wages × overhead` на дату записи.
- [ ] **Step 4: Прогнать.** `uv run pytest -q` → всё зелёное.
- [ ] **Step 5: Коммит.** `git add src/bulat/domain.py src/bulat/costing.py src/bulat/errors.py tests/test_costing.py`;
  `feat(core): себестоимость труда — оклад, почасовая, сдельная, история ставок`.

---

### Task 5: Экономика заказа — смета, факт, прогноз, маржа

**Files:**
- Create: `src/bulat/economics.py`, `tests/test_economics.py`
- Modify: `src/bulat/domain.py`

**Interfaces:**
- Consumes: `Coefficients`, `Entry`, `EntryCost` (задача 4).
- Produces (`domain.py`):
  - `CostKind`: `MATERIALS="materials"`, `PURCHASED="purchased"`, `SUBCONTRACT="subcontract"`, `LOGISTICS="logistics"`;
  - `SectionState`: `NOT_STARTED`, `IN_PROGRESS`, `DONE` со значениями `"not_started"`, `"in_progress"`, `"done"`;
  - `OrderSectionPlan(section_id, norm_hours, planned_rate, planned_quantity: Decimal | None, planned_start: date | None, planned_end: date | None, completed: bool)`;
  - `CostLine(kind: CostKind, amount: Decimal)`;
  - `Labor(wages, charges, overhead)` со свойством `total`;
  - `SectionEconomics(section_id, state, readiness: Decimal | None, method: str, estimate: Labor, fact: Labor | None, forecast: Labor)`;
  - `OrderEconomics(price_net, sections: list[SectionEconomics], costs_estimate: dict[CostKind, Decimal], costs_fact: dict[CostKind, Decimal] | None, costs_forecast: dict[CostKind, Decimal], estimate_total, fact_total: Decimal | None, forecast_total, margin_estimate, margin_fact: Decimal | None, margin_forecast)`.
- Produces (`economics.py`):
  - `READINESS_FLOOR = Decimal("0.10")`;
  - `readiness(plan: OrderSectionPlan, done_quantity: Decimal, today: date) -> Decimal | None`;
  - `order_economics(*, price_net, order_closed: bool, plans, estimate_lines: Sequence[CostLine], estimate_coefficients: Coefficients, entry_costs: Sequence[EntryCost], done_quantity: Mapping[UUID, Decimal], fact_lines: Sequence[CostLine], today: date) -> OrderEconomics`.
  - Значения `method`: `"estimate"`, `"done"`, `"done_no_fact"`, `"extrapolated"`, `"too_early"`, `"volume_done"`, `"unplanned"`.

- [ ] **Step 1: Падающие тесты.** `tests/test_economics.py`. Пример — заказ на 1 000 000 ₽ без НДС; начисления 0,30, накладные 0,50.

```python
from datetime import date
from decimal import Decimal as D
from uuid import uuid4
from bulat.domain import (Coefficients, CostKind, CostLine, Entry, EntryCost, Labor, OrderSectionPlan,
                          SectionState)
from bulat.economics import order_economics, readiness

ZAG, SB = uuid4(), uuid4()
COEF = Coefficients(date(2026, 1, 1), D("0.30"), D("0.50"))
PLANS = [OrderSectionPlan(ZAG, D("100"), D("400"), None, date(2026, 11, 2), date(2026, 11, 13), True),
         OrderSectionPlan(SB, D("200"), D("450"), D("10"), date(2026, 11, 10), date(2026, 11, 29), False)]
EST = [CostLine(CostKind.MATERIALS, D("300000")), CostLine(CostKind.PURCHASED, D("20000")),
       CostLine(CostKind.SUBCONTRACT, D("60000")), CostLine(CostKind.LOGISTICS, D("15000"))]

def ec(section, wages):
    e = Entry(uuid4(), uuid4(), uuid4(), section, date(2026, 11, 12), D("10"), None)
    return EntryCost(e, D(wages), D(wages) * D("0.30"), D(wages) * D("0.50"))

def econ(entry_costs=(), done=None, fact_lines=(), plans=PLANS, closed=False):
    return order_economics(price_net=D("1000000"), order_closed=closed, plans=plans, estimate_lines=EST,
                           estimate_coefficients=COEF, entry_costs=list(entry_costs), done_quantity=done or {},
                           fact_lines=list(fact_lines), today=date(2026, 11, 20))

def test_estimate_only_has_no_fact():
    r = econ()
    assert (r.estimate_total, r.margin_estimate, r.forecast_total) == (D("629000"), D("371000"), D("629000"))
    assert r.fact_total is None and r.margin_fact is None and r.costs_fact is None
    assert [s.method for s in r.sections] == ["done_no_fact", "estimate"]

def test_worked_example():
    r = econ([ec(ZAG, "44000"), ec(SB, "40000")], {SB: D("4")}, [CostLine(CostKind.MATERIALS, D("310000"))])
    assert (r.fact_total, r.margin_fact) == (D("461200"), D("538800"))
    assert (r.forecast_total, r.margin_forecast) == (D("664200"), D("335800"))
    zag, sb = r.sections
    assert (zag.state, zag.method) == (SectionState.DONE, "done")
    assert (sb.state, sb.method, sb.readiness) == (SectionState.IN_PROGRESS, "extrapolated", D("0.4"))
    assert sb.forecast == Labor(D("100000"), D("30000"), D("50000"))
    assert r.costs_forecast == {CostKind.MATERIALS: D("310000"), CostKind.PURCHASED: D("20000"),
                                CostKind.SUBCONTRACT: D("60000"), CostKind.LOGISTICS: D("15000")}

def test_readiness_by_elapsed_time():
    p = OrderSectionPlan(SB, D("200"), D("450"), None, date(2026, 11, 10), date(2026, 11, 29), False)
    assert readiness(p, D("0"), date(2026, 11, 19)) == D("0.5")
    assert readiness(p, D("0"), date(2026, 11, 1)) == 0 and readiness(p, D("0"), date(2026, 12, 5)) == 1
    assert readiness(OrderSectionPlan(SB, D("1"), D("1"), None, None, None, False), D("0"), date(2026, 11, 19)) is None

def test_too_early_takes_larger_of_estimate_and_fact():
    sb = econ([ec(SB, "4000")], {SB: D("0.5")}).sections[1]          # готовность 0,05
    assert (sb.method, sb.forecast) == ("too_early", sb.estimate)

def test_volume_done_but_not_closed_uses_fact():
    sb = econ([ec(SB, "95000")], {SB: D("12")}).sections[1]
    assert (sb.method, sb.forecast) == ("volume_done", sb.fact)

def test_closed_order_non_labor_forecast_is_fact():
    r = econ([ec(ZAG, "44000")], fact_lines=[CostLine(CostKind.MATERIALS, D("310000"))], closed=True)
    assert r.costs_forecast[CostKind.PURCHASED] == 0

def test_unplanned_section_counts_as_fact():
    stray = uuid4()
    s = econ([ec(stray, "1000")]).sections[2]
    assert (s.section_id, s.method, s.estimate.total, s.forecast) == (stray, "unplanned", 0, s.fact)
```

- [ ] **Step 2: Прогнать.** `uv run pytest tests/test_economics.py -q` → FAIL `ImportError`.
- [ ] **Step 3: Реализовать `readiness`.**
  - Если `planned_quantity > 0` → `done / planned`, без верхней границы.
  - Иначе, если обе даты есть и `end >= start`: `длина = (end − start).days + 1`, `прошло = (today − start).days + 1`, результат — `прошло / длина`, обрезанный в [0, 1].
  - Иначе `None`.
- [ ] **Step 4: Реализовать `order_economics`.**
  - Смета участка: зарплата = `norm_hours × planned_rate`, начисления и накладные — через `estimate_coefficients`.
  - Факт участка — сумма `EntryCost` по `entry.section_id`. Если записей нет → `None`.
  - Прогноз участка:
    - `completed` и факт есть → факт (`done`);
    - `completed` без факта → смета (`done_no_fact`);
    - факта нет → смета (`estimate`);
    - иначе по готовности: `None` или меньше `READINESS_FLOOR` → `Labor` с большим `total` из сметы и факта (`too_early`); 1 и больше → факт (`volume_done`); иначе каждая часть факта делится на готовность (`extrapolated`).
  - Участки вне плана идут в конец, по `str(section_id)` (`unplanned`).
  - Нетрудовые строки:
    - словари содержат все четыре вида, где нет строк — 0;
    - факт есть, если есть `entry_costs` или `fact_lines`; иначе `costs_fact`, `fact_total` и `margin_fact` — `None`;
    - прогноз: заказ закрыт → факт по виду; открыт → большее из сметы и факта по виду (факта по виду нет — 0).
  - Итоги: Σ `Labor.total` + Σ нетрудовых.
  - Маржа = `price_net − итог`.
- [ ] **Step 5: Прогнать.** `uv run pytest -q` → всё зелёное.
- [ ] **Step 6: Коммит.** `git add src/bulat/domain.py src/bulat/economics.py tests/test_economics.py`;
  `feat(core): смета, факт, прогноз и маржа заказа`.

---

### Task 6: Табель и загрузка участков

**Files:**
- Create: `src/bulat/timeclock.py`, `src/bulat/load.py`, `tests/test_timeclock.py`, `tests/test_load.py`
- Modify: `src/bulat/errors.py` (+`InvalidInterval`, `"invalid_interval"`)

**Interfaces:**
- Consumes: `WorkCalendar`, `working_days`, `capacity_hours` (задача 3).
- Produces:
  - `timeclock.paid_hours(started_at: datetime, ended_at: datetime, tz: ZoneInfo, unpaid_breaks: Sequence[tuple[time, time]]) -> Decimal` — округление до 0,01 ч, ROUND_HALF_UP;
  - `timeclock.work_date(started_at: datetime, tz: ZoneInfo) -> date`;
  - `load.LoadPlan(norm_hours: Decimal, planned_start: date, planned_end: date, completed_on: date | None)`;
  - `load.LoadDay(day: date, planned_hours: Decimal, capacity_hours: Decimal, load: Decimal | None, overloaded: bool)`;
  - `load.section_load(plans, cal: WorkCalendar, people: int, shift_hours: Decimal, start: date, end: date) -> list[LoadDay]` — по одному `LoadDay` на каждую календарную дату [start, end], выходные и праздники тоже.

- [ ] **Step 1: Падающие тесты.**

```python
# tests/test_timeclock.py
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal as D
from zoneinfo import ZoneInfo
import pytest
from bulat.errors import InvalidInterval
from bulat.timeclock import paid_hours, work_date

MSK, LUNCH = ZoneInfo("Europe/Moscow"), [(time(12), time(13))]

def at(d, h, m=0):
    return datetime(2026, 11, d, h, m, tzinfo=MSK)

def test_lunch_is_not_paid():
    assert paid_hours(at(10, 9), at(10, 17), MSK, LUNCH) == D("7.00")
    assert paid_hours(at(10, 11, 30), at(10, 12, 30), MSK, LUNCH) == D("0.50")

def test_across_midnight():
    assert paid_hours(at(10, 22), at(11, 2), MSK, LUNCH) == D("4.00")
    assert work_date(at(10, 22), MSK) == date(2026, 11, 10)

def test_utc_input():
    s = datetime(2026, 11, 10, 6, tzinfo=timezone.utc)                 # 09:00 по Москве
    assert paid_hours(s, s + timedelta(hours=8), MSK, LUNCH) == D("7.00")

@pytest.mark.parametrize("s,e", [(at(10, 17), at(10, 9)), (at(10, 9), at(10, 9)),
                                 (datetime(2026, 11, 10, 9), datetime(2026, 11, 10, 17))])
def test_bad_intervals(s, e):
    with pytest.raises(InvalidInterval):
        paid_hours(s, e, MSK, LUNCH)
```

```python
# tests/test_load.py
from datetime import date
from decimal import Decimal as D
from bulat.load import LoadPlan, section_load
from bulat.workcal import WorkCalendar

CAL = WorkCalendar(frozenset({0, 1, 2, 3, 4}), frozenset())
A = LoadPlan(D("160"), date(2026, 11, 9), date(2026, 11, 13), None)   # 32 ч в день
B = LoadPlan(D("40"), date(2026, 11, 12), date(2026, 11, 13), None)   # 20 ч в день

def days(plans, people=4):
    return {d.day: d for d in section_load(plans, CAL, people, D("8"), date(2026, 11, 9), date(2026, 11, 15))}

def test_load_and_overload():
    r = days([A, B])
    assert r[date(2026, 11, 9)].load == 1 and not r[date(2026, 11, 9)].overloaded
    assert (r[date(2026, 11, 12)].planned_hours, r[date(2026, 11, 12)].load) == (D("52"), D("1.625"))
    assert r[date(2026, 11, 12)].overloaded
    assert r[date(2026, 11, 14)].load is None and not r[date(2026, 11, 14)].overloaded

def test_completed_plan_stops_loading():
    assert days([LoadPlan(D("160"), date(2026, 11, 9), date(2026, 11, 13), date(2026, 11, 11)), B])[
        date(2026, 11, 12)].load == D("0.625")

def test_plan_without_working_days_is_flagged():
    d = days([LoadPlan(D("16"), date(2026, 11, 14), date(2026, 11, 15), None)])[date(2026, 11, 14)]
    assert d.planned_hours == D("16") and d.overloaded

def test_zero_people():
    d = days([A], people=0)[date(2026, 11, 9)]
    assert d.load is None and d.overloaded
```

- [ ] **Step 2: Прогнать.** `uv run pytest tests/test_timeclock.py tests/test_load.py -q` → FAIL `ImportError`.
- [ ] **Step 3: Реализовать.**
  - `paid_hours`:
    - время без часового пояса или конец не позже начала → `InvalidInterval`;
    - время переводится в `tz`;
    - из длительности вычитается пересечение с каждым перерывом на каждой местной дате, которую покрывает интервал.
  - `section_load`:
    - часы плана делятся поровну на рабочие дни отрезка плана;
    - если рабочих дней в отрезке нет → все часы ставятся на `planned_start`;
    - дни после `completed_on` этот план не грузит;
    - `load = planned / capacity` при `capacity > 0`, иначе `None`;
    - `overloaded` = (`capacity == 0` и `planned > 0`) или `planned > capacity`.
- [ ] **Step 4: Прогнать.** `uv run pytest -q` → всё зелёное.
- [ ] **Step 5: Коммит.** `git add src/bulat/timeclock.py src/bulat/load.py src/bulat/errors.py tests/test_timeclock.py tests/test_load.py`;
  `feat(core): оплачиваемые часы с обедом и загрузка участков`.

---

### Task 7: Схема БД, миграция, журнал

**Files:**
- Create: `src/bulat/db/__init__.py`, `src/bulat/db/base.py`, `src/bulat/db/models.py`, `src/bulat/db/session.py`,
  `src/bulat/journal.py`, `alembic.ini`, `migrations/env.py`, `migrations/script.py.mako`,
  `migrations/versions/0001_core.py`, `tests/test_migrations.py`, `tests/test_journal.py`
- Modify: `src/bulat/domain.py` (+`OrderStatus` draft/active/closed, `EntrySource` phone/tablet/master,
  `EntryStatus` pending/approved/rejected, `CostSource` manual/bank), `src/bulat/errors.py` (+`JournalActorMissing`,
  `"journal_actor_missing"`, 500: это ошибка кода, а не ввода), `tests/conftest.py` (+`migrated_url`, `session`)

**Interfaces:**
- Produces:
  - `db.base.Base` — DeclarativeBase с соглашением имён (ниже).
  - `db.session.BulatSession(Session)` и `make_session_factory(url: str) -> sessionmaker[BulatSession]`; `journal.install(BulatSession)` вызывается при импорте `db.session`, поэтому журнал пишет любая `BulatSession`, в том числе тестовая.
  - `journal.Actor(kind: Literal["human", "agent", "system"], name: str)` с методом `label()`, который даёт `"kind:name"`; `journal.parse_actor(label: str) -> Actor` — на неверном формате `ValueError`.
  - `journal.acting(session, actor, *, action: str | None = None, reason: str | None = None, source_doc: str | None = None)` — контекстный менеджер; на выходе возвращает прежний контекст (вложенность допустима).
  - `journal.install(session_class) -> None` — идемпотентно.
  - Правило для всех сервисов: строки меняются только через ORM-объекты (`s.add`, присваивание, `s.delete`). Запросы `update()` и `delete()` идут мимо слушателя и в журнал не попадают, поэтому в коде их нет.
  - Модели — таблица ниже, плюс `JournalEntry`.
  - Фикстуры:
    - `migrated_url` (session) — `alembic upgrade head` на `database_url`;
    - `session` (function; зависит от `engine` и `migrated_url`) — `BulatSession` на соединении с внешней транзакцией, `join_transaction_mode="create_savepoint"`, в конце откат.

Соглашение имён (точно): `{"ix": "ix_%(column_0_label)s", "uq": "uq_%(table_name)s_%(column_0_name)s",
"ck": "ck_%(table_name)s_%(constraint_name)s", "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
"pk": "pk_%(table_name)s"}`. Перечисления — `Enum(<StrEnum>, native_enum=False, length=16, values_callable=lambda e: [m.value for m in e])`.
UUID-ключи — `uuid4` на стороне Python, кроме `time_entries.id`: его присылает клиент.

| Модель / таблица | Колонки | Ограничения |
|---|---|---|
| `ShopSettings` / `shop_settings` | `id` int = 1, `name`, `timezone` = "Europe/Moscow", `country` = "ru", `currency` = "RUB", `unpaid_breaks` JSONB (пары «ЧЧ:ММ») | `CHECK id = 1` |
| `Holiday` / `holidays` | `day` date PK, `name` | |
| `CostCoefficients` / `cost_coefficients` | `id`, `valid_from` date, `payroll_charges` Numeric(6,4), `overhead` Numeric(6,4) | `UNIQUE valid_from` |
| `LegalEntity` / `legal_entities` | `id`, `name`, `tax_id` (12), `tax_branch_code` (9) null, `vat_mode` (32), `archived_at` tstz null | |
| `Counterparty` / `counterparties` | `id`, `name`, `tax_id` (12), `tax_branch_code` (9) null | |
| `Section` / `sections` | `id`, `name`, `position` int, `people` int, `shift_hours` Numeric(4,2), `workdays_mask` int = 31, `auto_approve` bool = false, `planned_rate` Numeric(12,2) | `UNIQUE name`, `CHECK people >= 0` |
| `PieceRate` / `piece_rates` | `id`, `section_id` FK, `valid_from` date, `unit` (16), `rate` Numeric(12,2) | `UNIQUE (section_id, valid_from)` |
| `Worker` / `workers` | `id`, `full_name`, `personnel_no` (32), `section_id` FK, `archived_at` null | `UNIQUE personnel_no` |
| `PayRate` / `pay_rates` | `id`, `worker_id` FK, `valid_from` date, `scheme` PayScheme, `amount` Numeric(12,2) | `UNIQUE (worker_id, valid_from)` |
| `Order` / `orders` | `id`, `number` (32), `legal_entity_id` FK, `counterparty_id` FK, `title`, `mass_t` Numeric(10,3) null, `price_net` Numeric(14,2), `vat_rate` Numeric(5,4), `status` OrderStatus = draft, `estimate_date` date | `UNIQUE number` |
| `OrderSection` / `order_sections` | `id`, `order_id` FK, `section_id` FK, `position` int, `norm_hours` Numeric(10,2), `planned_rate` Numeric(12,2), `planned_quantity` Numeric(12,3) null, `unit` (16) null, `planned_start`/`planned_end` date null, `completed_at` tstz null | `UNIQUE (order_id, section_id)` |
| `OrderCostLine` / `order_cost_lines` | `id`, `order_id` FK, `kind` CostKind, `amount` Numeric(14,2), `note` null | строки сметы |
| `PaymentStage` / `payment_stages` | `id`, `order_id` FK, `position` int, `name`, `share` Numeric(5,4), `due_date` date null | |
| `TimeEntry` / `time_entries` | `id` uuid, `worker_id`/`order_id`/`section_id` FK, `work_date` date, `hours` Numeric(6,2) = 0, `quantity` Numeric(12,3) null, `started_at`/`ended_at` tstz null, `source` EntrySource, `status` EntryStatus, `approved_by` FK workers null, `approved_at` tstz null, `created_at` tstz = now() | `CHECK hours > 0 OR quantity > 0`; `CHECK (started_at IS NULL) = (ended_at IS NULL)` |
| `OrderCost` / `order_costs` | `id`, `order_id` FK, `kind` CostKind, `amount` Numeric(14,2), `day` date, `source` CostSource = manual, `note` null | факт |
| `JournalEntry` / `journal` | `id` bigint identity, `at` tstz = now(), `actor`, `action`, `entity`, `entity_id`, `before`/`after` JSONB null, `reason` text null, `source_doc` text null | триггеры ниже |

- [ ] **Step 1: Падающие тесты.**

```python
# tests/test_migrations.py
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine
from bulat.db.base import Base
import bulat.db.models  # noqa: F401

def test_models_match_migrations(migrated_url):
    engine = create_engine(migrated_url)
    with engine.connect() as c:
        assert compare_metadata(MigrationContext.configure(c), Base.metadata) == []
    engine.dispose()
```

```python
# tests/test_journal.py
from decimal import Decimal as D
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from bulat.db.models import JournalEntry, Section
from bulat.errors import JournalActorMissing
from bulat.journal import Actor, acting

ACTOR = Actor("human", "test")

def new_section():
    return Section(name="Сборка", position=2, people=4, shift_hours=D("8"), planned_rate=D("450"))

def test_insert_is_journaled(session):
    with acting(session, ACTOR, action="section.create"):
        s = new_section(); session.add(s); session.flush()
    j = session.scalars(select(JournalEntry)).one()
    assert (j.actor, j.action, j.entity, j.entity_id) == ("human:test", "section.create", "sections", str(s.id))
    assert j.before is None and j.after["name"] == "Сборка" and j.after["people"] == 4

def test_update_records_changed_columns(session):
    with acting(session, ACTOR):
        s = new_section(); session.add(s); session.flush()
        s.people = 5; session.flush()
    j = session.scalars(select(JournalEntry).order_by(JournalEntry.id.desc())).first()
    assert (j.action, j.before, j.after) == ("sections.update", {"people": 4}, {"people": 5})

def test_update_after_expire_keeps_before(session):
    with acting(session, ACTOR):
        s = new_section(); session.add(s); session.flush()
        session.expire(s)
        s.people = 6; session.flush()
    j = session.scalars(select(JournalEntry).order_by(JournalEntry.id.desc())).first()
    assert (j.before, j.after) == ({"people": 4}, {"people": 6})

def test_flush_without_actor_fails(session):
    session.add(new_section())
    with pytest.raises(JournalActorMissing):
        session.flush()

@pytest.mark.parametrize("sql", ["UPDATE journal SET actor = 'x'", "DELETE FROM journal", "TRUNCATE journal"])
def test_journal_is_append_only(session, sql):
    with acting(session, ACTOR):
        session.add(new_section()); session.flush()
    with pytest.raises(DBAPIError, match="journal is append-only"):
        with session.begin_nested():
            session.execute(text(sql))
```

- [ ] **Step 2: Прогнать.** `uv run pytest tests/test_migrations.py tests/test_journal.py -q` → FAIL `ImportError`.
- [ ] **Step 3: Модели, сессия, журнал.**
  - `install` вешает `event.listen(session_class, "before_flush", _record)`.
  - `_record` перебирает объекты из `session.new`, `session.dirty` (только где `session.is_modified`) и `session.deleted`, кроме `JournalEntry`:
    - нет `session.info["bulat.actor"]` → `JournalActorMissing`;
    - пустой uuid-ключ нового объекта `_record` проставляет сам (`uuid4()`);
    - добавляет `JournalEntry`: при вставке `after` — все колонки; при изменении `before`/`after` — изменённые колонки из `inspect(obj).attrs[k].history`; при удалении `before` — все колонки;
    - `action` берётся из контекста, по умолчанию `f"{table}.{insert|update|delete}"`.
  - Значения в JSON: `Decimal` и `UUID` → `str`, даты → ISO, `Enum` → `.value`.
  - `acting` кладёт `actor`/`action`/`reason`/`source_doc` в `session.info`, а при выходе возвращает прежние значения.
  - Старое значение колонки нужно и у просроченного (expired) объекта — например, `mapped_column(..., active_history=True)`
    у всех колонок; иначе `history.deleted` пуст и `test_update_after_expire_keeps_before` падает.
- [ ] **Step 4: Миграция.**
  - Настроить `alembic.ini` и `migrations/env.py`: URL берётся из `sqlalchemy.url` конфигурации, иначе из `BULAT_DATABASE_URL`; `target_metadata = Base.metadata`.
  - Сгенерировать `0001_core` на пустой базе. PostgreSQL на машине нет, поэтому база — временный pgserver:

```bash
uv run python -c "import os, subprocess, sys, tempfile, pgserver; srv = pgserver.get_server(tempfile.mkdtemp(), cleanup_mode='delete'); os.environ['BULAT_DATABASE_URL'] = srv.get_uri().replace('postgresql://', 'postgresql+psycopg://', 1); sys.exit(subprocess.run([sys.executable, '-m', 'alembic', 'revision', '--autogenerate', '-m', 'core', '--rev-id', '0001']).returncode)"
```

  - Дописать в `upgrade()` точно такой SQL:

```sql
CREATE FUNCTION journal_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'journal is append-only'; END $$;
CREATE TRIGGER journal_no_update_delete BEFORE UPDATE OR DELETE ON journal
  FOR EACH ROW EXECUTE FUNCTION journal_append_only();
CREATE TRIGGER journal_no_truncate BEFORE TRUNCATE ON journal
  FOR EACH STATEMENT EXECUTE FUNCTION journal_append_only();
```

  В `downgrade()` — обратные `DROP`.
- [ ] **Step 5: Фикстуры** `migrated_url` и `session` в `tests/conftest.py` (по интерфейсу выше).
- [ ] **Step 6: Прогнать.** `uv run pytest -q` → всё зелёное.
- [ ] **Step 7: Коммит.** `git add alembic.ini migrations/env.py migrations/script.py.mako migrations/versions/0001_core.py src/bulat/db/__init__.py src/bulat/db/base.py src/bulat/db/models.py src/bulat/db/session.py src/bulat/journal.py src/bulat/domain.py src/bulat/errors.py tests/conftest.py tests/test_migrations.py tests/test_journal.py`;
  `feat(core): схема БД, миграция 0001 и журнал только на дописывание`.

---

### Task 8: Сервисы настроек и заказов

**Files:**
- Create: `src/bulat/services/__init__.py`, `src/bulat/services/settings.py`, `src/bulat/services/orders.py`,
  `tests/factories.py`, `tests/test_services_settings.py`, `tests/test_services_orders.py`
- Modify: `src/bulat/errors.py`. Добавить:
  - `NotFound` — `"not_found"`, 404;
  - `InvalidSettings` — `"invalid_timezone"`;
  - `SharesMustSumToOne` — `"shares_must_sum_to_one"`;
  - `InvalidPlan` — код задаётся при вызове: `"invalid_plan_dates"`, `"duplicate_section"`;
  - `OrderClosed` — `"order_closed"`;
  - `InvalidState` — код задаётся при вызове.

**Interfaces:**
- Consumes: модели и `acting` (задача 7), `get_package` (задача 3), `CostLine`/`CostKind`/`PayScheme`/`OrderStatus`.
- Общие правила для всех сервисов: сигнатура `(s: Session, actor: Actor, ...)`, работа внутри `acting(s, actor, action=…)`, в конце `s.flush()`. Коммит делает вызывающий. Нет записи с таким id → `NotFound`.
- Produces, `services/settings.py` (в скобках — `action` для журнала):
  - `get_shop(s) -> ShopSettings` (`NotFound`);
  - `upsert_shop(s, actor, *, name, timezone, unpaid_breaks: list[tuple[time, time]])` (`"shop.update"`);
  - `add_holiday(s, actor, *, day, name)` (`"holiday.add"`);
  - `add_coefficients(s, actor, *, valid_from, payroll_charges, overhead)` (`"coefficients.add"`);
  - `create_legal_entity(s, actor, *, name, tax_id, tax_branch_code, vat_mode)` (`"legal_entity.create"`);
  - `create_counterparty(s, actor, *, name, tax_id, tax_branch_code=None)` (`"counterparty.create"`);
  - в обоих ИНН и КПП проверяет пакет страны цеха, `get_package(get_shop(s).country)`: неверный ИНН → `InvalidTaxId`,
    неверный КПП → `InvalidTaxBranchCode`;
  - `create_section(s, actor, *, name, position, people, shift_hours, workdays: set[int], auto_approve, planned_rate)` (`"section.create"`);
  - `add_piece_rate(s, actor, *, section_id, valid_from, unit, rate)` (`"piece_rate.add"`);
  - `create_worker(s, actor, *, full_name, personnel_no, section_id)` (`"worker.create"`);
  - `add_pay_rate(s, actor, *, worker_id, valid_from, scheme, amount)` (`"pay_rate.add"`);
  - `shop_calendar(s, section: Section) -> WorkCalendar`.
- Produces, `services/orders.py`:
  - `OrderSectionInput(section_id, position, norm_hours, planned_rate=None, planned_quantity=None, unit=None, planned_start=None, planned_end=None)`;
  - `PaymentStageInput(name, share, due_date=None)`;
  - `create_order(s, actor, *, number, legal_entity_id, counterparty_id, title, price_net, vat_rate, estimate_date: date, mass_t=None) -> Order` (`"order.create"`, статус draft);
  - `set_order_status(s, actor, order_id, status) -> Order` (`"order.status"`; переходы только draft → active → closed, иначе `InvalidState(code="invalid_status_transition")`);
  - `replace_order_sections(s, actor, order_id, plans) -> list[OrderSection]` (`"order.sections.replace"`; ставка `None` → ставка участка; конец раньше начала → `InvalidPlan(code="invalid_plan_dates")`; участок дважды → `InvalidPlan(code="duplicate_section")`);
  - `complete_order_section(s, actor, order_id, section_id, *, completed_at: datetime)` (`"order.section.complete"`);
  - `replace_cost_lines(s, actor, order_id, lines: list[CostLine])` (`"order.cost_lines.replace"`);
  - `replace_payment_stages(s, actor, order_id, stages)` (`"order.payment_stages.replace"`; пустой список снимает этапы, иначе Σ долей ≠ 1 → `SharesMustSumToOne`);
  - `add_order_cost(s, actor, order_id, *, kind, amount, day, note=None) -> OrderCost` (`"order.cost.add"`).
  - Правки плана и сметы закрытого заказа → `OrderClosed`; `add_order_cost` закрытый заказ принимает.
- Produces, `tests/factories.py` (тесты импортируют `from factories import …`: pytest кладёт `tests/` в `sys.path`):
  - `SYS = Actor("system", "test")`;
  - `make_shop(s)` — «Тест-цех», Europe/Moscow, обед 12:00–13:00;
  - `make_coefficients(s)` — с 2026-01-01: 0,30 / 0,50;
  - `make_legal_entity(s)` (ИНН 0012345673, КПП 001601001), `make_counterparty(s)` (ИНН 0098765437);
  - `make_section(s, name, **kw)` — по умолчанию 4 чел., 8 ч, пн–пт, 450 ₽;
  - `make_worker(s, section, scheme, amount, valid_from=date(2026, 1, 1))`;
  - `make_order(s, number="T-1", price_net=D("1000000"), estimate_date=date(2026, 11, 1))`.

- [ ] **Step 1: Падающие тесты.** По одному тесту на правило:
  - `test_legal_entity_inn_validated`: «0012345674» → `InvalidTaxId`; КПП «00160100» → `InvalidTaxBranchCode`; «0012345673» с КПП «001601001» → строка и запись журнала `"legal_entity.create"`;
  - `test_section_workdays_mask`: дни `{0,1,2,3,4,5}` → `workdays_mask == 63`;
  - `test_shop_timezone_validated`: «Mars/Olympus» → `InvalidSettings`;
  - `test_payment_stages_sum`: `[0.3, 0.6]` → `SharesMustSumToOne`; `[0.3, 0.7]` → 2 строки; затем `[]` → 0 строк;
  - `test_replace_sections_keeps_only_new_set`: замена на `[A, B]`, затем на `[B]` → остаётся только `B`, ставка `None` → 450;
  - `test_plan_validated`: конец раньше начала → `InvalidPlan` с кодом `invalid_plan_dates`; один участок дважды → `duplicate_section`;
  - `test_closed_order_is_frozen`: после draft → active → closed `replace_cost_lines` → `OrderClosed`, а `add_order_cost` проходит;
  - `test_status_transitions`: closed → active → `InvalidState`.
- [ ] **Step 2: Прогнать.** `uv run pytest tests/test_services_settings.py tests/test_services_orders.py -q` → FAIL.
- [ ] **Step 3: Реализовать** по интерфейсу.
- [ ] **Step 4: Прогнать.** `uv run pytest -q` → всё зелёное.
- [ ] **Step 5: Коммит.** `git add src/bulat/services/__init__.py src/bulat/services/settings.py src/bulat/services/orders.py src/bulat/errors.py tests/factories.py tests/test_services_settings.py tests/test_services_orders.py`;
  `feat(core): сервисы настроек цеха и заказов`.

---

### Task 9: Отметки времени и фактические затраты

**Files:**
- Create: `src/bulat/services/time_entries.py`, `tests/test_time_entries.py`
- Modify: `src/bulat/errors.py`. Добавить:
  - `TimeEntryConflict` — `"time_entry_conflict"`, 409;
  - `InvalidEntry` — код задаётся при вызове;
  - `NotSectionMember` — `"not_section_member"`, 403.

**Interfaces:**
- Consumes: `paid_hours`, `work_date` (задача 6); `effective` (задача 4); `get_shop` (задача 8).
- Produces:
  - `TimeEntryInput(id: UUID, worker_id, order_id, section_id, source: EntrySource, started_at=None, ended_at=None, work_date=None, hours=None, quantity=None)`;
  - `submit_time_entry(s, actor, data) -> tuple[TimeEntry, bool]` — вторым элементом: создана ли запись (`"time_entry.submit"`);
  - `approve_day(s, actor, *, approver_id, section_id, work_date) -> int` (`"time_entry.approve"`);
  - `reject_entry(s, actor, *, approver_id, entry_id, reason) -> TimeEntry` (`"time_entry.reject"`, `reason` пишется в журнал).
- Правила:
  - **Интервал.** Есть `started_at` и `ended_at`, а `work_date` и `hours` пусты: часы и дата считаются по поясу и обеду цеха. Интервал вместе с `hours` или `work_date` → `InvalidEntry(code="ambiguous_entry")`.
  - **По дате.** Нужен `work_date` и `hours` или `quantity`, иначе `InvalidEntry(code="missing_amount")`.
  - **Величины.** Часы и количество округляются как в колонках (0,01 ч и 0,001). Отрицательные → `InvalidEntry(code="negative_amount")`. После расчёта 0 ч и нет количества (интервал целиком в обеде) → `InvalidEntry(code="missing_amount")`. Больше 24 ч в одной отметке (забыли нажать «закончил») → `InvalidEntry(code="too_many_hours")`.
  - **Проверки до записи:**
    - заказ не закрыт, иначе `OrderClosed`;
    - у работника есть ставка на дату, иначе `NoEffectiveRate`;
    - есть коэффициенты на дату, иначе `NoEffectiveRate`;
    - сдельщику с количеством нужна ставка участка на дату, иначе `NoEffectiveRate`.
  - **Идемпотентность.** Если `id` уже есть, сравниваются нормализованные поля (часы и дата интервала уже посчитаны, величины округлены): worker, order, section, work_date, hours, quantity, started_at, ended_at, source.
    - всё совпадает → `(запись, False)`, новой строки журнала нет;
    - есть расхождение → `TimeEntryConflict`.
  - **Статус.** На участке с `auto_approve` запись сразу `approved` (с `approved_at` и причиной в журнале `"auto_approve"`), иначе `pending`.
  - **Утверждение и отклонение.** Утверждает и отклоняет только работник этого участка, иначе `NotSectionMember` (роли — план 3; до него утвердить может любой работник участка). Отклонить можно только `pending`, иначе `InvalidState(code="entry_not_pending")`.

- [ ] **Step 1: Падающие тесты** `tests/test_time_entries.py`:
  - `test_interval_entry`: 2026-11-10 09:00–17:00 MSK → `hours == D("7.00")`, `work_date == date(2026, 11, 10)`, `pending`, `created is True`;
  - `test_auto_approve`: `approved`, у записи журнала `reason == "auto_approve"`;
  - `test_same_uuid_twice`: второй вызов → `(та же, False)`; в `time_entries` одна строка, в журнале одна запись для `time_entries`;
  - `test_same_uuid_other_payload_conflicts`: по дате 8 ч, затем 9 ч → `TimeEntryConflict`, в базе осталось 8;
  - `test_ambiguous_entry_rejected` и `test_date_mode_requires_amount`;
  - `test_bad_amounts`: −1 ч → `negative_amount`; интервал 12:10–12:50 без количества → `missing_amount`; 2026-11-10 09:00 – 2026-11-12 17:00 → `too_many_hours`;
  - `test_no_pay_rate_rejected`: первая ставка с 2026-12-01, отметка за 2026-11-10 → `NoEffectiveRate`;
  - `test_piece_quantity_needs_piece_rate`;
  - `test_closed_order_rejects_entries`;
  - `test_approve_day`: две `pending` за дату и одна за другую дату → утверждено 2, в журнале 2 записи `"time_entry.approve"`; утверждающий с чужого участка → `NotSectionMember`;
  - `test_reject_only_pending`.
- [ ] **Step 2: Прогнать.** `uv run pytest tests/test_time_entries.py -q` → FAIL.
- [ ] **Step 3: Реализовать** по правилам.
- [ ] **Step 4: Прогнать.** `uv run pytest -q` → всё зелёное.
- [ ] **Step 5: Коммит.** `git add src/bulat/services/time_entries.py src/bulat/errors.py tests/test_time_entries.py`;
  `feat(core): отметки времени — интервалы с обедом, идемпотентность, утверждение мастером`.

---

### Task 10: Расчётные запросы к БД

**Files:**
- Create: `src/bulat/services/reports.py`, `tests/test_reports.py`
- Modify: `tests/factories.py` (+`make_worked_example`)

**Interfaces:**
- Consumes: `cost_entries`, `effective` (задача 4); `order_economics` (задача 5); `section_load`, `LoadPlan` (задача 6);
  `shop_calendar`, `get_shop` (задача 8); `month_norm_hours` (задача 3).
- Produces: `order_economics_on(s, order_id: UUID, on: date) -> OrderEconomics`;
  `sections_load(s, start: date, end: date) -> dict[UUID, list[LoadDay]]` (ключ — каждый участок цеха);
  `tests/factories.py::make_worked_example(s) -> Order` — данные `test_worked_example_through_db`, их же берёт задача 11.
- Правила:
  - **Что входит в факт:**
    - только отметки `approved` с `work_date <= on`;
    - фактические затраты — `order_costs` с `day <= on`;
    - `done_quantity` — сумма `quantity` этих отметок по участку.
  - **Окладники:**
    - `month_marked_hours` — их утверждённые часы за месяц по всем заказам с `work_date <= on`;
    - `month_norm_hours` — по календарю и смене домашнего участка работника.
  - **Параметры расчёта:**
    - коэффициенты сметы — действующие на `order.estimate_date`;
    - участок закрыт, если `completed_at` в поясе цеха приходится не позже `on`;
    - `order_closed` = статус `closed`.
  - **Загрузка:** только заказы `active` и планы с обеими датами; `completed_on` — дата `completed_at` в поясе цеха.

- [ ] **Step 1: Падающие тесты** `tests/test_reports.py`:
  - `test_worked_example_through_db`. Тот же заказ, что в задаче 5, только собранный сервисами:
    - участки ZAG и SB с `auto_approve`; почасовик 400 ₽;
    - по ZAG 11 отметок по 10 ч на 2026-11-02 … 2026-11-12; по SB 10 отметок по 10 ч с `quantity` 0,4 на 2026-11-10 … 2026-11-19;
    - ZAG закрыт 2026-11-15 12:00 MSK; материалы 310 000 ₽ на 2026-11-12;
    - ожидание: `order_economics_on(s, order.id, date(2026, 11, 20))` → `fact_total == D("461200")`, `forecast_total == D("664200")`, `margin_forecast == D("335800")`.
  - `test_pending_and_future_entries_excluded`.
  - `test_salary_across_orders`:
    - календарь — ноябрь 2026 с праздником 2026-11-04, смена 8 ч, оклад 64 000;
    - отметки: 80 ч по заказу A и 40 ч по заказу B, всё утверждено;
    - ожидание: зарплата этого работника в факте A на 2026-11-30 равна `D("32000")`.
  - `test_sections_load_from_db`: планы из задачи 6 в двух `active`-заказах → на 2026-11-12 нагрузка `D("1.625")`; план заказа `draft` не учитывается.
- [ ] **Step 2: Прогнать.** `uv run pytest tests/test_reports.py -q` → FAIL.
- [ ] **Step 3: Реализовать** по правилам.
- [ ] **Step 4: Прогнать.** `uv run pytest -q` → всё зелёное.
- [ ] **Step 5: Коммит.** `git add src/bulat/services/reports.py tests/factories.py tests/test_reports.py`;
  `feat(core): экономика заказа и загрузка участков из БД`.

---

### Task 11: HTTP API

**Files:**
- Create: `src/bulat/api/__init__.py`, `src/bulat/api/app.py`, `src/bulat/api/deps.py`, `src/bulat/api/schemas.py`,
  `src/bulat/api/routers/settings.py`, `orders.py`, `time_entries.py`, `reports.py`, `tests/test_api.py`
- Modify: `src/bulat/cli.py` (+`serve` — uvicorn на `127.0.0.1:8000`), `tests/conftest.py` (+`client`). FastAPI, uvicorn
  и httpx поставлены в задаче 1, SBOM их уже содержит.

**Interfaces:**
- Consumes: все сервисы задач 8–10; `parse_actor`; `q2`.
- Produces:
  - `create_app(session_factory: Callable[[], Session] | None = None) -> FastAPI`. Без аргумента фабрика строится из `BULAT_DATABASE_URL` при первом запросе, а не при импорте. `/docs` и `/redoc` выключены: Swagger UI тянет скрипты с внешнего CDN, а §10 п. 6 требует обходиться «без внешних CDN». Схема — `GET /api/v1/openapi.json`.
  - `deps.get_session` — коммит при успехе, откат при исключении.
  - `deps.get_actor` — читает заголовок `X-Bulat-Actor` вида `kind:name`; без заголовка или при неверном формате → 400 `{"error": "actor_required"}`.
  - `BulatError` → ответ `{"error": code}` (плюс `"detail"`, если оно есть) со статусом `http_status`.
  - JSON: деньги — строки через `q2` («629000.00»); готовность и загрузка — строки с 4 знаками; даты ISO; UUID — строки.
  - Фикстура `client(session)`: переопределяет `get_session` генератором, который отдаёт тестовую сессию и после запроса вызывает `session.commit()` (режим savepoint).
- Маршруты (префикс `/api/v1`; изменения требуют `X-Bulat-Actor`, чтение — нет):

| Метод и путь | Тело → ответ |
|---|---|
| `PUT /shop` | `{name, timezone, unpaid_breaks: [["12:00","13:00"]]}` → 200 |
| `POST /holidays`, `GET /holidays` | `{day, name}` → 201 |
| `POST /coefficients`, `GET /coefficients` | `{valid_from, payroll_charges, overhead}` → 201 |
| `POST /legal-entities`, `POST /counterparties` | `{name, tax_id, tax_branch_code?, vat_mode}` → 201 / 422 `invalid_tax_id` |
| `POST /sections`, `GET /sections`, `POST /sections/{id}/piece-rates` | поля сервисов; `workdays` — список 0–6 → 201 |
| `POST /workers`, `GET /workers`, `POST /workers/{id}/pay-rates` | поля сервисов → 201 |
| `POST /orders`, `GET /orders`, `GET /orders/{id}` | поля `create_order`; `estimate_date` по умолчанию — сегодня в поясе цеха → 201 |
| `POST /orders/{id}/status` | `{status}` → 200 |
| `PUT /orders/{id}/sections`, `/cost-lines`, `/payment-stages` | списки → 200 |
| `POST /orders/{id}/sections/{section_id}/complete` | `{completed_at}` → 200 |
| `POST /orders/{id}/costs` | `{kind, amount, day, note?}` → 201 |
| `POST /time-entries` | `TimeEntryInput` → 201 новая / 200 та же / 409 `time_entry_conflict` |
| `POST /time-entries/approve` | `{approver_id, section_id, work_date}` → 200 `{"approved": n}` |
| `POST /time-entries/{id}/reject` | `{approver_id, reason}` → 200 |
| `GET /orders/{id}/economics?on=ГГГГ-ММ-ДД` | `OrderEconomics`; `on` по умолчанию — сегодня в поясе цеха |
| `GET /sections/load?from=…&to=…` | `{section_id: [LoadDay, …]}` |

- [ ] **Step 1: Падающие тесты** `tests/test_api.py`:
  - `test_actor_required`: `POST /holidays` без заголовка → 400, `{"error": "actor_required"}`;
  - `test_invalid_inn`: 422, `error == "invalid_tax_id"`;
  - `test_time_entry_idempotency`: первый запрос → 201; тот же повтор → 200, тело равно первому; тот же `id` с другими часами → 409 `time_entry_conflict`;
  - `test_economics_without_fact`: `fact_total is None`, `estimate_total == "629000.00"`;
  - `test_economics_worked_example`: `make_worked_example(session)`, затем GET с `on=2026-11-20` → `fact_total == "461200.00"`, `forecast_total == "664200.00"`;
  - `test_mutations_are_journaled_with_header_actor`: после `POST /holidays` последняя запись журнала имеет `actor == "human:test"`;
  - `test_sections_load_endpoint`: на 2026-11-12 `load == "1.6250"`, `overloaded is True`;
  - `test_docs_disabled`: `GET /docs` → 404, `GET /api/v1/openapi.json` → 200.
- [ ] **Step 2: Прогнать.** `uv run pytest tests/test_api.py -q` → FAIL.
- [ ] **Step 3: Реализовать.**
- [ ] **Step 4: Прогнать.** `uv run pytest -q` → всё зелёное.
- [ ] **Step 5: Коммит.** `git add src/bulat/cli.py src/bulat/api/__init__.py src/bulat/api/app.py src/bulat/api/deps.py src/bulat/api/schemas.py src/bulat/api/routers/settings.py src/bulat/api/routers/orders.py src/bulat/api/routers/time_entries.py src/bulat/api/routers/reports.py tests/conftest.py tests/test_api.py`;
  `feat(api): HTTP API ядра`.

---

### Task 12: Импорт сметы из таблицы

**Files:**
- Create: `src/bulat/imports/__init__.py`, `src/bulat/imports/estimate_table.py`, `tests/test_estimate_import.py`
- Modify: `src/bulat/api/routers/orders.py` (openpyxl и python-multipart поставлены в задаче 1),
  `src/bulat/errors.py` (+`EstimateImportError`, `"estimate_import_error"`, `detail={"rows": [...]}`)

**Interfaces:**
- Consumes: `OrderSectionInput`, `replace_order_sections`, `replace_cost_lines` (задача 8).
- Produces:
  - `HEADER = ["тип", "участок", "нормо-часы", "ставка", "объём", "ед", "сумма", "примечание"]`;
  - `RowError(row: int, code: str)`;
  - `EstimateImport(plans: list[OrderSectionInput], cost_lines: list[CostLine])`;
  - `parse_estimate_table(data: bytes, filename: str, sections_by_name: Mapping[str, UUID]) -> EstimateImport` (при ошибках — `EstimateImportError`);
  - `estimate_template_xlsx() -> bytes`;
  - маршруты `POST /api/v1/orders/{id}/estimate-import` (multipart, поле `file`) → 200 `{"sections": n, "cost_lines": m}` и `GET /api/v1/templates/estimate.xlsx`.
- Правила разбора:
  - **Формат файла:** `.xlsx` — первый лист; `.csv` — `utf-8-sig`, разделитель `;`, если он есть в заголовке, иначе `,`.
  - **Заголовок:** сравнивается без учёта регистра и пробелов по краям; не совпал → `RowError(1, "bad_header")`.
  - **Строка «участок»:** участок ищется по `casefold()` имени (ключи `sections_by_name` — тоже в `casefold()`), не найден → `unknown_section`. Нормо-часы должны быть больше 0, иначе `invalid_number`. Пустая ставка → `None`, тогда берётся ставка участка. `position` — порядковый номер строки участка в файле, с 1.
  - **Нетрудовые строки:** типы «материалы», «покупные», «субподряд», «логистика». Сумма должна быть больше 0, иначе `invalid_number`.
  - **Прочее:** неизвестный тип → `invalid_type`. Пустые строки пропускаются.
  - **Числа:** принимаются «1 234,50», «1234.50», «1234,5». Пробелы внутри числа убираются, в том числе неразрывные (U+00A0, U+202F): так выгружает Excel.
  - **Ошибки:** собираются все, а не только первая. Номер строки — как в файле (заголовок — строка 1).

- [ ] **Step 1: Падающие тесты** `tests/test_estimate_import.py`:

```python
OK = ("тип;участок;нормо-часы;ставка;объём;ед;сумма;примечание\n"
      "участок;Заготовка;100;400;;;;\nучасток;Сборка;200;;10;т;;\n"
      "материалы;;;;;;300 000,00;лист\nсубподряд;;;;;;60000;покраска\n")

def test_csv_semicolon_decimal_comma():
    r = parse_estimate_table(OK.encode("utf-8"), "smeta.csv", {"заготовка": ZAG, "сборка": SB})
    assert [(p.section_id, p.norm_hours, p.planned_rate) for p in r.plans] == [(ZAG, D("100"), D("400")), (SB, D("200"), None)]
    assert (r.plans[1].planned_quantity, r.plans[1].unit) == (D("10"), "т")
    assert r.cost_lines == [CostLine(CostKind.MATERIALS, D("300000")), CostLine(CostKind.SUBCONTRACT, D("60000"))]

def test_errors_are_collected_with_row_numbers():
    bad = ("тип;участок;нормо-часы;ставка;объём;ед;сумма;примечание\n"
           "участок;Покраска;10;;;;;\nучасток;Сборка;-5;;;;;\nпрочее;;;;;;100;\n")
    with pytest.raises(EstimateImportError) as e:
        parse_estimate_table(bad.encode(), "x.csv", {"сборка": SB})
    assert e.value.detail["rows"] == [{"row": 2, "code": "unknown_section"}, {"row": 3, "code": "invalid_number"},
                                      {"row": 4, "code": "invalid_type"}]
```

  Ещё три теста:
  - `test_csv_with_bom` — тот же OK в кодировке `utf-8-sig`, результат тот же;
  - `test_xlsx_roundtrip` — те же строки через openpyxl, результат тот же;
  - `test_template_parses_empty` — шаблон разбирается в `EstimateImport([], [])`.

  И тест API `test_api_import`: загрузка файла → 200 `{"sections": 2, "cost_lines": 2}`.
- [ ] **Step 2: Прогнать.** `uv run pytest tests/test_estimate_import.py -q` → FAIL.
- [ ] **Step 3: Реализовать.**
- [ ] **Step 4: Прогнать.** `uv run pytest -q` → всё зелёное.
- [ ] **Step 5: Коммит.** `git add src/bulat/imports/__init__.py src/bulat/imports/estimate_table.py src/bulat/api/routers/orders.py src/bulat/errors.py tests/test_estimate_import.py`;
  `feat(core): импорт сметы из xlsx и csv`.

---

### Task 13: Демо-цех

**Files:**
- Create: `src/bulat/demo/__init__.py`, `src/bulat/demo/seed.py`, `tests/test_demo_seed.py`
- Modify: `src/bulat/cli.py` (+`demo seed`), `src/bulat/errors.py` (+`DemoRefused`, `"demo_refused"`), `README.md`
  (как поднять демо)

**Interfaces:**
- Consumes: сервисы задач 8–9; `complete_inn` (задача 3); `sections_load`, `order_economics_on` (задача 10).
- Produces:
  - `DemoSummary(sections: int, workers: int, orders: int, time_entries: int)`;
  - `seed_demo(s, *, today: date, seed: int = 7) -> DemoSummary`. Если в базе уже есть заказ → `DemoRefused`;
  - CLI `uv run bulat demo seed --today ГГГГ-ММ-ДД [--seed N]` — берёт `BULAT_DATABASE_URL`, печатает сводку, коммитит. При отказе — код выхода 2 и `demo_refused`.
- Содержимое (всё вымышленное; генератор — `random.Random(seed)`):
  - **Цех:**
    - актор `Actor("system", "demo-seed")`;
    - «Демо-цех», Europe/Moscow, обед 12:00–13:00;
    - праздник 2026-11-04;
    - коэффициенты с 2026-01-01: 0,30 / 0,45.
  - **Участки** по порядку: Заготовка, Сборка, Обварка, Подготовка, Покраска, Склад, Отгрузка.
    - люди: 3 / 4 / 3 / 2 / 2 / 1 / 2;
    - смена 8 ч, пн–пт;
    - ставки: 400 / 450 / 480 / 380 / 420 / 350 / 350;
    - сдельные расценки за т: Сборка 2500, Обварка 3000;
    - у Покраски `auto_approve` выключен, у остальных включён.
  - **Юрлица и клиенты:**
    - юрлица «ООО «Демо-Металл»» (`vat`) и «ИП Демо» (`usn`);
    - 4 клиента;
    - все ИНН = `complete_inn("00" + цифры генератора)`, КПП ООО — тоже с «00».
  - **Работники:** 14, у каждого фамилия из фиксированного вымышленного списка и инициал. Мастера Заготовки и Сборки — оклад 80 000; рабочие Сборки и Обварки — сдельщики; остальные — почасовые, 350–480 ₽. Число людей участка (`people`) — настройка ёмкости, со списком работников оно не сверяется.
  - **Заказы** «Д-001» … «Д-008»: 2 закрытых, 4 активных, 2 черновика. У каждого смета по участкам, нетрудовые строки и этапы оплаты 30/70.
  - **Отметки:** у активных и закрытых заказов — в окнах участков по рабочим дням, 6–10 ч; сдельщики отмечают ещё и тонны (0,2–0,6 т). На Покраске за два последних дня отметки остаются `pending`.
  - **Факт и загрузка:** материалы — фактом у активных и закрытых заказов. Один активный заказ ставит Сборке загрузку больше 100 % в окне [today, today + 13].

- [ ] **Step 1: Падающие тесты** `tests/test_demo_seed.py`:
  - `test_seed_refuses_when_orders_exist`.
  - `test_seed_is_deterministic`:
    - внутри `session.begin_nested()` засеять и снять снимок `{номер: forecast_total}`, затем откатить вложенную транзакцию;
    - засеять ещё раз и снять снимок;
    - снимки должны совпасть.
  - `test_seed_is_sane`:
    - у активных заказов `fact_total is not None` и `forecast_total > 0`;
    - у закрытых `margin_fact is not None`;
    - все ИНН начинаются с «00» и проходят `RU.validate_tax_id`;
    - в журнале есть записи с `actor == "system:demo-seed"`.
  - `test_seed_has_overload_in_two_weeks`: хотя бы один `LoadDay.overloaded` в `sections_load(s, today, today + 13 дней)`.
  - `test_cli_seed`:
    - отдельная база `bulat_cli` (`pg_server.psql("CREATE DATABASE bulat_cli;")`, затем `alembic upgrade head`);
    - `main(["demo", "seed", "--today", "2026-11-20"])` с `BULAT_DATABASE_URL` на неё → 0;
    - повторный вызов → 2.
- [ ] **Step 2: Прогнать.** `uv run pytest tests/test_demo_seed.py -q` → FAIL.
- [ ] **Step 3: Реализовать** по описанию.
- [ ] **Step 4: Прогнать.** `uv run pytest -q` → всё зелёное.
- [ ] **Step 5: Коммит.** `git add src/bulat/demo/__init__.py src/bulat/demo/seed.py src/bulat/cli.py src/bulat/errors.py README.md tests/test_demo_seed.py`;
  `feat(demo): демо-цех одной командой`.

---

## Проверка плана целиком

- [ ] `uv run pytest -q` из корня → всё зелёное, хвост вывода вставить в отчёт.
- [ ] `uv run bulat sbom` совпадает с `docs/sbom.md` (иначе — `--write` и отдельный коммит).
- [ ] `git status` чистый; `git log --oneline` — 13 коммитов этого плана.
- [ ] `BACKLOG.md`: план 1 — «готов», следующий — план 2 «Деньги».
