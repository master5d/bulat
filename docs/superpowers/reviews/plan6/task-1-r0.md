# Ревью задачи 1 Булат, план 6

## Spec compliance

- ❌ Токены `WORKER`/`TABLET`, префиксы и `new_badge_secret()` добавлены: `src/bulat/domain.py:142-147`, `src/bulat/security.py:14-16,49-51`. Но миграция не сможет снять исходные CHECK: в базе имена `ck_api_tokens_owner` и `ck_api_tokens_human_expires`, а код удаляет `owner` и `human_expires`: `migrations/versions/0005_worker_auth.py:30-31`; исходные имена заданы в `migrations/versions/0003_decisions.py:51-57`.
- ❌ W2-схема `WorkerCredential` неполна: отсутствует обязательная колонка `pin_locked_until`, `pin_hash` имеет `String(128)` вместо `String(255)`, а `pin_failures` — `Integer` вместо `SmallInteger`: `src/bulat/db/models.py:460-480`, `migrations/versions/0005_worker_auth.py:48-60`.
- ❌ Имена CHECK W2 не соответствуют брифу (`badge_pair`, `pin_pair`, `pin_failures_nonneg`): модель и миграция используют `badge_consistent`, `pin_consistent`, `pin_failures_positive`: `src/bulat/db/models.py:474-480`, `migrations/versions/0005_worker_auth.py:58-60`.
- ❌ Ограничения W1 реализованы не теми CHECK: отдельного `expires` с правилом `kind = 'agent' OR expires_at IS NOT NULL` нет; срок встроен только в ветки `worker`/`tablet`, поэтому агент без срока и человек без срока проходят. `label_length` проверяет только нижнюю границу, хотя требование — `BETWEEN 1 AND 64`: `src/bulat/db/models.py:376-384`, `migrations/versions/0005_worker_auth.py:33-45`.
- ✅ `resolve_token` отбрасывает архивного рабочего и истёкший/отозванный токен: `src/bulat/services/users.py:214-227`.
- ✅ `token_actor`, `Principal`, разбор пяти видов акторов, запрет устройств на `human_action`/`reader` и logout для рабочего/планшета реализованы: `src/bulat/services/users.py:189-203`, `src/bulat/journal.py:28-39`, `src/bulat/api/deps.py:42-91`, `src/bulat/api/routers/auth.py:43-48`.
- ⚠️ Секреты, пути URL/логов и поведение последующих маршрутов выпуска бейджа/ПИН из этого diff проверить нельзя: в задаче присутствует только модель, токены и общие зависимости; соответствующие маршруты относятся к последующим задачам.
- ⚠️ Фактический прогон тестов не выполнялся по условиям пакета; заявленные исполнителем результаты находятся только в `.superpowers/sdd/2026-11-04-bulat-part1-worker/task-1-report.md:8-11`.

## Issues

1. **Critical — `migrations/versions/0005_worker_auth.py:30-31`**. `upgrade()` удаляет несуществующие имена исходных ограничений (`owner`, `human_expires`) вместо `ck_api_tokens_owner` и `ck_api_tokens_human_expires`. Миграция 0005 остановится на `drop_constraint`, поэтому таблица и новые токены не устанавливаются.

2. **Critical — `src/bulat/db/models.py:460-480`, `migrations/versions/0005_worker_auth.py:48-60`**. Модель и миграция не содержат `pin_locked_until` и не соответствуют типам/контракту W2. Будущий lockout ПИН некуда сохранять, а схема ORM и схема БД расходятся с брифом.

3. **Important — `src/bulat/db/models.py:376-384`, `migrations/versions/0005_worker_auth.py:33-45`**. Не создан CHECK `expires`, а `label_length` не ограничивает длину сверху. Это позволяет некорректным комбинациям срока токена пройти owner-логику и оставляет требование ограничения длины на неименованном поведении `VARCHAR(64);` заявленный контракт CHECK не выполнен.

4. **Important — `src/bulat/db/models.py:474-480`, `migrations/versions/0005_worker_auth.py:58-60`**. Имена CHECK W2 изменены относительно требуемых. Это ломает ожидаемую сверку имён моделей и миграций и делает downgrade/диагностику схемы несовместимыми с контрактом задачи.

## Strengths

- Секреты API-токенов по-прежнему хэшируются; добавлен отдельный генератор бейдж-секрета без записи сырого значения в модель: `src/bulat/security.py:14-16,49-51`.
- Для `badge_hash` и `pin_hash` выставлена журнальная редация: `src/bulat/db/models.py:462-465`.
- Owner CHECK расширен до четырёх видов и добавлены FK `worker_id`/`section_id`: `src/bulat/db/models.py:366-384`, `migrations/versions/0005_worker_auth.py:23-28,33-45`.
- Автор logout для устройства формируется по требуемой форме `worker:<personnel_no>` либо `tablet:<token.id>`: `src/bulat/services/users.py:189-198`.
- Downgrade удаляет токены новых видов до восстановления старого owner CHECK: `migrations/versions/0005_worker_auth.py:63-77`.

## Вердикт

spec ❌ | quality changes requested
