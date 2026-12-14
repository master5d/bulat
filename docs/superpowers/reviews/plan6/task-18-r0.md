# Task 18 — ревью диффа plan 6

## Spec compliance

- ✅ 4xx-отметки выводятся в отдельный список и снимаются кнопкой: `web/src/worker/rejected-page.tsx:144-175,177-211`.
- ✅ На планшете список фильтруется по вошедшему рабочему, а маршрут находится внутри ветки активной kiosk-сессии: `web/src/worker/rejected-page.tsx:150-153`, `web/src/worker/worker-app.tsx:122-190`.
- ✅ Строка показывает номер заказа из кэша с fallback, участок, интервал либо дату и количество, и причину через `ApiError`/`errorText`: `web/src/worker/rejected-page.tsx:155-165,183-206`.
- ✅ Queue badge показывает rejected и pending одновременно, а rejected-ссылка ведёт на `/w/rejected`: `web/src/worker/queue-status.tsx:93-115`.
- ✅ Сбой чтения IndexedDB делает статус `null` и пишет `console.error("worker_queue_status_failed", err)`; оболочка не рисует badge при `null`: `web/src/worker/use-flush.ts:41-52,126-133`, `web/src/worker/worker-shell.tsx:34-36`.
- ❌ Timer actions обёрнуты в обработку ошибок, кнопка «Пауза» скрыта для забытого таймера: `web/src/worker/timer-page.tsx:173-213,240-300,427-445`. Однако локальная ошибка неверного времени выводится без `role="alert"`: `web/src/worker/timer-page.tsx:244-250,384-395`.
- ✅ Добавлены требуемые строки локализации и audit-line: `web/src/i18n/ru.ts:45-50,72-74`, `logs/desops.log:29`.
- ❌ Требуемое покрытие тестами выполнено не полностью: новый тест проверяет только две rejected-записи и dismiss, но не создаёт pending-запись и не проверяет badge/link: `web/src/worker/rejected.test.tsx:255-266,275-290`. В диффе нет нового сценария `timer actions show errors` в `web/src/worker/timer.test.tsx`, и нет отдельного сценария `flush status unknown on storage failure` в `web/src/worker/shell.test.tsx`; изменён только существующий тест badge: `web/src/worker/shell.test.tsx:292-316`.
- ⚠️ Cannot verify from diff — фактические результаты полного прогона не перепроверялись по условию пакета; в отчёте исполнителя заявлены 208 vitest-тестов вместо ожидаемых 210 и ошибка полного pytest: `.superpowers/sdd/2026-11-04-bulat-part1-worker/task-18-report.md:23-50`.

## Issues

### Important

1. `web/src/worker/timer-page.tsx:244-250,384-395` — ошибка `invalid_end`, обнаруженная до вызова `finishTimer`, записывается в `endError`, но `<p>` не имеет `role="alert"`. При неверном времени окончания пользователь получает текстовое сообщение, не объявленное accessibility-уведомлением, тогда как интерфейс задачи требует `invalid_end` в `role="alert"`. Это также оставляет заявленный сценарий ошибки таймера непроверенным.

2. `web/src/worker/timer.test.tsx` — в диффе отсутствует обязательный сценарий `timer actions show errors`: нет проверки отсутствия «Паузы» у забытого таймера, `invalid_end` в alert и ошибки IndexedDB для `startTimer`. `web/src/worker/shell.test.tsx:292-316` меняет существующий тест, но не добавляет требуемую проверку неизвестного статуса и `console.error`. Регрессии в этих ветках могут пройти приёмку без тестового сигнала.

3. `web/src/worker/rejected.test.tsx:255-290` — новый тест не создаёт третью pending-запись и не проверяет одновременно два числа в badge и переход по ссылке, хотя это часть сценария из брифа. Реализованный `QueueStatusBadge` выглядит соответствующим, но его интеграция с экраном rejected этим тестом не зафиксирована.

## Strengths

- Rejected records не блокируют очередь и отображаются с исходными `status`/`code`; экран корректно использует общий `errorText` вместо дублирования маппинга ошибок.
- Фильтрация планшетных записей привязана к `workerId`, а маршрут не вынесен за пределы проверенной kiosk-ветки.
- `useFlush` различает неизвестное состояние и подтверждённое «всё отправлено», не маскируя ошибку IndexedDB нулевыми счётчиками.
- Все четыре пользовательских действия таймера, включая подтверждение количества, имеют путь показа ошибки; для забытого running timer кнопка паузы действительно скрывается.
- В изменённых файлах не обнаружены адреса узлов, ключи шлюза, имена пулов или локальные пути машины; секреты в диффе не добавляются.

## Вердикт

spec ❌

quality changes requested
