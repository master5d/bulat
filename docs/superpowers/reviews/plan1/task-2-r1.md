# Ревью задачи 2 плана 1, раунд починки 1

Рубрика: re-review-prompt.md (superpowers 7.0.0). Дифф: снимок r0 → рабочее дерево (`review-task-2-r1.diff`). Сабагенты не запускались, дерево не менялось.

## Finding Verdicts

1. **Запрет по подстроке пропускает полное имя лицензии (Affero/General Public License)** — ADDRESSED.
   - `src/bulat/sbom.py:94-99`: добавлены `"AFFERO"` и `"GENERAL PUBLIC LICENSE"`, так что `GNU Affero General Public License v3` и `GNU General Public License v2 or later` дают `True`.
   - `src/bulat/sbom.py:92`: LGPL-ветка расширена на `"LIBRARY"`, поэтому `GNU Library or Lesser General Public License (LGPL)` и `GNU Library General Public License v2` остаются `False`; порядок проверок (разрешение раньше запрета) сохранён.
   - `tests/test_licenses.py:19-22`: все четыре параметра, названные в находке и в добавке контроллера, на месте. Разбор вручную по коду: каждый из четырёх даёт ожидаемое значение. Отчёт исполнителя и пакет приёмки: 17 passed.
2. **`return 2` после `parser.error` недостижим** — ADDRESSED. `src/bulat/cli.py:17-22`: ветка `if args.command == "sbom"`, `parser.error(...)` и `return 2` удалены; при `required=True` единственная подкоманда — sbom, тело выполняется безусловно.
3. **`print(rendered, end="")` при перенаправлении вывода идёт в локальной кодировке** — ADDRESSED. `src/bulat/cli.py:21`: `sys.stdout.buffer.write(rendered.encode("utf-8"))` — байты UTF-8 без перекодировки и без CRLF (бинарный буфер); `import sys` добавлен на `src/bulat/cli.py:4`. Пакет приёмки: `docs/sbom.md` байт в байт равен снимку r0, `bulat sbom` rc 0.

## New Breakage in the Fix Diff

Critical/Important: нет.

- Minor, `src/bulat/sbom.py:92`: слово `"LIBRARY"` в разрешающей ветке шире, чем нужно. Строка вида `GPL-2.0 with library exception` или любая GPL-лицензия с упоминанием «library» теперь вернёт `False` (разрешено). Чинить, когда понадобится: сравнивать `"LIBRARY GENERAL PUBLIC"` вместо голого `"LIBRARY"`. Вариант из самого задания контроллера (названия «Lesser» и «Library General Public License») покрыт и сейчас; текущий SBOM на это не опирается.
- Minor, `src/bulat/cli.py:21`: `sys.stdout.buffer` отсутствует, если stdout подменён объектом без `.buffer`. Для `capsys`/`capfd` pytest буфер есть, для реального запуска тоже; сейчас не проявляется.

## Out-of-Scope Observations

- `tests/` не содержит теста CLI: ни `bulat sbom` в stdout (в том числе проверки, что вывод — UTF-8 без CRLF), ни `--write`. Находка 3 держится на ручном прогоне, регрессию тест не поймает.
- `src/bulat/cli.py:19`: `Path("docs/sbom.md")` зависит от cwd — `--write` из другого каталога пишет не туда или падает. Код починка не трогала.

## Итог раунда

**Fix round:** все находки ADDRESSED, новой Critical/Important поломки нет. Две Minor-записи выше — в журнал контроллера для финального ревью.

VERDICT KEEP | fixes ✅
