# Ревью r1 — задача 7 плана 1, раунд починки 1

### Finding Verdicts

1. **Миграция строит таблицы из живого `Base.metadata`** — ADDRESSED. `migrations/versions/0001_core.py:16-180` — статические `op.create_table(...)`, 16 штук; `downgrade()` (строки 206-225) — 3 `DROP` (триггеры, функция), затем 16 `op.drop_table` в обратном порядке зависимостей. В файле нет `bulat` и `Base`/`metadata` (grep по файлу пуст; они остаются только в `migrations/env.py:5-15` как `target_metadata`, что нормально). SQL триггеров (строки 197-203) на месте дословно. `test_models_match_migrations` (`tests/test_migrations.py:8-12`) теперь сравнивает живые модели с базой, построенной статическим кодом, — больше не тавтологичен: дрейф моделей даст непустой `compare_metadata`.
2. **`JournalEntry.id` — int4 `SERIAL`, нужен bigint identity** — ADDRESSED. `src/bulat/db/models.py:213` — `BigInteger, Identity(), primary_key=True`; миграция `0001_core.py:38` — `sa.BigInteger(), sa.Identity(always=False)`.
3. **`after` при вставке — не все колонки** — ADDRESSED. `src/bulat/journal.py:76-82`: после `_set_python_defaults` колонка в `state.dict` пишется, не заданная без `server_default` — `None`, с `server_default` (`at`, `created_at`) пропускается; ровно по решению контроллера. Тест `test_insert_after_lists_unset_nullable_columns` (`tests/test_journal.py`).
4. **`before`/`after` без `none_as_null=True`** — ADDRESSED. `models.py:219-220` и миграция `0001_core.py:45-46`. Тест `test_insert_before_is_sql_null` проверяет `WHERE before IS NULL` → 1.
5. **Фильтры по имени класса** — ADDRESSED. `journal.py:58-60` — `isinstance(obj, JournalEntry)` в трёх списках; строк `__class__.__name__` не осталось.
6. **Комментарий у `default.arg(None)`** — ADDRESSED. `journal.py:51` — комментарий про `ctx.get_current_parameters()` стоит над вызовом.
7. **`from .models import *` без `__all__`** — ADDRESSED. `models.py:16-33` — `__all__` с 16 моделями (все 16 таблиц покрыты).
8. **`Config("alembic.ini")` от cwd** — ADDRESSED. `tests/conftest.py:35` — `Path(__file__).resolve().parents[1] / "alembic.ini"`.

Новые тесты (`test_delete_is_journaled`, `test_insert_before_is_sql_null`, `test_insert_after_lists_unset_nullable_columns`, `test_parse_actor_roundtrip`, `test_parse_actor_rejects_bad_label` ×4) присутствуют, утверждения точные, как в пакете.

### New Breakage in the Fix Diff

None.

Проверка: `uv run --offline pytest -q` (с `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`) → 92 passed за 36 с; `grep -c` по `create_table|drop_table` в миграции → 32 (16+16). Не проверено: upgrade → downgrade → upgrade вручную (опираюсь на отчёт исполнителя, rc [0,0,0]; тест-фикстура `migrated_url` upgrade прогоняет).

### Out-of-Scope Observations

- `tests/test_journal.py::test_insert_after_lists_unset_nullable_columns` берёт `select(JournalEntry)...one()`, а `test_insert_before_is_sql_null` считает `count(*) == 1` — оба опираются на то, что фикстура `session` откатывает данные между тестами. Сегодня это так; при смене изоляции хрупко.
- Minor 3 и остаток Minor 7 ревью r0 отложены в финальное ревью — по решению контроллера, не находка.

### Итог раунда

**Fix round:** All findings addressed, no new Critical/Important breakage.

VERDICT KEEP | fixes ✅
