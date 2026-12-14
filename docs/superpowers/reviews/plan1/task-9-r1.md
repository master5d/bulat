# Ревью задачи 9, раунд починки 1 (r1)

## Finding Verdicts

1. **Проверка «есть ли id» и вставка не атомарны (гонка одного UUID → 409 вместо 200)** — ADDRESSED.
   `src/bulat/services/time_entries.py:157-168`: вставка и `flush` внутри `s.begin_nested()`; на `IntegrityError` запись
   перечитывается по `data.id` (стр. 163). Нет записи → `raise` исходной ошибки (стр. 164-165); есть и `_same` →
   `(existing, False)` (стр. 166-167); расходится → `TimeEntryConflict` (стр. 168).
   По существу: журнал не ломается — `_record` (`src/bulat/journal.py:58-105`) работает в `before_flush` и добавляет
   `JournalEntry` в тот же flush, то есть внутри точки сохранения; при её откате уходят и неудавшаяся отметка, и её
   строка журнала. Тест `tests/test_time_entries.py:185-204` проверяет ровно это: одна отметка, одна строка журнала
   сущности `time_entries`. Уровень изоляции не задан (`src/bulat/db/session.py:15`) → по умолчанию PostgreSQL READ COMMITTED:
   повторное чтение после отката видит закоммиченную запись первого запроса. Блокировки: второй INSERT ждёт коммита
   первого и затем падает по pk — ветка перечитывания именно под этот случай.
2. **`reject_entry` писал отклонившего в `approved_by`/`approved_at`; правка вне `acting`** — ADDRESSED.
   `time_entries.py:201-203`: внутри `with acting(...)` меняется только `entry.status`; присваиваний `approved_by`/`approved_at`
   больше нет. Тест `tests/test_time_entries.py:143-145` проверяет `approved_by is None` и `reason == "wrong shift"` в журнале.
3. **Неиспользуемый импорт `InvalidInterval`** — ADDRESSED. Удалён из импортов `time_entries.py:24-32`; тестовый файл импортирует
   его сам (стр. 120 диффа) и использует.
4. **Пробелы в тестах** — ADDRESSED. Добавлены: причина и правило п. 2 в `test_reject_only_pending`; `test_reject_needs_section_member`
   (`NotSectionMember`); `test_no_coefficients_rejected` (`NoEffectiveRate`); `test_interval_edges` — через полночь
   (8.00 ч, дата начала), конец раньше начала (`InvalidInterval`), `incomplete_interval`, `invalid_amount`.
   Прогон ревьюера: `uv run --offline pytest -q` → 117 passed, rc=0.
5. **Работник и участок отметки не сверяются** — записанная граница (роли и допуск — план 3), в раунде не чинится по решению
   контроллера. Состояние кода не менялось, расхождения с записью нет — ADDRESSED как граница; в итог не входит.

## New Breakage in the Fix Diff

Critical/Important — нет. Minor:

- Minor: тест гонки (`tests/test_time_entries.py:185-204`) моделирует гонку подменой `session.get`; ветки `existing is None → raise`
  (`time_entries.py:164-165`) и «расходится → `TimeEntryConflict`» (стр. 168) тестами не покрыты. Чинить: два теста с тем же
  `racing_get` — один с реально отсутствующей записью (мок `flush`, бросающий `IntegrityError`), другой с изменённым `hours`.
  Не блокирует.

## Out-of-Scope Observations

- `time_entries.py:154-155`: при `auto_approve` ставится `approved_at`, а `approved_by` остаётся `None` — поле «утвердил» у
  автоутверждённой отметки пусто (кто утвердил — только в журнале с `reason="auto_approve"`). Вне диффа; сверить с API задачи 11.

## Итог раунда

**Fix round:** все находки ADDRESSED, новой поломки Critical/Important нет. Открытых нет; одна Minor (покрытие веток тестами).

VERDICT KEEP | fixes ✅
