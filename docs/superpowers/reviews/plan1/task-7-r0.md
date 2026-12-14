# Ревью задачи 7 плана 1 (схема БД, миграция 0001, журнал), раунд 0

База `0d69718`, HEAD — рабочее дерево (не закоммичено, это не находка). Дифф: `review-task-7-r0.diff` (14 файлов). Проверка контроллера: `uv run --offline pytest -q` → `84 passed`, rc 0 (прогнано и здесь, дерево не менялось).

## Spec Compliance

- ❌ Issues found:
  - `migrations/versions/0001_core.py:20-22,32-33` — миграция строится из живого `Base.metadata.sorted_tables`, а не статическим autogenerate-кодом. Бриф, шаг 4: «Сгенерировать `0001_core` на пустой базе» (команда `alembic revision --autogenerate`). Исполнитель сам называет это в отчёте как «замечание» (task-7-report.md, п. 5).
  - `src/bulat/db/models.py:615` — `JournalEntry.id` = `Integer, autoincrement=True` (в PG это `SERIAL`, int4). Бриф: «`id` bigint identity».
  - `src/bulat/journal.py:20-30` (`_record`, ветка insert) — бриф: «при вставке `after` — все колонки». Берутся только колонки из `state.dict`: незаданные nullable-колонки (`archived_at`, `note`, …) и колонки с `server_default` (`created_at`) в `after` не попадают.
- ✅ Остальное соответствует: четыре новых enum в `domain.py`; `JournalActorMissing` с `http_status = 500` и кодом `journal_actor_missing`; соглашение имён в `base.py` дословно; `enum_type` по формуле брифа; таблицы и ограничения моделей сверены построчно с таблицей брифа (UNIQUE, CHECK, FK, типы Numeric, `time_entries.id` без default); SQL триггеров и обратные `DROP` дословно; `acting`/`install`/`parse_actor`/`Actor.label` по интерфейсу; фикстуры `migrated_url`/`session` с `create_savepoint`; перечень файлов задачи покрыт.
- ⚠️ Cannot verify from diff: (1) `alembic upgrade → downgrade base → upgrade` — по слову контроллера rc [0,0,0], в дифф не входит. (2) RED шага 2 не запускался (отчёт, п. 2): TDD-доказательства для этих тестов нет. (3) Совпадение схемы с брифом в БД проверяет только `test_models_match_migrations`, а он при текущей миграции тавтологичен (см. Important 1).

## Strengths

- Журнал собран на одном слушателе `before_flush`: вставка, изменение и удаление различаются, `before`/`after` у изменения берутся из `history` (`journal.py` ветка update), `active_history=True` стоит на всех колонках — `test_update_after_expire_keeps_before` проходит по делу.
- Ошибка по отсутствию актёра поднимается до записи (`JournalActorMissing`), а не молча: журнал нельзя обойти забытым `acting`.
- Решение с отложенным `import JournalEntry` в `_record` оправдано: прямой импорт в `journal.py` дал бы круг `journal → db.models → db/__init__ → session → journal` на частично инициализированном модуле.
- Append-only держится на триггерах БД (ROW и STATEMENT/TRUNCATE), три варианта SQL покрыты параметризованным тестом в savepoint.
- `acting` восстанавливает контекст в `finally`, вложенность не ломает внешний.
- `env.py`: порядок «`sqlalchemy.url` из конфига, иначе `BULAT_DATABASE_URL`», экранирование `%`, понятная ошибка без URL.
- Дисциплина границ: `src` без лишнего, внешних зависимостей не добавлено.

## Issues

### Critical (Must Fix)

нет.

### Important (Should Fix)

1. `migrations/versions/0001_core.py:20-22,32-33` — миграция вызывает `Base.metadata.sorted_tables`. Следствия: (а) любая будущая правка моделей молча переписывает «уже применённую» ревизию 0001: на свежей базе схема изменится, на существующей — нет, расхождение не видно; (б) `tests/test_migrations.py` теряет смысл: БД и `Base.metadata` строятся из одного источника, `compare_metadata(...) == []` выполняется всегда, дрейф моделей и миграций тест не поймает (при этом именно его брифом поручено ловить дрейф); (в) нарушен прямой пункт брифа (шаг 4). Чинить: сгенерировать 0001 командой из брифа на временном pgserver и закоммитить статический код `op.create_table(...)` с именами из соглашения; триггерный SQL оставить как есть. Исполнитель с песочницей без PG мог не суметь — тогда это работа контроллера, но принимать миграцию в нынешнем виде нельзя.
2. `src/bulat/db/models.py:615` — `JournalEntry.id` int4 вместо bigint identity. Журнал — самая быстрорастущая таблица, смена типа первичного ключа позже — миграция с переписыванием таблицы под триггерами append-only. Чинить: `mapped_column(BigInteger, Identity(), primary_key=True)` (тип в метаданных → попадёт в статическую миграцию из п. 1).

### Minor (Nice to Have)

1. `src/bulat/journal.py` (`_record`, insert) — `after` не содержит все колонки (см. Spec). Чинить: после `_set_python_defaults` проходить по `mapper.columns` и для отсутствующих в `state.dict` писать `None` (кроме server_default-колонок — их либо опускать, либо дочитывать после flush).
2. `src/bulat/db/models.py:621-622` — `before`/`after` объявлены `JSONB` с `none_as_null=False`; `None` из `_record` (вставка: `before=None`; удаление: `after=None`) ORM сохранит как JSON `'null'`, а не SQL `NULL` (у JSON `should_evaluate_none` истинно). Через ORM читается как `None`, поэтому `test_insert_is_journaled` (`j.before is None`) зелёный, но `WHERE before IS NULL` в SQL не сработает. Выведено по исходникам SQLAlchemy, не замерено. Чинить: `JSONB(none_as_null=True)`.
3. `src/bulat/journal.py` (`acting`) — вложенный `acting` без `action`/`reason`/`source_doc` не наследует внешние, а стирает их (`pop` при `None`). Бриф требует лишь возврата прежнего контекста на выходе, так что это допустимо, но поведение нигде не зафиксировано и тестом не закреплено; решить и описать (наследование или явный сброс).
4. `src/bulat/journal.py` (`_record`, фильтры `obj.__class__.__name__ != "JournalEntry"`) — сравнение по строке имени, при том что `JournalEntry` уже импортирован в функции; заменить на `isinstance`/`type(obj) is JournalEntry`.
5. `src/bulat/journal.py` (`_set_python_defaults`, `default.arg(None)`) — вызов умолчаний с контекстом `None` сломается на первом умолчании, читающем `ctx` (`ctx.get_current_parameters()`). Сегодня таких нет; оставить комментарий-предупреждение.
6. `src/bulat/db/__init__.py:2` — `from .models import *` без `__all__` в `models.py` выгружает в пространство `bulat.db` всё публичное (`date`, `Decimal`, `uuid4`, `Base`…). Задать `__all__` в `models.py` или импортировать явно.
7. Покрытие тестов (набор тестов брифа выполнен дословно, поэтому это пожелание): нет кейсов на удаление (`before` целиком, `after=None`), на уникальный id `uuid4` при вставке нескольких объектов, на вложенный `acting`, на `parse_actor` (ошибка формата). Эти ветки реализованы и не проверены.
8. `tests/conftest.py:34` — `Config("alembic.ini")` зависит от cwd; по правилу проекта прогон идёт из корня, но надёжнее путь от `Path(__file__).parent.parent`.

## Assessment

**Task quality:** Needs fixes

**Reasoning:** Журнал, модели и триггеры сделаны добротно и совпадают с брифом, но миграция 0001 не статична: она строится из живых метаданных, из-за чего `test_models_match_migrations` тавтологичен, а история схемы дрейфует вместе с моделями. К этому добавляется `JournalEntry.id` int4 вместо bigint identity; обе правки точечные и вместе меняют статический код миграции.

VERDICT DROP | миграцию 0001 сгенерировать статическим autogenerate-кодом (не из Base.metadata) и сделать journal.id bigint identity
