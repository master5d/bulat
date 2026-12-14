# Повторное ревью волны починки финального ревью плана 1 (final r1)

Fix base `7abda2f`, head — рабочее дерево (волна не закоммичена по правилу лаборатории — не находка).
Дифф волны (`review-final-r1-7abda2f..worktree.diff`, 5 файлов, +18 −4) прочитан целиком за один проход сам, без сабагентов;
`git diff --stat 7abda2f` по дереву совпадает с пакетом. Набор тестов не перезапускался ревьюером (рубрика), приёмочные команды
пакета прогнаны в конце.

### Finding Verdicts

- **[final r0 Minor 1] Имена PK `order_cost_lines` / `order_costs` перепутаны в ревизии 0001** — ADDRESSED.
  `migrations/versions/0001_core.py:125` — у `order_cost_lines` теперь `pk_order_cost_lines`; `:136` — у `order_costs`
  `pk_order_costs`. Все 16 PK ревизии сверены с соглашением `src/bulat/db/base.py:12` (`pk_%(table_name)s`) — расхождений нет.
  Других ревизий нет (`migrations/versions/` содержит только `0001_core.py`), ссылок на старые имена в коде нет.
  Заслон от рецидива — `tests/test_migrations.py:15` `test_primary_key_names_follow_convention`: сверяет фактические имена PK
  в мигрированной базе с `pk_<table>` по всем таблицам `Base.metadata`. По отчёту контроллера без правки п. 1 тест падает
  (1 failed) — тест реально ловит дефект.
- **[final r0, парковка T2] `is_denied` пропускает GPL с «GCC Runtime Library Exception» из-за голого `"LIBRARY"`** — ADDRESSED.
  `src/bulat/sbom.py:92` — `"LIBRARY"` заменено на `"LIBRARY GENERAL PUBLIC"`, прочее в функции не тронуто. Строка
  «GNU General Public License v3 or later with GCC Runtime Library Exception» теперь не попадает в разрешающую ветку и
  ловится `"GPL"` → `True`. Старые LGPL-случаи сохранены: «GNU Library General Public License v2» (`tests/test_licenses.py:22`)
  ловится новой подстрокой, «GNU Library or Lesser …» (`:21`) — по `"LESSER"`/`"LGPL"`. Новый случай — `tests/test_licenses.py:23`
  с ожиданием `True`; по отчёту контроллера без правки п. 2 он падает.
- **[final r0, парковка T13] README, раздел «Демо»: строка о номинальной мощности против числа работников** — ADDRESSED.
  `README.md:24` (внутри раздела «## Демо», `README.md:9`). Числа сверены ревьюером с засевом: `src/bulat/demo/seed.py:51-59`
  — 7 участков, Σ people = 3+4+3+2+2+1+2 = 17; `src/bulat/demo/seed.py:60` — Σ работников 2+4+3+2+1+1+1 = 14. Утверждение «загрузка
  считается по номинальной мощности» подтверждено кодом: `src/bulat/workcal.py:52-55` (`shift_hours * people`), вызов —
  `src/bulat/load.py:54`, источник — `section.people` в `src/bulat/services/reports.py:172`.

### New Breakage in the Fix Diff

None.

Проверено: переименование PK меняет только имя ограничения в ревизии, которая по разбору не отгружена ни одной установке, —
downgrade (`drop_table`) имён PK не использует; новый тест закрывает движок в `finally`; узкая подстрока `"LIBRARY GENERAL PUBLIC"`
не сужает разрешение ни для одного из прежних параметров `test_is_denied`; строка README не содержит данных, кроме чисел демо.
Реальных персональных данных и ИНН в диффе нет.

### Out-of-Scope Observations

- Minor · `src/bulat/sbom.py:92` — разрешающая ветка по-прежнему построена на подстроках `"LESSER"` и `"LGPL"` и проверяется
  раньше запрещающей: составная строка вида «GPL-3.0-only OR LGPL-2.1» или «GPL … with Lesser …-exception» уйдёт в «разрешено».
  Сейчас таких лицензий в замыкании нет (sbom не изменился). Чинить, если понадобится: разбирать SPDX-выражение по операндам
  (или сначала проверять запрещающие маркеры вне LGPL-токенов) и добавить случай в `test_is_denied`. В BACKLOG, не в эту волну.
- Строки отчёта исполнителя (Codex, `delegate-runs/final-fix1/codex.txt`) ревьюеру не переданы; результаты тестов взяты из пакета
  контроллера (177 passed; контрольные прогоны «без правки» — 1 failed на каждую). Не находка по коду.

### Итог раунда

**Fix round:** All findings addressed, no new Critical/Important breakage. Открытых нет.

VERDICT KEEP | fixes ✅
