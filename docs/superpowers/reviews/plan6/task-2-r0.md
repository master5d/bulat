# Ревью задачи 2 плана 6 Булата

## Spec compliance

- ✅ Сигнатура `reader` имеет обязательный keyword-only `roles`, необязательный `devices` и возвращает dependency: `src/bulat/api/deps.py:103-119`.
- ✅ Dependency проставляет все три метки (`__bulat_reader__`, `__bulat_reader_roles__`, `__bulat_reader_devices__`): `src/bulat/api/deps.py:116-118`.
- ✅ Ролевая проверка человека возвращает `role_forbidden` для роли вне `roles`, а рабочий и планшет отвергаются: `src/bulat/api/deps.py:105-114`.
- ✅ `/auth/me` и `/workers` используют `ANY_HUMAN`: `src/bulat/api/routers/auth.py:51-52`, `src/bulat/api/routers/settings.py:110`.
- ✅ Остальные текущие GET используют `OFFICE`; модульные `HUMAN_READ` и `AGENT_READ` обновлены в `actions.py`, `decisions.py`, `money.py`, `orders.py`, `outbox.py`, `reports.py`, `settings.py` (дифф `22f04dd..c782596`).
- ✅ `test_every_get_declares_roles` проверяет ровно одну метку, тип `frozenset` и подмножество `UserRole`: `tests/test_read_roles.py:20-30`.
- ✅ `test_master_readable_exact` проверяет точное множество мастерских GET: `tests/test_read_roles.py:32-42`.
- ✅ `test_master_403_on_money_and_profit` проверяет все 11 перечисленных брифом путей и точное тело ошибки: `tests/test_read_roles.py:46-57`.
- ⚠️ `test_master_reads_floor_lists` должен проверять `200`, но проверяет лишь отсутствие `401/403`: `tests/test_read_roles.py:59-63`; это не соответствует брифу `task-2-brief.md:20`.
- ⚠️ `test_staff_reads_money` имеет ту же ослабленную проверку вместо `200` для всех трёх маршрутов: `tests/test_read_roles.py:65-69`; это не соответствует `task-2-brief.md:21`.
- ⚠️ Падающий прогон из шага 2 не подтверждён диффом; по принятой методике тесты в этом ревью не запускались. Отчёт исполнителя лишь заявляет проверки в `task-2-report.md:13-61`.
- ✅ Изменения ограничены файлами, перечисленными в брифе; `docs/superpowers/specs/` не изменён.

## Issues

### Important

1. `tests/test_read_roles.py:62-68` — проверки успешного чтения ослаблены с требуемого `status_code == 200` до `status_code not in (401, 403)`. Это пропускает `404`, `422` и другие ошибки обработчика, поэтому тесты могут пройти при фактически неработающем чтении и не подтверждают требования для мастера и staff. Исправить на точную проверку `200` (и, если нужна пустая база, подготовить данные так, чтобы обработчики вернули `200`).

### Critical

Нет.

### Minor

Нет подтверждённых находок.

## Strengths

- Ролевые метки проверяются на реальных FastAPI route contexts через `iter_route_contexts`, а не только по исходному тексту: `tests/test_read_roles.py:9-18`.
- Проверка точного множества мастерских чтений предотвращает случайное расширение доступа мастера к офисным и финансовым GET: `tests/test_read_roles.py:32-42`.
- Денежные и экономические маршруты явно покрыты точным `403` и `role_forbidden`: `tests/test_read_roles.py:49-57`.
- Реализация сохраняет отдельную политику для агентов и устройств, одновременно публикуя метаданные для route-completeness: `src/bulat/api/deps.py:103-118`.

## Вердикт

spec ✅, quality changes requested
