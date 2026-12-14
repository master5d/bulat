# Ревью задачи 1 Булат — раунд исправлений 1

## Находки

1. **Critical №1 — ADDRESSED.** В миграции `0005` имена ограничений и ключей передаются через `op.f(...)` в `upgrade()` и `downgrade()`: `migrations/versions/0005_worker_auth.py:27-31`, `migrations/versions/0005_worker_auth.py:34-66`, `migrations/versions/0005_worker_auth.py:75-87`.

2. **Critical №2 — ADDRESSED.** Модель и миграция содержат `pin_hash` длиной 255, `pin_failures` типа `SmallInteger` с default/server default 0 и `pin_locked_until` с timezone-aware `DateTime`: `src/bulat/db/models.py:467-470`, `migrations/versions/0005_worker_auth.py:57-60`.

3. **Important №3 — ADDRESSED.** В модели и миграции `owner` содержит четыре ветки W1, `human_expires` заменено на `expires`, добавлено `label_length`; downgrade удаляет новые ограничения и восстанавливает старые: `src/bulat/db/models.py:376-386`, `migrations/versions/0005_worker_auth.py:33-50`, `migrations/versions/0005_worker_auth.py:75-84`.

4. **Important №4 — ADDRESSED.** CHECK W2 названы `badge_pair`, `pin_pair`, `pin_failures_nonneg` и используют требуемые выражения; в модели и миграции имена и выражения совпадают: `src/bulat/db/models.py:474-477`, `migrations/versions/0005_worker_auth.py:64-66`.

## Новая поломка

Не обнаружена. В рассмотренном diff изменены только миграция, модель и проверки миграции; новые проверки закрепляют требуемые имена, типы и ограничения (`tests/test_migrations.py:340-367`, `tests/test_migrations.py:403-416`). Прогоны тестов в рамках этого ревью не выполнялись.

## Вердикт

all addressed
