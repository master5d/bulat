# Ревью задачи 2 (плана 1): лицензии и SBOM — раунд 0

База `eed7c57`, голова — рабочее дерево (не закоммичено, по правилу лаборатории это не находка).

## Spec Compliance

- ✅ Spec compliant. Файлы брифа на месте: `src/bulat/sbom.py`, `src/bulat/cli.py`, `docs/sbom.md`, `tests/test_licenses.py`, `pyproject.toml` (`[project.scripts] bulat = "bulat.cli:main"`, pyproject.toml:22-23).
  - Интерфейсы совпадают с брифом: `DistInfo` frozen (sbom.py:125-129), `runtime_distributions(root="bulat")` (sbom.py:156), `is_denied -> bool | None` (sbom.py:201), `render_sbom` (sbom.py:210), `main(argv=None) -> int` с `sbom [--write]` (cli.py:62-75).
  - Обход начинается с метаданных корня и берёт `Requirement` из `dist.requires` (sbom.py:158-196). Маркер оценивается для каждого запрошенного extra и для `""` (sbom.py:153). Имена идут через `canonicalize_name`. `PackageNotFoundError` пропускается (sbom.py:171-174).
  - Порядок лицензии: `License-Expression` → первая строка `License` короче 100 знаков → классификаторы через «; » → пустая строка (sbom.py:132-147).
  - `is_denied`: пусто → `None`; LGPL/Lesser → `False`; GPL/AGPL → `True` (sbom.py:201-207).
  - `render_sbom`: заголовок, строка про `uv run bulat sbom --write`, таблица `| Пакет | Версия | Лицензия |` с сортировкой по имени (sbom.py:211-220). SBOM записан в UTF-8 без BOM через `write_bytes` (cli.py:72).
  - Тесты дословно соответствуют брифу (test_licenses.py:1-47); `OVERRIDES = {}` оправдан: неизвестных и запрещённых лицензий нет.
- ⚠️ Не проверяется по диффу:
  - `uv.lock` в списке `git add` брифа; в диффе его нет. Добавление `[project.scripts]` lock обычно не меняет, но контроллеру стоит проверить `git status` перед коммитом.
  - `docs/sbom.md` содержит только пакеты, активные на Windows/Python 3.12 (маркеры платформы оцениваются на текущей машине). На Linux/macOS `test_sbom_is_current` может разойтись. Это следствие дизайна брифа, не дефект задачи; решение нужно к моменту CI или установки на другой ОС.
  - Проверено вне диффа (named risk «пакет выпал из замыкания»): в `.venv` `colorama` стоит, но `click 8.5.0` его не требует; `opentelemetry-api` в SBOM законно — его требует `fastapi>=0.162` (extra `full` у starlette не включается). Ложных включений и пропусков не найдено.

## Strengths

- Обход замыкания ведётся по состоянию `(имя, extras)` с `seen` — циклы зависимостей и повторы посещаются корректно. Комментарий sbom.py:186-188 объясняет, почему extras не раскрываются «просто так», а запрашиваются только родителем. Это держит dev-инструменты вне замыкания (проверяет `test_runtime_closure_has_core_and_no_dev_tools`).
- Запись SBOM через `write_bytes` исключает перевод `\n` в CRLF на Windows и BOM (cli.py:72) — это соответствует правилу лаборатории (UTF-8 без BOM, LF).
- Код компактный, одна ответственность на модуль (инспекция/рендер отдельно от CLI), CLI готов к расширению подкомандами.
- Улика GREEN полная: RED (`ModuleNotFoundError`), затем 13 passed в прогоне обёртки вне песочницы; честно названо ограничение PostgreSQL в песочнице.

## Issues

### Critical (Must Fix)

Нет.

### Important (Should Fix)

Нет.

### Minor (Nice to Have)

1. `src/bulat/sbom.py:201-207` — запрет по подстроке «GPL»/«AGPL» пропускает лицензию, названную полностью без аббревиатуры. Реальный классификатор PyPI `License :: OSI Approved :: GNU Affero General Public License v3` не содержит ни «AGPL», ни «GPL», и `is_denied` вернёт `False` (разрешено). Сейчас ни один пакет под это не попадает (все 25 лицензий в SBOM чистые), но запрещающий заслон открывается молча. Это унаследовано от брифа. Чинить: дополнительно проверять `"GENERAL PUBLIC LICENSE"` (при отсутствии «LESSER»/«LGPL» → `True`) и добавить параметры `("GNU Affero General Public License v3", True)` и `("GNU General Public License v2 or later", True)` в `test_is_denied`.
2. `src/bulat/cli.py:72` — `Path("docs/sbom.md")` относителен к текущему каталогу. Из подкаталога команда упадёт с `FileNotFoundError` либо запишет в чужое место; тест читает `Path(__file__).parents[1]`, то есть корень репозитория. Чинить: искать корень вверх от cwd по `pyproject.toml` либо принимать `--output` с дефолтом от корня.
3. `src/bulat/cli.py:77-78` — после `parser.error(...)` (он поднимает `SystemExit`) `return 2` недостижим, а ветка недостижима и сама, потому что `required=True`. Убрать мёртвый код или заменить на `raise AssertionError`/`match`, когда подкоманд станет больше.
4. `src/bulat/cli.py:74` — `print(rendered, end="")` при перенаправлении вывода (`bulat sbom > file` в PowerShell/cmd) идёт в локальной кодировке: на Windows консольный `cp866` не содержит «—», возможен `UnicodeEncodeError`; перенаправление также добавит CRLF. Улика прогона (rc 0) относится к варианту без `cp866`. Чинить: `sys.stdout.buffer.write(rendered.encode("utf-8"))` либо `sys.stdout.reconfigure(encoding="utf-8")`. Не замерено — по источнику.
5. `tests/test_licenses.py` — нет прямых тестов на порядок `_license` (выражение → `License` → классификаторы, граница 100 знаков), на `_active` с extras и на `main(["sbom", "--write"])` (BOM/LF). Дословные тесты брифа это не покрывают; тесты проходят и без этих ветвей, а замыкание проверено лишь косвенно через живое окружение. Добавить 2-3 небольших теста с поддельным `Distribution` и `tmp_path`/`monkeypatch.chdir`.

## Assessment

**Task quality:** Approved

**Reasoning:** Реализация соответствует брифу построчно, замыкание зависимостей и лицензии проверены на живом окружении и правдоподобны, SBOM актуален. Находки — Minor: дыра в распознавании AGPL по полному названию (унаследована от брифа, на текущих данных не срабатывает), относительный путь записи SBOM и пробелы в тестах ветвей.

VERDICT KEEP | spec ✅ | quality Approved
