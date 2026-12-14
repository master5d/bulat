# Task 14 review — plan 6

## Spec compliance

- ✅ `cachedGet` не делает запрос при `navigator.onLine === false`, читает и записывает `meta`, отдаёт `cached: true/false`, использует `ApiError(0, "network_error", null)` при отсутствии записи и очищает запись на 401/404 (`web/src/worker/offline-cache.ts:50-80`).
- ✅ Ответы устройства проходят через `workerFetch`; `workerFetch` получает токен из device-local storage, а `offline-cache.ts` не записывает токен в IndexedDB (`web/src/worker/offline-cache.ts:63-66`, `web/src/worker/worker-client.ts:15-25`).
- ✅ `WorkerMeProvider` использует `cachedGet(kind, "/worker/me", "me")`, отбрасывает кэш с чужим `kind`, пишет `today` только для свежего ответа и повторяет загрузку по событию `online` (`web/src/worker/worker-me.tsx:78-105`, `web/src/worker/worker-me.tsx:122-131`).
- ✅ `HomePage` и `TimerPage` используют требуемые ключи `orders` и `order:<id>`; при отсутствии данных заказа экран таймера скрывает кнопки (`web/src/worker/home-page.tsx:43-55`, `web/src/worker/timer-page.tsx:65-82`, `web/src/worker/timer-page.tsx:278-280`).
- ✅ `WorkerShell` принимает `null` и не рисует ложный бейдж, пока `owner` неизвестен; обе ветки устройства передают `null` в этом состоянии (`web/src/worker/worker-shell.tsx:8-38`, `web/src/worker/worker-app.tsx:106-112`, `web/src/worker/worker-app.tsx:176-182`).
- ⚠️ Условие текста «нет связи и нет кэша» реализовано шире брифа: любое исключение из загрузки выставляет `offlineNoCache`/`orderOffline`, включая 401, 404 и прочие ошибки API (`web/src/worker/home-page.tsx:51-54`, `web/src/worker/timer-page.tsx:74-77`). Это даёт неверный текст и скрывает причину ошибки; `cachedGet` как раз различает эти статусы (`web/src/worker/offline-cache.ts:69-80`).
- ⚠️ Cannot verify from diff — заявленные исполнителем полные прогоны не перепроверялись по условиям пакета; отчёт содержит их выводы, но живую приёмку и браузерный service-worker-контекст этот diff не доказывает (`.superpowers/sdd/2026-11-04-bulat-part1-worker/task-14-report.md:42-92`).

## Issues

### Critical (Must Fix)

None.

### Important (Should Fix)

- `web/src/worker/home-page.tsx:51-54` и `web/src/worker/timer-page.tsx:74-77`: UI считает любую ошибку равной отсутствию сети и кэша. После 401/404 кэш удалён, а после 5xx он должен остаться неизменным, но пользователь всё равно видит offline-сообщение. Это противоречит условию показа строки и маскирует авторизацию, отсутствие заказа и серверную ошибку. Ограничить этот UI-режим `ApiError.status === 0` с отсутствием кэша, остальные ошибки обрабатывать отдельно.

### Minor (Nice to Have)

- `web/src/worker/home-page.tsx:84-101`: `ordersMap` создаётся заново при каждом рендере и входит в зависимости эффекта. Таймер обновляет `now` каждую секунду (`web/src/worker/home-page.tsx:73-75`), поэтому для отсутствующего заказа эффект повторяет `cachedGet` каждую секунду; при 404/5xx это превращается в повторные сетевые запросы. Стабилизировать карту/зависимость и дедуплицировать загрузку.
- `web/src/worker/offline.test.tsx:29-89`: тест проверяет очистку после 401, но не утверждает `status === 401`, не проверяет 404 и сохранение кэша на прочих ошибках, хотя это отдельные ветви контракта `cachedGet` (`web/src/worker/offline-cache.ts:69-80`).
- `web/src/worker/offline.test.tsx:91-196`: интеграционный сценарий покрывает телефон, но не проверяет отказ кэша `me` с чужим `kind`, повтор `WorkerMeProvider` по `online`, отсутствие кнопок при отсутствии кэша заказа и ошибку списка заказов. Эти сценарии прямо перечислены в брифе и сейчас не защищены тестом.

## Strengths

- Интеграционный тест действительно проходит через `WorkerApp`, `MemoryRouter`, IndexedDB и реальные операции таймера/очереди, а не через ручной payload (`web/src/worker/offline.test.tsx:132-195`).
- Офлайн-ветка проверяет отсутствие сетевого вызова после перезапуска и восстанавливает номер заказа из кэша, участок таймера и доступность «Продолжить» (`web/src/worker/offline.test.tsx:159-195`).
- Исправление ложного «всё отправлено» локализовано в контракте `WorkerShell` и ветках устройства: неизвестный `owner` теперь явно отображается без статуса очереди (`web/src/worker/worker-shell.tsx:29-30`, `web/src/worker/worker-app.tsx:110`, `web/src/worker/worker-app.tsx:180`).
- Изменённые файлы не содержат адресов узлов, ключей, имён пулов шлюза или локальных путей машины; секретный токен используется только через существующий `workerFetch`.

## Вердикт

spec ❌ | quality changes requested

Причина: основная офлайн-механика соответствует брифу, но неверное отображение всех API-ошибок как отсутствия сети является наблюдаемым нарушением условия UI и требует исправления. Тестовые пробелы перечислены отдельно; тесты в этом ревью не запускались по контракту пакета.
