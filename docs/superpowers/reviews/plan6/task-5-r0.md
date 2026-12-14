# Ревью задачи 5 Булат, план 6

Основание: полный `.superpowers/sdd/2026-11-04-bulat-part1-worker/review-5.diff`, бриф задачи 5, отчёт исполнителя и Global Constraints. Код и тесты в рабочем дереве этим ревью не менялись.

## Spec compliance

- ✅ Интерфейсы `DEVICES`, `device_action`, `WorkerTimeEntryInput` и потребление `submit_time_entry(..., now)`, `effective`, `money`, `fixed`, `work_date` реализованы по брифу: `src/bulat/api/deps.py:85-106`, `src/bulat/api/schemas.py:240-250`, `src/bulat/api/routers/worker.py:87-129`, `src/bulat/services/worker_app.py:29-34`.
- ✅ `POST /worker/time-entries` использует `device_action("time_entry.submit", DEVICES)`, выбирает `worker_id` и `source` по виду токена, журналирует через `principal.actor()`, различает новую и повторную отметку: `src/bulat/api/routers/worker.py:87-129`.
- ✅ `worker_me` возвращает виды worker/tablet/human, актуальную схему без ставки, дату цеха, timezone и участки без `planned_rate`: `src/bulat/services/worker_app.py:37-81`.
- ✅ `worker_orders` отдаёт только активные заказы в списке, одиночный заказ в любом статусе, сортирует участки и выдаёт `completed` как boolean; денежные и плановые ставки не сериализуются: `src/bulat/services/worker_app.py:84-122`.
- ✅ `worker_summary` агрегирует день и месяц, отделяет approved/pending, исключает rejected из итогов, рассчитывает piece pay только при `include_pay=True` и сортирует дневные отметки по требуемому ключу: `src/bulat/services/worker_app.py:125-238`.
- ✅ `tablet_roster` фильтрует архивных работников, ставит работников участка планшета первыми, сортирует по табельному номеру и не возвращает `pin_hash`: `src/bulat/services/worker_app.py:241-267`.
- ✅ Роли маршрутов совпадают с W6; `MASTER_READABLE` дополнен ровно тремя маршрутами рабочего приложения: `src/bulat/api/routers/worker.py:132-191`, `tests/test_read_roles.py:7-15`.
- ✅ Ответ `POST /worker/tablet/pin` содержит `worker` и `summary` на `shop_today` с `include_pay=True`: `src/bulat/api/routers/worker.py:49-84`.
- ✅ Локализация нового кода ошибки заявлена в изменённом файле; наличие ключа покрыто заявленным web errors-gate в отчёте исполнителя: `web/src/i18n/ru.ts:769-790`, `.superpowers/sdd/2026-11-04-bulat-part1-worker/task-5-report.md:89-107`.
- ✅ Тестовый файл содержит все 11 сценариев из брифа, включая повторы, роли устройств, core rules, отсутствие денег, расчёт сдельной оплаты, roster, `/worker/me` и PIN summary: `tests/test_worker_api.py:27-570`.
- ✅ В диффе нет адресов узлов, ключей, имён пулов шлюза или локальных путей машины; изменены только файлы, перечисленные в брифе: `review-5.diff:1-10`.
- ⚠️ Cannot verify from diff — фактическое выполнение pytest, Vitest, typecheck и build; отчёт исполнителя заявляет коды 0 и `788 passed`/`128 passed`, но по условиям пакета прогон не выполнялся: `.superpowers/sdd/2026-11-04-bulat-part1-worker/task-5-report.md:70-153`.
- ⚠️ Cannot verify from diff — секреты и хранилища PWA (URL/localStorage/IndexedDB) реализованы в других задачах и в этом диффе не изменялись; в изменённых файлах нет новых мест для таких данных. За PIN-сверку отвечает неизменённый в этом пакете `worker_auth.py`.

## Issues

Не найдено подтверждённых проблем. Тесты в диффе содержат содержательные проверки результата и не ослабляют эталонные условия. Непроверенные прогоном свойства отмечены выше как `Cannot verify from diff`, а не как находки.

## Strengths

- Граница доступа устройств объявлена централизованно через `device_action` и `reader`, включая явное `DEVICES`.
- Денежные данные рабочего приложения ограничены намеренным `piece_pay`; ответы заказов, профиля и roster строятся явными payload-словарями.
- Повтор отметки возвращает 200 только после проверки совпадения сервисом, а журнал получает actor устройства.
- Набор API-тестов напрямую отражает сценарии брифа, включая отрицательные ответы и скрытие коммерческих полей.

## Вердикт

spec ✅

quality approved
